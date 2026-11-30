from datetime import datetime, timedelta
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile
from zoneinfo import ZoneInfo

import requests
from django.conf import settings
from django.utils import timezone
from rest_framework_simplejwt.tokens import AccessToken

from core.models import AssistantConfiguration, AssistantUsage, Shift, TimeEntry, User
from core.shift_slots import ShiftSlot

api = 'https://app.aplus-solution.de/api'
session = requests.Session()

def check(condition, label):
    if not condition:
        raise SystemExit(f'QA FAILED: {label}')
    print(f'QA OK: {label}', flush=True)

def call(method, path, code, user=None, **kwargs):
    headers = {}
    if user is not None:
        token = AccessToken.for_user(user)
        token.set_exp(lifetime=timedelta(minutes=2))
        headers['Authorization'] = f'Bearer {token}'
    response = session.request(method, f'{api}/{path}', headers=headers, timeout=(5, 42), **kwargs)
    if response.status_code != code:
        raise SystemExit(f'QA FAILED: {method} {path.split("/")[0]} returned {response.status_code}, expected {code}')
    return response

active = User.objects.filter(is_active=True, deletion_requested_at__isnull=True)
admin = active.filter(role=User.Role.ADMIN).order_by('pk').first()
worker = active.filter(role=User.Role.WORKER, worker_profile__active=True, worker_profile__time_entries__clock_out__isnull=False).order_by('pk').first()
check(bool(admin and worker), 'active admin and employee available')
check(bool(settings.OPENAI_API_KEY), 'existing production provider configured')
check(call('GET', 'status/ready/', 200).json()['status'] == 'ok', 'public production readiness')
call('GET', 'assistant/status/', 401)
for user, allowed in [(admin, True), (worker, False)]:
    check(call('GET', 'assistant/status/', 200, user).json() == {'enabled': allowed}, f'JWT and assistant visibility for {user.role}')
    call('GET', 'auth/me/', 200, user)
for role in (User.Role.MANAGER, User.Role.CLIENT):
    user = active.filter(role=role).order_by('pk').first()
    if user:
        check(call('GET', 'assistant/status/', 200, user).json() == {'enabled': False}, f'visibility for {role}')
        call('GET', 'assistant/conversations/', 403, user)
call('GET', 'assistant/conversations/', 403, worker)
config = AssistantConfiguration.objects.get(pk=1)
check(config.enabled and not config.allow_managers, 'admin-only production AI configuration')

berlin = ZoneInfo('Europe/Berlin')
now = timezone.now().astimezone(berlin)
month = datetime(now.year, now.month, 1, tzinfo=berlin)
next_month = datetime(now.year + (now.month == 12), now.month % 12 + 1, 1, tzinfo=berlin)
worker_rows = TimeEntry.objects.filter(worker=worker.worker_profile, clock_out__isnull=False, clock_in__gte=month, clock_in__lt=next_month).select_related('shift')
reply = call('GET', 'attendance/home/', 200, worker).json()
check(reply['month_worked_minutes'] == sum(entry.worked_minutes for entry in worker_rows), 'employee month totals equal Berlin calendar-month DB totals')
admin_history = call('GET', 'attendance/history/', 200, admin).json()
check(admin_history['count'] == len(admin_history['history']), 'admin attendance history serves the calendar-month web filter')

start = now.date() - timedelta(days=7)
end = now.date() - timedelta(days=1)
conv = call('POST', 'assistant/conversations/', 201, admin, json={}).json()['id']
try:
    created = timezone.now()
    path = f'assistant/conversations/{conv}/turns/'
    question = f'Welche offenen Schichten gab es im Dienstplan vom {start:%d.%m.%Y} bis zum {end:%d.%m.%Y}?'
    response = call('POST', path, 200, admin, json={'id': str(uuid4()), 'question': question})
    import json
    events = [json.loads(line) for line in response.content.decode('utf-8').splitlines()]
    turn = next((event['turn'] for event in events if event['event'] == 'turn'), {})
    check(turn.get('state') == 'done' and turn.get('result', {}).get('status') == 'ok' and turn.get('plan', {}).get('tool') == 'open_shifts', 'real OpenAI request returns verified production schedule report')
    check(turn['plan']['start'] == start.isoformat() and turn['plan']['end'] == end.isoformat(), 'explicit report dates preserved')
    lower = datetime.combine(start, datetime.min.time(), tzinfo=berlin)
    upper = datetime.combine(end + timedelta(days=1), datetime.min.time(), tzinfo=berlin)
    shifts = Shift.objects.filter(starts_at__gte=lower, starts_at__lt=upper, status__in=[Shift.Status.PUBLISHED, Shift.Status.CONFIRMED])
    expected = ShiftSlot.objects.filter(shift__in=shifts, status=ShiftSlot.Status.OPEN, worker__isnull=True).count()
    expected += sum(max(1, n) for n in shifts.filter(slots__isnull=True, worker__isnull=True, is_open=True).values_list('required_count', flat=True))
    check(turn['result']['totals'][0]['open_slots'] == expected, 'AI report count matches independent production query')
    evidence = f"{path}{turn['id']}/evidence/"
    pdf = call('GET', f'{evidence}?file=pdf', 200, admin)
    check(pdf.content.startswith(b'%PDF-') and b'%%EOF' in pdf.content[-1024:], 'PDF payload integrity')
    with ZipFile(BytesIO(call('GET', f'{evidence}?file=xlsx', 200, admin).content)) as xlsx:
        check(xlsx.testzip() is None and 'xl/workbook.xml' in xlsx.namelist(), 'Excel workbook integrity')
    csv = call('GET', f'{evidence}?file=csv', 200, admin)
    check('text/csv' in csv.headers['Content-Type'] and len(csv.content) > 20, 'CSV export')
    usage = AssistantUsage.objects.filter(actor=admin, operation='chat', created_at__gte=created, outcome='ok', tool='open_shifts').latest('created_at')
    check(usage.input_tokens > 0 and usage.output_tokens > 0, 'production provider token metering')
    print(f'KI_MODEL={usage.model} INPUT_TOKENS={usage.input_tokens} OUTPUT_TOKENS={usage.output_tokens} LATENCY_MS={usage.latency_ms}')
finally:
    call('DELETE', f'assistant/conversations/{conv}/', 204, admin)
