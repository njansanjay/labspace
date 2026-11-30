from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import Space


class Command(BaseCommand):
    help = 'Permanently delete expired rooms, notes, and stored files. Safe to rerun.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **options):
        count = 0
        for space in Space.objects.filter(expires_at__lte=timezone.now()).iterator():
            if not options['dry_run']:
                # Keep the room record if storage deletion fails, so the next run retries.
                for item in space.files.all():
                    item.file.delete(save=False)
                space.delete()
            count += 1
        action = 'Would delete' if options['dry_run'] else 'Deleted'
        self.stdout.write(f'{action} {count} expired room(s).')
