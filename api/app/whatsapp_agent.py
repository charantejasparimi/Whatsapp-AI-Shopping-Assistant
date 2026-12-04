"""Bounded, owner-controlled WhatsApp shopping test sessions.

This module is the transport adapter: bridge authentication, contact gates, locking,
dedupe, owner takeover, persistence and delivery bookkeeping. What to say is decided by
`app.whatsapp_dialogue.handle_turn` (rules first, then a structured Groq interpretation),
rendered from fresh catalogue facts. See docs/whatsapp-agent/v2-implementation-plan.md §5.
"""

import asyncio
import json
import logging
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, text

from app import whatsapp_dialogue as dialogue
from app import whatsapp_notes as notes
from app import whatsapp_rules as rules
from app.config import get_settings
from app.db import Db, get_sessionmaker
from app.models import (
    WhatsAppAgentSettings,
    WhatsAppConversation,
    WhatsAppTestContact,
)
from app.whatsapp import _private, owner_access
from app.whatsapp_catalogue import FixtureCatalogue, SqlCatalogue, readiness
from app.whatsapp_contacts import normalize_phone
from app.whatsapp_interpreter import groq_interpret
from app.whatsapp_planner import plan_turn
from app.whatsapp_types import (
    DialogueInput,
    DialogueOutput,
    DialogueState,
    HistoryLine,
    Language,
    Stage,
    load_state,
)

# v3 planner used for the assistant stage when WHATSAPP_ENGINE=v3 (tests monkeypatch this;
# None means the v2 interpreter path).
planner = plan_turn


def planner_kwargs() -> dict:
    """{"planner": planner} when the v3 engine is selected, else {} (v2)."""
    try:
        engine = str(getattr(get_settings(), "whatsapp_engine", "v3") or "v3").strip().lower()
    except Exception:  # noqa: BLE001 - settings must never break a turn
        engine = "v3"
    if engine == "v2" or planner is None:
        return {}
    return {"planner": planner}

owner = APIRouter(
    prefix="/whatsapp/agent",
    dependencies=[Depends(owner_access)],
    tags=["WhatsApp assistant"],
)
internal = APIRouter(prefix="/whatsapp/internal", tags=["Private WhatsApp bridge"])
TTL = timedelta(minutes=10)
logger = logging.getLogger(__name__)
MAX_DEDUPE_IDS = 10_000
STAGES: tuple[str, ...] = ("idle", "language", "choice", "assistant", "human")
HIDDEN_MESSAGE_KEYS = ("revision", "epoch")
SYNTHETIC_FIXTURE = (
    Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "whatsapp_conversations.json"
)


def bridge_access(request: Request):
    secret = get_settings().whatsapp_bridge_secret
    if not secret or not secrets.compare_digest(
        request.headers.get("authorization", "").encode(), ("Bearer " + secret).encode()
    ):
        raise HTTPException(401, "bridge_access_required")


internal.dependencies.append(Depends(bridge_access))


async def settings(db: Db):
    value = await db.get(WhatsAppAgentSettings, 1)
    if value is None:
        raise HTTPException(503, "Run database migrations")
    return value


def config_out(value):
    return {"enabled": value.enabled, "self_chat": value.self_chat}


class SettingsPatch(BaseModel):
    enabled: bool | None = None
    self_chat: bool | None = None


@owner.get("")
async def get_config(db: Db, response: Response):
    _private(response)
    return config_out(await settings(db))


@owner.patch("")
async def set_config(body: SettingsPatch, db: Db, response: Response):
    _private(response)
    await db.execute(text("SELECT pg_advisory_xact_lock(817204, 0)"))
    value = await settings(db)
    for key, item in body.model_dump(exclude_unset=True).items():
        if item is None:
            raise HTTPException(422, "Boolean settings required")
        setattr(value, key, item)
    # Cancel all pending responses after any mode change.
    sessions = (await db.execute(select(WhatsAppConversation))).scalars().all()
    for session in sessions:
        session.revision += 1
        session.messages = [
            dict(m, delivery="failed") if m.get("delivery") == "pending" else m
            for m in session.messages
        ]
    await db.commit()
    return config_out(value)


async def conversation_lock(db: Db, contact_id: int):
    # Settings updates take the exclusive global lock. Every conversation
    # writer takes its shared counterpart before the individual contact lock.
    await db.execute(text("SELECT pg_advisory_xact_lock_shared(817204, 0)"))
    await db.execute(
        text("SELECT pg_advisory_xact_lock(817204, :id)"), {"id": contact_id}
    )


async def contact_for(db: Db, contact_id: int):
    contact = await db.get(WhatsAppTestContact, contact_id)
    if contact is None:
        raise HTTPException(404, "contact_not_found")
    return contact


def history_message(m: dict) -> dict:
    """A stored message as the owner UI sees it: internal bookkeeping removed, v2 keys present."""
    out = {k: v for k, v in m.items() if k not in HIDDEN_MESSAGE_KEYS}
    out.setdefault("quoted_text", None)
    out.setdefault("is_forwarded", False)
    out.setdefault("product_ids", [])
    out.setdefault("self_chat", False)
    return out


async def message_products(db, messages) -> dict[str, dict]:
    """Title and a short-lived thumbnail for products already named in these messages only."""
    ids: list[int] = []
    for m in messages:
        for pid in m.get("product_ids") or []:
            if isinstance(pid, int) and pid not in ids:
                ids.append(pid)
    if not ids:
        return {}
    from app.uploads import presign_get

    out = {}
    for p in await SqlCatalogue(db).get(ids[:30]):
        key = next((v.photo_key for v in p.variants if v.photo_key), None)
        thumb = None
        if key:
            try:
                thumb = presign_get(key, ttl=900)
            except (BotoCoreError, ClientError, RuntimeError, ValueError):
                thumb = None
        out[str(p.id)] = {"title": p.title_en, "thumb_url": thumb}
    return out


@owner.get("/history/{contact_id}")
async def history(contact_id: int, db: Db, response: Response):
    _private(response)
    contact = await contact_for(db, contact_id)
    config = await db.get(WhatsAppAgentSettings, 1)
    session = await db.get(WhatsAppConversation, contact_id)
    messages = session.messages[-10:] if session else []
    state = session.state if session else "idle"
    expired = bool(
        session
        and state != "human"
        and session.last_customer_at
        and datetime.now(UTC) - session.last_customer_at > TTL
    )
    language = None
    if session and state != "human" and not expired:
        language = load_state(session.context).language
    products = await message_products(db, messages)
    # Read everything before rollback: rollback expires loaded rows, and reloading them
    # lazily outside an awaited query fails under asyncio.
    agent_enabled = bool(config and config.enabled)
    contact_enabled = bool(contact.enabled)
    await db.rollback()
    return {
        "messages": [history_message(m) for m in messages],
        "products": products,
        "state": state,
        "expired": expired,
        "language": language,
        "agent_enabled": agent_enabled,
        "contact_enabled": contact_enabled,
        "history_available": bool(messages),
    }


@owner.post("/resume/{contact_id}")
async def resume(contact_id: int, db: Db, response: Response):
    _private(response)
    await contact_for(db, contact_id)
    await conversation_lock(db, contact_id)
    db.expire_all()
    session = await db.get(WhatsAppConversation, contact_id)
    if session:
        session.state = "idle"
        session.context = {}
        session.revision += 1
        await db.commit()
    return {"state": "idle"}


@owner.get("/catalogue-readiness")
async def catalogue_readiness(db: Db, response: Response):
    """Products the assistant cannot describe or match fully. Reports only; never writes."""
    _private(response)
    items = await readiness(db, limit=1_000_000)
    await db.rollback()
    return {"items": items[:50], "total": len(items)}


@internal.get("/config")
async def bridge_config(db: Db, response: Response):
    _private(response)
    value = await settings(db)
    contacts = (
        (
            await db.execute(
                select(WhatsAppTestContact.phone).where(
                    WhatsAppTestContact.enabled.is_(True)
                )
            )
        )
        .scalars()
        .all()
    )
    return {**config_out(value), "contacts": list(contacts)}


class Event(BaseModel):
    message_id: str = Field(min_length=1, max_length=150)
    chat_jid: str = Field(
        min_length=3, max_length=100, pattern=r"^[0-9:]+@(s\.whatsapp\.net|lid)$"
    )
    sender_phone: str = Field(max_length=45)
    text: str = Field(default="", max_length=4000)
    timestamp: int = Field(gt=0)
    from_me: bool = False
    source: Literal["live", "history"] = "live"
    bot_echo: bool = False
    self_chat: bool = False
    # Sent by newer bridges only; older payloads validate without them.
    reply_to_id: str | None = Field(default=None, max_length=150)
    quoted_text: str | None = Field(default=None, max_length=1000)
    is_forwarded: bool = False


def recent_seen_ids(session, now=None):
    """Retain replay-window IDs and timestamps, without retaining message text."""
    now = now or datetime.now(UTC)
    cutoff = (now - TTL).timestamp()
    return [
        item
        for item in session.seen_ids
        if isinstance(item, dict) and item.get("at", 0) >= cutoff
    ]


def append_message(session, message):
    # Sort by original WhatsApp timestamp, not time a history replay arrives.
    messages = [m for m in session.messages if m["id"] != message["id"]] + [message]
    session.messages = sorted(messages, key=lambda m: m["created_at"])[-10:]
    seen = recent_seen_ids(session)
    at = datetime.fromisoformat(message["created_at"]).timestamp()
    if at >= (datetime.now(UTC) - TTL).timestamp():
        seen = [item for item in seen if item["id"] != message["id"]]
        seen.append({"id": message["id"], "at": at})
    session.seen_ids = seen


def owner_choice(value, state):
    """Kept for callers and tests: digits count only in the choice stage."""
    return rules.parse_choice(value, state) == "owner"


ROLES = {"in": "customer", "out": "assistant", "owner": "owner"}


def history_lines(messages, exclude_id=None) -> tuple[HistoryLine, ...]:
    """At most 10 earlier lines of at most 300 characters, oldest first."""
    lines = [
        HistoryLine(role=ROLES[m["direction"]], text=str(m.get("text") or "")[:300])
        for m in messages
        if m.get("id") != exclude_id and m.get("direction") in ROLES
    ]
    return tuple(lines[-10:])


def as_stage(value) -> Stage:
    return value if value in STAGES else "idle"


def shown_colour(out: DialogueOutput) -> str | None:
    """The colour of the single product a reply showed, when one is known."""
    if len(out.shown_product_ids) != 1:
        return None
    pid = out.shown_product_ids[0]
    for image in out.images:
        if image.product_id == pid and image.colour_key:
            return image.colour_key
    if out.state.selected == pid:
        return out.state.selected_colour
    return None


LANGUAGES: tuple[str, ...] = ("en", "te", "tenglish")


def chat_language(out_language: str | None, text: str | None) -> Language:
    """The chat language to keep across a handover: the dialogue's, else a guess from the text."""
    if out_language in LANGUAGES:
        return out_language  # type: ignore[return-value]
    guess = getattr(dialogue, "_default_language", None)
    try:
        lang = guess(text) if guess else "en"
    except Exception:  # noqa: BLE001
        lang = "en"
    return lang if lang in LANGUAGES else "en"


def handover_context(lang: Language) -> dict:
    """Context stored while the owner handles the chat. A version-1 shaped dict: load_state()
    keeps only the language from it, so nothing else leaks into a later dialogue."""
    return {"language": lang, "human_note_sent": False}


def handover_reply(out: DialogueOutput, customer_text: str | None) -> str | None:
    """The dialogue's handover text, plus the shop phone when the customer asked for a number."""
    if not out.reply:
        return out.reply
    lang = chat_language(out.state.language, customer_text)
    return notes.with_owner_phone(out.reply, customer_text, lang)


def waiting_note_due(state: str, context: dict | None, messages: list[dict]) -> bool:
    """In the human stage, after a bot handover, before the owner replied and before the one
    waiting note was sent. An owner message anywhere after the last bot message stops it."""
    ctx = context if isinstance(context, dict) else {}
    if state != "human" or ctx.get("human_note_sent") is not False:
        return False
    last_out = max((i for i, m in enumerate(messages) if m.get("direction") == "out"), default=-1)
    return not any(m.get("direction") == "owner" for m in messages[last_out + 1 :])


def waiting_note(context: dict | None) -> tuple[str, dict]:
    """The note text and the context to store once it is sent."""
    ctx = context if isinstance(context, dict) else {}
    lang = chat_language(ctx.get("language"), None)
    return notes.owner_waiting_note(lang), {"language": lang, "human_note_sent": True}


ACK_EVERY = timedelta(minutes=10)


def bot_handover_open(context: dict | None, messages: list[dict]) -> bool:
    """The bot handed the chat over and the owner has not replied yet. An owner takeover clears
    the context, and an owner message after the last bot message also closes it."""
    ctx = context if isinstance(context, dict) else {}
    if not isinstance(ctx.get("human_note_sent"), bool):
        return False
    last_out = max((i for i, m in enumerate(messages) if m.get("direction") == "out"), default=-1)
    return not any(m.get("direction") == "owner" for m in messages[last_out + 1 :])


def _ack_time(raw) -> datetime | None:
    if not isinstance(raw, str):
        return None
    try:
        at = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def human_turn(
    text: str | None, context: dict | None, messages: list[dict], now: datetime | None = None
) -> tuple[str | None, dict, Stage]:
    """One customer message while the chat waits for the owner after a bot handover.
    Returns (reply or None for silence, context to store, stage). In order:
    - the owner replied (or took over himself): silence, nothing changes;
    - "menu" / "assistant" / "bot" / "shopping": back to the assistant, language kept;
    - shop questions (address, hours, phone, Sunday): the configured facts, all parts;
    - the first message: the one waiting note;
    - a later request: at most one short acknowledgement per 10 minutes ("ok"/"thanks" get none)."""
    ctx = dict(context) if isinstance(context, dict) else {}
    if not bot_handover_open(ctx, messages):
        return None, ctx, "human"
    now = now or datetime.now(UTC)
    lang = chat_language(ctx.get("language"), None)
    if notes.wants_assistant(text):
        return notes.note("assistant_back", lang), DialogueState(language=lang).model_dump(mode="json"), "assistant"
    info = notes.shop_info_multi(text, lang)
    if info:
        return info, ctx, "human"
    if ctx.get("human_note_sent") is False:
        reply, new = waiting_note(ctx)
        return reply, new, "human"
    if notes.is_small_talk(text):
        return None, ctx, "human"
    last = _ack_time(ctx.get("ack_at"))
    if last is not None and now - last < ACK_EVERY:
        return None, ctx, "human"
    return notes.note("owner_ack", lang), {**ctx, "language": lang, "ack_at": now.isoformat()}, "human"


def presigned_images(out: DialogueOutput) -> list[dict]:
    """Up to 3 photos; a photo whose URL cannot be signed is dropped, the text still goes."""
    from app.uploads import presign_get

    images = []
    for image in out.images[:3]:
        try:
            url = presign_get(image.object_key, ttl=900)
        except (BotoCoreError, ClientError, RuntimeError, ValueError):
            logger.warning("WhatsApp product image unavailable; sending verified text only")
            continue
        images.append(
            {
                "url": url,
                "caption": image.caption[:1000],
                "product_id": image.product_id,
                "colour_key": image.colour_key,
            }
        )
    return images


@internal.post("/event")
async def event(body: Event, db: Db):
    if body.bot_echo:
        return {}
    try:
        phone = normalize_phone(body.sender_phone)
    except ValueError:
        return {}
    contact_id = (
        await db.execute(
            select(WhatsAppTestContact.id).where(
                WhatsAppTestContact.phone == phone,
                WhatsAppTestContact.enabled.is_(True),
            )
        )
    ).scalar_one_or_none()
    if contact_id is None:
        return {}
    await conversation_lock(db, contact_id)
    # Eligibility/settings may have changed while the locks were pending.
    db.expire_all()
    contact = await db.get(WhatsAppTestContact, contact_id)
    config = await settings(db)
    if (
        not contact
        or not contact.enabled
        or contact.phone != phone
        or (body.self_chat and not config.self_chat)
    ):
        return {}
    session = await db.get(WhatsAppConversation, contact_id)
    if session is None:
        session = WhatsAppConversation(
            contact_id=contact_id,
            chat_jid=body.chat_jid,
            state="idle",
            revision=0,
            messages=[],
            seen_ids=[],
            context={},
        )
        db.add(session)
    now = datetime.now(UTC)
    try:
        stamp = datetime.fromtimestamp(body.timestamp, UTC)
    except (ValueError, OverflowError, OSError):
        return {}
    seen = recent_seen_ids(session, now)
    if stamp > now + timedelta(minutes=1) or any(
        item["id"] == body.message_id for item in seen
    ):
        return {}
    if body.source == "live" and len(seen) >= MAX_DEDUPE_IDS - 1:
        # Fail closed rather than evicting dedupe IDs from the live window.
        return {}
    session.chat_jid = body.chat_jid
    direction = "owner" if body.from_me and not body.self_chat else "in"
    append_message(
        session,
        {
            "id": body.message_id,
            "direction": direction,
            "text": body.text,
            "created_at": stamp.isoformat(),
            "source": body.source,
            "delivery": "received",
            "reply_to_id": body.reply_to_id,
            "quoted_text": body.quoted_text[:300] if body.quoted_text else None,
            "is_forwarded": body.is_forwarded,
            "self_chat": body.self_chat,
        },
    )
    if body.source == "history" or now - stamp > TTL:
        await db.commit()
        return {}
    session.revision += 1
    if direction == "owner":
        session.state = "human"
        session.context = {}
        await db.commit()
        return {}
    if not config.enabled:
        await db.commit()
        return {}
    if (
        session.last_customer_at
        and now - session.last_customer_at > TTL
        and session.state != "human"
    ):
        # Expired: start again from a fresh DialogueState (new epoch, no language).
        session.state = "idle"
        session.context = {}
    session.last_customer_at = now
    if session.state == "human":
        # Waiting for the owner: shop facts, a way back to the assistant, and at most a short
        # acknowledgement now and then. Nothing at all once the owner has replied.
        reply, context, stage = human_turn(body.text, session.context, session.messages, now)
        session.context = context
        session.state = stage
        if not reply:
            await db.commit()
            return {}
        reply = reply[:4000]
        token = uuid4().hex
        append_message(
            session,
            {
                "id": token,
                "direction": "out",
                "text": reply,
                "created_at": datetime.now(UTC).isoformat(),
                "source": "live",
                "delivery": "pending",
                "revision": session.revision,
                "self_chat": body.self_chat,
                "product_ids": [],
                "colour_key": None,
            },
        )
        await db.commit()
        return {"reply": reply, "reply_token": token, "images": []}
    revision = session.revision
    inp = DialogueInput(
        text=body.text,
        stage=as_stage(session.state),
        state=load_state(session.context),
        history=history_lines(session.messages, exclude_id=body.message_id),
        reply_to_id=body.reply_to_id,
        quoted_text=body.quoted_text,
        is_forwarded=body.is_forwarded,
    )
    # Release locks while the turn runs so owner intervention can cancel.
    await db.commit()
    try:
        out = await dialogue.handle_turn(inp, SqlCatalogue(db), groq_interpret, **planner_kwargs())
    except Exception as exc:  # noqa: BLE001
        # Never send a half-turn; the bridge stays silent. Log the type only, never content.
        logger.warning("WhatsApp dialogue turn failed: %s", type(exc).__name__)
        await db.rollback()
        return {}
    await db.rollback()  # Drop catalogue snapshot before rechecking controls.
    await conversation_lock(db, contact_id)
    db.expire_all()
    session = await db.get(WhatsAppConversation, contact_id)
    config = await settings(db)
    contact = await db.get(WhatsAppTestContact, contact_id)
    if (
        not session
        or session.revision != revision
        or not config.enabled
        or not contact
        or not contact.enabled
        or contact.phone != phone
        or (body.self_chat and not config.self_chat)
    ):
        return {}
    handover = out.handover or out.stage == "human"
    if handover:
        session.state = "human"
        session.context = handover_context(chat_language(out.state.language, body.text))
    else:
        session.state = out.stage
        session.context = out.state.model_dump(mode="json")
    if not out.reply:
        await db.commit()
        return {}
    reply = (handover_reply(out, body.text) if handover else out.reply)[:4000]
    shown = out.shown_product_ids[:3]
    colour = shown_colour(out)
    images = presigned_images(out)
    token = uuid4().hex
    append_message(
        session,
        {
            "id": token,
            "direction": "out",
            "text": reply,
            "created_at": datetime.now(UTC).isoformat(),
            "source": "live",
            "delivery": "pending",
            "revision": revision,
            "self_chat": body.self_chat,
            "product_ids": shown,
            "colour_key": colour,
            "epoch": out.state.epoch,
        },
    )
    await db.commit()
    result = {"reply": reply, "reply_token": token, "images": images}
    if len(shown) == 1:
        result["product_id"] = shown[0]
        if colour:
            result["colour_key"] = colour
    return result


class Permit(BaseModel):
    reply_token: str = Field(max_length=150)
    chat_jid: str = Field(max_length=100)


@internal.post("/permit")
async def permit(body: Permit, db: Db):
    contact_ids = (
        (
            await db.execute(
                select(WhatsAppConversation.contact_id)
                .where(WhatsAppConversation.chat_jid == body.chat_jid)
                .order_by(WhatsAppConversation.contact_id)
            )
        )
        .scalars()
        .all()
    )
    for contact_id in contact_ids:
        await conversation_lock(db, contact_id)
        db.expire_all()
        config = await settings(db)
        session = await db.get(WhatsAppConversation, contact_id)
        contact = await db.get(WhatsAppTestContact, contact_id)
        if (
            not config.enabled
            or not session
            or session.chat_jid != body.chat_jid
            or not contact
            or not contact.enabled
            or not session.last_customer_at
            or datetime.now(UTC) - session.last_customer_at > TTL
        ):
            continue
        for item in session.messages:
            if (
                item["id"] == body.reply_token
                and item.get("revision") == session.revision
                and item.get("delivery") in {"pending", "sent"}
                and (not item.get("self_chat") or config.self_chat)
            ):
                return {"allowed": True}
    return {"allowed": False}


class RefIn(BaseModel):
    """One WhatsApp message the bridge sent, and the product it showed."""

    message_id: str = Field(min_length=1, max_length=150)
    product_id: int = Field(gt=0)
    colour_key: str | None = Field(default=None, pattern=r"^[a-z0-9_-]{1,30}$")


class Delivery(Permit):
    message_id: str | None = Field(default=None, max_length=150)
    status: Literal["sent", "failed"]
    # Sent by newer bridges only; older payloads validate without it.
    references: list[RefIn] = Field(default_factory=list, max_length=4)


def delivered_state(session, item: dict, body: Delivery) -> dict | None:
    """The session context after recording which products this chat actually received.
    None when nothing applies (not sent, not in the assistant stage, or a legacy message)."""
    if body.status != "sent" or session.state != "assistant" or not item.get("epoch"):
        return None
    state = dialogue.record_delivery(
        load_state(session.context),
        epoch=item["epoch"],
        shown_ids=list(item.get("product_ids") or []),
        colour=item.get("colour_key"),
        text_message_id=body.message_id,
        references=[r.model_dump() for r in body.references],
    )
    return state.model_dump(mode="json")


@internal.post("/delivery")
async def delivery(body: Delivery, db: Db):
    contact_ids = (
        (
            await db.execute(
                select(WhatsAppConversation.contact_id)
                .where(WhatsAppConversation.chat_jid == body.chat_jid)
                .order_by(WhatsAppConversation.contact_id)
            )
        )
        .scalars()
        .all()
    )
    for contact_id in contact_ids:
        await conversation_lock(db, contact_id)
        db.expire_all()
        session = await db.get(WhatsAppConversation, contact_id)
        if not session or session.chat_jid != body.chat_jid:
            continue
        messages = []
        context = None
        for item in session.messages:
            if item["id"] == body.reply_token:
                context = delivered_state(session, item, body)
                item = {**item, "delivery": body.status}
                if body.message_id:
                    item["whatsapp_id"] = body.message_id
            messages.append(item)
        session.messages = messages
        if context is not None:
            session.context = context
    await db.commit()
    return {"ok": True}


# --- Offline simulator ------------------------------------------------------------------------
# The fake sender: owner-only, stateless, and never touches WhatsAppConversation, the
# internal bridge routes, permits or the bridge itself. Nothing is sent to WhatsApp.

_SIM_SLOTS = asyncio.Semaphore(2)


class SimImage(BaseModel):
    url: str | None = Field(default=None, max_length=4000)
    caption: str | None = Field(default=None, max_length=1000)
    product_id: int | None = None
    colour_key: str | None = Field(default=None, max_length=30)


class SimMessage(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    direction: Literal["in", "out"]
    text: str = Field(default="", max_length=4000)
    created_at: str = Field(max_length=40)
    reply_to_id: str | None = Field(default=None, max_length=40)
    product_ids: list[int] = Field(default_factory=list, max_length=3)
    image: SimImage | None = None


class SimulateIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    reply_to_id: str | None = Field(default=None, max_length=40)
    is_forwarded: bool = False
    stage: Stage = "idle"
    state: dict = Field(default_factory=dict)
    messages: list[SimMessage] = Field(default_factory=list, max_length=10)
    catalogue: Literal["synthetic", "shop"] = "synthetic"


def sim_id() -> str:
    return "sim-" + uuid4().hex[:12]


def synthetic_catalogue() -> FixtureCatalogue:
    try:
        rows = json.loads(SYNTHETIC_FIXTURE.read_text(encoding="utf-8"))["inventory"]
        return FixtureCatalogue(rows)
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(404, "synthetic_catalogue_unavailable") from None


def sim_quoted_text(messages: list[SimMessage], reply_to_id: str | None) -> str | None:
    """What WhatsApp would show as the quoted text of the replied-to message."""
    for m in messages:
        if reply_to_id and m.id == reply_to_id:
            quoted = ("[Photo] " + (m.image.caption or "")).strip() if m.image else m.text
            return quoted[:1000] or None
    return None


def sim_image_url(object_key: str, shop: bool) -> str | None:
    if not shop:
        return None  # synthetic inventory has no stored photos
    from app.uploads import presign_get

    try:
        return presign_get(object_key, ttl=900)
    except (BotoCoreError, ClientError, RuntimeError, ValueError):
        return None


@owner.post("/simulate")
async def simulate(body: SimulateIn, response: Response):
    _private(response)
    now = datetime.now(UTC).isoformat()
    incoming = SimMessage(
        id=sim_id(), direction="in", text=body.text, created_at=now, reply_to_id=body.reply_to_id
    )
    stage = as_stage(body.stage)
    state = load_state(body.state)  # a forged state is merely bounded
    messages = list(body.messages)
    if stage == "human":
        # Waiting for the owner (the simulator has no owner messages): same rules as live.
        raw = body.state if isinstance(body.state, dict) else {}
        kept: dict = {}
        if raw.get("language") in LANGUAGES:
            kept["language"] = raw["language"]
        if isinstance(raw.get("human_note_sent"), bool):
            kept["human_note_sent"] = raw["human_note_sent"]
        if _ack_time(raw.get("ack_at")) is not None:
            kept["ack_at"] = raw["ack_at"]
        messages.append(incoming)
        reply, kept, next_stage = human_turn(body.text, kept, [m.model_dump() for m in messages])
        if reply:
            messages.append(
                SimMessage(id=sim_id(), direction="out", text=reply[:4000], created_at=datetime.now(UTC).isoformat())
            )
        return {
            "stage": next_stage,
            "state": kept,
            "messages": [m.model_dump() for m in messages[-10:]],
            "action": "owner_choice",
            "resolved_by": "rule",
            "provider_error": None,
            "shown_product_ids": [],
            "handover": False,
            "draft_used": False,
            "draft_problems": [],
        }
    inp = DialogueInput(
        text=body.text,
        stage=stage,
        state=state,
        history=history_lines([m.model_dump() for m in messages]),
        reply_to_id=body.reply_to_id,
        quoted_text=sim_quoted_text(messages, body.reply_to_id),
        is_forwarded=body.is_forwarded,
    )
    shop = body.catalogue == "shop"
    async with _SIM_SLOTS:
        if shop:
            async with get_sessionmaker()() as db:
                try:
                    out = await dialogue.handle_turn(inp, SqlCatalogue(db), groq_interpret, **planner_kwargs())
                finally:
                    await db.rollback()  # read-only
        else:
            out = await dialogue.handle_turn(inp, synthetic_catalogue(), groq_interpret, **planner_kwargs())
    messages.append(incoming)
    shown = out.shown_product_ids[:3]
    colour = shown_colour(out)
    text_id = None
    references: list[dict] = []
    handover = out.handover or out.stage == "human"
    reply = handover_reply(out, body.text) if handover else out.reply
    if reply:
        text_id = sim_id()
        messages.append(
            SimMessage(
                id=text_id,
                direction="out",
                text=reply[:4000],
                created_at=datetime.now(UTC).isoformat(),
                product_ids=shown,
            )
        )
        for image in out.images[:3]:
            image_id = sim_id()
            caption = image.caption[:1000]
            messages.append(
                SimMessage(
                    id=image_id,
                    direction="out",
                    text=caption,
                    created_at=datetime.now(UTC).isoformat(),
                    product_ids=[image.product_id],
                    image=SimImage(
                        url=sim_image_url(image.object_key, shop),
                        caption=caption,
                        product_id=image.product_id,
                        colour_key=image.colour_key,
                    ),
                )
            )
            references.append(
                {
                    "message_id": image_id,
                    "product_id": image.product_id,
                    "colour_key": image.colour_key,
                }
            )
    next_state: DialogueState | None = None if handover else out.state
    if next_state is not None and out.reply and out.stage == "assistant":
        next_state = dialogue.record_delivery(
            next_state,
            epoch=next_state.epoch,
            shown_ids=shown,
            colour=colour,
            text_message_id=text_id,
            references=references,
        )
    return {
        "stage": "human" if handover else out.stage,
        "state": (
            next_state.model_dump(mode="json")
            if next_state is not None
            else handover_context(chat_language(out.state.language, body.text))
        ),
        "messages": [m.model_dump() for m in messages[-10:]],
        "action": out.action,
        "resolved_by": out.resolved_by,
        "provider_error": out.provider_error,
        "shown_product_ids": shown,
        "handover": handover,
        "draft_used": bool(getattr(out, "draft_used", False)),
        "draft_problems": list(getattr(out, "draft_problems", []) or []),
    }
