"""The one waiting note after an owner handover, shop facts and the owner phone.
Fake database session, faked dialogue: no WhatsApp, no Groq, no Postgres."""

import asyncio
import time
from types import SimpleNamespace

import pytest

from app import whatsapp_agent as agent
from app import whatsapp_notes as notes
from app.models import WhatsAppAgentSettings, WhatsAppConversation, WhatsAppTestContact
from app.whatsapp_agent import Event, handover_context, waiting_note_due
from app.whatsapp_types import DialogueOutput, DialogueState, load_state

PHONE = "+12025550190"
JID = "12025550190@s.whatsapp.net"


def shop(**kw):
    base = {"shop_name": "", "shop_address": "", "shop_phone": "", "shop_hours": "", "shop_maps_url": ""}
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.fixture()
def configured(monkeypatch):
    def set_(**kw):
        monkeypatch.setattr(notes, "get_settings", lambda: shop(**kw))

    set_()
    return set_


# --- shop facts -------------------------------------------------------------------------------


def test_shop_info_none_when_not_configured(configured):
    for topic in ("location", "hours", "phone"):
        for lang in ("en", "te", "tenglish"):
            assert notes.shop_info_reply(topic, lang) is None


def test_shop_info_in_each_language(configured):
    configured(
        shop_address="Main Road, Guntur",
        shop_phone="+91 98765 43210",
        shop_hours="10am–9pm, Mon–Sat.",
        shop_maps_url="https://maps.example/x",
    )
    assert notes.shop_info_reply("hours", "en") == "We're open 10am–9pm, Mon–Sat."
    assert notes.shop_info_reply("hours", "te") == "మా షాప్ సమయాలు: 10am–9pm, Mon–Sat."
    assert notes.shop_info_reply("hours", "tenglish") == "Ma shop timings: 10am–9pm, Mon–Sat."
    loc = notes.shop_info_reply("location", "te")
    assert loc == "మా షాప్ అడ్రస్: Main Road, Guntur.\nమ్యాప్: https://maps.example/x"  # no transliteration
    assert notes.shop_info_reply("phone", "en") == "You can call the shop on +91 98765 43210."
    assert "+91 98765 43210" in notes.shop_info_reply("phone", "tenglish")
    configured(shop_maps_url="https://maps.example/x")
    assert notes.shop_info_reply("location", "en") == "Map: https://maps.example/x"


def test_shop_name_and_known_telugu_address(configured):
    configured(shop_name="Test Shop", shop_address="Near Govt College,  CHODAVARAM", shop_phone="12345", shop_hours="9 to 5")
    assert notes.shop_info_reply("location", "te") == "Test Shop అడ్రస్: చోడవరం, ప్రభుత్వ కళాశాల దగ్గర."
    assert notes.shop_info_reply("location", "en") == "Test Shop address: Near Govt College,  CHODAVARAM."
    assert notes.shop_info_reply("location", "tenglish").startswith("Test Shop address: Near Govt")
    assert notes.shop_info_reply("phone", "en") == "You can call Test Shop on 12345."
    assert notes.shop_info_reply("hours", "te") == "Test Shop సమయాలు: 9 to 5."
    assert notes.owner_waiting_note("en") == "I've told the Test Shop owner; they'll reply here soon. We're open 9 to 5."
    assert notes.owner_waiting_note("te").startswith("Test Shop ఓనర్‌కి తెలియజేశాను")
    assert notes.owner_waiting_note("tenglish").startswith("Test Shop owner ki cheppanu")


def test_every_note_has_three_languages():
    for key, texts in notes.NOTES.items():
        assert set(texts) == {"en", "te", "tenglish"}, key
        assert any("ఀ" <= ch <= "౿" for ch in texts["te"]), key
        assert texts["tenglish"].isascii(), key


def test_waiting_note_adds_hours_only_when_configured(configured):
    assert notes.owner_waiting_note("en") == "I've told the owner; they'll reply here soon."
    configured(shop_hours="10am to 9pm")
    assert notes.owner_waiting_note("te") == (
        "ఓనర్‌కి తెలియజేశాను; వారు త్వరలో ఇక్కడే సమాధానం ఇస్తారు. మా షాప్ సమయాలు: 10am to 9pm."
    )
    assert notes.owner_waiting_note(None).startswith("I've told the owner")


def test_owner_phone_added_only_when_asked_and_configured(configured):
    assert notes.with_owner_phone("Handover.", "owner number ivvu", "tenglish") == "Handover."
    configured(shop_phone="9876543210")
    assert notes.with_owner_phone("Handover.", "owner number ivvu", "tenglish") == (
        "Handover.\nMa shop number: 9876543210. Call cheyyochu."
    )
    assert "9876543210" in notes.with_owner_phone("H", "ఓనర్ నంబర్ ఇవ్వండి", "te")
    assert notes.with_owner_phone("H", "owner tho matladali", "en") == "H"
    assert notes.with_owner_phone("H", "no, owner please", "en") == "H"


# --- waiting-note decision --------------------------------------------------------------------


def test_handover_context_keeps_language_and_load_state_ignores_the_flag():
    ctx = handover_context("te")
    assert ctx == {"language": "te", "human_note_sent": False}
    state = load_state(ctx)
    assert state.language == "te" and state.pending is None and state.filters.is_empty()


def test_waiting_note_due_rules():
    bot = {"direction": "out"}
    cust = {"direction": "in"}
    own = {"direction": "owner"}
    ctx = handover_context("en")
    assert waiting_note_due("human", ctx, [cust, bot, cust])
    assert not waiting_note_due("human", ctx, [cust, bot, own, cust])  # owner replied
    assert not waiting_note_due("human", {**ctx, "human_note_sent": True}, [cust, bot, cust])
    assert not waiting_note_due("human", {}, [cust, own, cust])  # owner took over himself
    assert not waiting_note_due("assistant", ctx, [cust, bot, cust])


# --- live event() with a fake session -----------------------------------------------------------


class FakeResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class FakeDb:
    def __init__(self, *, enabled=True, contact_enabled=True, state="assistant", context=None, messages=None):
        self.config = SimpleNamespace(enabled=enabled, self_chat=False)
        self.contact = SimpleNamespace(id=1, phone=PHONE, enabled=contact_enabled)
        self.session = SimpleNamespace(
            contact_id=1,
            chat_jid=JID,
            state=state,
            revision=0,
            messages=list(messages or []),
            seen_ids=[],
            context=dict(context or {}),
            last_customer_at=None,
        )

    async def execute(self, stmt, params=None):
        return FakeResult(self.contact.id if self.contact.enabled else None)

    async def get(self, model, key):
        return {
            WhatsAppAgentSettings: self.config,
            WhatsAppTestContact: self.contact,
            WhatsAppConversation: self.session,
        }[model]

    def add(self, obj):
        raise AssertionError("session exists")

    async def commit(self):
        pass

    async def rollback(self):
        pass

    def expire_all(self):
        pass


_counter = iter(range(10_000))


def send(db, text, from_me=False):
    body = Event(
        message_id=f"m-{next(_counter)}",
        chat_jid=JID,
        sender_phone=PHONE,
        text=text,
        timestamp=int(time.time()),
        from_me=from_me,
    )
    return asyncio.run(agent.event(body, db))


@pytest.fixture()
def fake_turn(monkeypatch):
    calls = []

    async def turn(inp, catalogue, interpret):
        calls.append(inp)
        state = inp.state.model_copy(deep=True)
        if "owner" in inp.text:
            return DialogueOutput(
                reply="Okay, I'll leave this chat with the shop owner.",
                stage="human",
                state=state,
                action="owner_choice",
                resolved_by="rule",
                handover=True,
            )
        return DialogueOutput(reply="ok", stage="assistant", state=state, action="search", resolved_by="rule")

    monkeypatch.setattr(agent.dialogue, "handle_turn", turn)
    monkeypatch.setattr(agent, "SqlCatalogue", lambda db: None)
    return calls


def test_live_handover_then_one_note_then_silence(fake_turn, configured):
    configured(shop_hours="10am to 9pm")
    db = FakeDb(context=DialogueState(language="tenglish").model_dump(mode="json"))
    first = send(db, "owner tho matladali")
    assert first["reply"].startswith("Okay") and db.session.state == "human"
    assert db.session.context == {"language": "tenglish", "human_note_sent": False}
    note = send(db, "hello?")
    assert note["reply"] == "Owner ki cheppanu; vaaru tondaralo ikkade reply istaru. Ma shop timings: 10am to 9pm."
    assert note["reply_token"] and note["images"] == []
    stored = db.session.messages[-1]
    assert stored["direction"] == "out" and stored["delivery"] == "pending"
    assert stored["revision"] == db.session.revision  # permit() will allow it
    assert db.session.context == {"language": "tenglish", "human_note_sent": True}
    assert send(db, "anyone there?") == {}
    assert len(fake_turn) == 1  # the dialogue never runs in the human stage


def test_live_no_note_after_owner_replied(fake_turn, configured):
    db = FakeDb()
    send(db, "owner")
    assert send(db, "Hi, owner here", from_me=True) == {}
    assert send(db, "ok thanks") == {}
    assert db.session.state == "human"


def test_live_no_note_when_agent_or_contact_disabled(fake_turn, configured):
    human = {"state": "human", "context": handover_context("en"), "messages": [{"id": "x", "direction": "out", "text": "bye", "created_at": "2026-01-01T00:00:00+00:00"}]}
    db = FakeDb(enabled=False, **human)
    assert send(db, "hello?") == {}
    assert db.session.context["human_note_sent"] is False
    db = FakeDb(contact_enabled=False, **human)
    assert send(db, "hello?") == {}


def test_live_handover_adds_phone_when_customer_asks_for_number(fake_turn, configured):
    configured(shop_phone="9876543210")
    db = FakeDb(context=DialogueState(language="en").model_dump(mode="json"))
    out = send(db, "owner number please")
    assert out["reply"].endswith("You can call the shop on 9876543210.")
