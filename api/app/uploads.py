"""Direct-to-bucket uploads.

The app asks for presigned PUT URLs, uploads the compressed files straight to the Neon
bucket (photos never pass through this server), then attaches them. The signed URL fixes
the content type and exact byte size, and attaching checks the files really arrived.
"""

import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.config import get_settings
from app.db import Db
from app.models import Upload
from app.storage import get_s3

router = APIRouter(prefix="/uploads", tags=["uploads"])

# The app compresses to a 1600 px JPEG at quality 0.75 (normally 150-400 KB) and a 400 px thumbnail.
MAX_PHOTO_BYTES = 1_500_000
MAX_THUMB_BYTES = 200_000
URL_TTL = 15 * 60


class PhotoUploadIn(BaseModel):
    bytes: int = Field(gt=0, le=MAX_PHOTO_BYTES)
    thumb_bytes: int = Field(gt=0, le=MAX_THUMB_BYTES)


def _key(prefix: str, suffix: str = "") -> str:
    now = datetime.now(UTC)
    return f"{prefix}/{now:%Y/%m}/{secrets.token_hex(12)}{suffix}.jpg"


def _presign_put(key: str, size: int) -> str:
    return get_s3().generate_presigned_url(
        "put_object",
        Params={
            "Bucket": get_settings().neon_storage_bucket,
            "Key": key,
            "ContentType": "image/jpeg",
            "ContentLength": size,
        },
        ExpiresIn=URL_TTL,
    )


@router.post("/photo", status_code=status.HTTP_201_CREATED)
async def presign_photo(body: PhotoUploadIn, db: Db):
    """Two presigned PUT URLs: the photo and its thumbnail."""
    key = _key("photos")
    thumb_key = key.removesuffix(".jpg") + "_thumb.jpg"
    main = Upload(object_key=key, content_type="image/jpeg", bytes=body.bytes)
    thumb = Upload(object_key=thumb_key, content_type="image/jpeg", bytes=body.thumb_bytes)
    db.add_all([main, thumb])
    await db.commit()
    return {
        "upload_id": main.id,
        "thumb_upload_id": thumb.id,
        "put_url": _presign_put(key, body.bytes),
        "thumb_put_url": _presign_put(thumb_key, body.thumb_bytes),
        "content_type": "image/jpeg",
        "expires_in": URL_TTL,
    }


async def claim(db: Db, upload_id: int) -> Upload:
    """Check a pending upload really landed in the bucket with the promised size, and mark it attached."""
    up = (await db.execute(select(Upload).where(Upload.id == upload_id).with_for_update())).scalar_one_or_none()
    if up is None or up.status != "pending":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Upload not found or already used")

    def head() -> int | None:
        try:
            return get_s3().head_object(Bucket=get_settings().neon_storage_bucket, Key=up.object_key)["ContentLength"]
        except get_s3().exceptions.ClientError:
            return None

    size = await run_in_threadpool(head)
    if size is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "The file has not finished uploading")
    if size != up.bytes:
        raise HTTPException(status.HTTP_409_CONFLICT, "The uploaded file has the wrong size")
    up.status = "attached"
    return up


def presign_get(key: str, ttl: int = 3600) -> str:
    return get_s3().generate_presigned_url(
        "get_object", Params={"Bucket": get_settings().neon_storage_bucket, "Key": key}, ExpiresIn=ttl
    )
