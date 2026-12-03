"""Stock side: brands, models, colours, sizes and the +/- buttons."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import and_, exists, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import Db
from app.models import (
    Brand,
    Colour,
    ColourSize,
    Model,
    Photo,
    StockMovement,
    StockOption,
)
from app.options import option_out, validate_model_options
from app.palette import COLOUR_INFO, PALETTE, UNTAGGED, normalize_size, size_sort
from app.uploads import claim, presign_get

router = APIRouter(prefix="/stock", tags=["stock"])


# --- shapes ----------------------------------------------------------------------------------
def _clean(v: str | None) -> str | None:
    if v is None:
        return None
    v = " ".join(v.split())
    return v or None


class SizeIn(BaseModel):
    label: str = Field(min_length=1, max_length=12)
    qty: int = Field(default=0, ge=0, le=100_000)

    @field_validator("label")
    @classmethod
    def _label(cls, v: str) -> str:
        v = normalize_size(v)
        if not v:
            raise ValueError("Size can't be empty")
        return v


class ColourIn(BaseModel):
    key: str
    sizes: list[SizeIn] = []

    @field_validator("key")
    @classmethod
    def _key(cls, v: str) -> str:
        if v not in COLOUR_INFO:
            raise ValueError("Unknown colour")
        return v

    @model_validator(mode="after")
    def _unique_sizes(self):
        labels = [s.label for s in self.sizes]
        if len(labels) != len(set(labels)):
            raise ValueError("A size is listed twice")
        return self


class ModelFields(BaseModel):
    audience_id: int | None = Field(default=None, gt=0)
    category_id: int | None = Field(default=None, gt=0)
    code: str | None = Field(default=None, max_length=40)
    title_en: str = Field(min_length=1, max_length=120)
    title_te: str | None = Field(default=None, max_length=120)
    fabric: str | None = Field(default=None, max_length=80)
    price: Decimal | None = Field(default=None, ge=0, le=10_000_000, decimal_places=2)
    low_stock_threshold: int = Field(default=2, ge=0, le=1000)

    @field_validator("code", "title_en", "title_te", "fabric")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return _clean(v)


class ModelCreate(ModelFields):
    @field_validator("title_en")
    @classmethod
    def _title(cls, v: str) -> str:
        if not v:
            raise ValueError("Model name is required")
        return v

    brand: str | None = Field(default=None, max_length=80)
    raw_text: str | None = Field(default=None, max_length=4000)
    colours: list[ColourIn] = Field(default=[], max_length=40)
    # Photos uploaded with /uploads/photo, in the order shown; colours they name are created.
    photos: list["NewPhotoIn"] = Field(default=[], max_length=60)

    @field_validator("brand")
    @classmethod
    def _brand(cls, v: str | None) -> str | None:
        return _clean(v)

    @model_validator(mode="after")
    def _unique_colours(self):
        keys = [c.key for c in self.colours]
        if len(keys) != len(set(keys)):
            raise ValueError("A colour is listed twice")
        return self


class ModelUpdate(ModelFields):
    title_en: str | None = Field(default=None, min_length=1, max_length=120)
    brand: str | None = Field(default=None, max_length=80)

    @field_validator("brand")
    @classmethod
    def _brand(cls, v: str | None) -> str | None:
        return _clean(v)

    @field_validator("title_en")
    @classmethod
    def _title(cls, v: str | None) -> str:
        if not v:
            raise ValueError("Model name is required")
        return v


class PhotoIn(BaseModel):
    upload_id: int
    thumb_upload_id: int
    width: int = Field(gt=0, le=10_000)
    height: int = Field(gt=0, le=10_000)


class NewPhotoIn(PhotoIn):
    """A photo for a model; no colour (null or "untagged") puts it in the "No colour" group."""

    colour_key: str | None = None

    @field_validator("colour_key")
    @classmethod
    def _colour(cls, v: str | None) -> str:
        v = v or UNTAGGED
        if v not in COLOUR_INFO:
            raise ValueError("Unknown colour")
        return v


class PhotosIn(BaseModel):
    photos: list[NewPhotoIn] = Field(min_length=1, max_length=60)


class PhotoColourIn(BaseModel):
    key: str

    @field_validator("key")
    @classmethod
    def _key(cls, v: str) -> str:
        if v not in COLOUR_INFO:
            raise ValueError("Unknown colour")
        return v


ModelCreate.model_rebuild()


class AdjustIn(BaseModel):
    colour_id: int
    size_label: str
    delta: int = Field(ge=-1000, le=1000)

    @field_validator("delta")
    @classmethod
    def _nonzero(cls, v: int) -> int:
        if v == 0:
            raise ValueError("Change must not be zero")
        return v


def _colour_out(c: Colour, threshold: int) -> dict:
    en, te, hex_ = COLOUR_INFO.get(c.key, (c.key, c.key, "#999999"))
    sizes = [{"label": s.size_label, "qty": s.qty, "low": s.qty <= threshold} for s in c.sizes]
    photos = [_photo_out(p) for p in c.photos]
    return {
        "id": c.id,
        "key": c.key,
        "name_en": en,
        "name_te": te,
        "hex": hex_,
        "sizes": sizes,
        "pieces": sum(s.qty for s in c.sizes),
        "photos": photos,
        "untagged": c.key == UNTAGGED,
    }


def _photo_out(p: Photo) -> dict:
    # Private bucket: the app gets short-lived signed links (made locally, no network call).
    return {
        "id": p.id,
        "url": presign_get(p.object_key),
        "thumb_url": presign_get(p.thumb_key),
        "width": p.width,
        "height": p.height,
    }


def _model_out(m: Model) -> dict:
    colours = [_colour_out(c, m.low_stock_threshold) for c in m.colours]
    return {
        "id": m.id,
        "brand": {"id": m.brand.id, "name_en": m.brand.name_en, "name_te": m.brand.name_te} if m.brand else None,
        "audience_id": m.audience_id,
        "category_id": m.category_id,
        "audience": option_out(m.audience) if m.audience else None,
        "category": option_out(m.category) if m.category else None,
        "code": m.code,
        "title_en": m.title_en,
        "title_te": m.title_te,
        "fabric": m.fabric,
        "price": float(m.price) if m.price is not None else None,
        "low_stock_threshold": m.low_stock_threshold,
        "archived": m.archived_at is not None,
        "colours": colours,
        "pieces": sum(c["pieces"] for c in colours),
        "low": any(s["low"] for c in colours for s in c["sizes"]),
        "cover": next((c["photos"][0] for c in colours if c["photos"]), None),
        "sizes": sorted({s["label"] for c in colours for s in c["sizes"]}, key=size_sort),
    }


async def _load(db: AsyncSession, model_id: int) -> Model:
    m = await db.get(Model, model_id, populate_existing=True)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Model not found")
    return m


async def _brand(db: AsyncSession, name: str) -> Brand:
    b = (await db.execute(select(Brand).where(func.lower(Brand.name_en) == name.lower()))).scalar_one_or_none()
    if b is None:
        b = Brand(name_en=name)
        db.add(b)
        await db.flush()
    return b


def _add_colour(m: Model, c: ColourIn, sort: int) -> Colour:
    # "No colour" always sorts first.
    colour = Colour(key=c.key, sort=-1 if c.key == UNTAGGED else sort)
    colour.sizes = [ColourSize(size_label=s.label, sort=size_sort(s.label), qty=s.qty) for s in c.sizes]
    m.colours.append(colour)
    return colour


def _log_initial(db: AsyncSession, colour: Colour) -> None:
    for s in colour.sizes:
        if s.qty:
            db.add(StockMovement(colour_id=colour.id, size_label=s.size_label, delta=s.qty, qty_after=s.qty, reason="initial"))


def _duplicate_code() -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, "This brand already has a model with that code")


# --- routes ----------------------------------------------------------------------------------
@router.get("/palette")
async def palette():
    return [{"key": k, "name_en": en, "name_te": te, "hex": h} for k, (en, te, h) in PALETTE.items()]


@router.get("/brands")
async def brands(db: Db):
    active = exists().where(and_(Model.brand_id == Brand.id, Model.archived_at.is_(None)))
    rows = (await db.execute(select(Brand).where(active).order_by(func.lower(Brand.name_en)))).scalars()
    return [{"id": b.id, "name_en": b.name_en, "name_te": b.name_te} for b in rows]


@router.get("/summary")
async def summary(db: Db):
    """Numbers for the Home card and the Stock header."""
    row = (
        await db.execute(
            text(
                """
                SELECT count(DISTINCT m.id) AS models,
                       coalesce(sum(cs.qty), 0) AS pieces,
                       count(DISTINCT m.id) FILTER (WHERE cs.qty <= m.low_stock_threshold) AS low_models
                FROM models m
                LEFT JOIN colours c ON c.model_id = m.id
                LEFT JOIN colour_sizes cs ON cs.colour_id = c.id
                WHERE m.archived_at IS NULL
                """
            )
        )
    ).one()
    return {"models": row.models, "pieces": int(row.pieces), "low_models": row.low_models}


@router.get("/models")
async def list_models(
    db: Db,
    q: Annotated[str | None, Query(max_length=80)] = None,
    brand_id: int | None = None,
    audience_id: int | None = None,
    category_id: int | None = None,
    low: bool = False,
    archived: bool = False,
):
    stmt = select(Model).outerjoin(Model.brand)
    stmt = stmt.where(Model.archived_at.is_not(None) if archived else Model.archived_at.is_(None))
    if brand_id is not None:
        stmt = stmt.where(Model.brand_id == brand_id)
    if audience_id is not None:
        stmt = stmt.where(Model.audience_id == audience_id)
    if category_id is not None:
        stmt = stmt.where(Model.category_id == category_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Model.title_en.ilike(like),
                Model.title_te.ilike(like),
                Model.code.ilike(like),
                Model.fabric.ilike(like),
                Brand.name_en.ilike(like),
                Brand.name_te.ilike(like),
                Model.audience.has(or_(StockOption.name_en.ilike(like), StockOption.name_te.ilike(like))),
                Model.category.has(or_(StockOption.name_en.ilike(like), StockOption.name_te.ilike(like))),
            )
        )
    if low:
        stmt = stmt.where(
            exists()
            .where(ColourSize.colour_id == Colour.id)
            .where(Colour.model_id == Model.id)
            .where(ColourSize.qty <= Model.low_stock_threshold)
        )
    stmt = stmt.order_by(Model.updated_at.desc(), Model.id.desc()).limit(500)
    return [_model_out(m) for m in (await db.execute(stmt)).unique().scalars()]


@router.post("/models", status_code=status.HTTP_201_CREATED)
async def create_model(body: ModelCreate, db: Db):
    await validate_model_options(db, body.audience_id, body.category_id)
    brand = await _brand(db, body.brand) if body.brand else None
    m = Model(brand_id=brand.id if brand else None, brand=brand, **body.model_dump(exclude={"brand", "colours", "photos"}))
    m.colours = []
    for i, c in enumerate(body.colours):
        _add_colour(m, c, i)
    db.add(m)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise _duplicate_code() from None
    for colour in m.colours:
        _log_initial(db, colour)
    # Photos are attached in the same transaction: if one upload is missing, nothing is saved.
    await _attach_photos(db, m, body.photos)
    await db.commit()
    return _model_out(await _load(db, m.id))


async def _colour_for(db: AsyncSession, m: Model, key: str) -> Colour:
    """The model's colour with this key, created (with no sizes) if it doesn't exist yet."""
    for c in m.colours:
        if c.key == key:
            return c
    colour = _add_colour(m, ColourIn(key=key), max((c.sort for c in m.colours), default=-1) + 1)
    await db.flush()
    return colour


async def _next_sort(db: AsyncSession, colour_id: int) -> int:
    top = (await db.execute(select(func.max(Photo.sort)).where(Photo.colour_id == colour_id))).scalar_one_or_none()
    return -1 if top is None else top


async def _attach_photos(db: AsyncSession, m: Model, photos: list[NewPhotoIn]) -> None:
    sorts: dict[int, int] = {}
    for p in photos:
        colour = await _colour_for(db, m, p.colour_key or UNTAGGED)
        if colour.id not in sorts:
            sorts[colour.id] = await _next_sort(db, colour.id)
        sorts[colour.id] += 1
        main = await claim(db, p.upload_id)
        thumb = await claim(db, p.thumb_upload_id)
        db.add(
            Photo(
                colour_id=colour.id,
                object_key=main.object_key,
                thumb_key=thumb.object_key,
                width=p.width,
                height=p.height,
                bytes=main.bytes,
                sort=sorts[colour.id],
            )
        )
    if photos:
        m.updated_at = datetime.now(UTC)


@router.get("/models/{model_id}")
async def get_model(model_id: int, db: Db):
    return _model_out(await _load(db, model_id))


@router.patch("/models/{model_id}")
async def update_model(model_id: int, body: ModelUpdate, db: Db):
    m = await _load(db, model_id)
    fields = body.model_dump(exclude_unset=True, exclude={"brand"})
    await validate_model_options(
        db, fields.get("audience_id", m.audience_id), fields.get("category_id", m.category_id),
        previous_audience_id=m.audience_id, previous_category_id=m.category_id,
    )
    for k, v in fields.items():
        setattr(m, k, v)
    if "brand" in body.model_fields_set:
        b = await _brand(db, body.brand) if body.brand else None
        m.brand_id, m.brand = b.id if b else None, b
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _duplicate_code() from None
    return _model_out(await _load(db, model_id))


@router.post("/models/{model_id}/archive")
async def archive_model(model_id: int, db: Db):
    """Hide a model from the list. It can be restored, so nothing is lost."""
    m = await _load(db, model_id)
    m.archived_at = datetime.now(UTC)
    await db.commit()
    return _model_out(await _load(db, model_id))


@router.post("/models/{model_id}/restore")
async def restore_model(model_id: int, db: Db):
    m = await _load(db, model_id)
    m.archived_at = None
    await db.commit()
    return _model_out(await _load(db, model_id))


@router.post("/models/{model_id}/colours", status_code=status.HTTP_201_CREATED)
async def add_colour(model_id: int, body: ColourIn, db: Db):
    m = await _load(db, model_id)
    if any(c.key == body.key for c in m.colours):
        raise HTTPException(status.HTTP_409_CONFLICT, "This model already has that colour")
    colour = _add_colour(m, body, max((c.sort for c in m.colours), default=-1) + 1)
    await db.flush()
    _log_initial(db, colour)
    m.updated_at = datetime.now(UTC)
    await db.commit()
    return _model_out(await _load(db, model_id))


@router.post("/colours/{colour_id}/sizes", status_code=status.HTTP_201_CREATED)
async def add_size(colour_id: int, body: SizeIn, db: Db):
    colour = await db.get(Colour, colour_id)
    if colour is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Colour not found")
    if any(s.size_label == body.label for s in colour.sizes):
        raise HTTPException(status.HTTP_409_CONFLICT, "This colour already has that size")
    colour.sizes.append(ColourSize(size_label=body.label, sort=size_sort(body.label), qty=body.qty))
    if body.qty:
        db.add(StockMovement(colour_id=colour.id, size_label=body.label, delta=body.qty, qty_after=body.qty, reason="initial"))
    await db.commit()
    return _model_out(await _load(db, colour.model_id))


@router.post("/adjust")
async def adjust(body: AdjustIn, db: Db):
    """The +/- buttons. One atomic update, so two phones tapping at once both count."""
    label = normalize_size(body.size_label)
    row = (
        await db.execute(
            text(
                """
                UPDATE colour_sizes SET qty = qty + :delta
                WHERE colour_id = :colour_id AND size_label = :label AND qty + :delta >= 0
                RETURNING qty
                """
            ),
            {"delta": body.delta, "colour_id": body.colour_id, "label": label},
        )
    ).one_or_none()
    if row is None:
        found = await db.get(ColourSize, (body.colour_id, label))
        await db.rollback()
        if found is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Size not found")
        raise HTTPException(status.HTTP_409_CONFLICT, "Quantity can't go below zero")
    db.add(StockMovement(colour_id=body.colour_id, size_label=label, delta=body.delta, qty_after=row.qty, reason="adjust"))
    await db.execute(
        text("UPDATE models SET updated_at = now() FROM colours WHERE colours.id = :cid AND models.id = colours.model_id"),
        {"cid": body.colour_id},
    )
    await db.commit()
    return {"colour_id": body.colour_id, "size_label": label, "qty": row.qty}


@router.post("/colours/{colour_id}/photos", status_code=status.HTTP_201_CREATED)
async def add_photo(colour_id: int, body: PhotoIn, db: Db):
    """Attach an uploaded photo (and its thumbnail) to a colour."""
    colour = await db.get(Colour, colour_id)
    if colour is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Colour not found")
    main = await claim(db, body.upload_id)
    thumb = await claim(db, body.thumb_upload_id)
    sort = max((p.sort for p in colour.photos), default=-1) + 1
    db.add(
        Photo(
            colour_id=colour.id,
            object_key=main.object_key,
            thumb_key=thumb.object_key,
            width=body.width,
            height=body.height,
            bytes=main.bytes,
            sort=sort,
        )
    )
    await db.execute(text("UPDATE models SET updated_at = now() WHERE id = :id"), {"id": colour.model_id})
    await db.commit()
    return _model_out(await _load(db, colour.model_id))


async def _set_photo_deleted(db: AsyncSession, photo_id: int, deleted: bool) -> dict:
    photo = await db.get(Photo, photo_id)
    if photo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Photo not found")
    photo.deleted_at = datetime.now(UTC) if deleted else None
    colour = await db.get(Colour, photo.colour_id)
    await db.commit()
    return _model_out(await _load(db, colour.model_id))


@router.post("/photos/{photo_id}/remove")
async def remove_photo(photo_id: int, db: Db):
    """Hide a photo. The file stays in the bucket so it can be restored."""
    return await _set_photo_deleted(db, photo_id, True)


@router.post("/photos/{photo_id}/restore")
async def restore_photo(photo_id: int, db: Db):
    return await _set_photo_deleted(db, photo_id, False)


@router.post("/models/{model_id}/photos", status_code=status.HTTP_201_CREATED)
async def add_model_photos(model_id: int, body: PhotosIn, db: Db):
    """Attach uploaded photos to a model, each to its colour ("No colour" if none is given)."""
    m = await _load(db, model_id)
    await _attach_photos(db, m, body.photos)
    await db.commit()
    return _model_out(await _load(db, model_id))


async def _colour_unused(db: AsyncSession, colour_id: int) -> bool:
    """True only if the colour has no photos (removed ones included), no sizes and no stock movements."""
    row = (
        await db.execute(
            text(
                """
                SELECT EXISTS (SELECT 1 FROM photos WHERE colour_id = :c)
                    OR EXISTS (SELECT 1 FROM colour_sizes WHERE colour_id = :c)
                    OR EXISTS (SELECT 1 FROM stock_movements WHERE colour_id = :c) AS used
                """
            ),
            {"c": colour_id},
        )
    ).one()
    return not row.used


@router.post("/photos/{photo_id}/colour")
async def set_photo_colour(photo_id: int, body: PhotoColourIn, db: Db):
    """Move a photo to another colour of its model (created if missing)."""
    photo = await db.get(Photo, photo_id)
    if photo is None or photo.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Photo not found")
    old = await db.get(Colour, photo.colour_id)
    m = await _load(db, old.model_id)
    target = await _colour_for(db, m, body.key)
    if target.id != old.id:
        photo.colour_id = target.id
        photo.sort = await _next_sort(db, target.id) + 1
        await db.flush()
        # A "No colour" group that was never used for anything else is removed so it doesn't linger.
        # Groups with sizes, stock history or removed photos are kept (the app hides empty ones),
        # so no audit row is ever deleted or relabelled as another colour.
        if old.key == UNTAGGED and await _colour_unused(db, old.id):
            await db.delete(old)
        m.updated_at = datetime.now(UTC)
        await db.commit()
    return _model_out(await _load(db, m.id))
