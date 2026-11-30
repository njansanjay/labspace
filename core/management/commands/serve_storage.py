import os
import signal
import subprocess
import sys

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Run Gunicorn and hourly expired-room cleanup together (Linux hosting).'

    def handle(self, *args, **options):
        def cleanup():
            try:
                call_command('cleanup_expired_rooms')
                call_command('clearsessions')
            except Exception as error:
                self.stderr.write(f'Cleanup failed; will retry in an hour: {error}')

        cleanup()
        process = subprocess.Popen([sys.executable, '-m', 'gunicorn', 'labspace.wsgi:application',
            '--bind', '0.0.0.0:' + os.getenv('PORT', '8000'), '--workers', '1', '--threads', '4',
            '--timeout', '120', '--access-logfile', '-'])
        previous = {}

        def stop(signum, frame):
            process.send_signal(signum)

        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, stop)
        try:
            while True:
                try:
                    code = process.wait(timeout=3600)
                    if code:
                        raise CommandError(f'Gunicorn exited with status {code}.')
                    break
                except subprocess.TimeoutExpired:
                    cleanup()
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            for signum, handler in previous.items():
                signal.signal(signum, handler)
