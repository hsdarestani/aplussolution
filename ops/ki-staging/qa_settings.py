"""Settings loaded only by the synthetic staging deployment."""
import os
from datetime import datetime, timezone

from django.http import JsonResponse

from config.settings import *  # noqa: F403

assert APP_URL == 'https://staging.app.aplus-solution.de'
assert DATABASES['default']['HOST'] == 'staging_db'
assert DATABASES['default']['NAME'] == 'aplussolution_ki_qa'
assert DATABASES['default']['USER'] == 'aplus_ki_qa'
assert not WORKER_EMAILS_ENABLED and not EMAIL_HOST and not WIW_SYNC_ENABLED
assert SECRET_KEY != 'development-only-key'

expiration = datetime.fromisoformat(os.environ['KI_QA_EXPIRES_AT'])


class ExpiredStagingAccess:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if datetime.now(timezone.utc) >= expiration and request.path.startswith(('/api/', '/admin/')):
            return JsonResponse({'detail': 'Staging-QA-Zugang abgelaufen.'}, status=403)
        return self.get_response(request)


MIDDLEWARE = ['qa_settings.ExpiredStagingAccess', *MIDDLEWARE]
