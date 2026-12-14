"""Read-only, start-date-based operational reporting for the company admin scope."""
from collections import defaultdict
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta
from difflib import SequenceMatcher
import re
import unicodedata
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db import connection, transaction
from django.db.models import Exists, F, OuterRef, Q
from django.utils import timezone

from .models import AuditLog, ClientCompany, EmployeeMasterData, Shift, TimeEntry, User, WorkerProfile, WorkingTimeAccountRecord
from .shift_slots import ShiftSlot
from .workforce_scope import CANONICAL_POSITIONS, normalize


BERLIN = ZoneInfo('Europe/Berlin')
MAX_ROWS = 25_000
WORK_TOOLS = {'employee_work', 'customer_work', 'event_work'}
SCHEDULE_TOOLS = {'schedule', 'open_shifts', 'employees_without_shift'}
REPORT_TOOLS = WORK_TOOLS | SCHEDULE_TOOLS | {'planned_actual', 'changed_shifts', 'employee_dates', 'employee_balances'}
VERIFIED = Q(approved=True) | Q(wiw_time_id__isnull=False) & ~Q(wiw_time_id='')
PUBLISHED = (Shift.Status.PUBLISHED, Shift.Status.CONFIRMED, Shift.Status.COMPLETED)
CHANGE_ACTIONS = (
    'shift.card_updated', 'shift.card_bulk_updated', 'shift.card_split_updated',
    'shift.admin_assigned', 'shift.assigned', 'shift.card_deleted',
    'shift.claimed', 'shift.released_to_pool', 'shift.confirmation_changed',
)
POSITION_ALIASES = {
    'SL': {'sl', *(normalize(value).replace(' ', '') for value in CANONICAL_POSITIONS['Serviceleitung'])},
    'SK': {'sk', *(normalize(value).replace(' ', '') for value in CANONICAL_POSITIONS['Servicekraft'])},
}


class ReportLimit(Exception):
    pass


@contextmanager
def query_budget():
    if connection.vendor != 'postgresql':
        yield
        return
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL statement_timeout = '5s'")
        yield


def local_day(value):
    return value.astimezone(BERLIN).date()


def boundary(value):
    return datetime.combine(date.fromisoformat(value), time.min, BERLIN)


def workers():
    return WorkerProfile.objects.filter(user__role=User.Role.WORKER).exclude(
        user__email__iendswith='@sync.invalid',
    ).exclude(user__deletion_requested_at__isnull=False)


def worker_name(worker):
    return worker.user.get_full_name() or worker.display_name or worker.employee_number


def name_key(value):
    value = value.casefold().replace('ي', 'ی').replace('ك', 'ک')
    value = re.sub(r'(?<=[aou])e', '', value)
    letters = unicodedata.normalize('NFKD', value)
    return ' '.join(''.join(char if char.isalnum() else ' ' for char in letters
                            if not unicodedata.combining(char)).split())


def directory_match(query, candidates):
    key = name_key(query)
    if not key:
        return []
    scored = []
    for obj, aliases in candidates:
        labels = [name_key(label) for label in aliases if label]
        if key in labels:
            score = 1.0
        elif any(set(key.split()) <= set(label.split()) or label.startswith(key)
                 or any(token.startswith(key) for token in label.split()) for label in labels) and len(key) >= 3:
            score = .95
        else:
            score = max((SequenceMatcher(None, key, part).ratio()
                         for label in labels for part in (label, *label.split())), default=0)
            if len(key) < 4 or score < .82:
                continue
            score = min(score, .93)
        scored.append((score, obj))
    if not scored:
        return []
    best = max(score for score, _ in scored)
    return [obj for score, obj in scored if score >= best - (.01 if best == 1 else .07)]


def resolve(plan):
    """Resolve only in the caller's company directory, including archived workers."""
    plan = dict(plan)
    if plan.get('employees'):
        directory = list(workers().select_related('user').order_by('user__last_name', 'pk')[:MAX_ROWS + 1])
        if len(directory) > MAX_ROWS:
            raise ReportLimit
        candidates = [(worker, (worker_name(worker), worker.display_name, worker.employee_number)) for worker in directory]
        ids = []
        for query in plan['employees']:
            matches = directory_match(query, candidates)
            if len(matches) != 1:
                return plan, {'status': 'ambiguous' if matches else 'not_found', 'query': query,
                              'choices': [{'name': worker_name(w), 'code': w.employee_number} for w in matches[:8]]}
            ids.append(str(matches[0].pk))
        plan['worker_ids'] = list(dict.fromkeys(ids))
    if plan.get('customer'):
        candidates = [(client, (client.name, client.customer_number)) for client in
                      ClientCompany.objects.only('id', 'name', 'customer_number').order_by('name')[:MAX_ROWS + 1]]
        if len(candidates) > MAX_ROWS:
            raise ReportLimit
        matches = directory_match(plan['customer'], candidates)
        if len(matches) != 1:
            return plan, {'status': 'ambiguous' if matches else 'not_found', 'query': plan['customer'],
                          'choices': [{'name': c.name, 'code': c.customer_number} for c in matches[:8]]}
        plan['customer_id'] = str(matches[0].pk)
    return plan, None


def position_role(name):
    key = normalize(name).replace(' ', '')
    return next((role for role, aliases in POSITION_ALIASES.items() if key in aliases), 'other' if key else '')


def bounded(query):
    for index, item in enumerate(query[:MAX_ROWS + 1].iterator(chunk_size=500)):
        if index == MAX_ROWS:
            raise ReportLimit
        yield item


def range_filter(query, field, plan):
    if plan.get('start'):
        query = query.filter(**{f'{field}__gte': boundary(plan['start'])})
    if plan.get('end'):
        stop = boundary(plan['end']) + timedelta(days=1)
        query = query.filter(**{f'{field}__lt': stop})
    return query


def linked_filters(query, plan, prefix=''):
    if plan.get('customer_id'):
        query = query.filter(**{f'{prefix}client_id': plan['customer_id']})
    if plan.get('event'):
        query = query.filter(**{f'{prefix}event_number__iexact': plan['event']})
    return query


def work_rows(plan):
    query = TimeEntry.objects.filter(worker__in=workers()).select_related(
        'worker__user', 'shift__position', 'shift__client',
    ).order_by('clock_in', 'pk')
    query = linked_filters(range_filter(query, 'clock_in', plan), plan, 'shift__')
    if plan.get('worker_ids'):
        query = query.filter(worker_id__in=plan['worker_ids'])
    for entry in bounded(query):
        shift = entry.shift
        role = position_role(shift.position.name) if shift else ''
        if plan.get('role') and role != plan['role']:
            continue
        source = 'historical' if entry.wiw_time_id else 'approved' if entry.approved else 'pending'
        if plan.get('approval') == 'approved' and not entry.approved:
            continue
        if plan.get('approval') == 'pending' and source != 'pending':
            continue
        if plan.get('approval', 'verified') == 'verified' and source == 'pending':
            yield {'excluded': 'pending'}
            continue
        if not entry.clock_out or entry.clock_out <= entry.clock_in or entry.clock_out > timezone.now():
            yield {'excluded': 'incomplete'}
            continue
        if shift and shift.status == Shift.Status.CANCELLED:
            yield {'excluded': 'cancelled_link'}
            continue
        gross = (entry.clock_out.astimezone(UTC) - entry.clock_in.astimezone(UTC)) // timedelta(minutes=1)
        pause = entry.effective_break_minutes
        if pause > gross or gross == 0:
            yield {'excluded': 'invalid_duration'}
            continue
        yield {
            'date': local_day(entry.clock_in).isoformat(), 'name': worker_name(entry.worker),
            'entity': str(entry.worker_id), 'kind': 'worker',
            'start': entry.clock_in.astimezone(BERLIN).isoformat(),
            'end': entry.clock_out.astimezone(BERLIN).isoformat(),
            'gross_minutes': gross, 'break_minutes': pause, 'net_minutes': gross - pause,
            'source': source, 'record_id': str(entry.pk), 'entry_approved': entry.approved, 'role': role, 'shift': str(entry.shift_id or ''),
            'customer': shift.client.name if shift else '', 'customer_id': str(shift.client_id) if shift else '',
            'event': shift.event_number if shift else '', 'freshness': entry.updated_at.isoformat(),
            'break_source': 'entry' if entry.break_minutes is not None else 'planned' if shift else 'missing',
        }


def summarize_work(rows):
    days = {row['date'] for row in rows}
    shifts = {(row['entity'], row['shift']) for row in rows if row['shift']}
    net = sum(row['net_minutes'] for row in rows)
    return {'worked_shifts': len(shifts), 'working_days': len(days), 'entries': len(rows),
            'gross_minutes': sum(row['gross_minutes'] for row in rows),
            'break_minutes': sum(row['break_minutes'] for row in rows), 'net_minutes': net,
            'average_minutes': (2 * net + len(days)) // (2 * len(days)) if days else None,
            'unlinked_entries': sum(not row['shift'] for row in rows),
            'historical_entries': sum(row['source'] == 'historical' for row in rows),
            'pending_entries_included': sum(row['source'] == 'pending' for row in rows)}


def roster(plan):
    query = Shift.objects.select_related('client', 'position', 'worker__user')
    if plan['tool'] == 'employees_without_shift':
        query = query.filter(
            ends_at__gt=boundary(plan['start']),
            starts_at__lt=boundary(plan['end']) + timedelta(days=1),
        )
    else:
        query = range_filter(query, 'starts_at', plan)
    query = linked_filters(query, plan)
    status = plan.get('schedule_status', 'published')
    query = query.filter(status__in=PUBLISHED if status == 'published' else [status]) if status != 'all' else query
    return query


def slot_rows(plan):
    shifts = roster(plan)
    active_slots = ShiftSlot.objects.exclude(status=ShiftSlot.Status.CANCELLED)
    if plan.get('schedule_status') in {'all', 'cancelled'}:
        active_slots = ShiftSlot.objects.all()
    slots = active_slots.filter(shift__in=shifts).select_related('shift__client', 'shift__position', 'worker__user')
    if plan['tool'] == 'open_shifts':
        slots = slots.filter(status=ShiftSlot.Status.OPEN, worker__isnull=True).exclude(shift__status=Shift.Status.COMPLETED)
    if plan.get('worker_ids'):
        slots = slots.filter(worker_id__in=plan['worker_ids'])
    for slot in bounded(slots.order_by('shift__starts_at', 'pk')):
        yield scheduled_row(slot.shift, slot.worker, slot.status, slot.updated_at)
    # Pre-slot records can still have a legacy assignment or an open shift.
    fallback = shifts.annotate(has_slot=Exists(ShiftSlot.objects.filter(shift_id=OuterRef('pk')))).filter(has_slot=False)
    if plan['tool'] == 'open_shifts':
        fallback = fallback.filter(worker__isnull=True, is_open=True).exclude(status=Shift.Status.COMPLETED)
    if plan.get('worker_ids'):
        fallback = fallback.filter(worker_id__in=plan['worker_ids'])
    for shift in bounded(fallback.order_by('starts_at', 'pk')):
        if shift.worker_id:
            yield scheduled_row(shift, shift.worker, 'claimed', shift.updated_at)
        else:
            for _ in range(max(1, min(shift.required_count, MAX_ROWS + 1))):
                yield scheduled_row(shift, None, 'open' if shift.is_open else 'unassigned', shift.updated_at)


def scheduled_row(shift, worker, status, updated):
    gross = max(0, (shift.ends_at.astimezone(UTC) - shift.starts_at.astimezone(UTC)) // timedelta(minutes=1))
    return {'date': local_day(shift.starts_at).isoformat(), 'name': worker_name(worker) if worker else '',
            'entity': str(worker.pk) if worker else '', 'kind': 'worker' if worker else '',
            'start': shift.starts_at.astimezone(BERLIN).isoformat(), 'end': shift.ends_at.astimezone(BERLIN).isoformat(),
            'shift': str(shift.pk), 'status': shift.status, 'assignment': status,
            'customer': shift.client.name, 'customer_id': str(shift.client_id), 'event': shift.event_number,
            'role': position_role(shift.position.name), 'gross_minutes': gross,
            'break_minutes': min(gross, shift.break_minutes), 'net_minutes': max(0, gross - shift.break_minutes),
            'freshness': max(updated, shift.updated_at).isoformat()}



def changed_shifts(plan):
    # Date filters refer to the audit event, not the current start of a moved shift.
    query = range_filter(AuditLog.objects.filter(object_type='Shift', action__in=CHANGE_ACTIONS), 'created_at', plan)
    events = list(bounded(query.order_by('-created_at', 'pk')))
    object_ids = []
    for event in events:
        try:
            object_ids.append(UUID(event.object_id))
        except ValueError:
            continue
    shifts = {}
    for offset in range(0, len(object_ids), 500):
        shifts.update(Shift.objects.filter(pk__in=object_ids[offset:offset + 500]).select_related('client', 'position').in_bulk())
    shifts = {str(key): value for key, value in shifts.items()}
    rows = []
    for event in events:
        shift = shifts.get(event.object_id)
        row = {'date': local_day(event.created_at).isoformat(), 'change': event.action,
               'change_time': event.created_at.astimezone(BERLIN).isoformat(),
               'freshness': event.created_at.isoformat(), 'shift': event.object_id}
        if shift:
            row.update(customer=shift.client.name, event=shift.event_number, role=position_role(shift.position.name),
                       start=shift.starts_at.astimezone(BERLIN).isoformat(), status=shift.status)
        rows.append(row)
    return rows


def employee_dates(plan):
    rows = []
    for worker in workers().filter(pk__in=plan['worker_ids']).select_related('user'):
        master = EmployeeMasterData.objects.filter(worker=worker).only('data', 'verified_at', 'updated_at').first()
        raw = master.data.get('entry_date') if master and isinstance(master.data, dict) else None
        start = None
        for date_format in ('%Y-%m-%d', '%d.%m.%Y'):
            try:
                start = datetime.strptime(str(raw), date_format).date().isoformat()
                break
            except ValueError:
                continue
        first = TimeEntry.objects.filter(VERIFIED, worker=worker, clock_out__gt=F('clock_in'),
                                         clock_out__lte=timezone.now()).exclude(
            shift__status=Shift.Status.CANCELLED,
        ).order_by('clock_in', 'pk').values_list('clock_in', 'updated_at').first()
        rows.append({'name': worker_name(worker), 'entity': str(worker.pk), 'kind': 'worker', 'employment_date': start,
                     'employment_date_verified': bool(master and master.verified_at and start),
                     'first_working_day': local_day(first[0]).isoformat() if first else None,
                     'freshness': max((value.isoformat() for value in (master.updated_at if master else None,
                                                                       first[1] if first else None) if value), default='')})
    return rows


def balances(plan):
    query = WorkingTimeAccountRecord.objects.filter(worker__in=workers(), worker_id__in=plan['worker_ids'])
    if plan.get('start'):
        query = query.filter(year_month__gte=date.fromisoformat(plan['start']).replace(day=1))
    if plan.get('end'):
        query = query.filter(year_month__lte=date.fromisoformat(plan['end']).replace(day=1))
    from .working_time import _statement_map, record_dict
    records = list(bounded(query.select_related(
        'worker__user', 'worker__master_data',
    ).order_by('year_month', 'worker_id')))
    statements = _statement_map(records)
    output = []
    for record in records:
        data = record_dict(record, statements.get((str(record.worker_id), record.year_month)))
        target_verified = not data['historical_soll_unverified']
        output.append({
            'date': data['year_month'], 'name': worker_name(record.worker), 'kind': 'worker',
            'entity': str(record.worker_id), 'actual_hours': data['ist_hours'],
            'target_hours': data['soll_hours'] if target_verified else None,
            'difference_hours': data['difference_hours'] if target_verified else None,
            'balance_hours': data['saldo_cumulative'], 'freshness': record.updated_at.isoformat(),
            'balance_open': data['is_open_month'], 'target_verified': target_verified,
        })
    return output


def overlaps(rows):
    latest_end = {}
    total = 0
    for row in rows:
        worker = row['entity']
        start, end = datetime.fromisoformat(row['start']), datetime.fromisoformat(row['end'])
        if worker in latest_end and start < latest_end[worker]:
            total += 1
        latest_end[worker] = max(end, latest_end.get(worker, end))
    return total


def result_for(plan):
    tool = plan['tool']
    warnings = defaultdict(int)
    totals = []
    if tool in WORK_TOOLS:
        rows = []
        for entry in work_rows(plan):
            if 'excluded' in entry:
                warnings[entry['excluded']] += 1
            elif tool == 'customer_work' and not entry['customer_id']:
                warnings['missing_customer'] += 1
            elif tool == 'event_work' and not entry['event']:
                warnings['unlinked_entries'] += 1
            else:
                rows.append(entry)
        warnings['overlaps'] = overlaps(rows)
        warnings['missing_break'] = sum(row['break_source'] == 'missing' for row in rows)
        warnings['planned_break'] = sum(row['break_source'] == 'planned' for row in rows)
        group = plan.get('group', 'none')
        groups = defaultdict(list)
        for row in rows:
            key = (row['entity'], row['name'])
            if tool == 'customer_work':
                key = (row['customer_id'], row['customer'])
            if tool == 'event_work':
                key = (row['event'], row['event'])
            period = row['date'][:4 if group == 'year' else 7] if group != 'none' else ''
            groups[(*key, period)].append(row)
        if tool == 'employee_work' and group == 'none':
            for worker in workers().filter(pk__in=plan.get('worker_ids', [])).select_related('user'):
                groups[(str(worker.pk), worker_name(worker), '')]
        for (entity, label, period), group_rows in groups.items():
            totals.append({'entity': entity, 'name': label, 'period': period, **summarize_work(group_rows)})
        totals.sort(key=lambda item: (-item['net_minutes'], item['name'], item['period'])
                    if tool != 'employee_work' else (item['name'], item['period']))
        if tool == 'employee_work':
            for item in totals:
                item['kind'] = 'worker'
        if tool == 'customer_work':
            for item in totals:
                item['kind'] = 'client'
        source = 'TimeEntry'
    elif tool in SCHEDULE_TOOLS or tool == 'planned_actual':
        rows = []
        for index, row in enumerate(slot_rows(plan)):
            if index >= MAX_ROWS:
                raise ReportLimit
            if not plan.get('role') or row['role'] == plan['role']:
                rows.append(row)
        rows.sort(key=lambda row: (row['date'], row['start']))
        totals = [{'scheduled_slots': len(rows), 'open_slots': sum(row['assignment'] == 'open' for row in rows),
                   'unassigned_slots': sum(row['assignment'] in {'open', 'unassigned'} for row in rows)}]
        source = 'Shift + ShiftSlot'
        if tool == 'schedule':
            assigned = [row for row in rows if row['assignment'] == 'claimed']
            totals[0].update(gross_minutes=sum(row['gross_minutes'] for row in assigned),
                             break_minutes=sum(row['break_minutes'] for row in assigned),
                             net_minutes=sum(row['net_minutes'] for row in assigned))
        if tool == 'employees_without_shift':
            assigned = {row['entity'] for row in rows if row['assignment'] == 'claimed'}
            rows = [{'name': worker_name(worker), 'entity': str(worker.pk), 'kind': 'worker'}
                    for worker in bounded(workers().filter(active=True, user__is_active=True).exclude(pk__in=assigned)
                                          .select_related('user').order_by('user__last_name', 'pk'))]
            totals = [{'employees_without_shift': len(rows)}]
        if tool == 'planned_actual':
            actual = result_for({**plan, 'tool': 'employee_work'})
            planned = sum(row['net_minutes'] for row in rows if row['assignment'] == 'claimed')
            totals[0].update(planned_minutes=planned,
                             actual_minutes=sum(row['net_minutes'] for row in actual['totals']))
            warnings.update(actual['warnings'])
            rows = [{**row, 'record_type': 'planned'} for row in rows]
            rows.extend({**row, 'record_type': 'actual'} for row in actual['rows'])
            if len(rows) > MAX_ROWS:
                raise ReportLimit
            source += ' + TimeEntry'
    elif tool == 'changed_shifts':
        rows = changed_shifts(plan)
        totals = [{'change_count': len(rows)}]
        warnings['missing_shift'] = sum('start' not in row for row in rows)
        source = 'AuditLog + Shift'
    elif tool == 'employee_dates':
        rows = employee_dates(plan)
        source = 'EmployeeMasterData + TimeEntry'
    elif tool == 'employee_balances':
        rows = balances(plan)
        source = 'WorkingTimeAccountRecord'
    else:
        raise ValueError('Unknown assistant report')
    return {'status': 'ok', 'source': source, 'rows': rows, 'totals': totals,
            'warnings': {key: value for key, value in warnings.items() if value},
            'freshness': max((row.get('freshness', '') for row in rows), default=''),
            'as_of': timezone.now().isoformat()}
