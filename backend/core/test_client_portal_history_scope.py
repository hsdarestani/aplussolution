from datetime import date, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from core.models import ClientCompany, Location, Position, Shift, User
from core.portal_models import ClientPortalAccess


class ClientPortalHistoryScopeTests(TestCase):
    def setUp(self):
        self.city = ClientCompany.objects.create(name='City Beach test', customer_number='CITY-HISTORY-TEST')
        self.other = ClientCompany.objects.create(name='Other client test', customer_number='OTHER-HISTORY-TEST')
        self.location = Location.objects.create(client=self.city, name='Beach', address='Test')
        self.second = Location.objects.create(client=self.city, name='Beach 2', address='Test')
        self.other_location = Location.objects.create(client=self.other, name='Other', address='Test')
        self.position = Position.objects.create(name='History test service')
        self.viewer = User.objects.create_user(email='history-viewer@example.test', password='TestPassword123!', role=User.Role.CLIENT)
        self.city.contacts.add(self.viewer)
        self.access = ClientPortalAccess.objects.create(user=self.viewer, client=self.city, read_only=True, capabilities={'schedule': True, 'all_locations': True, 'history_days': 14})
        self.admin = User.objects.create_user(email='history-admin@example.test', password='TestPassword123!', role=User.Role.ADMIN)
        self.api = APIClient()

    def login_as(self, user):
        self.api.credentials(HTTP_AUTHORIZATION='Bearer ' + str(RefreshToken.for_user(user).access_token))

    def make_shift(self, location, days, hour=0):
        starts = datetime(2026, 12, 2, hour, tzinfo=ZoneInfo('Europe/Berlin')) + timedelta(days=days)
        return Shift.objects.create(client=location.client, location=location, position=self.position, starts_at=starts, ends_at=starts + timedelta(hours=4), status=Shift.Status.PUBLISHED)

    def test_calendar_boundary_customer_and_future(self):
        excluded = self.make_shift(self.location, -15, 23)
        cutoff = self.make_shift(self.location, -14)
        recent = self.make_shift(self.second, -1)
        future = self.make_shift(self.location, 365)
        other = self.make_shift(self.other_location, 0)
        self.login_as(self.viewer)
        with patch('core.client_portal_access.timezone.localdate', return_value=date(2026, 12, 2)):
            response = self.api.get('/api/portal/client-shifts/')
        self.assertEqual(response.status_code, 200, response.data)
        ids = {str(item['id']) for item in response.data}
        self.assertEqual(ids, {str(cutoff.pk), str(recent.pk), str(future.pk)})
        self.assertNotIn(str(excluded.pk), ids)
        self.assertNotIn(str(other.pk), ids)
        self.assertTrue(all(not item['plans'] and not item['admin_time_entries'] for item in response.data))

    def test_direct_endpoints_and_mutations_are_denied_with_real_jwt(self):
        shift = self.make_shift(self.location, 0)
        self.login_as(self.viewer)
        for url in ['/api/shifts/', f'/api/shifts/{shift.pk}/', '/api/workers/', '/api/time-entries/', '/api/clients/', '/api/portal/client-documents/']:
            self.assertEqual(self.api.get(url).status_code, 403, url)
        for verb, url in [('post', '/api/shifts/'), ('patch', f'/api/shifts/{shift.pk}/'), ('delete', f'/api/shifts/{shift.pk}/'), ('post', '/api/portal/shift-change-requests/')]:
            self.assertEqual(getattr(self.api, verb)(url).status_code, 403, url)
        self.assertTrue(Shift.objects.filter(pk=shift.pk).exists())

    def test_legacy_location_scope_retains_unlimited_history(self):
        old = self.make_shift(self.location, -90)
        self.make_shift(self.second, 0)
        self.access.location_scope = self.location
        self.access.capabilities = {'schedule': True}
        self.access.save()
        self.login_as(self.viewer)
        response = self.api.get('/api/portal/client-shifts/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual({str(item['id']) for item in response.data}, {str(old.pk)})

    def test_admin_can_create_scoped_account_and_retains_access(self):
        self.login_as(self.admin)
        response = self.api.post(f'/api/clients/{self.city.pk}/portal-users/', {
            'email': 'new-history-viewer@example.test', 'first_name': 'Test', 'last_name': 'Viewer',
            'read_only': True, 'location_scope_id': 'all', 'position_ids': [], 'history_days': 14,
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        account = response.data['account']
        self.assertEqual(account['history_days'], 14)
        self.assertEqual(account['location_scope_id'], 'all')
        self.assertTrue(account['read_only'])
        self.assertEqual(self.api.get('/api/shifts/').status_code, 200)
        bad = self.api.post(f'/api/clients/{self.city.pk}/portal-users/', {
            'email': 'bad-history-viewer@example.test', 'first_name': 'Test', 'last_name': 'Viewer',
            'read_only': True, 'location_scope_id': 'all', 'position_ids': [], 'history_days': -1,
        }, format='json')
        self.assertEqual(bad.status_code, 400)
