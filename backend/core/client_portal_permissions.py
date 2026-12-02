from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.exceptions import PermissionDenied
from rest_framework_simplejwt.authentication import JWTAuthentication


class ClientPortalRestrictionPermission(IsAuthenticated):
    """Hard-stop read-only scoped client accounts outside their permitted shift view."""

    READ_ONLY_PATHS = {
        '/api/auth/me',
        '/api/portal/client-access',
        '/api/portal/client-dashboard',
        '/api/portal/client-shifts',
        '/api/shifts',
    }

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        user = request.user
        if getattr(user, 'role', None) != 'client':
            return True

        from .client_portal_access import is_read_only_client
        restricted = is_read_only_client(user)
        if not restricted:
            return True

        path = request.path.rstrip('/') or '/'
        return request.method in SAFE_METHODS and path in self.READ_ONLY_PATHS


class ScopedPortalJWTAuthentication(JWTAuthentication):
    """Apply the portal allowlist even when a view overrides DRF permissions."""
    def authenticate(self, request):
        result = super().authenticate(request)
        if result is None:
            return None
        user, token = result
        if getattr(user, 'role', None) == 'client':
            from .client_portal_access import is_read_only_client
            if is_read_only_client(user):
                path = request.path.rstrip('/') or '/'
                if request.method not in SAFE_METHODS or path not in ClientPortalRestrictionPermission.READ_ONLY_PATHS:
                    raise PermissionDenied('Dieser Kundenzugang hat ausschließlich Lesezugriff auf den Dienstplan.')
        return user, token
