"""Server-only Supabase configuration."""
from urllib.parse import urlsplit

from botocore.config import Config
from django.core.exceptions import ImproperlyConfigured


def supabase_storage(environ):
    required = ('DATABASE_URL', 'SUPABASE_S3_ENDPOINT', 'SUPABASE_S3_REGION',
                'SUPABASE_S3_ACCESS_KEY_ID', 'SUPABASE_S3_SECRET_ACCESS_KEY')
    missing = [name for name in required if not environ.get(name)]
    if missing:
        raise ImproperlyConfigured('Supabase is enabled. Set: ' + ', '.join(missing))
    endpoint = environ['SUPABASE_S3_ENDPOINT'].rstrip('/')
    parsed = urlsplit(endpoint)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ImproperlyConfigured('SUPABASE_S3_ENDPOINT must be an HTTPS endpoint without credentials or query parameters.')
    if parsed.path != '/storage/v1/s3':
        raise ImproperlyConfigured('Copy the complete Supabase S3 endpoint ending in /storage/v1/s3.')
    return {
        'BACKEND': 'storages.backends.s3.S3Storage',
        'OPTIONS': {
            'endpoint_url': endpoint,
            'access_key': environ['SUPABASE_S3_ACCESS_KEY_ID'],
            'secret_key': environ['SUPABASE_S3_SECRET_ACCESS_KEY'],
            'region_name': environ['SUPABASE_S3_REGION'],
            'bucket_name': environ.get('SUPABASE_STORAGE_BUCKET', 'labspace'),
            'default_acl': None,
            'file_overwrite': False,
            'querystring_auth': True,
            'custom_domain': None,
            'max_memory_size': 5 * 1024 * 1024,
            'object_parameters': {'CacheControl': 'private, no-store'},
            'client_config': Config(
                signature_version='s3v4', s3={'addressing_style': 'path'},
                request_checksum_calculation='when_required',
                response_checksum_validation='when_required',
                connect_timeout=10, read_timeout=60, retries={'max_attempts': 3},
            ),
        },
    }
