"""Reviewable collage crops. The source Upload is retained and referenced by each Photo."""

import base64
import json
import logging
from io import BytesIO

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select, text

from app.ai import get_ai
from app.ai_routes import _rate_limit
from app.config import get_settings
from app.db import Db
from app.models import Colour, Model, Photo, Upload
from app.palette import PALETTE
from app.stock import _load, _model_out
from app.storage import get_s3
from app.uploads import MAX_PHOTO_BYTES, _key, claim, presign_get

log = logging.getLogger("shop.api.collages")

router = APIRouter(prefix="/collages", tags=["collages"])


class Box(BaseModel):
    # Normalized coordinates, independent of the phone's display size.
    x: float = Field(ge=0, lt=1, allow_inf_nan=False)
    y: float = Field(ge=0, lt=1, allow_inf_nan=False)
    width: float = Field(ge=0.02, le=1, allow_inf_nan=False)
    height: float = Field(ge=0.02, le=1, allow_inf_nan=False)
    colour: str

    @model_validator(mode="after")
    def valid(self):
        if self.x + self.width > 1.000001 or self.y + self.height > 1.000001:
            raise ValueError("Box extends outside the image")
        if self.colour not in PALETTE:
            raise ValueError("Unknown colour")
        return self


class SourceIn(BaseModel):
    upload_id: int = Field(gt=0)


class SplitIn(SourceIn):
    thumb_upload_id: int = Field(gt=0)
    boxes: list[Box] = Field(min_length=1, max_length=16)


class Suggestions(BaseModel):
    boxes: list[Box] = Field(max_length=16)


VISION_SCHEMA = {
    "type": "object",
    "properties": {
        "boxes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    **{k: {"type": "number"} for k in ("x", "y", "width", "height")},
                    "colour": {"type": "string", "enum": list(PALETTE)},
                },
                "required": ["x", "y", "width", "height", "colour"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["boxes"],
    "additionalProperties": False,
}


def read_image(up: Upload) -> Image.Image:
    response = get_s3().get_object(
        Bucket=get_settings().neon_storage_bucket, Key=up.object_key
    )
    stream = response["Body"]
    try:
        data = stream.read(MAX_PHOTO_BYTES + 1)
    finally:
        stream.close()
    if len(data) != up.bytes or len(data) > MAX_PHOTO_BYTES:
        raise HTTPException(409, "The uploaded file has the wrong size")
    try:
        with Image.open(BytesIO(data)) as source:
            if source.width * source.height > 16_000_000:
                raise HTTPException(422, "Image is too large")
            return ImageOps.exif_transpose(source).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as e:
        raise HTTPException(422, "Upload is not a valid image") from e


def jpeg(image: Image.Image, max_px: int, quality: int) -> bytes:
    image = image.copy()
    image.thumbnail((max_px, max_px))
    buffer = BytesIO()
    image.save(buffer, "JPEG", quality=quality, optimize=True)
    return buffer.getvalue()


def crop_image(image: Image.Image, box: Box) -> Image.Image:
    w, h = image.size
    left, top = round(box.x * w), round(box.y * h)
    right = min(w, max(left + 1, round((box.x + box.width) * w)))
    bottom = min(h, max(top + 1, round((box.y + box.height) * h)))
    return image.crop((left, top, right, bottom))


@router.post("/suggest")
async def suggest(body: SourceIn, request: Request, db: Db):
    _rate_limit(request)
    up = await db.get(Upload, body.upload_id)
    if up is None or up.status != "pending" or up.bytes > MAX_PHOTO_BYTES:
        raise HTTPException(404, "Pending upload not found")
    image = await run_in_threadpool(read_image, up)
    encoded = base64.b64encode(await run_in_threadpool(jpeg, image, 1600, 80)).decode()
    try:
        result = await get_ai().chat.completions.create(
            model=get_settings().ai_vision_model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                "Find each separate clothing photo panel in this collage. Return JSON only: "
                                '{"boxes":[{"x":0,"y":0,"width":0.5,"height":0.5,"colour":"red"}]}. '
                                "Coordinates are fractions of the entire image, origin at top left. "
                                "Exclude captions and borders where possible. At most 16 boxes. "
                                f"Colour must be one of: {', '.join(PALETTE)}. Return an empty list if no panels are visible."
                            ),
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
                        },
                    ],
                }
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "collage_boxes",
                    "strict": True,
                    "schema": VISION_SCHEMA,
                },
            },
            temperature=0,
            max_completion_tokens=2000,
        )
        return Suggestions.model_validate(
            json.loads(result.choices[0].message.content or "{}")
        ).model_dump()
    except Exception as e:
        raise HTTPException(
            503, "Could not suggest boxes. You can add them manually."
        ) from e


@router.post("/models/{model_id}/split", status_code=201)
async def split(model_id: int, body: SplitIn, db: Db):
    # Serializes retries and simultaneous splits for this model. Claim prevents duplicate crops.
    model = (
        await db.execute(
            select(Model.id)
            .where(Model.id == model_id, Model.archived_at.is_(None))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if model is None:
        raise HTTPException(404, "Active model not found")
    if body.upload_id == body.thumb_upload_id:
        raise HTTPException(422, "Photo and thumbnail must be different uploads")
    colours = (
        (await db.execute(select(Colour).where(Colour.model_id == model_id)))
        .scalars()
        .all()
    )
    by_key = {c.key: c for c in colours}
    next_sort = {
        c.key: max((p.sort for p in c.photos), default=-1) + 1 for c in colours
    }
    source = await claim(db, body.upload_id)
    thumb = await claim(db, body.thumb_upload_id)
    if (
        source.bytes > MAX_PHOTO_BYTES
        or thumb.object_key != source.object_key.removesuffix(".jpg") + "_thumb.jpg"
    ):
        raise HTTPException(422, "Invalid source photo pair")
    image = await run_in_threadpool(read_image, source)
    for key in dict.fromkeys(b.colour for b in body.boxes):
        if key not in by_key:
            colour = Colour(model_id=model_id, key=key, sort=len(by_key))
            db.add(colour)
            await db.flush()
            by_key[key] = colour
    written: list[str] = []
    try:
        for box in body.boxes:
            crop = await run_in_threadpool(crop_image, image, box)
            crop.thumbnail((1600, 1600))
            data = await run_in_threadpool(jpeg, crop, 1600, 80)
            small = await run_in_threadpool(jpeg, crop, 400, 70)
            key = _key("crops")
            thumb_key = key.removesuffix(".jpg") + "_thumb.jpg"
            for object_key, content in ((key, data), (thumb_key, small)):
                written.append(object_key)
                await run_in_threadpool(
                    get_s3().put_object,
                    Bucket=get_settings().neon_storage_bucket,
                    Key=object_key,
                    Body=content,
                    ContentType="image/jpeg",
                )
                db.add(
                    Upload(
                        object_key=object_key,
                        content_type="image/jpeg",
                        bytes=len(content),
                        status="attached",
                    )
                )
            colour = by_key[box.colour]
            db.add(
                Photo(
                    colour_id=colour.id,
                    object_key=key,
                    thumb_key=thumb_key,
                    width=crop.width,
                    height=crop.height,
                    bytes=len(data),
                    sort=next_sort.get(box.colour, 0),
                    source_collage_id=source.id,
                )
            )
            next_sort[box.colour] = next_sort.get(box.colour, 0) + 1
        await db.execute(
            text("UPDATE models SET updated_at = now() WHERE id = :id"),
            {"id": model_id},
        )
        await db.commit()
    except Exception:
        await db.rollback()
        for key in written:
            try:
                await run_in_threadpool(
                    get_s3().delete_object,
                    Bucket=get_settings().neon_storage_bucket,
                    Key=key,
                )
            except (BotoCoreError, ClientError):
                log.warning("Could not clean up a failed collage crop")
        raise
    return _model_out(await _load(db, model_id))


@router.get("/sources/{upload_id}")
async def original(upload_id: int, db: Db):
    up = await db.get(Upload, upload_id)
    linked = (
        await db.execute(
            select(Photo.id).where(Photo.source_collage_id == upload_id).limit(1)
        )
    ).scalar_one_or_none()
    if up is None or linked is None:
        raise HTTPException(404, "Original collage not found")
    return {"url": presign_get(up.object_key)}
