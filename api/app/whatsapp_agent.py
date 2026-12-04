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
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text

from app import whatsapp_dialogue as dialogue
from app import whatsapp_notes as notes
from app import whatsapp_rules as rules
from app.config import get_settings
from app.db import Db, get_sessionmaker
from app.models import (
    WhatsAppAgentSettings,
    WhatsAppConversation,
    WhatsAppRequest,
    WhatsAppTestContact,
)
from app.palette import COLOUR_INFO
from app.whatsapp import _private, owner_access
from app.whatsapp_catalogue import (
    FixtureCatalogue,
    MemoCatalogue,
    SqlCatalogue,
    readiness,
)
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
HIDDEN_MESSAGE_KEYS = ("revision", "epoch", "bot_turn")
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
    # One round trip: PostgreSQL evaluates a plain SELECT list left to right, so the shared
    # global lock is still taken before the contact lock.
    await db.execute(
        text("SELECT pg_advisory_xact_lock_shared(817204, 0), pg_advisory_xact_lock(817204, :id)"),
        {"id": contact_id},
    )


async def locked_rows(db: Db, contact_id: int):
    """(contact, settings, conversation) re-read in one statement after conversation_lock.
    contact/conversation may be None; missing settings is a 503 as in settings()."""
    row = (
        await db.execute(
            select(WhatsAppTestContact, WhatsAppAgentSettings, WhatsAppConversation)
            .outerjoin(WhatsAppAgentSettings, WhatsAppAgentSettings.id == 1)
            .outerjoin(WhatsAppConversation, WhatsAppConversation.contact_id == WhatsAppTestContact.id)
            .where(WhatsAppTestContact.id == contact_id)
            .execution_options(populate_existing=True)
        )
    ).first()
    if row is None:
        return None, None, None
    contact, config, session = row
    if config is None:
        raise HTTPException(503, "Run database migrations")
    return contact, config, session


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


def history_lines(messages, exclude_id=None, exclude_ids=()) -> tuple[HistoryLine, ...]:
    """At most 10 earlier lines of at most 300 characters, oldest first."""
    skip = {exclude_id, *exclude_ids}
    lines = [
        HistoryLine(role=ROLES[m["direction"]], text=str(m.get("text") or "")[:300])
        for m in messages
        if m.get("id") not in skip and m.get("direction") in ROLES
    ]
    return tuple(lines[-10:])


MERGE_TEXTS = 3  # at most this many customer texts in one turn (earlier unanswered + current)
# A reply the customer saw or may still see. "failed" (and "skipped") replies never reached
# the chat: the bridge reports a stale reply it dropped as "failed".
ANSWERED = frozenset({"sent", "pending"})


def unanswered_before(messages, current_id) -> tuple[list[dict], list[str]]:
    """Earlier customer messages of this chat, oldest first, whose bot turn produced no reply the
    customer received (the reply failed or was dropped as stale, or a newer message overtook the
    turn), plus the ids of those undelivered replies. A customer message records the revision of
    its bot turn (`bot_turn`); a reply carries the same `revision`. The walk back stops at an owner
    message, a message that was not a bot turn (or was deliberately left silent), or one answered
    by a sent/pending reply."""
    answered = {m.get("revision") for m in messages if m.get("direction") == "out" and m.get("delivery") in ANSWERED}
    earlier: list[dict] = []
    for m in messages:
        if m.get("id") == current_id:
            break
        earlier.append(m)
    texts: list[dict] = []
    for m in reversed(earlier):
        direction = m.get("direction")
        if direction == "out":
            continue
        turn = m.get("bot_turn")
        if direction != "in" or isinstance(turn, bool) or not isinstance(turn, int) or turn in answered:
            break
        if str(m.get("text") or "").strip():
            texts.append(m)
            if len(texts) >= MERGE_TEXTS - 1:
                break
    turns = {m["bot_turn"] for m in texts}
    dead = [
        m["id"] for m in messages
        if m.get("direction") == "out" and m.get("revision") in turns and m.get("delivery") not in ANSWERED
    ]
    return texts[::-1], dead


def mark_bot_turn(session, message_id: str, value: int | bool) -> None:
    """Record on the stored customer message the revision of its bot turn (False once a
    deliberate silence answered it)."""
    session.messages = [
        dict(m, bot_turn=value) if m.get("id") == message_id else m for m in session.messages
    ]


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


RETURNING_WINDOW = timedelta(days=7)
CUSTOMER_REQUESTS = 10


def expired_context(context: dict | None, last_at: datetime | None, now: datetime) -> tuple[dict, bool]:
    """The context to keep when a chat went quiet for longer than TTL, and whether the customer
    counts as returning. Within 7 days a context with a language keeps its search (language,
    filters, last results, selection, delivered refs); only the stale open question (pending,
    expect, onboarding enquiry) is dropped. Older, or no language: a fresh start ({}, False)."""
    if last_at is None:
        return {}, False
    if last_at.tzinfo is None:
        last_at = last_at.replace(tzinfo=UTC)
    if now - last_at > RETURNING_WINDOW:
        return {}, False
    state = load_state(context if isinstance(context, dict) else None)
    if state.language is None:
        return {}, False
    kept = state.model_copy(update={"pending": None, "expect": None, "pending_enquiry": None})
    return kept.model_dump(mode="json"), True


def request_summary(row, product) -> dict:
    """One of the customer's own requests as the dialogue sees it (facts only)."""
    info = COLOUR_INFO.get(row.colour_key) if row.colour_key else None
    title = product.title_en if product is not None else None
    created = row.created_at
    return {
        "kind": row.kind,
        "status": row.status,
        "title": title or row.note,
        "colour": info[0] if info else None,
        "size": row.size_label,
        "quantity": int(getattr(row, "quantity", None) or 1),
        "price": _money(row.price),
        "created_at": created.isoformat() if created else None,
    }


async def customer_requests(db, contact_id: int, catalogue=None) -> tuple[dict, ...]:
    """This contact's last 10 requests, newest first. Read-only; any failure (e.g. the table is
    not migrated yet) gives an empty tuple and never blocks the turn."""
    try:
        async with db.begin_nested():
            rows = (
                await db.execute(
                    select(WhatsAppRequest)
                    .where(WhatsAppRequest.contact_id == contact_id)
                    .order_by(WhatsAppRequest.created_at.desc(), WhatsAppRequest.id.desc())
                    .limit(CUSTOMER_REQUESTS)
                )
            ).scalars().all()
            ids = list(dict.fromkeys(r.product_id for r in rows if r.product_id))
            facts = {}
            if ids:
                try:
                    async with db.begin_nested():
                        facts = {p.id: p for p in await (catalogue or SqlCatalogue(db)).get(ids)}
                except Exception as exc:  # noqa: BLE001 - titles are optional
                    logger.warning("WhatsApp request products unavailable: %s", type(exc).__name__)
                    facts = {}
            return tuple(request_summary(r, facts.get(r.product_id)) for r in rows)
    except Exception as exc:  # noqa: BLE001
        logger.warning("WhatsApp customer requests unavailable: %s", type(exc).__name__)
        return ()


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
    contact, config, session = await locked_rows(db, contact_id)
    if (
        not contact
        or not contact.enabled
        or contact.phone != phone
        or (body.self_chat and not config.self_chat)
    ):
        return {}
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
    returning = False
    if (
        session.last_customer_at
        and now - session.last_customer_at > TTL
        and session.state != "human"
    ):
        # Quiet for longer than TTL: back to idle. A recent chat (7 days) keeps its context and the
        # dialogue offers "continue or start new"; an older one starts fresh (no language).
        session.state = "idle"
        session.context, returning = expired_context(session.context, session.last_customer_at, now)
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
    # Earlier messages the customer got no reply to (a newer message overtook their turn, or
    # the bridge dropped the reply as stale) are answered together with this one. Only in the
    # assistant stage: the idle/language/choice rules expect one short message ("2", "hi").
    merge = session.state == "assistant" and not returning
    merged, dead = unanswered_before(session.messages, body.message_id) if merge else ([], [])
    turn_text = "\n".join([*(str(m["text"]) for m in merged), body.text])
    mark_bot_turn(session, body.message_id, revision)
    catalogue = MemoCatalogue(SqlCatalogue(db))
    # Only an order-status question (or a returning customer) reads the saved requests.
    requests = (
        await customer_requests(db, contact_id, catalogue)
        if returning or rules.order_status_question(turn_text)
        else ()
    )
    inp = DialogueInput(
        text=turn_text,
        stage=as_stage(session.state),
        state=load_state(session.context),
        history=history_lines(
            session.messages, exclude_id=body.message_id, exclude_ids=[m["id"] for m in merged] + dead
        ),
        reply_to_id=body.reply_to_id,
        quoted_text=body.quoted_text,
        is_forwarded=body.is_forwarded,
        customer_requests=requests,
        returning=returning,
    )
    # Release locks while the turn runs so owner intervention can cancel.
    await db.commit()
    try:
        out = await dialogue.handle_turn(inp, catalogue, groq_interpret, **planner_kwargs())
    except Exception as exc:  # noqa: BLE001
        # Never send a half-turn; the bridge stays silent. Log the type only, never content.
        logger.warning("WhatsApp dialogue turn failed: %s", type(exc).__name__)
        await db.rollback()
        return {}
    await db.rollback()  # Drop catalogue snapshot before rechecking controls.
    await conversation_lock(db, contact_id)
    db.expire_all()
    contact, config, session = await locked_rows(db, contact_id)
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
        # A deliberate silence answers the message: never merge it into a later turn.
        mark_bot_turn(session, body.message_id, False)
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
    if out.leads:
        await save_leads(db, contact_id, out.leads, datetime.now(UTC))
    await db.commit()
    result = {"reply": reply, "reply_token": token, "images": images}
    if len(shown) == 1:
        result["product_id"] = shown[0]
        if colour:
            result["colour_key"] = colour
    return result


# --- Customer requests ("leads") -------------------------------------------------------------
# Rows for the owner, written only from live turns (never the simulator).

LEAD_WINDOW = timedelta(hours=24)
LEAD_KINDS = ("order", "interest", "service")
LEAD_FIELDS = ("kind", "product_id", "colour_key", "size_label", "price", "quantity", "note")
MAX_QUANTITY = 10_000


def _quantity(value) -> int:
    """Pieces asked for: a whole number 1..10000, else 1."""
    if isinstance(value, bool):
        return 1
    try:
        n = int(value)
    except (TypeError, ValueError):
        return 1
    if isinstance(value, float) and value != n:
        return 1
    return n if 1 <= n <= MAX_QUANTITY else 1


def _clean_lead(lead: dict) -> dict | None:
    """A dialogue lead bounded to the table's columns; None when unusable."""
    if not isinstance(lead, dict) or lead.get("kind") not in LEAD_KINDS:
        return None
    pid = lead.get("product_id")
    pid = pid if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 else None
    if lead["kind"] in ("order", "interest") and pid is None:
        return None
    price = lead.get("price")
    try:
        price = Decimal(str(price)) if price is not None else None
    except (InvalidOperation, ValueError):
        price = None
    if price is not None and (price < 0 or price >= Decimal("100000000")):
        price = None

    def short(key: str, n: int) -> str | None:
        v = lead.get(key)
        return str(v)[:n] if v else None

    note = short("note", 1000)
    if lead["kind"] == "service" and not note:
        return None
    return {
        "kind": lead["kind"],
        "product_id": pid,
        "colour_key": short("colour_key", 30),
        "size_label": short("size_label", 12),
        "price": price,
        "quantity": _quantity(lead.get("quantity", 1)),
        "note": note,
    }


def plan_leads(existing: list[dict], leads: list[dict], now: datetime) -> list[tuple]:
    """What to write for this turn's leads, given this contact's requests from the last 24 hours
    (dicts with id, kind, product_id, colour_key, size_label, status, created_at). Pure.

    Returns ops: ("insert", fields) or ("update", row_id, fields). Rules:
    - interest: skipped when the same product already has a 'new' interest or order (24h);
    - order: an order for the same product + size + colour in the last 24h is updated (price, quantity) instead of adding one, but only while it is still 'new' — a repeat order after the owner
      marked it done becomes a new card; a new order marks that product's earlier
      'new' interests done;
    - service: the contact's latest 'new' service enquiry (24h) gets the new summary, else a row.
    Leads later in the same list see the earlier ones (a just-inserted row counts as existing)."""
    cutoff = now - LEAD_WINDOW
    rows: list[dict] = []
    for r in existing:
        at = r.get("created_at")
        if at is not None and at.tzinfo is None:
            at = at.replace(tzinfo=UTC)
        if at is None or at >= cutoff:
            rows.append(dict(r))
    ops: list[tuple] = []
    inserts: list[dict] = []  # same objects as in ops, so later leads can amend them

    def update(row: dict, fields: dict) -> None:
        row.update(fields)
        if row.get("id") is None:
            row["_insert"].update(fields)
        else:
            ops.append(("update", row["id"], dict(fields)))

    def insert(fields: dict) -> None:
        data = dict(fields)
        ops.append(("insert", data))
        inserts.append(data)
        rows.append({**fields, "id": None, "status": "new", "created_at": now, "_insert": data})

    for raw in leads:
        lead = _clean_lead(raw)
        if lead is None:
            continue
        kind, pid = lead["kind"], lead["product_id"]
        if kind == "interest":
            if any(r["kind"] in ("interest", "order") and r.get("product_id") == pid and r.get("status") == "new"
                   for r in rows):
                continue
            insert(lead)
        elif kind == "order":
            # Only an still-open (new) order is refreshed; once the owner marked it done, a repeat
            # order is a fresh card so it is never missed.
            same = [r for r in rows if r["kind"] == "order" and r.get("product_id") == pid and r.get("status") == "new"
                    and r.get("size_label") == lead["size_label"] and r.get("colour_key") == lead["colour_key"]]
            if same:
                update(same[-1], {"price": lead["price"], "quantity": lead["quantity"], "status": "new", "updated_at": now})
            else:
                insert(lead)
            for r in rows:
                if r["kind"] == "interest" and r.get("product_id") == pid and r.get("status") == "new":
                    update(r, {"status": "done", "updated_at": now})
        else:  # service
            open_ = [r for r in rows if r["kind"] == "service" and r.get("status") == "new"]
            if open_:
                if open_[-1].get("note") != lead["note"]:
                    update(open_[-1], {"note": lead["note"], "updated_at": now})
            else:
                insert(lead)
    for data in inserts:
        data.pop("updated_at", None)
        if data.get("status") == "new":
            data.pop("status")
    return ops


async def save_leads(db, contact_id: int, leads: list[dict], now: datetime) -> None:
    """Write this turn's leads inside a savepoint: a failure (e.g. the table is not migrated
    yet) is logged and never blocks the reply."""
    try:
        async with db.begin_nested():
            rows = (
                await db.execute(
                    select(WhatsAppRequest).where(
                        WhatsAppRequest.contact_id == contact_id,
                        WhatsAppRequest.created_at >= now - LEAD_WINDOW,
                    ).order_by(WhatsAppRequest.created_at, WhatsAppRequest.id)
                )
            ).scalars().all()
            by_id = {r.id: r for r in rows}
            existing = [
                {
                    "id": r.id, "kind": r.kind, "product_id": r.product_id, "colour_key": r.colour_key,
                    "size_label": r.size_label, "status": r.status, "created_at": r.created_at, "note": r.note,
                }
                for r in rows
            ]
            for op in plan_leads(existing, leads, now):
                if op[0] == "insert":
                    db.add(WhatsAppRequest(contact_id=contact_id, **op[1]))
                else:
                    row = by_id.get(op[1])
                    if row is not None:
                        for key, value in op[2].items():
                            setattr(row, key, value)
            await db.flush()
    except Exception as exc:  # noqa: BLE001 - leads are a convenience; the reply must still go
        logger.warning("WhatsApp request not saved: %s", type(exc).__name__)


def _money(value) -> float | None:
    return float(value) if value is not None else None


async def request_items(db, rows: list) -> list[dict]:
    """Owner view of request rows: contact, product (title, brand, price, short-lived thumb)."""
    from app.uploads import presign_get

    contact_ids = list({r.contact_id for r in rows})
    contacts = {}
    if contact_ids:
        found = (
            await db.execute(select(WhatsAppTestContact).where(WhatsAppTestContact.id.in_(contact_ids)))
        ).scalars().all()
        contacts = {c.id: {"id": c.id, "name": c.name, "phone": c.phone} for c in found}
    product_ids = list(dict.fromkeys(r.product_id for r in rows if r.product_id))
    facts = {}
    if product_ids:
        try:
            facts = {p.id: p for p in await SqlCatalogue(db).get(product_ids)}
        except Exception as exc:  # noqa: BLE001
            logger.warning("WhatsApp request products unavailable: %s", type(exc).__name__)
            facts = {}
    thumbs: dict[tuple[int, str | None], str | None] = {}

    def thumb(p, colour: str | None) -> str | None:
        key = (p.id, colour)
        if key not in thumbs:
            photo = next((v.photo_key for v in p.variants if v.photo_key and v.colour_key == colour), None)
            photo = photo or next((v.photo_key for v in p.variants if v.photo_key), None)
            url = None
            if photo:
                try:
                    url = presign_get(photo, ttl=900)
                except Exception:  # noqa: BLE001 - a missing thumbnail never hides the request
                    url = None
            thumbs[key] = url
        return thumbs[key]

    items = []
    for r in rows:
        p = facts.get(r.product_id) if r.product_id else None
        product = None
        if p is not None:
            product = {
                "id": p.id,
                "title": p.title_en,
                "brand": p.brand,
                "price": _money(p.price),
                "thumb_url": thumb(p, r.colour_key),
            }
        info = COLOUR_INFO.get(r.colour_key) if r.colour_key else None
        items.append(
            {
                "id": r.id,
                "kind": r.kind,
                "status": r.status,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "contact": contacts.get(r.contact_id, {"id": r.contact_id, "name": None, "phone": None}),
                "product": product,
                "colour_key": r.colour_key,
                "colour_name": info[0] if info else None,
                "size_label": r.size_label,
                "price": _money(r.price),
                "quantity": int(getattr(r, "quantity", None) or 1),
                "note": r.note,
            }
        )
    return items


@owner.get("/requests")
async def list_requests(
    db: Db, response: Response, status: Literal["new", "done", "all"] = "new", limit: int = 50
):
    _private(response)
    limit = max(1, min(limit, 200))
    query = select(WhatsAppRequest).order_by(WhatsAppRequest.created_at.desc(), WhatsAppRequest.id.desc())
    if status != "all":
        query = query.where(WhatsAppRequest.status == status)
    rows = (await db.execute(query.limit(limit))).scalars().all()
    new_count = (
        await db.execute(select(func.count()).select_from(WhatsAppRequest).where(WhatsAppRequest.status == "new"))
    ).scalar_one()
    items = await request_items(db, list(rows))
    await db.rollback()
    return {"items": items, "counts": {"new": int(new_count)}}


class RequestPatch(BaseModel):
    status: Literal["new", "done"]


@owner.patch("/requests/{request_id}")
async def update_request(request_id: int, body: RequestPatch, db: Db, response: Response):
    _private(response)
    row = await db.get(WhatsAppRequest, request_id)
    if row is None:
        raise HTTPException(404, "request_not_found")
    row.status = body.status
    row.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(row)
    items = await request_items(db, [row])
    await db.rollback()
    return items[0]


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
    # The bridge reports a stale reply it dropped as "failed"; "skipped" is accepted too.
    status: Literal["sent", "failed", "skipped"]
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
    # The chat went quiet and kept its context (test the "continue or start new" offer).
    returning: bool = False
    # With catalogue "shop": read this contact's saved requests (read-only).
    contact_id: int | None = Field(default=None, gt=0)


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
        returning=body.returning,
    )
    shop = body.catalogue == "shop"
    async with _SIM_SLOTS:
        if shop:
            async with get_sessionmaker()() as db:
                try:
                    catalogue = MemoCatalogue(SqlCatalogue(db))
                    if body.contact_id is not None and (body.returning or rules.order_status_question(body.text)):
                        inp = replace(inp, customer_requests=await customer_requests(db, body.contact_id, catalogue))
                    out = await dialogue.handle_turn(inp, catalogue, groq_interpret, **planner_kwargs())
                finally:
                    await db.rollback()  # read-only
        else:
            out = await dialogue.handle_turn(inp, MemoCatalogue(synthetic_catalogue()), groq_interpret, **planner_kwargs())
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
