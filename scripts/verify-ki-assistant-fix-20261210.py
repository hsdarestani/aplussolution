from datetime import timedelta
from django.conf import settings
from django.utils import timezone
from core import assistant_intent as intent, assistant_reporting as reports
from core.models import AssistantConfiguration, Shift
from core.shift_slots import ShiftSlot

today = timezone.localdate()
args = dict(language='de', employees=['Example'], start='2026-10-01', end='2026-10-31', group='none',
            role='', approval='verified', customer='', event='', export='')
plan = intent.validate('employee_work', args, today, 'find Einsätze for Example in Nov. 2026')
assert plan['tool'] == 'schedule' and plan['start'] == '2026-11-01' and plan['end'] == '2026-11-30'
assert intent.validate('employee_work', args, today, 'How many assignments did Example actually work in November 2026?')['tool'] == 'employee_work'
assert len(intent.validate('employee_work', {**args, 'employees': [f'Example {i}' for i in range(24)]}, today)['employees']) == 24
assert intent.MAX_EMPLOYEES == 30
print('LIVE_ROUTING_AND_BULK_VALIDATION_OK', flush=True)

start, end = '2026-11-01', '2026-11-30'
shifts = Shift.objects.filter(starts_at__gte=reports.boundary(start), starts_at__lt=reports.boundary(end)+timedelta(days=1), status__in=reports.PUBLISHED)
slots = ShiftSlot.objects.filter(shift__in=shifts, status=ShiftSlot.Status.CLAIMED, worker__in=reports.workers())
worker_id = slots.order_by('pk').values_list('worker_id', flat=True).first()
assert worker_id is not None, 'No qualifying real scheduled worker'
expected = slots.filter(worker_id=worker_id).count() + shifts.filter(slots__isnull=True, worker_id=worker_id).count()
plan = {**plan, 'worker_ids': [str(worker_id)]}
with reports.query_budget():
    result = reports.result_for(plan)
assert expected > 0 and result['source'] == 'Shift + ShiftSlot' and len(result['rows']) == expected
assert all(row['entity'] == str(worker_id) for row in result['rows'])
assert result['totals'][0]['gross_minutes'] == sum(row['gross_minutes'] for row in result['rows'])
print('LIVE_SCHEDULE_DATA_MATCH_OK', flush=True)

config = AssistantConfiguration.objects.get(pk=1)
assert config.enabled and settings.OPENAI_API_KEY
provider_plan, _ = intent.interpret('find Einsätze in Nov. 2026', {}, '', config.model or settings.OPENAI_MODEL, today)
assert provider_plan['tool'] == 'schedule' and provider_plan['start'] == start and provider_plan['end'] == end
print('LIVE_PROVIDER_SCHEDULE_ROUTING_OK', flush=True)
