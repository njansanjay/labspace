import io
import tempfile
import zipfile
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from django.contrib.auth.hashers import check_password, make_password
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import Note, Space, SpaceFile, six_months_later


@override_settings(STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class RoomTests(TestCase):
    def setUp(self):
        cache.clear()
        self.storage = tempfile.TemporaryDirectory()
        self.settings_override = override_settings(MEDIA_ROOT=self.storage.name)
        self.settings_override.enable()
        self.addCleanup(self.storage.cleanup)
        self.addCleanup(self.settings_override.disable)
        self.room = Space.objects.create(space_id='room123', password=make_password('secret'))
        self.unlock()

    def unlock(self, client=None, room=None):
        client = client or self.client
        session = client.session
        session['space_id'] = (room or self.room).space_id
        session.save()

    def url(self, name, **kwargs):
        return reverse(name, kwargs={'space_id': self.room.space_id, **kwargs})

    def upload(self, name='code.txt', content=b'print(42)', client=None):
        return (client or self.client).post(self.url('upload_file'), {'file': SimpleUploadedFile(name, content)})

    def contents(self, response):
        # Django's test client closes the response when its iterator is consumed.
        return b''.join(response.streaming_content)

    def test_create_passwordless_room_with_generated_unique_codes(self):
        codes = set()
        for _ in range(2):
            response = self.client.post(reverse('create_space'), {})
            self.assertEqual(response.status_code, 302)
            code = self.client.session['space_id']
            self.assertRegex(code, r'^[a-f0-9]{12}$')
            room = Space.objects.get(space_id=code)
            self.assertEqual(room.password, '')
            self.assertEqual(room.expires_at.date(), six_months_later(room.created_at).date())
            codes.add(code)
        self.assertEqual(len(codes), 2)

    def test_password_optional_and_confirmed(self):
        response = self.client.post(reverse('create_space'), {'password': 'test', 'confirm_password': 'wrong'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Passwords do not match')
        self.client.post(reverse('create_space'), {'password': 'test', 'confirm_password': 'test'})
        room = Space.objects.get(space_id=self.client.session['space_id'])
        self.assertTrue(check_password('test', room.password))
        self.assertNotEqual(room.password, 'test')

    def test_room_name_persists_after_join_and_is_escaped(self):
        self.client.post(reverse('create_space'), {'name': 'S3 Java Lab <script>'})
        room = Space.objects.get(space_id=self.client.session['space_id'])
        self.assertEqual(room.name, 'S3 Java Lab <script>')
        visitor = Client()
        visitor.post(reverse('open_space'), {'space_id': room.space_id})
        page = visitor.get(reverse('dashboard', kwargs={'space_id': room.space_id}))
        self.assertContains(page, 'S3 Java Lab &lt;script&gt;')
        self.assertNotContains(page, 'S3 Java Lab <script>')

    def test_room_name_limit_and_existing_unnamed_room(self):
        before = Space.objects.count()
        self.assertEqual(self.client.post(reverse('create_space'), {'name': 'x' * 81}).status_code, 200)
        self.assertEqual(Space.objects.count(), before)
        self.assertContains(self.client.get(self.url('dashboard')), 'Untitled room')

    def test_home_has_create_and_join_forms_without_duplicate_ids(self):
        page = self.client.get(reverse('home'))
        self.assertContains(page, 'action="/create/"')
        self.assertContains(page, 'action="/open/"')
        self.assertContains(page, 'id="join_password"')
        self.assertContains(page, 'id="id_password"', count=1)

    def test_join_from_another_device(self):
        self.upload()
        visitor = Client()
        self.assertEqual(visitor.get(self.url('dashboard')).status_code, 302)
        response = visitor.post(reverse('open_space'), {'space_id': ' ROOM123 ', 'password': 'secret'})
        self.assertEqual(response.status_code, 302)
        self.assertContains(visitor.get(self.url('dashboard')), 'code.txt')
        item = self.room.files.get()
        self.assertEqual(self.contents(visitor.get(self.url('download_file', file_id=item.pk))), b'print(42)')

    def test_wrong_password_and_unknown_code(self):
        for code, password in [('room123', 'wrong'), ('unknown', '')]:
            visitor = Client()
            self.assertContains(visitor.post(reverse('open_space'), {'space_id': code, 'password': password}), 'Room unavailable')
            self.assertNotIn('space_id', visitor.session)

    def test_join_passwordless(self):
        self.room.password = ''
        self.room.save()
        visitor = Client()
        self.assertEqual(visitor.post(reverse('open_space'), {'space_id': self.room.space_id}).status_code, 302)

    def test_notes_preserve_code_and_download_as_text(self):
        code = '  print("hello")\n\n'
        self.client.post(self.url('add_note'), {'title': 'Lab 01', 'content': code})
        note = self.room.notes.get()
        response = self.client.get(self.url('download_note', note_id=note.pk))
        self.assertIn('.txt', response['Content-Disposition'])
        self.assertEqual(self.contents(response).decode(), code)

    def test_upload_and_delete_removes_stored_file(self):
        self.upload()
        item = self.room.files.get()
        path = Path(item.file.path)
        self.assertTrue(path.exists())
        self.assertEqual(self.client.get(self.url('delete_file', file_id=item.pk)).status_code, 405)
        self.assertTrue(path.exists())
        self.client.post(self.url('delete_file', file_id=item.pk))
        self.assertFalse(path.exists())
        self.assertEqual(self.room.files.count(), 0)

    def test_delete_note_requires_post(self):
        note = Note.objects.create(space=self.room, content='hi')
        self.assertEqual(self.client.get(self.url('delete_note', note_id=note.pk)).status_code, 405)
        self.client.post(self.url('delete_note', note_id=note.pk))
        self.assertEqual(self.room.notes.count(), 0)

    def test_private_download_and_raw_media_blocked(self):
        self.upload()
        item = self.room.files.get()
        visitor = Client()
        self.assertEqual(visitor.get(self.url('download_file', file_id=item.pk)).status_code, 302)
        self.assertEqual(self.client.get(item.file.url).status_code, 404)
        other = Space.objects.create(space_id='other')
        self.unlock(room=other)
        self.assertEqual(self.client.get(reverse('download_file', kwargs={'space_id': other.space_id, 'file_id': item.pk})).status_code, 404)

    def test_disallowed_and_mislabeled_files_rejected(self):
        for filename, content in [('bad.html', b'<script>'), ('bad.jpg', b'not an image'), ('bad.pdf', b'not pdf'), ('bad.txt', b'\xff\xfe')]:
            self.upload(filename, content)
        self.assertEqual(self.room.files.count(), 0)

    def test_images_and_pdf_supported(self):
        for extension, image_format in [('jpg', 'JPEG'), ('jpeg', 'JPEG'), ('png', 'PNG')]:
            stream = io.BytesIO()
            Image.new('RGB', (4, 4)).save(stream, image_format)
            self.upload('output.' + extension, stream.getvalue())
        self.upload('manual.pdf', b'%PDF-1.7\n%%EOF')
        self.assertEqual(self.room.files.count(), 4)
        item = self.room.files.filter(file_type='image').first()
        response = self.client.get(self.url('download_file', file_id=item.pk) + '?preview=1')
        self.assertTrue(response['Content-Type'].startswith('image/'))
        self.contents(response)

    @override_settings(MAX_FILE_BYTES=3)
    def test_file_size_limit(self):
        self.upload(content=b'large')
        self.assertEqual(self.room.files.count(), 0)

    @override_settings(MAX_ROOM_BYTES=10)
    def test_room_limit_includes_notes_and_rejects_whole_batch(self):
        Note.objects.create(space=self.room, content='12345678')
        self.upload(content=b'abc')
        self.assertEqual(self.room.files.count(), 0)
        self.client.post(self.url('add_note'), {'content': 'abc'})
        self.assertEqual(self.room.notes.count(), 1)

    def test_multi_upload_validates_before_saving(self):
        self.client.post(self.url('upload_file'), {'file': [SimpleUploadedFile('a.txt', b'good'), SimpleUploadedFile('b.exe', b'bad')]})
        self.assertEqual(self.room.files.count(), 0)
        self.client.post(self.url('upload_file'), {'file': [SimpleUploadedFile('a.txt', b'one'), SimpleUploadedFile('b.txt', b'two')]})
        self.assertEqual(self.room.files.count(), 2)

    def test_zip_contains_files_and_notes(self):
        self.upload()
        Note.objects.create(space=self.room, title='Code', content='hello')
        data = self.contents(self.client.get(self.url('download_all')))
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertEqual(len(archive.namelist()), 2)
            self.assertIn(b'hello', [archive.read(name) for name in archive.namelist()])
            self.assertIn(b'print(42)', [archive.read(name) for name in archive.namelist()])

    def test_expiry_blocks_every_access_even_existing_sessions(self):
        self.upload()
        item = self.room.files.get()
        note = Note.objects.create(space=self.room, content='test')
        self.room.expires_at = timezone.now() - timedelta(seconds=1)
        self.room.save()
        endpoints = [('dashboard', {}, 'get'), ('download_file', {'file_id': item.pk}, 'get'),
                     ('download_note', {'note_id': note.pk}, 'get'), ('download_all', {}, 'get'),
                     ('add_note', {}, 'post'), ('upload_file', {}, 'post'),
                     ('delete_note', {'note_id': note.pk}, 'post'), ('delete_file', {'file_id': item.pk}, 'post')]
        for name, kwargs, method in endpoints:
            self.unlock()
            self.assertEqual(getattr(self.client, method)(self.url(name, **kwargs)).status_code, 410, name)
        visitor = Client()
        self.assertContains(visitor.post(reverse('open_space'), {'space_id': self.room.space_id, 'password': 'secret'}), 'Room unavailable')

    def test_cleanup_deletes_only_expired_files_and_records(self):
        self.upload()
        item = self.room.files.get()
        path = Path(item.file.path)
        Note.objects.create(space=self.room, content='test')
        active = Space.objects.create(space_id='active')
        self.room.expires_at = timezone.now() - timedelta(days=1)
        self.room.save()
        call_command('cleanup_expired_rooms', dry_run=True, stdout=io.StringIO())
        self.assertTrue(path.exists())
        call_command('cleanup_expired_rooms', stdout=io.StringIO())
        self.assertFalse(path.exists())
        self.assertFalse(Space.objects.filter(pk=self.room.pk).exists())
        self.assertEqual(Note.objects.count(), 0)
        self.assertTrue(Space.objects.filter(pk=active.pk).exists())
        call_command('cleanup_expired_rooms', stdout=io.StringIO())

    def test_cleanup_storage_failure_keeps_room_for_retry(self):
        self.upload()
        self.room.expires_at = timezone.now() - timedelta(days=1)
        self.room.save()
        with patch('django.core.files.storage.FileSystemStorage.delete', side_effect=OSError('Unavailable')):
            with self.assertRaises(OSError):
                call_command('cleanup_expired_rooms', stdout=io.StringIO())
        self.assertTrue(Space.objects.filter(pk=self.room.pk).exists())

    def test_six_calendar_months_handles_short_months_and_leap_years(self):
        for start, expected in [((2025, 8, 31), (2026, 2, 28)), ((2023, 8, 31), (2024, 2, 29)), ((2026, 11, 30), (2027, 5, 30))]:
            value = datetime(*start, 12, 30, tzinfo=dt_timezone.utc)
            self.assertEqual(six_months_later(value), datetime(*expected, 12, 30, tzinfo=dt_timezone.utc))

    def test_lock_clears_access_and_private_response_not_cached(self):
        self.assertIn('no-store', self.client.get(self.url('dashboard'))['Cache-Control'])
        self.assertEqual(self.client.get(reverse('exit_space')).status_code, 405)
        self.client.post(reverse('exit_space'))
        self.assertNotIn('space_id', self.client.session)
        self.assertEqual(self.client.get(self.url('dashboard')).status_code, 302)

    def test_delete_requires_csrf(self):
        note = Note.objects.create(space=self.room, content='test')
        visitor = Client(enforce_csrf_checks=True)
        self.unlock(client=visitor)
        self.assertEqual(visitor.post(self.url('delete_note', note_id=note.pk)).status_code, 403)
        self.assertTrue(Note.objects.filter(pk=note.pk).exists())

    def test_join_throttled(self):
        visitor = Client()
        for _ in range(30):
            visitor.post(reverse('open_space'), {'space_id': 'missing'})
        self.assertEqual(visitor.post(reverse('open_space'), {'space_id': 'missing'}).status_code, 429)

    def test_screens_render_without_media_url_exposure(self):
        for name in ['home', 'create_space', 'open_space']:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        self.upload()
        response = self.client.get(self.url('dashboard'))
        self.assertContains(response, 'Expires')
        self.assertContains(response, 'Lock room')
        self.assertNotContains(response, '/media/spaces/')
