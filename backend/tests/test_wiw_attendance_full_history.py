from datetime import timedelta

import pytest
from django.utils import timezone

from core.models import TimeEntry


@pytest.mark.django_db
def test_worker_attendance_home_returns_complete_imported_wiw_history(auth_worker, worker_user, shift):
    now = timezone.now()
    created = []
    for index in range(35):
        clock_in = now - timedelta(days=index + 40, hours=8)
        entry = TimeEntry.objects.create(
            worker=worker_user.worker_profile,
            shift=shift,
            clock_in=clock_in,
            clock_out=clock_in + timedelta(hours=7),
            approved=True,
            wiw_time_id=f'full-history-{index}',
            wiw_synced_at=now,
        )
        created.append(entry)

    response = auth_worker.get('/api/attendance/home/')

    assert response.status_code == 200
    assert len(response.data['history']) == 35
    history_ids = {row['id'] for row in response.data['history']}
    assert str(created[-1].id) in history_ids
    assert all(row['wiw_time_id'] for row in response.data['history'])


@pytest.mark.django_db
def test_attendance_history_archive_is_role_scoped(auth_admin, auth_worker, auth_client, worker_user, shift):
    now = timezone.now()
    for index in range(3):
        clock_in = now - timedelta(days=500 + index)
        TimeEntry.objects.create(
            worker=worker_user.worker_profile,
            shift=shift,
            clock_in=clock_in,
            clock_out=clock_in + timedelta(hours=6),
            approved=True,
            wiw_time_id=f'archive-{index}',
            wiw_synced_at=now,
        )

    worker = auth_worker.get('/api/attendance/history/')
    assert worker.status_code == 200
    assert worker.data['count'] == 3
    assert len(worker.data['history']) == 3
    assert {str(row['worker']) for row in worker.data['history']} == {str(worker_user.worker_profile.id)}

    admin = auth_admin.get('/api/attendance/history/')
    assert admin.status_code == 200
    assert admin.data['count'] >= 3
    assert any(row['wiw_time_id'] == 'archive-2' for row in admin.data['history'])

    client = auth_client.get('/api/attendance/history/')
    assert client.status_code == 403


@pytest.mark.django_db
def test_attendance_archive_projection_preserves_legacy_rows_and_query_count(
    auth_admin, worker_user, shift, django_assert_num_queries,
):
    from core.attendance_views import _attendance_entry_rows
    from core.serializers import TimeEntrySerializer

    now = timezone.now()
    rows = [
        TimeEntry.objects.create(
            worker=worker_user.worker_profile,
            shift=shift if index != 2 else None,
            clock_in=now,
            clock_out=now + timedelta(hours=6),
            break_minutes=0 if index == 0 else None,
            approved=True,
            wiw_time_id=f'projection-{index}',
            wiw_payload={'source': 'historical', 'value': index},
        )
        for index in range(3)
    ]
    base = TimeEntry.objects.filter(pk__in=[row.pk for row in rows]).order_by('-clock_in', 'pk')
    expected = TimeEntrySerializer(
        base.select_related('worker__user', 'shift__position'), many=True,
    ).data
    with django_assert_num_queries(1):
        actual = TimeEntrySerializer(_attendance_entry_rows(base), many=True).data
    assert actual == expected

    response = auth_admin.get('/api/attendance/history/')
    assert response.status_code == 200
    returned = [row for row in response.data['history'] if row['wiw_time_id'] in {
        'projection-0', 'projection-1', 'projection-2',
    }]
    assert [row['id'] for row in returned] == [row['id'] for row in expected]
    assert [row['worked_minutes'] for row in returned] == [row['worked_minutes'] for row in expected]
    assert [row['wiw_payload'] for row in returned] == [row['wiw_payload'] for row in expected]
