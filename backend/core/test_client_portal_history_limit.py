from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from .models import ClientCompany, Location, Position, Shift, User
from .portal_models import ClientPortalAccess


def _jwt_client(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {RefreshToken.for_user(user).access_token}')
    return client


@pytest.mark.django_db
def test_restricted_portal_rolling_history_customer_scope_and_no_mutations():
    company = ClientCompany.objects.create(name='Scoped customer', customer_number='HISTORY-1')
    other = ClientCompany.objects.create(name='Other customer', customer_number='HISTORY-2')
    site = Location.objects.create(client=company, name='Site A', address='Test')
    site2 = Location.objects.create(client=company, name='Site B', address='Test')
    other_site = Location.objects.create(client=other, name='Other site', address='Test')
    position = Position.objects.create(name='History test service')
    admin = User.objects.create_user(email='history-admin@example.test', password='test-password', role=User.Role.ADMIN)
    manager_client = _jwt_client(admin)
    endpoint = f'/api/clients/{company.id}/portal-users/'
    response = manager_client.post(endpoint, {
        'email': 'history-viewer@example.test', 'first_name': 'Test', 'last_name': 'Viewer',
        'read_only': True, 'location_scope_id': '', 'all_locations': True,
        'past_days': 14, 'position_ids': [],
    }, format='json')
    assert response.status_code == 201, response.data
    assert response.data['account']['past_days'] == 14
    assert response.data['account']['all_locations'] is True
    viewer = User.objects.get(email='history-viewer@example.test')
    assert viewer.role == User.Role.CLIENT
    berlin = ZoneInfo('Europe/Berlin')
    cutoff = datetime.combine(timezone.localdate(timezone=berlin) - timedelta(days=14), time.min, tzinfo=berlin)

    def shift(customer, location, start):
        return Shift.objects.create(client=customer, location=location, position=position,
                                    starts_at=start, ends_at=start + timedelta(hours=2),
                                    status=Shift.Status.PUBLISHED)

    old = shift(company, site, cutoff - timedelta(seconds=1))
    boundary = shift(company, site, cutoff)
    future = shift(company, site2, cutoff + timedelta(days=380))
    outside = shift(other, other_site, cutoff + timedelta(days=15))
    restricted = _jwt_client(viewer)
    response = restricted.get('/api/portal/client-shifts/')
    assert response.status_code == 200, response.data
    assert {row['id'] for row in response.data} == {str(boundary.id), str(future.id)}
    assert all(not row['plans'] for row in response.data)
    legacy_list = restricted.get('/api/shifts/?ordering=starts_at')
    assert legacy_list.status_code == 200, legacy_list.data
    assert {row['id'] for row in legacy_list.data} == {str(boundary.id), str(future.id)}
    assert all(not row['plans'] for row in legacy_list.data)
    assert restricted.get(f'/api/shifts/?client={other.id}').data == []
    assert restricted.get(f'/api/shifts/{old.id}/').status_code == 403
    assert restricted.get(f'/api/shifts/{outside.id}/').status_code == 403
    assert restricted.post('/api/shifts/', {}, format='json').status_code == 403
    assert restricted.patch(f'/api/shifts/{boundary.id}/', {'notes': 'forbidden'}, format='json').status_code == 403
    assert restricted.delete(f'/api/shifts/{boundary.id}/').status_code == 403
    assert restricted.get('/api/portal/client-documents/').status_code == 403
    assert restricted.post('/api/portal/shift-change-requests/', {}, format='json').status_code == 403
    assert manager_client.get('/api/shifts/').status_code == 200
    # An existing scoped account without a date limit retains its historical access.
    legacy = User.objects.create_user(email='history-legacy@example.test', password='test-password', role=User.Role.CLIENT)
    company.contacts.add(legacy)
    ClientPortalAccess.objects.create(user=legacy, client=company, read_only=True, location_scope=site)
    response = _jwt_client(legacy).get('/api/portal/client-shifts/')
    assert response.status_code == 200, response.data
    assert {row['id'] for row in response.data} == {str(old.id), str(boundary.id)}
    # Updating a restricted account with an older client payload must not erase the cutoff.
    response = manager_client.patch(f'{endpoint}{viewer.id}/', {
        'read_only': True, 'location_scope_id': '', 'position_ids': [], 'is_active': True,
    }, format='json')
    assert response.status_code == 200, response.data
    assert response.data['account']['past_days'] == 14
    assert response.data['account']['all_locations'] is True
    response = manager_client.patch(f'{endpoint}{viewer.id}/', {
        'read_only': True, 'all_locations': True, 'past_days': -1,
        'location_scope_id': '', 'position_ids': [],
    }, format='json')
    assert response.status_code == 400
    assert ClientPortalAccess.objects.get(user=viewer).capabilities['past_days'] == 14
