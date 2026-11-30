"""Initialize only the dedicated synthetic database on the staging cluster."""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import django
django.setup()

from django.db import connection, migrations, transaction
from django.db.migrations.executor import MigrationExecutor
from core.models import AssistantConfiguration, ClientCompany, Location, Position, Shift, TimeEntry, User, WorkerProfile

assert connection.settings_dict['NAME'] == 'aplussolution_ki_qa'
assert connection.settings_dict['HOST'] == 'staging_db'
with connection.cursor() as cursor:
    cursor.execute('SELECT current_database(), current_user')
    assert cursor.fetchone() == ('aplussolution_ki_qa', 'aplus_ki_qa')

executor = MigrationExecutor(connection)
# The production data fixes refer to real employees, customers and notifications.
# Execute their schema operations, recording the migrations normally, on QA only.
portable_data_operations = {'0034_enable_admin_open_shift_push', '0044_auev_settings'}
omitted = []
for (app, name), migration in executor.loader.disk_migrations.items():
    if app == 'core' and name not in portable_data_operations:
        operations = [item for item in migration.operations if not isinstance(item, migrations.RunPython)]
        if len(operations) != len(migration.operations):
            omitted.append(name)
        migration.operations = operations
executor.migrate(executor.loader.graph.leaf_nodes())
assert not MigrationExecutor(connection).migration_plan(executor.loader.graph.leaf_nodes())
print(f'Staging schema current, including 0063–0064; skipped historical data operations in {len(omitted)} migrations.')

with transaction.atomic():
    admin, _ = User.objects.get_or_create(email='ki-assistant.qa@example.test')
    admin.first_name, admin.last_name = 'Staging', 'QA'
    admin.role = 'admin'
    admin.is_staff = admin.is_superuser = False
    admin.is_active = admin.is_onboarded = True
    admin.set_password(Path('/ki-runtime/admin-password').read_text().strip())
    admin.save()
    AssistantConfiguration.objects.update_or_create(pk=1, defaults={'enabled': True, 'allow_managers': False})
    worker_user, _ = User.objects.get_or_create(email='dana.fixture@example.test', defaults={
        'first_name': 'Dana', 'last_name': 'Fixture', 'role': 'worker', 'is_active': True,
    })
    worker, _ = WorkerProfile.objects.get_or_create(user=worker_user, defaults={'employee_number': 'SYNTH-001'})
    customer, _ = ClientCompany.objects.get_or_create(customer_number='SYNTH-001', defaults={'name': 'Nordlicht Demo'})
    site, _ = Location.objects.get_or_create(client=customer, name='Nordlicht Demo Halle', defaults={'address': 'Teststrasse 1'})
    lead, _ = Position.objects.get_or_create(name='Serviceleitung')
    service, _ = Position.objects.get_or_create(name='Servicekraft')
    fixtures = [
        (1, 12, 8, 4, 30, lead, 'QA-100'),
        (1, 12, 14, 3, 15, service, 'QA-100'),
        (2, 8, 8, 5, 30, service, 'QA-200'),
        (7, 6, 8, 6, 30, lead, 'QA-300'),
        (7, 7, 8, 4, 30, service, 'QA-300'),
    ]
    for month, day, hour, hours, pause, position, event in fixtures:
        starts = datetime(2026, month, day, hour, tzinfo=timezone.utc)
        ends = starts + timedelta(hours=hours)
        shift, _ = Shift.objects.get_or_create(client=customer, worker=worker, starts_at=starts, defaults={
            'ends_at': ends, 'location': site, 'position': position, 'status': 'completed',
            'break_minutes': pause, 'event_number': event,
        })
        TimeEntry.objects.get_or_create(worker=worker, shift=shift, defaults={
            'clock_in': starts, 'clock_out': ends, 'break_minutes': pause, 'approved': True,
        })
print('Synthetic administrator and five representative attendance records are ready.')
