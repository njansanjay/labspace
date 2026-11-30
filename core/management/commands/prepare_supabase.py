from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction


class Command(BaseCommand):
    help = 'Create a private PostgreSQL schema before running Django migrations on Supabase.'

    def handle(self, *args, **options):
        if not settings.USE_SUPABASE:
            self.stdout.write('Supabase is disabled; using local development storage.')
            return
        if connection.vendor != 'postgresql':
            raise CommandError('Supabase requires PostgreSQL.')
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute('CREATE SCHEMA IF NOT EXISTS labspace')
            cursor.execute('REVOKE ALL ON SCHEMA labspace FROM PUBLIC')
            cursor.execute("SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated')")
            for (role,) in cursor.fetchall():
                cursor.execute('REVOKE ALL ON SCHEMA labspace FROM ' + connection.ops.quote_name(role))
        self.stdout.write(self.style.SUCCESS('Private labspace schema ready. Run migrate next.'))
