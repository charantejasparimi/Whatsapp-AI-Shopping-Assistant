"""Shop-maintained audience, garment and fabric dropdowns."""

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import Db
from app.models import StockOption
from app.palette import normalize_size, size_sort


def clean_sizes(value: list[str] | None) -> list[str] | None:
    """Normalise ("xxl" -> "2XL"), drop blanks and repeats, keep wearing order. [] -> None."""
    if value is None:
        return None
    out: list[str] = []
    for raw in value:
        label = normalize_size(str(raw))
        if not label:
            continue
        if len(label) > 12:
            raise ValueError("A size can be at most 12 characters")
        if label not in out:
            out.append(label)
    if len(out) > 30:
        raise ValueError("At most 30 sizes")
    return sorted(out, key=lambda s: (size_sort(s), s)) or None

router = APIRouter(prefix="/stock/options", tags=["stock options"])


def option_out(option: StockOption) -> dict:
    return {
        key: getattr(option, key)
        for key in ("id", "kind", "name_en", "name_te", "audience_id", "active", "sort", "sizes")
    }


class OptionCreate(BaseModel):
    kind: Literal["audience", "category", "fabric"]
    name_en: str = Field(min_length=1, max_length=80)
    name_te: str | None = Field(default=None, max_length=80)
    audience_id: int | None = Field(default=None, gt=0)
    sizes: list[str] | None = Field(default=None, max_length=40)

    @field_validator("sizes")
    @classmethod
    def _sizes(cls, value: list[str] | None) -> list[str] | None:
        return clean_sizes(value)

    @field_validator("name_en", "name_te")
    @classmethod
    def clean_name(cls, value: str | None, info) -> str | None:
        value = " ".join(value.split()) if value else None
        if info.field_name == "name_en" and not value:
            raise ValueError("Name is required")
        return value or None

    @model_validator(mode="after")
    def scope(self):
        if self.audience_id is not None and self.kind != "category":
            raise ValueError("Only categories can belong to an audience")
        if self.sizes is not None and self.kind != "category":
            raise ValueError("Only clothing types have sizes")
        return self


class OptionUpdate(BaseModel):
    name_en: str = Field(default="", min_length=1, max_length=80)
    name_te: str | None = Field(default=None, max_length=80)
    active: bool = True
    sort: int = Field(default=0, ge=0, le=100_000)
    sizes: list[str] | None = Field(default=None, max_length=40)  # send null for automatic

    @field_validator("sizes")
    @classmethod
    def _sizes(cls, value: list[str] | None) -> list[str] | None:
        return clean_sizes(value)

    @field_validator("name_en", "name_te")
    @classmethod
    def clean_name(cls, value: str | None, info) -> str | None:
        value = " ".join(value.split()) if value else None
        if info.field_name == "name_en" and not value:
            raise ValueError("Name is required")
        return value or None


async def _choice(
    db: AsyncSession, option_id: int | None, kind: str, previous_id: int | None = None
) -> StockOption | None:
    if option_id is None:
        return None
    option = await db.get(StockOption, option_id)
    if (
        option is None
        or option.kind != kind
        or (not option.active and option_id != previous_id)
    ):
        raise HTTPException(422, f"Choose an active {kind}")
    return option


async def validate_model_options(
    db: AsyncSession,
    audience_id: int | None,
    category_id: int | None,
    previous_audience_id: int | None = None,
    previous_category_id: int | None = None,
) -> None:
    await _choice(db, audience_id, "audience", previous_audience_id)
    category = await _choice(db, category_id, "category", previous_category_id)
    if (
        category
        and category.audience_id is not None
        and category.audience_id != audience_id
    ):
        raise HTTPException(422, "This category belongs to a different audience")


async def _commit(db: AsyncSession):
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "This dropdown already has that name") from None


@router.get("")
async def list_options(db: Db):
    choices = (
        await db.execute(
            select(StockOption).order_by(
                StockOption.kind,
                StockOption.sort,
                func.lower(StockOption.name_en),
                StockOption.id,
            )
        )
    ).scalars()
    return [option_out(choice) for choice in choices]


@router.post("", status_code=201)
async def create_option(body: OptionCreate, db: Db):
    if body.audience_id is not None:
        await _choice(db, body.audience_id, "audience")
    last = (
        await db.execute(
            select(func.max(StockOption.sort)).where(StockOption.kind == body.kind)
        )
    ).scalar()
    option = StockOption(**body.model_dump(), active=True, sort=(last or 0) + 1)
    db.add(option)
    await _commit(db)
    return option_out(option)


@router.patch("/{option_id}")
async def update_option(option_id: int, body: OptionUpdate, db: Db):
    option = await db.get(StockOption, option_id)
    if option is None:
        raise HTTPException(404, "Dropdown choice not found")
    if "sizes" in body.model_fields_set and option.kind != "category" and body.sizes is not None:
        raise HTTPException(422, "Only clothing types have sizes")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(option, key, value)
    await _commit(db)
    return option_out(option)
