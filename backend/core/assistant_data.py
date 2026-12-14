"""Approved read-only projections for the conversational assistant."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from django.db.models import Q
from django.utils import timezone

from . import assistant_reporting as reports
from .models import ClientCompany, ClientOrder, Contract, PayrollStatement, TimeOffRequest, WorkingTimeAccountRecord
from .premium_services import estimated_slot_labor_cost, hours
from .shift_slots import ShiftSlot
from .working_time import _statement_map, absence_summary_map, iter_months, record_dict


TOOLS = {
    'time_account': (
        'Authoritative overtime and Working Time Account (AZK/Überstunden/اضافه‌کاری), '
        'historical monthly actual, target, period differences, opening/closing/carry, and paid hours. '
        'Use for overtime even when phrased imperfectly. Empty employees with a period compares everyone. '
        'For a named employee and no period the range is the current Gregorian year.',
        ('employees', 'start', 'end', 'group', 'sort'),
    ),
    'employee_directory': (
        'Current and archived workforce, employment type, active status, current contractual monthly hours.',
        ('employees',),
    ),
    'employment_history': (
        'Dated signed worker contracts. Use employee_dates separately for verified master-data entry dates.',
        ('employees', 'start', 'end'),
    ),
    'customer_orders': (
        'Customer orders and requested staffing, distinct from scheduled or completed assignments.',
        ('customer', 'start', 'end'),
    ),
    'customer_directory': ('Customer organization names and active status.', ('customer',)),
    'customer_scheduled_cost': (
        'Administrator-only estimated scheduled base labor cost in EUR by customer, from assigned roster slots '
        'and current staff rates. For a cost question distinguish this available estimate from actual employer cost. '
        'A missing pay rate or cost allocation is not zero.',
        ('customer', 'start', 'end', 'group'),
    ),
    'absence_requests': (
        'Recorded leave and absence requests (including approved vacations and recorded sick leave), with dates '
        'and status. No medical details. Sickness classifications are administrator-only.',
        ('employees', 'start', 'end'),
    ),
    'payroll_gross': (
        'Imported/stored monthly gross payroll in EUR. Admin only. Not net pay, employer on-cost, '
        'or a cost allocated to a customer. Use for payroll reconciliation.',
        ('employees', 'start', 'end', 'group'),
    ),
}
ADMIN_ONLY = {'payroll_gross', 'employment_history', 'customer_scheduled_cost'}
DATED = {'time_account', 'customer_orders', 'absence_requests', 'payroll_gross', 'customer_scheduled_cost'}
ACCOUNT_SORTS = ['name', 'highest_balance', 'lowest_difference']


def selected_workers(plan):
    query = reports.workers().select_related('user')
    if 'worker_ids' in plan:
        query = query.filter(pk__in=plan['worker_ids'])
    return query


def months_for(plan):
    return [month for month in iter_months(date.fromisoformat(plan['start']).replace(day=1),
                                          date.fromisoformat(plan['end']).replace(day=1))]


def identity(worker):
    return {'name': reports.worker_name(worker), 'kind': 'worker', 'entity': str(worker.pk)}


def time_account(plan):
    months = months_for(plan)
    current = timezone.localdate().replace(day=1)
    elapsed = [month for month in months if month <= current]
    closed_calendar = [month for month in elapsed if month < current]
    records = list(reports.bounded(WorkingTimeAccountRecord.objects.filter(
        worker__in=selected_workers(plan), year_month__in=elapsed,
    ).select_related('worker__user', 'worker__master_data').order_by('year_month', 'worker_id')))
    statements = _statement_map(records)
    rows, totals = [], []
    series = defaultdict(dict)
    for record in records:
        statement = statements.get((str(record.worker_id), record.year_month))
        item = record_dict(record, statement)
        open_month = item['is_open_month']
        target_verified = not item['historical_soll_unverified']
        basis = item['balance_basis']
        payroll = item['payroll_statement'] or {}
        row = {
            **identity(record.worker), 'date': item['year_month'], 'record_id': str(record.pk),
            'actual_hours': None if open_month else item['ist_hours'],
            'target_hours': item['soll_hours'] if target_verified else None,
            'difference_hours': item['difference_hours'] if target_verified and not open_month else None,
            'opening_hours': item['carryover_previous'],
            'balance_hours': None if open_month else item['saldo_cumulative'],
            'monthly_balance_hours': None if open_month else item['monthly_balance_hours'],
            'adjustment_hours': item['manual_adjustment'],
            'reference_hours': (item['balance_reference_hours'] if not open_month
                                and (basis != 'soll_salary' or target_verified) else None),
            'paid_hours': None if open_month else payroll.get('lexware_paid_hours'),
            'paid_extra_entered_hours': item['paid_hours'],
            'recorded_paid_total_hours': str(record.paid_total_hours) if record.paid_total_hours is not None else None,
            'target_verified': target_verified, 'balance_open': open_month,
            'record_type': 'provisional' if record.year_month == current else 'account_month',
            'balance_basis': basis, 'reconciliation': item['reconciliation_status'],
            'entries': item['entry_count'], 'freshness': record.updated_at.isoformat(),
        }
        series[record.worker_id][record.year_month] = row
        rows.append(row)
    missing_accounts = 0
    for worker in reports.bounded(selected_workers(plan).order_by('user__last_name', 'pk')):
        by_month = series.get(worker.pk, {})
        if not by_month:
            missing_accounts += 1
            if not plan.get('worker_ids'):
                continue
        posted = {month: row for month, row in by_month.items() if not row['balance_open']}
        last = max(posted, default=None)
        missing = [month.strftime('%Y-%m') for month in closed_calendar if month not in posted]
        comparable = [posted[month] for month in closed_calendar
                      if month in posted and posted[month]['difference_hours'] is not None]
        complete = bool(closed_calendar) and len(comparable) == len(closed_calendar)
        first = by_month.get(months[0], {})
        last_closed = max((month for month in posted if month < current), default=None)
        summary = {
            **identity(worker), 'record_type': 'period_summary',
            'period': f"{months[0]:%Y-%m} – {months[-1]:%Y-%m}",
            'opening_hours': first.get('opening_hours'),
            'date': last.strftime('%Y-%m') if last else None,
            'balance_hours': posted[last]['balance_hours'] if last else None,
            'balance_open': bool(elapsed and elapsed[-1] == current),
            'closing_basis': ('provisional' if last == current else 'last_posted' if last else 'missing'),
            'ranking_eligible': bool(closed_calendar and last_closed == closed_calendar[-1]),
            'last_closed_period': last_closed.strftime('%Y-%m') if last_closed else None,
            'last_closed_balance_hours': posted[last_closed]['balance_hours'] if last_closed else None,
            'posted_months': len(posted), 'expected_closed_months': len(closed_calendar),
            'missing_closed_periods': ', '.join(missing),
            'comparable_months': len(comparable),
            'difference_hours': (str(sum(Decimal(row['difference_hours']) for row in comparable)) if complete else None),
            'actual_hours': str(sum(Decimal(row['actual_hours']) for row in comparable)) if complete else None,
            'target_hours': str(sum(Decimal(row['target_hours']) for row in comparable)) if complete else None,
        }
        totals.append(summary)
    sort = plan.get('sort')
    if sort in {'highest_balance', 'lowest_difference'}:
        field = 'last_closed_balance_hours' if sort == 'highest_balance' else 'difference_hours'
        direction = -1 if sort == 'highest_balance' else 1
        totals.sort(key=lambda row: (not row['ranking_eligible'], row[field] is None, direction * Decimal(row[field] or 0)))
    warnings = {'missing_accounts': missing_accounts} if missing_accounts else {}
    return rows, totals, 'WorkingTimeAccountRecord + payroll workspace (record_dict)', warnings


def employee_directory(plan):
    rows = [
        {**identity(worker), 'employment_type': worker.employment_type,
         'active': worker.active and worker.user.is_active, 'target_hours': worker.monthly_hours,
         'freshness': worker.updated_at.isoformat()}
        for worker in reports.bounded(selected_workers(plan).order_by('user__last_name', 'pk'))
    ]
    return rows, [{'employees': len(rows)}], 'WorkerProfile', {}


def employment_history(plan):
    query = Contract.objects.filter(worker__in=selected_workers(plan), status=Contract.Status.SIGNED)
    if plan.get('start'):
        query = query.filter(Q(ends_on__gte=plan['start']) | Q(ends_on__isnull=True))
    if plan.get('end'):
        query = query.filter(Q(starts_on__lte=plan['end']) | Q(starts_on__isnull=True))
    rows = [
        {**identity(contract.worker), 'start': contract.starts_on, 'end': contract.ends_on,
         'status': contract.status, 'freshness': contract.updated_at.isoformat()}
        for contract in reports.bounded(query.select_related('worker__user').order_by('starts_on', 'pk'))
    ]
    return rows, [], 'Contract (signed worker contracts)', {}


def customer_directory(plan):
    query = ClientCompany.objects.all()
    if plan.get('customer_id'):
        query = query.filter(pk=plan['customer_id'])
    rows = [
        {'name': client.name, 'kind': 'client', 'entity': str(client.pk), 'active': client.active,
         'freshness': client.updated_at.isoformat()}
        for client in reports.bounded(query.order_by('name', 'pk'))
    ]
    return rows, [], 'ClientCompany', {}


def customer_orders(plan):
    query = reports.range_filter(ClientOrder.objects.select_related('client'), 'starts_at', plan)
    if plan.get('customer_id'):
        query = query.filter(client_id=plan['customer_id'])
    rows = [
        {'name': order.client.name, 'customer': order.client.name, 'kind': 'client', 'entity': str(order.client_id),
         'date': reports.local_day(order.starts_at), 'start': order.starts_at.astimezone(reports.BERLIN),
         'end': order.ends_at.astimezone(reports.BERLIN), 'status': order.status,
         'requested_staff': order.requested_staff, 'freshness': order.updated_at.isoformat()}
        for order in reports.bounded(query.order_by('starts_at', 'pk'))
    ]
    return rows, [], 'ClientOrder (requested staff)', {}


def absence_requests(plan, administrator):
    query = TimeOffRequest.objects.filter(
        worker__in=selected_workers(plan), starts_on__lte=plan['end'], ends_on__gte=plan['start'],
    ).select_related('worker__user').order_by('starts_on', 'pk')
    requests = list(reports.bounded(query))
    rows = [
        {**identity(item.worker), 'start': item.starts_on, 'end': item.ends_on,
         'status': item.status, 'record_type': 'absence_request', 'freshness': item.updated_at.isoformat()}
        for item in requests
    ]
    # Reuse the payroll summary, including its distinct-day semantics and conservative
    # classification of legacy reasons. The raw reason and category labels stay local.
    workers = {item.worker_id: item.worker for item in requests if item.status == TimeOffRequest.Status.APPROVED}
    months = months_for(plan)
    if len(workers) * len(months) > reports.MAX_ROWS:
        raise reports.ReportLimit
    scope = [SimpleNamespace(worker_id=worker_id, year_month=month)
             for worker_id in workers for month in {months[0], months[-1]}]
    totals = []
    for (worker_id, month), summary in sorted(absence_summary_map(scope, starts_on=date.fromisoformat(plan['start']),
                                                      ends_on=date.fromisoformat(plan['end'])).items(), key=lambda entry: entry[0][1]):
        row = {**identity(workers[worker_id]), 'date': month.strftime('%Y-%m'),
               'absence_days': summary['absence_days'], 'vacation_days': summary['vacation_days']}
        if administrator:
            row['sick_days'] = summary['sick_days']
        totals.append(row)
    return rows, totals, 'TimeOffRequest + payroll absence summary (approved distinct days within period)', {}


def customer_scheduled_cost(plan):
    shifts = reports.roster({**plan, 'tool': 'schedule'})
    slots = ShiftSlot.objects.filter(shift__in=shifts, status=ShiftSlot.Status.CLAIMED,
                                     worker__in=reports.workers()).select_related('shift__client', 'worker')
    rows, groups = [], defaultdict(list)
    for slot in reports.bounded(slots.order_by('shift__starts_at', 'pk')):
        shift = slot.shift
        day = reports.local_day(shift.starts_at)
        net = hours(shift)
        cost = (estimated_slot_labor_cost(slot, scheduled_hours=net)
                if slot.worker.tariff_hourly_rate is not None else None)
        customer = shift.client
        period = day.strftime('%Y-%m') if plan.get('group') == 'month' else day.strftime('%Y') if plan.get('group') == 'year' else ''
        groups[(str(customer.pk), customer.name, period)].append(cost)
        rows.append({
            'name': customer.name, 'kind': 'client', 'entity': str(customer.pk), 'date': day,
            'planned_cost_eur': cost.quantize(Decimal('.01')) if cost is not None else None,
            'planned_hours': net.quantize(Decimal('.01')), 'record_id': str(slot.pk),
            'freshness': max(slot.updated_at, shift.updated_at, slot.worker.updated_at).isoformat(),
        })
    totals = [
        {'name': name, 'kind': 'client', 'entity': entity, 'period': period, 'scheduled_slots': len(values),
         'amounts_present': sum(value is not None for value in values),
         'planned_cost_eur': sum(values, Decimal(0)).quantize(Decimal('.01')) if all(
             value is not None for value in values) else None}
        for (entity, name, period), values in groups.items()
    ]
    return rows, totals, 'ShiftSlot + premium labor estimate (current rates, scheduled base cost)', {}


def payroll_gross(plan):
    query = PayrollStatement.objects.filter(worker__in=selected_workers(plan), period__in=months_for(plan))
    rows = [
        {**identity(item.worker), 'date': item.period.strftime('%Y-%m'),
         'gross_eur': item.gross_amount, 'freshness': item.updated_at.isoformat()}
        for item in reports.bounded(query.select_related('worker__user').order_by('period', 'worker_id'))
    ]
    groups = defaultdict(list)
    for row in rows:
        key = row['date'] if plan.get('group') == 'month' else row['date'][:4] if plan.get('group') == 'year' else ''
        groups[key].append((row['entity'], row['gross_eur']))
    totals = [
        {'period': key, 'entries': len(values), 'amounts_present': sum(value is not None for _, value in values),
         'subject_count': len({entity for entity, _ in values}),
         'gross_eur': sum((value for _, value in values), Decimal(0)) if all(value is not None for _, value in values) else None}
        for key, values in groups.items()
    ]
    return rows, totals, 'PayrollStatement (gross payroll, EUR)', {}


READERS = {
    'time_account': time_account, 'employee_directory': employee_directory, 'employment_history': employment_history,
    'customer_orders': customer_orders, 'customer_directory': customer_directory, 'payroll_gross': payroll_gross,
    'customer_scheduled_cost': customer_scheduled_cost,
}


def read(plan, administrator):
    tool = plan['tool']
    if tool in ADMIN_ONLY and not administrator:
        raise PermissionError
    if tool == 'absence_requests':
        rows, totals, source, warnings = absence_requests(plan, administrator)
    elif tool in READERS:
        rows, totals, source, warnings = READERS[tool](plan)
    elif tool in reports.REPORT_TOOLS:
        return reports.result_for(plan)
    else:
        raise ValueError('Unknown assistant report')
    return {
        'status': 'ok', 'rows': rows, 'totals': totals, 'source': source, 'warnings': warnings,
        'freshness': max((row.get('freshness', '') for row in rows), default=''),
        'as_of': timezone.now().isoformat(),
    }
