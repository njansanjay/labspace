import io
import zipfile
from datetime import timedelta
from unittest import skipUnless
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.core.files.base import ContentFile
from django.core.files.storage import Storage, default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import Space
from labspace.cloud import supabase_storage


class CloudConfigurationTests(SimpleTestCase):
    def config(self):
        return {'DATABASE_URL': 'postgresql://example',
                'SUPABASE_S3_ENDPOINT': 'https://example.storage.supabase.co/storage/v1/s3',
                'SUPABASE_S3_REGION': 'example-region',
                'SUPABASE_S3_ACCESS_KEY_ID': 'test-key',
                'SUPABASE_S3_SECRET_ACCESS_KEY': 'test-secret'}

    def test_missing_credentials_fail_closed(self):
        with self.assertRaisesMessage(ImproperlyConfigured, 'SUPABASE_S3_ACCESS_KEY_ID'):
            supabase_storage({'DATABASE_URL': 'postgresql://example'})

    def test_storage_signs_requests_and_does_not_set_public_acl(self):
        options = supabase_storage(self.config())['OPTIONS']
        self.assertIsNone(options['default_acl'])
        self.assertIsNone(options['custom_domain'])
        self.assertTrue(options['querystring_auth'])
        self.assertEqual(options['client_config'].s3['addressing_style'], 'path')
        self.assertEqual(options['client_config'].request_checksum_calculation, 'when_required')
        from storages.backends.s3 import S3Storage
        from botocore.stub import Stubber
        storage = S3Storage(**options)
        with Stubber(storage.connection.meta.client) as stub:
            stub.add_client_error('head_object', service_error_code='404', http_status_code=404)
            stub.add_response('delete_object', {})
            self.assertFalse(storage.exists('missing.txt'))
            storage.delete('missing.txt')
            stub.assert_no_pending_responses()

    def test_incorrect_storage_endpoints_rejected(self):
        for endpoint in ['http://example/storage/v1/s3', 'https://example', 'https://key:secret@example/storage/v1/s3']:
            config = self.config()
            config['SUPABASE_S3_ENDPOINT'] = endpoint
            with self.assertRaises(ImproperlyConfigured):
                supabase_storage(config)


class MemoryObjectStorage(Storage):
    """An object store with no filesystem path or publicly accessible URL."""
    objects = {}

    def _save(self, name, content):
        self.objects[name] = b''.join(content.chunks())
        return name

    def _open(self, name, mode='rb'):
        if name not in self.objects:
            raise FileNotFoundError(name)
        return ContentFile(self.objects[name], name=name)

    def exists(self, name):
        return name in self.objects

    def delete(self, name):
        self.objects.pop(name, None)

    def size(self, name):
        return len(self.objects[name])


@override_settings(STORAGES={
    'default': {'BACKEND': 'core.test_cloud.MemoryObjectStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class ObjectStorageFlowTests(TestCase):
    def setUp(self):
        MemoryObjectStorage.objects.clear()
        self.room = Space.objects.create(space_id='cloudroom')
        session = self.client.session
        session['space_id'] = self.room.space_id
        session.save()

    def url(self, name, **kwargs):
        return reverse(name, kwargs={'space_id': self.room.space_id, **kwargs})

    def test_upload_dashboard_download_zip_and_cleanup_without_disk(self):
        self.client.post(self.url('upload_file'), {'file': SimpleUploadedFile('lab.txt', b'print(42)')})
        item = self.room.files.get()
        with self.assertRaises(NotImplementedError):
            item.file.path
        self.assertContains(self.client.get(self.url('dashboard')), 'lab.txt')
        response = self.client.get(self.url('download_file', file_id=item.pk))
        self.assertEqual(b''.join(response.streaming_content), b'print(42)')
        response.close()
        response = self.client.get(self.url('download_all'))
        with zipfile.ZipFile(io.BytesIO(b''.join(response.streaming_content))) as archive:
            self.assertEqual(archive.read(archive.namelist()[0]), b'print(42)')
        response.close()
        self.room.expires_at = timezone.now() - timedelta(seconds=1)
        self.room.save()
        call_command('cleanup_expired_rooms', stdout=io.StringIO())
        self.assertFalse(default_storage.exists(item.file.name))
        self.assertFalse(Space.objects.filter(pk=self.room.pk).exists())

    def test_individual_delete_removes_remote_object(self):
        self.client.post(self.url('upload_file'), {'file': SimpleUploadedFile('lab.txt', b'test')})
        item = self.room.files.get()
        name = item.file.name
        self.client.post(self.url('delete_file', file_id=item.pk))
        self.assertFalse(default_storage.exists(name))


class ScheduledCleanupTests(TestCase):
    def test_disabled_without_strong_secret(self):
        with override_settings(CLEANUP_TOKEN=''):
            self.assertEqual(self.client.post(reverse('cleanup_rooms')).status_code, 503)

    @override_settings(CLEANUP_TOKEN='a' * 40)
    def test_external_cleanup_requires_token_and_post(self):
        endpoint = reverse('cleanup_rooms')
        self.assertEqual(self.client.get(endpoint).status_code, 405)
        self.assertEqual(self.client.post(endpoint).status_code, 403)
        self.assertEqual(self.client.post(endpoint, HTTP_AUTHORIZATION='Bearer wrong').status_code, 403)
        room = Space.objects.create(space_id='expired', expires_at=timezone.now() - timedelta(days=1))
        response = self.client.post(endpoint, HTTP_AUTHORIZATION='Bearer ' + 'a' * 40)
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertFalse(Space.objects.filter(pk=room.pk).exists())

    @override_settings(CLEANUP_TOKEN='a' * 40)
    def test_failed_storage_cleanup_returns_retryable_error(self):
        with patch('core.views.call_command', side_effect=OSError('private-error')):
            response = self.client.post(reverse('cleanup_rooms'), HTTP_AUTHORIZATION='Bearer ' + 'a' * 40)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('private-error', response.content.decode())


@skipUnless(connection.vendor == 'postgresql', 'Requires PostgreSQL')
class PrivateSchemaTests(TestCase):
    @override_settings(USE_SUPABASE=True)
    def test_schema_bootstrap_is_idempotent_and_private(self):
        call_command('prepare_supabase', stdout=io.StringIO())
        call_command('prepare_supabase', stdout=io.StringIO())
        with connection.cursor() as cursor:
            cursor.execute("SELECT nspname FROM pg_namespace WHERE nspname = 'labspace'")
            self.assertEqual(cursor.fetchone()[0], 'labspace')
            cursor.execute("SELECT count(*) FROM pg_namespace n, aclexplode(n.nspacl) a WHERE n.nspname = 'labspace' AND a.grantee = 0")
            self.assertEqual(cursor.fetchone()[0], 0)
