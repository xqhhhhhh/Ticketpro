from contextlib import closing
from io import SEEK_CUR, SEEK_END, SEEK_SET
from time import time
from urllib.parse import quote
from zipfile import BadZipFile, ZipFile

from .store import ShopError

ARCHIVE_LIMIT = 250 * 1024 * 1024
ZIP_METADATA_LIMIT = 4 * 1024 * 1024
UPLOAD_EXPIRY = 900
DOWNLOAD_EXPIRY = 900
RETIRE_GRACE = max(UPLOAD_EXPIRY, DOWNLOAD_EXPIRY) + 60
ZIP_HEADERS = {'Content-Type': 'application/zip', 'If-None-Match': '*'}


def archive_key(slug, archive_id):
    return f'{slug}/{archive_id}.zip'


def retire_archives(db, slug, archive_ids):
    # Let existing download and upload signatures expire before removing the object.
    delete_after = int(time()) + RETIRE_GRACE
    db.executemany('INSERT INTO guide_archive_deletions(slug,id,delete_after) VALUES(?,?,?)',
                   ((slug, archive_id, delete_after) for archive_id in archive_ids))
    db.executemany('DELETE FROM guide_archives WHERE slug=? AND id=?',
                   ((slug, archive_id) for archive_id in archive_ids))


def clean_retired_archives(store, archives):
    now = int(time())
    with store.connection() as db:
        pending = db.execute('''SELECT slug, id FROM guide_archive_deletions
                                WHERE delete_after<=? ORDER BY delete_after LIMIT 50''', (now,)).fetchall()
    result = {'deleted': 0, 'failed': 0}
    for row in pending:
        try:
            archives.delete(archive_key(row['slug'], row['id']))
        except ShopError:
            result['failed'] += 1
            continue
        # If interrupted after R2 deletes the object, the next run can delete the same key again.
        with store.connection(write=True) as db:
            db.execute('DELETE FROM guide_archive_deletions WHERE slug=? AND id=?', (row['slug'], row['id']))
        result['deleted'] += 1
    return result


class RemoteZip:
    """Read the ZIP directory over HTTP ranges without fetching file contents."""

    def __init__(self, client, bucket, key, size):
        self.client = client
        self.bucket = bucket
        self.key = key
        self.size = size
        self.position = 0
        self.remaining = ZIP_METADATA_LIMIT

    def seek(self, offset, whence=SEEK_SET):
        origin = {SEEK_SET: 0, SEEK_CUR: self.position, SEEK_END: self.size}[whence]
        if origin + offset < 0:
            raise OSError('Invalid ZIP offset')
        self.position = origin + offset
        return self.position

    def tell(self):
        return self.position

    def read(self, length=-1):
        end = self.size if length < 0 else min(self.position + length, self.size)
        if end <= self.position:
            return b''
        length = end - self.position
        if length > self.remaining:
            raise BadZipFile('ZIP directory exceeds the metadata limit')
        result = self.client.get_object(Bucket=self.bucket, Key=self.key, Range=f'bytes={self.position}-{end - 1}')
        with closing(result['Body']) as body:
            data = body.read(length)
        self.position += len(data)
        self.remaining -= len(data)
        return data


class GuideArchives:
    def __init__(self, settings):
        self.bucket = settings.r2_archive_bucket
        self.client = None
        if all((settings.r2_archive_endpoint, self.bucket, settings.r2_archive_access_key_id,
                settings.r2_archive_secret_access_key)):
            import boto3
            from botocore.config import Config

            self.client = boto3.client(
                's3', endpoint_url=settings.r2_archive_endpoint, region_name='auto',
                aws_access_key_id=settings.r2_archive_access_key_id,
                aws_secret_access_key=settings.r2_archive_secret_access_key,
                config=Config(signature_version='s3v4', s3={'addressing_style': 'path'},
                              connect_timeout=3, read_timeout=4, retries={'total_max_attempts': 1},
                              request_checksum_calculation='when_required',
                              response_checksum_validation='when_required'),
            )

    def require_client(self):
        if self.client is None:
            raise ShopError('guide_archives_unavailable', 503)
        return self.client

    def presign_upload(self, key, size):
        return self.require_client().generate_presigned_url('put_object', Params={
            'Bucket': self.bucket, 'Key': key, 'ContentLength': size, 'ContentType': ZIP_HEADERS['Content-Type'],
            'IfNoneMatch': ZIP_HEADERS['If-None-Match'],
        }, ExpiresIn=UPLOAD_EXPIRY)

    def verify(self, key, size):
        from botocore.exceptions import BotoCoreError, ClientError

        client = self.require_client()
        try:
            head = client.head_object(Bucket=self.bucket, Key=key)
            if head['ContentLength'] != size or head.get('ContentType') != ZIP_HEADERS['Content-Type']:
                raise ShopError('guide_invalid_archive', 422)
            with ZipFile(RemoteZip(client, self.bucket, key, size)) as archive:
                if not any(not entry.is_dir() for entry in archive.infolist()):
                    raise ShopError('guide_invalid_archive', 422)
        except (BadZipFile, OSError, UnicodeError, ValueError) as exc:
            raise ShopError('guide_invalid_archive', 422) from exc
        except ClientError as exc:
            if exc.response['ResponseMetadata']['HTTPStatusCode'] == 404:
                raise ShopError('guide_missing_archive', 404) from exc
            raise ShopError('guide_archives_unavailable', 503) from exc
        except BotoCoreError as exc:
            raise ShopError('guide_archives_unavailable', 503) from exc

    def presign_download(self, key, filename):
        return self.require_client().generate_presigned_url('get_object', Params={
            'Bucket': self.bucket, 'Key': key,
            'ResponseContentDisposition': "attachment; filename=guide.zip; filename*=UTF-8''" + quote(filename, safe=''),
            'ResponseCacheControl': 'private, no-store',
        }, ExpiresIn=DOWNLOAD_EXPIRY)

    def delete(self, key):
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            self.require_client().delete_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if exc.response['Error']['Code'] != 'NoSuchKey':
                raise ShopError('guide_archives_unavailable', 503) from exc
        except BotoCoreError as exc:
            raise ShopError('guide_archives_unavailable', 503) from exc
