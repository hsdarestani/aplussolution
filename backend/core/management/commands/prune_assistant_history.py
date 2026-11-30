from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core.models import AssistantConversation, AssistantUsage


class Command(BaseCommand):
    help = 'Remove aged assistant conversation history and request telemetry.'

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=90)
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **options):
        if not 1 <= options['days'] <= 3650:
            raise CommandError('--days must be between 1 and 3650.')
        cutoff = timezone.now() - timedelta(days=options['days'])
        conversations = AssistantConversation.objects.filter(updated_at__lt=cutoff)
        usage = AssistantUsage.objects.filter(created_at__lt=cutoff)
        with transaction.atomic():
            if options['dry_run']:
                counts = (conversations.count(), usage.count())
            else:
                _, conversation_rows = conversations.delete()
                _, usage_rows = usage.delete()
                counts = (conversation_rows.get('core.AssistantConversation', 0),
                          usage_rows.get('core.AssistantUsage', 0))
        self.stdout.write(f'conversations={counts[0]} usage_rows={counts[1]} dry_run={options["dry_run"]}')
