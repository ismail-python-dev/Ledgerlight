"""S3-compatible object storage (SeaweedFS locally, AWS S3 in production)."""
from __future__ import annotations

from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from .config import get_settings


@lru_cache
def _client():
    s = get_settings()
    return boto3.client(
        "s3", endpoint_url=s.s3_endpoint, aws_access_key_id=s.s3_access_key,
        aws_secret_access_key=s.s3_secret_key.get_secret_value(), region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 5, "mode": "standard"}),
    )


def _bucket() -> str:
    return get_settings().s3_bucket


def original_key(sha256: str) -> str:
    return f"documents/{sha256}/original"


def page_image_key(sha256: str, page_no: int) -> str:
    return f"documents/{sha256}/pages/{page_no}.png"


THUMB_WIDTH = 200


def render_key(sha256: str, page_no: int, width: int) -> str:
    return f"documents/{sha256}/render/{page_no}-{width}.png"


def ensure_bucket() -> None:
    try:
        _client().head_bucket(Bucket=_bucket())
    except ClientError:
        _client().create_bucket(Bucket=_bucket())


def put_bytes(key: str, data: bytes, content_type: str) -> None:
    _client().put_object(Bucket=_bucket(), Key=key, Body=data, ContentType=content_type)


def get_bytes(key: str) -> bytes:
    return _client().get_object(Bucket=_bucket(), Key=key)["Body"].read()


def check() -> None:
    """Raise if the bucket is unreachable (used by /health)."""
    _client().head_bucket(Bucket=_bucket())


def exists(key: str) -> bool:
    try:
        _client().head_object(Bucket=_bucket(), Key=key)
        return True
    except ClientError:
        return False
