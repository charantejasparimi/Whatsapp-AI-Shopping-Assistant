"""Orders side: customers, tailoring and printing orders, payments, status steps and files."""

import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import Db
from app.models import Customer, Order, OrderFile, OrderItem, OrderPayment, OrderStatusHistory
from app.palette import normalize_size, size_sort
from app.uploads import claim, presign_get

router = APIRouter(tags=["orders"])

OrderType = Literal["tailoring", "printing"]

STEPS: dict[str, list[str]] = {
    "tailoring": ["new", "measuring", "stitching", "ready", "delivered"],
    "printing": ["new", "design", "printing", "ready", "delivered"],
}

PHONE_RE = re.compile(r"^[6-9]\d{9}$")


def normalize_phone(raw: str) -> str:
    """'98765 43210', '+91 98765-43210' or '098765...' -> the 10 digits."""
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


def check_status(order_type: str, value: str) -> str:
    if value not in STEPS[order_type]:
        raise ValueError(f"'{value}' is not a step of a {order_type} order")
    return value


def _clean(v: str | None) -> str | None:
    if v is None:
        return None
    v = " ".join(v.split())
    return v or None


# --- shapes ----------------------------------------------------------------------------------
class CustomerIn(BaseModel):
    id: int | None = Field(default=None, gt=0)
    name: str | None = Field(default=None, max_length=80)
    phone: str | None = Field(default=None, max_length=20)
    address: str | None = Field(default=None, max_length=500)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return _clean(v)

    @field_validator("address")
    @classmethod
    def _address(cls, v: str | None) -> str | None:
        return v.strip() or None if v is not None else None

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        p = normalize_phone(v)
        if not PHONE_RE.fullmatch(p):
            raise ValueError("Enter a 10-digit mobile number")
        return p


class ItemIn(BaseModel):
    size_label: str = Field(min_length=1, max_length=12)
    qty: int = Field(gt=0, le=100_000)

    @field_validator("size_label")
    @classmethod
    def _label(cls, v: str) -> str:
        v = normalize_size(v)
        if not v:
            raise ValueError("Size can't be empty")
        return v


class FileIn(BaseModel):
    upload_id: int
    thumb_upload_id: int
    width: int = Field(gt=0, le=10_000)
    height: int = Field(gt=0, le=10_000)


def _unique_items(items: list[ItemIn] | None) -> list[ItemIn] | None:
    if items is not None:
        labels = [i.size_label for i in items]
        if len(labels) != len(set(labels)):
            raise ValueError("A size is listed twice")
    return items


def _clean_measurements(m: dict[str, str] | None) -> dict[str, str] | None:
    if m is None:
        return None
    out: dict[str, str] = {}
    for k, v in m.items():
        k, v = _clean(str(k)), _clean(str(v))
        if k and v:
            out[k[:40]] = v[:20]
    return out or None


class OrderCreate(BaseModel):
    type: OrderType
    customer: CustomerIn
    title: str = Field(min_length=1, max_length=120)
    due_date: date | None = None
    total: Decimal | None = Field(default=None, ge=0, le=10_000_000, decimal_places=2)
    colour: str | None = Field(default=None, max_length=80)
    notes: str | None = Field(default=None, max_length=4000)
    measurements: dict[str, str] | None = None
    measure_unit: Literal["in", "cm"] = "in"
    items: list[ItemIn] | None = Field(default=None, max_length=40)
    advance: Decimal | None = Field(default=None, ge=0, le=10_000_000, decimal_places=2)
    files: list[FileIn] = Field(default=[], max_length=20)

    @field_validator("title", "colour")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return _clean(v)

    @model_validator(mode="after")
    def _checks(self):
        if not self.title:
            raise ValueError("Title is required")
        if self.customer.id is None and not self.customer.name:
            raise ValueError("Customer name is required")
        if self.items and self.type != "printing":
            raise ValueError("Sizes and quantities are only for printing orders")
        _unique_items(self.items)
        self.measurements = _clean_measurements(self.measurements)
        return self


class OrderUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    due_date: date | None = None
    total: Decimal | None = Field(default=None, ge=0, le=10_000_000, decimal_places=2)
    colour: str | None = Field(default=None, max_length=80)
    notes: str | None = Field(default=None, max_length=4000)
    measurements: dict[str, str] | None = None
    measure_unit: Literal["in", "cm"] | None = None
    items: list[ItemIn] | None = Field(default=None, max_length=40)
    customer: CustomerIn | None = None

    @field_validator("title", "colour")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return _clean(v)

    @model_validator(mode="after")
    def _checks(self):
        if "title" in self.model_fields_set and not self.title:
            raise ValueError("Title is required")
        _unique_items(self.items)
        self.measurements = _clean_measurements(self.measurements)
        return self


class StatusIn(BaseModel):
    status: str


class PaymentIn(BaseModel):
    amount: Decimal = Field(gt=0, le=10_000_000, decimal_places=2)
    note: str | None = Field(default=None, max_length=80)


class FilesIn(BaseModel):
    files: list[FileIn] = Field(min_length=1, max_length=20)


# --- output ----------------------------------------------------------------------------------
def _money(d: Decimal | None) -> float | None:
    return float(d) if d is not None else None


def _paid(o: Order) -> Decimal:
    return sum((p.amount for p in o.payments if p.removed_at is None), Decimal(0))


def _live_files(o: Order) -> list[OrderFile]:
    return [f for f in o.files if f.removed_at is None]


def _list_out(o: Order, today: date) -> dict:
    paid = _paid(o)
    files = _live_files(o)
    return {
        "id": o.id,
        "type": o.type,
        "title": o.title,
        "status": o.status,
        "due_date": o.due_date.isoformat() if o.due_date else None,
        "customer": {"id": o.customer.id, "name": o.customer.name, "phone": o.customer.phone},
        "total": _money(o.total),
        "paid": float(paid),
        "balance": float((o.total or Decimal(0)) - paid),
        "item_count": sum(i.qty for i in o.items) if o.type == "printing" else 0,
        "cover_thumb_url": presign_get(files[0].thumb_key) if files else None,
        "overdue": bool(o.due_date and o.due_date < today and o.status != "delivered"),
    }


def _detail_out(o: Order) -> dict:
    out = _list_out(o, date.today())
    out["customer"] = {"id": o.customer.id, "name": o.customer.name, "phone": o.customer.phone, "address": o.customer.address}
    out.update(
        {
            "colour": o.colour,
            "notes": o.notes,
            "measurements": o.measurements,
            "measure_unit": o.measure_unit,
            "items": [{"size_label": i.size_label, "qty": i.qty} for i in sorted(o.items, key=lambda i: size_sort(i.size_label))],
            "payments": [
                {"id": p.id, "amount": float(p.amount), "note": p.note, "paid_at": p.paid_at.isoformat()}
                for p in sorted((p for p in o.payments if p.removed_at is None), key=lambda p: (p.paid_at, p.id), reverse=True)
            ],
            "files": [
                {"id": f.id, "url": presign_get(f.object_key), "thumb_url": presign_get(f.thumb_key), "width": f.width, "height": f.height}
                for f in _live_files(o)
            ],
            "history": [{"status": h.status, "at": h.at.isoformat()} for h in o.history],
            "steps": STEPS[o.type],
            "archived": o.archived_at is not None,
            "created_at": o.created_at.isoformat(),
        }
    )
    return out


async def _load(db: AsyncSession, order_id: int) -> Order:
    o = await db.get(Order, order_id, populate_existing=True)
    if o is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Order not found")
    return o


async def _reload(db: AsyncSession, order_id: int) -> dict:
    db.expire_all()
    return _detail_out(await _load(db, order_id))


async def _attach_files(db: AsyncSession, o: Order, files: list[FileIn]) -> None:
    sort = max((f.sort for f in o.files), default=-1) + 1
    for f in files:
        main = await claim(db, f.upload_id)
        thumb = await claim(db, f.thumb_upload_id)
        db.add(
            OrderFile(
                order_id=o.id,
                object_key=main.object_key,
                thumb_key=thumb.object_key,
                width=f.width,
                height=f.height,
                bytes=main.bytes,
                sort=sort,
            )
        )
        sort += 1


async def _customer_for(db: AsyncSession, c: CustomerIn) -> Customer:
    """Use the given customer, else the one with this phone, else a new one. Name/address are updated."""
    cust: Customer | None = None
    if c.id is not None:
        cust = await db.get(Customer, c.id)
        if cust is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Customer not found")
    elif c.phone:
        cust = (await db.execute(select(Customer).where(Customer.phone == c.phone))).scalar_one_or_none()
    if cust is None:
        cust = Customer(name=c.name, phone=c.phone, address=c.address)
        db.add(cust)
        await db.flush()
        return cust
    if c.name:
        cust.name = c.name
    if c.address is not None:
        cust.address = c.address
    if c.phone and c.id is not None and c.phone != cust.phone:
        await _set_phone(db, cust, c.phone)
    return cust


async def _set_phone(db: AsyncSession, cust: Customer, phone: str | None) -> None:
    if phone:
        other = (await db.execute(select(Customer).where(Customer.phone == phone, Customer.id != cust.id))).scalar_one_or_none()
        if other is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "Another customer already has this phone number")
    cust.phone = phone


# --- customers -------------------------------------------------------------------------------
@router.get("/customers")
async def customers(db: Db, q: Annotated[str | None, Query(max_length=80)] = None):
    stmt = select(Customer)
    if q and q.strip():
        q = q.strip()
        conds = [Customer.name.ilike(f"%{q}%")]
        digits = re.sub(r"\D", "", q)
        if digits:
            conds.append(Customer.phone.like(f"{normalize_phone(digits) if len(digits) > 10 else digits}%"))
        stmt = stmt.where(or_(*conds))
    rows = (await db.execute(stmt.order_by(Customer.id.desc()).limit(10))).scalars()
    return [{"id": c.id, "name": c.name, "phone": c.phone, "address": c.address} for c in rows]


# --- orders ----------------------------------------------------------------------------------
@router.get("/orders")
async def list_orders(
    db: Db,
    type: OrderType | None = None,
    q: Annotated[str | None, Query(max_length=80)] = None,
    status_: Annotated[str | None, Query(alias="status", max_length=12)] = None,
    open: bool = False,
):
    today = date.today()
    stmt = select(Order).join(Order.customer).where(Order.archived_at.is_(None))
    if type:
        stmt = stmt.where(Order.type == type)
    if status_:
        stmt = stmt.where(Order.status == status_)
    if open:
        stmt = stmt.where(Order.status != "delivered")
    if q and q.strip():
        like = f"%{q.strip()}%"
        conds = [Order.title.ilike(like), Customer.name.ilike(like), Order.colour.ilike(like), Order.notes.ilike(like)]
        digits = re.sub(r"\D", "", q)
        if digits:
            conds.append(Customer.phone.like(f"%{digits}%"))
            if digits.isdigit() and len(digits) < 9:
                conds.append(Order.id == int(digits))
        stmt = stmt.where(or_(*conds))
    # coalesce: with no due date the comparison is NULL, which Postgres would sort first.
    overdue_first = func.coalesce((Order.due_date < today) & (Order.status != "delivered"), False).desc()
    stmt = stmt.order_by(overdue_first, Order.due_date.asc().nulls_last(), Order.id.desc()).limit(300)
    return [_list_out(o, today) for o in (await db.execute(stmt)).unique().scalars()]


@router.get("/orders/summary")
async def summary(db: Db):
    today = date.today()
    orders = (
        await db.execute(select(Order).where(Order.archived_at.is_(None), Order.status != "delivered"))
    ).unique().scalars().all()
    week_end = today + timedelta(days=6)
    to_collect = sum((max((o.total or Decimal(0)) - _paid(o), Decimal(0)) for o in orders), Decimal(0))
    return {
        "tailoring_open": sum(o.type == "tailoring" for o in orders),
        "printing_open": sum(o.type == "printing" for o in orders),
        "new": sum(o.status == "new" for o in orders),
        "due_this_week": sum(bool(o.due_date and today <= o.due_date <= week_end) for o in orders),
        "to_collect": float(to_collect),
    }


@router.post("/orders", status_code=status.HTTP_201_CREATED)
async def create_order(body: OrderCreate, db: Db):
    cust = await _customer_for(db, body.customer)
    o = Order(
        type=body.type,
        customer_id=cust.id,
        title=body.title,
        status="new",
        due_date=body.due_date,
        total=body.total,
        colour=body.colour,
        notes=body.notes.strip() if body.notes and body.notes.strip() else None,
        measurements=body.measurements,
        measure_unit=body.measure_unit,
    )
    o.items = [OrderItem(size_label=i.size_label, qty=i.qty) for i in body.items or []]
    o.history = [OrderStatusHistory(status="new")]
    o.payments = [OrderPayment(amount=body.advance, note="Advance")] if body.advance and body.advance > 0 else []
    o.files = []
    db.add(o)
    await db.flush()
    await _attach_files(db, o, body.files)
    await db.commit()
    return await _reload(db, o.id)


@router.get("/orders/{order_id}")
async def get_order(order_id: int, db: Db):
    return _detail_out(await _load(db, order_id))


@router.patch("/orders/{order_id}")
async def update_order(order_id: int, body: OrderUpdate, db: Db):
    o = await _load(db, order_id)
    sent = body.model_fields_set
    for k in ("title", "due_date", "total", "colour", "measurements", "measure_unit"):
        if k in sent:
            if k in ("title", "measure_unit") and getattr(body, k) is None:
                continue
            setattr(o, k, getattr(body, k))
    if "notes" in sent:
        o.notes = body.notes.strip() if body.notes and body.notes.strip() else None
    if "items" in sent:
        if body.items and o.type != "printing":
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Sizes and quantities are only for printing orders")
        o.items = [OrderItem(size_label=i.size_label, qty=i.qty) for i in body.items or []]
    if body.customer is not None:
        c = body.customer
        if c.name:
            o.customer.name = c.name
        if "address" in c.model_fields_set:
            o.customer.address = c.address
        if "phone" in c.model_fields_set:
            await _set_phone(db, o.customer, c.phone)
    o.updated_at = datetime.now(UTC)
    await db.commit()
    return await _reload(db, order_id)


@router.post("/orders/{order_id}/status")
async def set_status(order_id: int, body: StatusIn, db: Db):
    o = await _load(db, order_id)
    try:
        new = check_status(o.type, body.status)
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from None
    if new != o.status:
        o.status = new
        o.history.append(OrderStatusHistory(status=new))
        o.updated_at = datetime.now(UTC)
    await db.commit()
    return await _reload(db, order_id)


@router.post("/orders/{order_id}/payments", status_code=status.HTTP_201_CREATED)
async def add_payment(order_id: int, body: PaymentIn, db: Db):
    o = await _load(db, order_id)
    o.payments.append(OrderPayment(amount=body.amount, note=_clean(body.note)))
    o.updated_at = datetime.now(UTC)
    await db.commit()
    return await _reload(db, order_id)


async def _set_payment_removed(db: AsyncSession, payment_id: int, removed: bool) -> dict:
    p = await db.get(OrderPayment, payment_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment not found")
    p.removed_at = datetime.now(UTC) if removed else None
    await db.commit()
    return await _reload(db, p.order_id)


@router.post("/orders/payments/{payment_id}/remove")
async def remove_payment(payment_id: int, db: Db):
    return await _set_payment_removed(db, payment_id, True)


@router.post("/orders/payments/{payment_id}/restore")
async def restore_payment(payment_id: int, db: Db):
    return await _set_payment_removed(db, payment_id, False)


@router.post("/orders/{order_id}/files", status_code=status.HTTP_201_CREATED)
async def add_files(order_id: int, body: FilesIn, db: Db):
    o = await _load(db, order_id)
    await _attach_files(db, o, body.files)
    o.updated_at = datetime.now(UTC)
    await db.commit()
    return await _reload(db, order_id)


async def _set_file_removed(db: AsyncSession, file_id: int, removed: bool) -> dict:
    f = await db.get(OrderFile, file_id)
    if f is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    f.removed_at = datetime.now(UTC) if removed else None
    await db.commit()
    return await _reload(db, f.order_id)


@router.post("/orders/files/{file_id}/remove")
async def remove_file(file_id: int, db: Db):
    return await _set_file_removed(db, file_id, True)


@router.post("/orders/files/{file_id}/restore")
async def restore_file(file_id: int, db: Db):
    return await _set_file_removed(db, file_id, False)


@router.post("/orders/{order_id}/archive")
async def archive_order(order_id: int, db: Db):
    o = await _load(db, order_id)
    o.archived_at = datetime.now(UTC)
    await db.commit()
    return await _reload(db, order_id)


@router.post("/orders/{order_id}/restore")
async def restore_order(order_id: int, db: Db):
    o = await _load(db, order_id)
    o.archived_at = None
    await db.commit()
    return await _reload(db, order_id)
