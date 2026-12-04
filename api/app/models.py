"""SQLAlchemy models. Alembic migrations in /migrations are the source of truth for the schema.

Stock is a tree: brand -> model -> colour -> sizes (with quantities). Every +/- is logged in
stock_movements so a wrong tap can be traced.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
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
from sqlalchemy.dialects.postgresql import JSONB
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
    # Size buttons for a clothing type, in wearing order; None = automatic.
    sizes: Mapped[list[str] | None] = mapped_column(JSONB)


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
    source_collage_id: Mapped[int | None] = mapped_column(Integer)  # unused since the collage split was removed
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- Orders: tailoring and printing ----------------------------------------------------------


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (
        Index("customers_phone_key", "phone", unique=True, postgresql_where=text("phone IS NOT NULL")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    phone: Mapped[str | None] = mapped_column(String(15))  # 10-digit Indian mobile, digits only
    address: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Order(Base):
    """A tailoring order (shirts, suits, wedding wear, alterations) or a printing order."""

    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("type IN ('tailoring', 'printing')", name="orders_type_check"),
        CheckConstraint(
            "status IN ('new', 'measuring', 'stitching', 'design', 'printing', 'ready', 'delivered')",
            name="orders_status_check",
        ),
        CheckConstraint("total IS NULL OR total >= 0", name="orders_total_check"),
        CheckConstraint("measure_unit IN ('in', 'cm')", name="orders_unit_check"),
        Index("orders_type_status_idx", "type", "status"),
        Index("orders_due_date_idx", "due_date"),
        Index("orders_customer_idx", "customer_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[str] = mapped_column(String(10))
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    title: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(12), server_default="new")
    due_date: Mapped[date | None] = mapped_column(Date)
    total: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    colour: Mapped[str | None] = mapped_column(String(80))
    notes: Mapped[str | None] = mapped_column(Text)
    measurements: Mapped[dict | None] = mapped_column(JSONB)
    measure_unit: Mapped[str] = mapped_column(String(2), server_default="in")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    customer: Mapped[Customer] = relationship(lazy="joined")
    items: Mapped[list["OrderItem"]] = relationship(cascade="all, delete-orphan", lazy="selectin")
    payments: Mapped[list["OrderPayment"]] = relationship(
        order_by="OrderPayment.id", cascade="all, delete-orphan", lazy="selectin"
    )
    files: Mapped[list["OrderFile"]] = relationship(
        order_by="OrderFile.sort, OrderFile.id", cascade="all, delete-orphan", lazy="selectin"
    )
    history: Mapped[list["OrderStatusHistory"]] = relationship(
        order_by="OrderStatusHistory.id", cascade="all, delete-orphan", lazy="selectin"
    )


class OrderItem(Base):
    """Printing quantities by size."""

    __tablename__ = "order_items"
    __table_args__ = (CheckConstraint("qty > 0", name="order_items_qty_check"),)

    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True)
    size_label: Mapped[str] = mapped_column(String(12), primary_key=True)
    qty: Mapped[int] = mapped_column(Integer)


class OrderPayment(Base):
    """Advance and later payments. Advance is the sum; the balance is computed."""

    __tablename__ = "order_payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="order_payments_amount_check"),
        Index("order_payments_order_idx", "order_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    note: Mapped[str | None] = mapped_column(String(80))
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"
    __table_args__ = (Index("order_status_history_order_idx", "order_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(12))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OrderFile(Base):
    """Reference photos and design files (images), uploaded like stock photos."""

    __tablename__ = "order_files"
    __table_args__ = (Index("order_files_order_idx", "order_id", "sort"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    object_key: Mapped[str] = mapped_column(String(200))
    thumb_key: Mapped[str] = mapped_column(String(200))
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    bytes: Mapped[int] = mapped_column(Integer)
    sort: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- Downloads -------------------------------------------------------------------------------

EXPORT_KINDS = ("stock_xlsx", "stock_pdf", "catalogue_pdf", "photos_zip", "orders_xlsx", "orders_pdf")


class Export(Base):
    """A download the owner asked for. Built in the background, then stored in the bucket."""

    __tablename__ = "exports"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('stock_xlsx', 'stock_pdf', 'catalogue_pdf', 'photos_zip', 'orders_xlsx', 'orders_pdf')",
            name="exports_kind_check",
        ),
        CheckConstraint("lang IN ('en', 'te')", name="exports_lang_check"),
        CheckConstraint("status IN ('queued', 'running', 'done', 'failed')", name="exports_status_check"),
        Index("exports_created_at_idx", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    params: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    lang: Mapped[str] = mapped_column(String(2), server_default="en")
    status: Mapped[str] = mapped_column(String(10), server_default="queued")
    object_key: Mapped[str | None] = mapped_column(String(300))
    filename: Mapped[str | None] = mapped_column(String(200))
    content_type: Mapped[str | None] = mapped_column(String(100))
    bytes: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WhatsAppTestContact(Base):
    """Owner-approved test numbers. Configuring a contact does not activate replies."""

    __tablename__ = "whatsapp_test_contacts"
    __table_args__ = (
        CheckConstraint("phone ~ '^\\+[1-9][0-9]{7,14}$'", name="whatsapp_test_contacts_phone_check"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str] = mapped_column(String(16), unique=True)
    name: Mapped[str | None] = mapped_column(String(80))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class WhatsAppAgentSettings(Base):
    __tablename__ = "whatsapp_agent_settings"
    __table_args__ = (CheckConstraint("id = 1", name="whatsapp_agent_settings_singleton"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    self_chat: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class WhatsAppConversation(Base):
    __tablename__ = "whatsapp_conversations"
    contact_id: Mapped[int] = mapped_column(ForeignKey("whatsapp_test_contacts.id", ondelete="CASCADE"), primary_key=True)
    chat_jid: Mapped[str] = mapped_column(String(100))
    state: Mapped[str] = mapped_column(String(20), server_default="idle")
    revision: Mapped[int] = mapped_column(Integer, server_default="0")
    last_customer_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    messages: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    seen_ids: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    context: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))


class WhatsAppRequest(Base):
    """A customer request the assistant collected for the owner: an order handed over, interest
    in one product (details/photo/price/sizes asked), or a tailoring/printing enquiry."""

    __tablename__ = "whatsapp_requests"
    __table_args__ = (
        CheckConstraint("kind IN ('order', 'interest', 'service')", name="whatsapp_requests_kind_check"),
        CheckConstraint("status IN ('new', 'done')", name="whatsapp_requests_status_check"),
        CheckConstraint("quantity BETWEEN 1 AND 10000", name="whatsapp_requests_quantity_check"),
        Index("whatsapp_requests_status_idx", "status", text("created_at DESC")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("whatsapp_test_contacts.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))
    product_id: Mapped[int | None] = mapped_column(ForeignKey("models.id", ondelete="SET NULL"))
    colour_key: Mapped[str | None] = mapped_column(String(30))
    size_label: Mapped[str | None] = mapped_column(String(12))
    price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    quantity: Mapped[int] = mapped_column(Integer, server_default="1", default=1)  # pieces ordered
    note: Mapped[str | None] = mapped_column(Text)  # short English summary (service details)
    status: Mapped[str] = mapped_column(String(12), server_default="new")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
