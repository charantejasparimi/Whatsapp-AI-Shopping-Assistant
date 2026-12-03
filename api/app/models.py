"""SQLAlchemy models. Alembic migrations in /migrations are the source of truth for the schema.

Stock is a tree: brand -> model -> colour -> sizes (with quantities). Every +/- is logged in
stock_movements so a wrong tap can be traced.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Brand(Base):
    __tablename__ = "brands"
    __table_args__ = (Index("brands_name_en_key", text("lower(name_en)"), unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name_en: Mapped[str] = mapped_column(String(80))
    name_te: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class StockOption(Base):
    """Editable choices; hiding an option preserves labels on historical stock."""

    __tablename__ = "stock_options"
    __table_args__ = (
        CheckConstraint("kind IN ('audience', 'category', 'fabric')", name="stock_options_kind_check"),
        CheckConstraint("kind = 'category' OR audience_id IS NULL", name="stock_options_scope_check"),
        Index("stock_options_name_key", "kind", text("coalesce(audience_id, 0)"), text("lower(name_en)"), unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    name_en: Mapped[str] = mapped_column(String(80))
    name_te: Mapped[str | None] = mapped_column(String(80))
    audience_id: Mapped[int | None] = mapped_column(ForeignKey("stock_options.id"))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    sort: Mapped[int] = mapped_column(Integer, server_default="0")


class Model(Base):
    """One design, e.g. PUMA F 192 narrow fit joggers."""

    __tablename__ = "models"
    __table_args__ = (
        # One code per brand (case-insensitive); models without a code are allowed.
        Index("models_brand_code_key", "brand_id", text("upper(code)"), unique=True, postgresql_where=text("code IS NOT NULL")),
        Index("models_brand_id_idx", "brand_id"),
        Index("models_audience_id_idx", "audience_id"),
        Index("models_category_id_idx", "category_id"),
        CheckConstraint("price IS NULL OR price >= 0", name="models_price_check"),
        CheckConstraint("low_stock_threshold >= 0", name="models_threshold_check"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    brand_id: Mapped[int | None] = mapped_column(ForeignKey("brands.id"))
    audience_id: Mapped[int | None] = mapped_column(ForeignKey("stock_options.id"))
    category_id: Mapped[int | None] = mapped_column(ForeignKey("stock_options.id"))
    code: Mapped[str | None] = mapped_column(String(40))
    title_en: Mapped[str] = mapped_column(String(120))
    title_te: Mapped[str | None] = mapped_column(String(120))
    fabric: Mapped[str | None] = mapped_column(String(80))
    price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))  # empty = "market price"
    low_stock_threshold: Mapped[int] = mapped_column(Integer, server_default="2")
    raw_text: Mapped[str | None] = mapped_column(Text)  # the pasted WhatsApp post, kept as written
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    brand: Mapped[Brand | None] = relationship(lazy="joined")
    audience: Mapped[StockOption | None] = relationship(foreign_keys=[audience_id], lazy="joined")
    category: Mapped[StockOption | None] = relationship(foreign_keys=[category_id], lazy="joined")
    colours: Mapped[list["Colour"]] = relationship(
        back_populates="model", order_by="Colour.sort", cascade="all, delete-orphan", lazy="selectin"
    )


class Colour(Base):
    """A colour of a model. The key comes from a fixed palette so "red" always means one thing."""

    __tablename__ = "colours"
    __table_args__ = (UniqueConstraint("model_id", "key", name="colours_model_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(String(30))
    sort: Mapped[int] = mapped_column(Integer, server_default="0")

    model: Mapped[Model] = relationship(back_populates="colours")
    sizes: Mapped[list["ColourSize"]] = relationship(
        order_by="ColourSize.sort", cascade="all, delete-orphan", lazy="selectin"
    )
    photos: Mapped[list["Photo"]] = relationship(
        order_by="Photo.sort, Photo.id",
        primaryjoin="and_(Photo.colour_id == Colour.id, Photo.deleted_at.is_(None))",
        viewonly=True,
        lazy="selectin",
    )


class ColourSize(Base):
    __tablename__ = "colour_sizes"
    __table_args__ = (CheckConstraint("qty >= 0", name="colour_sizes_qty_check"),)

    colour_id: Mapped[int] = mapped_column(ForeignKey("colours.id", ondelete="CASCADE"), primary_key=True)
    size_label: Mapped[str] = mapped_column(String(12), primary_key=True)
    sort: Mapped[int] = mapped_column(Integer, server_default="0")
    qty: Mapped[int] = mapped_column(Integer, server_default="0")


class StockMovement(Base):
    """Audit trail: every change to a quantity, with what it became."""

    __tablename__ = "stock_movements"
    __table_args__ = (Index("stock_movements_colour_idx", "colour_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    colour_id: Mapped[int] = mapped_column(ForeignKey("colours.id", ondelete="CASCADE"))
    size_label: Mapped[str] = mapped_column(String(12))
    delta: Mapped[int] = mapped_column(Integer)
    qty_after: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text)  # "initial", "adjust"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Upload(Base):
    """A file the app was given a presigned URL for. Pending until a photo row uses it,
    so files that were never attached can be cleaned up."""

    __tablename__ = "uploads"
    __table_args__ = (CheckConstraint("status IN ('pending', 'attached')", name="uploads_status_check"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    object_key: Mapped[str] = mapped_column(String(200), unique=True)
    content_type: Mapped[str] = mapped_column(String(60))
    bytes: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), server_default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Photo(Base):
    """A photo of one colour of a model (1600 px JPEG plus a 400 px thumbnail)."""

    __tablename__ = "photos"
    __table_args__ = (Index("photos_colour_idx", "colour_id", "sort"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    colour_id: Mapped[int] = mapped_column(ForeignKey("colours.id", ondelete="CASCADE"))
    object_key: Mapped[str] = mapped_column(String(200))
    thumb_key: Mapped[str] = mapped_column(String(200))
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    bytes: Mapped[int] = mapped_column(Integer)
    sort: Mapped[int] = mapped_column(Integer, server_default="0")
    source_collage_id: Mapped[int | None] = mapped_column(Integer)  # source Upload.id; retained when the collage is split
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
