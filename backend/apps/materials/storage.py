"""Cloudflare R2 file storage (S3-compatible, via boto3).

File blobs never touch the database — only the public URL is stored.
Key scheme and URL format are identical to the old backend, so existing
file URLs remain valid.
"""
import logging
import uuid
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from rest_framework.exceptions import APIException

logger = logging.getLogger(__name__)

_REQUIRED = ("R2_ENDPOINT", "R2_ACCESS_KEY", "R2_SECRET_KEY", "R2_BUCKET", "R2_PUBLIC_URL")


class StorageUnavailable(APIException):
    status_code = 503
    default_detail = "File storage is not configured on the server"


class StorageError(APIException):
    status_code = 502
    default_detail = "Could not save the file. Please try again."


def is_configured():
    return all(getattr(settings, name) for name in _REQUIRED)


def _client():
    if not is_configured():
        raise StorageUnavailable()
    return boto3.client(
        "s3",
        endpoint_url=settings.R2_ENDPOINT,
        aws_access_key_id=settings.R2_ACCESS_KEY,
        aws_secret_access_key=settings.R2_SECRET_KEY,
        region_name="auto",
        config=Config(s3={"addressing_style": "path"}),  # required by R2
    )


def _upload(file, key):
    client = _client()
    try:
        client.upload_fileobj(
            file,
            settings.R2_BUCKET,
            key,
            ExtraArgs={"ContentType": file.content_type or "application/octet-stream"},
        )
    except (BotoCoreError, ClientError) as exc:
        logger.exception("R2 upload failed for key %s", key)
        raise StorageError() from exc
    return f"{settings.R2_PUBLIC_URL.rstrip('/')}/{key}"


def upload_material(file, course_id, uploader_id):
    ext = Path(file.name).suffix
    return _upload(file, f"materials/{course_id}/{uploader_id}/{uuid.uuid4()}{ext}")


def upload_profile_pic(file, user_id):
    ext = Path(file.name).suffix
    # Fixed key per user — a new upload overwrites the old picture. The version
    # query string changes on every upload so browsers don't keep the old image.
    url = _upload(file, f"profiles/{user_id}{ext}")
    return f"{url}?v={uuid.uuid4().hex[:8]}"


def delete_by_url(file_url):
    """Best-effort delete: a failed R2 delete is logged, never raised,
    so the DB row can still be removed (same behavior as the old backend)."""
    if not is_configured():
        return
    prefix = f"{settings.R2_PUBLIC_URL.rstrip('/')}/"
    if not file_url or not file_url.startswith(prefix):
        return
    try:
        _client().delete_object(Bucket=settings.R2_BUCKET, Key=file_url.removeprefix(prefix))
    except Exception:
        logger.warning("Failed to delete R2 object for %s", file_url, exc_info=True)
