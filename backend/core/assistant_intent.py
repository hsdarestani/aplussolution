"""Legacy report descriptors and shared typed assistant filters."""
import re

from django.conf import settings
from rest_framework import serializers

from . import assistant_reporting as reports


MAX_EMPLOYEES = 30

TOOLS = {
    'employee_work': 'Time records, worked shifts and days, net/gross/break totals and history. Provide employee names, or an explicit period for an all-employee report.',
    'employee_dates': 'Employment start and first recorded work date. Requires employee names.',
    'employee_balances': 'Recorded monthly time-account balances and target/actual differences. Requires employee names.',
    'schedule': 'Scheduled assignments (Einsatz, Einsätze, Dienstplan, planned shifts, roster) and cancellations, even if attendance records are absent. Requires a bounded date range.',
    'open_shifts': 'Unfilled published schedule slots. Requires a bounded date range.',
    'employees_without_shift': 'Active employees without an assignment in the selected period, not a declaration of availability.',
    'changed_shifts': 'Logged edits, assignments and releases. Date range is when the change was logged.',
    'planned_actual': 'Compare planned assigned net minutes with verified actual net minutes over a bounded period.',
    'customer_work': 'Rank or report customers by recorded actual work. Requires a bounded date range.',
    'event_work': 'Actual work by structured event number. Requires a bounded date range.',
}
SCHEDULE = reports.SCHEDULE_TOOLS | {'planned_actual'}
NEEDS_RANGE = SCHEDULE | {'customer_work', 'event_work', 'changed_shifts'}
FIELDS = {
    'language': {'type': 'string', 'enum': ['de', 'en', 'fa']},
    'employees': {'type': 'array', 'items': {'type': 'string'}},
    'start': {'type': ['string', 'null'], 'description': 'Inclusive ISO Gregorian date'},
    'end': {'type': ['string', 'null'], 'description': 'Inclusive ISO Gregorian date'},
    'group': {'type': 'string', 'enum': ['none', 'month', 'year']},
    'role': {'type': 'string', 'enum': ['', 'SL', 'SK']},
    'approval': {'type': 'string', 'enum': ['verified', 'approved', 'pending', 'all']},
    'customer': {'type': 'string'},
    'event': {'type': 'string'},
    'schedule_status': {'type': 'string', 'enum': ['published', 'completed', 'cancelled', 'draft', 'all']},
    'export': {'type': 'string', 'enum': ['', 'pdf', 'xlsx', 'csv']},
}
FIELDS_BY_TOOL = {
    'employee_work': ('employees', 'start', 'end', 'group', 'role', 'approval', 'customer', 'event', 'export'),
    'employee_dates': ('employees', 'export'),
    'employee_balances': ('employees', 'start', 'end', 'export'),
    'customer_work': ('start', 'end', 'group', 'role', 'approval', 'customer', 'export'),
    'event_work': ('start', 'end', 'group', 'role', 'approval', 'customer', 'event', 'export'),
    'schedule': ('employees', 'start', 'end', 'role', 'customer', 'event', 'schedule_status', 'export'),
    'open_shifts': ('start', 'end', 'role', 'customer', 'event', 'export'),
    'employees_without_shift': ('start', 'end', 'export'),
    'changed_shifts': ('start', 'end', 'export'),
    'planned_actual': ('employees', 'start', 'end', 'role', 'customer', 'event', 'export'),
}


class IntentError(Exception):
    pass


class Intent(serializers.Serializer):
    language = serializers.ChoiceField(['de', 'en', 'fa'])
    employees = serializers.ListField(child=serializers.CharField(max_length=100), max_length=MAX_EMPLOYEES, required=False)
    start = serializers.DateField(input_formats=['%Y-%m-%d'], allow_null=True, required=False)
    end = serializers.DateField(input_formats=['%Y-%m-%d'], allow_null=True, required=False)
    group = serializers.ChoiceField(['none', 'month', 'year'], required=False)
    role = serializers.ChoiceField(['', 'SL', 'SK'], required=False)
    approval = serializers.ChoiceField(['verified', 'approved', 'pending', 'all'], required=False)
    customer = serializers.CharField(max_length=120, allow_blank=True, required=False)
    event = serializers.CharField(max_length=64, allow_blank=True, required=False)
    schedule_status = serializers.ChoiceField(['published', 'completed', 'cancelled', 'draft', 'all'], required=False)
    export = serializers.ChoiceField(['', 'pdf', 'xlsx', 'csv'], required=False)


def allowed_models():
    models = [settings.OPENAI_MODEL]
    models.extend(getattr(settings, 'ADMIN_ASSISTANT_MODELS', []))
    return list(dict.fromkeys(model for model in models if re.fullmatch(r'[a-zA-Z0-9._-]{1,80}', model)))
