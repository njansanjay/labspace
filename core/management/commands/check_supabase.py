from uuid import uuid4

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = 'Verify the configured database and a temporary Supabase upload/download/delete.'

    def handle(self, *args, **options):
        if not settings.USE_SUPABASE:
            raise CommandError('Enable USE_SUPABASE and configure the server environment first.')
        with connection.cursor() as cursor:
            cursor.execute('SELECT current_schema()')
            if cursor.fetchone()[0] != 'labspace':
                raise CommandError('Run prepare_supabase first; Django must use the private labspace schema.')
        self.stdout.write('Database connection and private schema: OK')
        name = None
        try:
            name = default_storage.save(f'connection-checks/{uuid4().hex}.txt', ContentFile(b'LabSpace connection check'))
            with default_storage.open(name, 'rb') as source:
                if source.read() != b'LabSpace connection check':
                    raise CommandError('Storage round trip returned different content.')
        except Exception:
            raise CommandError('Storage check failed. Verify the private bucket, endpoint, region, and S3 keys.') from None
        finally:
            if name:
                default_storage.delete(name)
        self.stdout.write(self.style.SUCCESS('Storage upload/download/delete: OK. Keep the bucket private in Supabase.'))
