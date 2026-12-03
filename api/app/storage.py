"""Neon Object Storage through the S3 API (path-style addressing)."""

from functools import lru_cache

import boto3
from botocore.config import Config

from app.config import get_settings


@lru_cache
def get_s3():
    s = get_settings()
    if not (s.aws_access_key_id and s.aws_secret_access_key and s.aws_endpoint_url_s3):
        raise RuntimeError("Object storage is not configured: run `neon deploy` to pull its keys")
    return boto3.client(
        "s3",
        endpoint_url=s.aws_endpoint_url_s3,
        region_name=s.aws_region,
        aws_access_key_id=s.aws_access_key_id,
        aws_secret_access_key=s.aws_secret_access_key,
        config=Config(s3={"addressing_style": "path"}, signature_version="s3v4"),
    )


def presign_put(key: str, content_type: str, expires: int = 600) -> str:
    """URL the app PUTs a file to directly, so photos never pass through the API."""
    return get_s3().generate_presigned_url(
        "put_object",
        Params={"Bucket": get_settings().neon_storage_bucket, "Key": key, "ContentType": content_type},
        ExpiresIn=expires,
    )


def presign_get(key: str, expires: int = 3600) -> str:
    return get_s3().generate_presigned_url(
        "get_object",
        Params={"Bucket": get_settings().neon_storage_bucket, "Key": key},
        ExpiresIn=expires,
    )
