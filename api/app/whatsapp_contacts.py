"""Owner-only contact configuration; no WhatsApp messages or pairing side effects."""

import re

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError

from app.db import Db
from app.models import WhatsAppAgentSettings, WhatsAppConversation, WhatsAppTestContact
from app.whatsapp import _private, owner_access

MAX_ENABLED = 3
router = APIRouter(
    prefix="/whatsapp/contacts",
    tags=["WhatsApp test contacts"],
    dependencies=[Depends(owner_access)],
)


def normalize_phone(raw: str) -> str:
    value = raw.strip()
    if not value or not re.fullmatch(r"[0-9+()\s.\-]+", value):
        raise ValueError("Use a phone number with country code")
    value = re.sub(r"[()\s.\-]", "", value)
    if value.startswith("00"):
        value = "+" + value[2:]
    if re.fullmatch(r"91[6-9][0-9]{9}", value):
        value = "+" + value
    if re.fullmatch(r"[6-9][0-9]{9}", value):
        value = "+91" + value
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", value):
        raise ValueError("Use a phone number with country code")
    return value


class ContactIn(BaseModel):
    phone: str = Field(min_length=1, max_length=45)
    name: str | None = Field(default=None, max_length=80)
    enabled: bool = True

    @field_validator("phone")
    @classmethod
    def phone_format(cls, value: str) -> str:
        return normalize_phone(value)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str | None) -> str | None:
        return " ".join(value.split()) or None if value else None


class ContactUpdate(ContactIn):
    # Unset fields are excluded; explicit null/empty phone remains invalid.
    phone: str = Field(default="", min_length=1, max_length=45)


class ContactOut(BaseModel):
    id: int
    phone: str
    name: str | None
    enabled: bool


def contact_out(contact: WhatsAppTestContact) -> ContactOut:
    return ContactOut(
        id=contact.id, phone=contact.phone, name=contact.name, enabled=contact.enabled
    )


async def _lock(db: Db) -> None:
    # Serializes enable/create requests across processes so the three-contact cap cannot race.
    await db.execute(text("SELECT pg_advisory_xact_lock(817203, 1)"))


async def _check_limit(db: Db, enabled: bool, excluding: int | None = None) -> None:
    if not enabled:
        return
    query = (
        select(func.count())
        .select_from(WhatsAppTestContact)
        .where(WhatsAppTestContact.enabled.is_(True))
    )
    if excluding is not None:
        query = query.where(WhatsAppTestContact.id != excluding)
    count = (await db.execute(query)).scalar_one()
    if count >= MAX_ENABLED:
        raise HTTPException(409, "test_contact_limit")


async def _commit(db: Db) -> None:
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "contact_exists") from None


@router.get("")
async def list_contacts(db: Db, response: Response):
    _private(response)
    contacts = (
        (await db.execute(select(WhatsAppTestContact).order_by(WhatsAppTestContact.id)))
        .scalars()
        .all()
    )
    config = await db.get(WhatsAppAgentSettings, 1)
    return {
        "contacts": [contact_out(c) for c in contacts],
        "max_enabled": MAX_ENABLED,
        "auto_replies_enabled": bool(config and config.enabled),
    }


@router.post("", response_model=ContactOut, status_code=201)
async def add_contact(body: ContactIn, db: Db, response: Response):
    _private(response)
    await _lock(db)
    existing = (
        await db.execute(
            select(WhatsAppTestContact.id).where(
                WhatsAppTestContact.phone == body.phone
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(409, "contact_exists")
    await _check_limit(db, body.enabled)
    contact = WhatsAppTestContact(**body.model_dump())
    db.add(contact)
    await _commit(db)
    return contact_out(contact)


@router.patch("/{contact_id}", response_model=ContactOut)
async def edit_contact(
    contact_id: int, body: ContactUpdate, db: Db, response: Response
):
    _private(response)
    await _lock(db)
    await db.execute(text("SELECT pg_advisory_xact_lock_shared(817204, 0)"))
    await db.execute(
        text("SELECT pg_advisory_xact_lock(817204, :id)"), {"id": contact_id}
    )
    contact = await db.get(WhatsAppTestContact, contact_id)
    if contact is None:
        raise HTTPException(404, "contact_not_found")
    fields = body.model_dump(exclude_unset=True)
    if "phone" in fields and fields["phone"] != contact.phone:
        # A replacement number must not inherit another person’s conversation.
        await db.execute(
            delete(WhatsAppConversation).where(
                WhatsAppConversation.contact_id == contact_id
            )
        )
    await _check_limit(db, fields.get("enabled", contact.enabled), excluding=contact.id)
    for key, value in fields.items():
        setattr(contact, key, value)
    await _commit(db)
    return contact_out(contact)


@router.delete("/{contact_id}", status_code=204)
async def remove_contact(contact_id: int, db: Db):
    await _lock(db)
    await db.execute(text("SELECT pg_advisory_xact_lock_shared(817204, 0)"))
    await db.execute(
        text("SELECT pg_advisory_xact_lock(817204, :id)"), {"id": contact_id}
    )
    contact = await db.get(WhatsAppTestContact, contact_id)
    if contact is None:
        raise HTTPException(404, "contact_not_found")
    await db.delete(contact)
    await db.commit()
    return Response(status_code=204, headers={"Cache-Control": "no-store, private"})
