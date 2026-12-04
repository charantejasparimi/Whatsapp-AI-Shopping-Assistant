"""The one waiting note after an owner handover, shop facts and the owner phone.
Fake database session, faked dialogue: no WhatsApp, no Groq, no Postgres."""

import asyncio
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app import whatsapp_agent as agent
from app import whatsapp_notes as notes
from app.models import WhatsAppAgentSettings, WhatsAppConversation, WhatsAppTestContact
from app.whatsapp_agent import (
    Event,
    bot_handover_open,
    customer_requests,
    expired_context,
    handover_context,
    human_turn,
    waiting_note_due,
)
from app.whatsapp_types import DialogueOutput, DialogueState, Expect, Filters, Pending, load_state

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
    def __init__(self, value, row=None):
        self.value = value
        self.row = row

    def scalar_one_or_none(self):
        return self.value

    def first(self):  # locked_rows: (contact, settings, conversation)
        return self.row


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
        return FakeResult(
            self.contact.id if self.contact.enabled else None, (self.contact, self.config, self.session)
        )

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
    monkeypatch.setattr(agent, "planner", None)  # never the real v3 planner (no AI calls)
    monkeypatch.setattr(agent, "SqlCatalogue", lambda db: None)
    return calls


def test_live_handover_then_note_then_ack_then_silence(fake_turn, configured):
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
    ack = send(db, "anyone there?")  # one short acknowledgement ...
    assert ack["reply"] == "Owner ki cheppanu; vaaru reply istaru. Shopping kosam 'menu' ani pampandi."
    assert db.session.context["ack_at"]
    assert send(db, "please reply") == {}  # ... per 10 minutes, then silence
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


# --- round 2: multi-part shop info, way back to the assistant, rate-limited acks ---------------

FULL = {
    "shop_address": "Main Road, Guntur",
    "shop_phone": "9876543210",
    "shop_hours": "10am to 9pm",
    "shop_maps_url": "",
}


@pytest.mark.parametrize(
    ("text", "topics"),
    [
        ("adress, timings and fone nambar?", ["location", "hours", "phone"]),
        ("shop ekkada?", ["location"]),
        ("time enti", ["hours"]),
        ("aadivaram open aa?", ["hours", "sunday"]),
        ("ఆదివారం ఉంటుందా", ["sunday"]),
        ("అడ్రస్ ఎక్కడ, టైమింగ్స్?", ["location", "hours"]),
        ("ఫోన్ నంబర్", ["phone"]),
        ("Sunday holiday aa?", ["sunday"]),
        ("where is the shop and what time do you open", ["location", "hours"]),
        ("blue hoodie kavali", []),
        ("hello", []),
    ],
)
def test_shop_topics(text, topics):
    assert notes.shop_topics(text) == topics


def test_shop_info_multi_all_parts_in_each_language(configured):
    assert notes.shop_info_multi("adress and timings?", "en") is None  # nothing configured
    configured(**FULL)
    en = notes.shop_info_multi("adress, timings and fone nambar?", "en")
    assert en == (
        "Our shop address: Main Road, Guntur.\nWe're open 10am to 9pm.\nYou can call the shop on 9876543210."
    )
    te = notes.shop_info_multi("అడ్రస్ ఎక్కడ? టైమింగ్స్?", "te")
    assert te == "మా షాప్ అడ్రస్: Main Road, Guntur.\nమా షాప్ సమయాలు: 10am to 9pm."
    assert notes.shop_info_multi("hoodie kavali", "en") is None


def test_shop_info_multi_sunday_adds_hours_and_owner_confirms(configured):
    assert notes.shop_info_multi("sunday open aa?", "tenglish") == "Sunday timings owner confirm chestaru."
    configured(**FULL)
    assert notes.shop_info_multi("aadivaram?", "tenglish") == (
        "Ma shop timings: 10am to 9pm.\nSunday timings owner confirm chestaru."
    )
    assert notes.shop_info_multi("ఆదివారం", "te").endswith("ఆదివారం సమయాలు ఓనర్‌ నిర్ధారిస్తారు.")
    assert notes.shop_info_multi("Sunday holiday?", "en").endswith("Sunday timings will be confirmed by the owner.")


@pytest.mark.parametrize("text", ["assistant", "bot", "menu", "shopping", "assistant kavali", "అసిస్టెంట్", "MENU please"])
def test_wants_assistant(text):
    assert notes.wants_assistant(text)


def test_wants_assistant_and_small_talk_negatives():
    assert not notes.wants_assistant("owner please call me")
    assert notes.is_small_talk("ok") and notes.is_small_talk("Thanks!") and notes.is_small_talk("👍")
    assert not notes.is_small_talk("ok but blue size?")


def test_human_turn_rules(configured):
    t0 = datetime(2026, 1, 1, 10, tzinfo=UTC)
    bot, cust, own = {"direction": "out"}, {"direction": "in"}, {"direction": "owner"}
    ctx = handover_context("en")
    assert bot_handover_open(ctx, [cust, bot, cust])
    assert not bot_handover_open(ctx, [cust, bot, own, cust])
    assert not bot_handover_open({}, [cust, own, cust])
    # first message: the waiting note
    reply, ctx1, stage = human_turn("hello?", ctx, [cust, bot, cust], t0)
    assert reply.startswith("I've told the owner") and ctx1["human_note_sent"] is True and stage == "human"
    msgs = [cust, bot, cust, bot, cust]
    # next request: one acknowledgement, then silence for 10 minutes; small talk never acks
    reply, ctx2, _ = human_turn("blue shirt?", ctx1, msgs, t0 + timedelta(minutes=1))
    assert reply == "I've told the owner; they'll reply. To shop with me, send 'menu'."
    assert human_turn("hello??", ctx2, msgs, t0 + timedelta(minutes=5))[0] is None
    assert human_turn("ok", ctx2, msgs, t0 + timedelta(minutes=30))[0] is None
    reply, ctx3, _ = human_turn("hello??", ctx2, msgs, t0 + timedelta(minutes=12))
    assert reply and ctx3["ack_at"] != ctx2["ack_at"]
    # shop facts while waiting (when configured), not counted as an acknowledgement
    assert human_turn("adress?", ctx2, msgs, t0 + timedelta(minutes=2))[0] is None  # nothing configured
    configured(**FULL)
    reply, ctx4, _ = human_turn("adress and timings?", ctx2, msgs, t0 + timedelta(minutes=2))
    assert "Main Road" in reply and "10am" in reply and ctx4 == ctx2
    # back to the assistant, language kept
    reply, ctx5, stage = human_turn("assistant kavali", {**ctx2, "language": "tenglish"}, msgs, t0)
    assert stage == "assistant" and ctx5["language"] == "tenglish" and ctx5["v"] == 2
    assert reply.startswith("Sare")
    # after the owner replied: nothing at all, even shop facts or "menu"
    for text in ("menu", "adress?", "hello?"):
        assert human_turn(text, ctx2, [*msgs, own, cust], t0 + timedelta(hours=1)) == (None, ctx2, "human")


def test_live_human_stage_shop_info_and_menu(fake_turn, configured):
    configured(**FULL)
    db = FakeDb(context=DialogueState(language="te").model_dump(mode="json"))
    send(db, "owner")
    assert db.session.state == "human"
    info = send(db, "అడ్రస్ ఎక్కడ? ఫోన్ నంబర్?")
    assert "Main Road, Guntur" in info["reply"] and "9876543210" in info["reply"]
    assert db.session.messages[-1]["revision"] == db.session.revision  # permit() will allow it
    assert db.session.context["human_note_sent"] is False  # the waiting note is still owed
    back = send(db, "అసిస్టెంట్")
    assert db.session.state == "assistant" and db.session.context["language"] == "te"
    assert back["reply"].startswith("సరే")
    assert len(fake_turn) == 1  # "menu" did not run the dialogue
    send(db, "blue hoodie")
    assert len(fake_turn) == 2  # the assistant answers again


def test_live_owner_reply_stops_facts_and_menu(fake_turn, configured):
    configured(**FULL)
    db = FakeDb(context=DialogueState(language="en").model_dump(mode="json"))
    send(db, "owner")
    assert send(db, "Hi, owner here", from_me=True) == {}
    assert send(db, "address?") == {}
    assert send(db, "menu") == {}
    assert db.session.state == "human" and len(fake_turn) == 1


def test_live_human_stage_respects_disabled_agent(fake_turn, configured):
    configured(**FULL)
    human = {"state": "human", "context": handover_context("en"), "messages": [{"id": "x", "direction": "out", "text": "bye", "created_at": "2026-01-01T00:00:00+00:00"}]}
    assert send(FakeDb(enabled=False, **human), "address?") == {}
    assert send(FakeDb(enabled=False, **human), "menu") == {}
    assert send(FakeDb(contact_enabled=False, **human), "menu") == {}


# --- returning customers, the customer's own requests, orders without handover ----------------

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def kept_state():
    return DialogueState(
        language="tenglish",
        filters=Filters(category="shirt", size="M"),
        last_results=[2, 3],
        selected=2,
        pending=Pending(kind="more"),
        expect=Expect(kind="size", product_ids=[2]),
    )


def test_expired_context_keeps_a_recent_search_and_drops_the_open_question():
    ctx, returning = expired_context(kept_state().model_dump(mode="json"), NOW - timedelta(hours=3), NOW)
    assert returning is True
    state = load_state(ctx)
    assert state.language == "tenglish" and state.filters.category == "shirt" and state.filters.size == "M"
    assert state.last_results == [2, 3] and state.selected == 2
    assert state.pending is None and state.expect is None


def test_expired_context_older_than_a_week_or_without_language_starts_fresh():
    raw = kept_state().model_dump(mode="json")
    assert expired_context(raw, NOW - timedelta(days=8), NOW) == ({}, False)
    assert expired_context(DialogueState().model_dump(mode="json"), NOW - timedelta(hours=1), NOW) == ({}, False)
    assert expired_context({}, NOW - timedelta(hours=1), NOW) == ({}, False)
    assert expired_context(raw, None, NOW) == ({}, False)
    naive = (NOW - timedelta(days=2)).replace(tzinfo=None)
    assert expired_context(raw, naive, NOW)[1] is True


def test_live_returning_customer_keeps_context_and_is_flagged(fake_turn, configured):
    db = FakeDb(state="assistant", context=kept_state().model_dump(mode="json"))
    db.session.last_customer_at = datetime.now(UTC) - timedelta(hours=2)
    send(db, "hi")
    inp = fake_turn[-1]
    assert inp.stage == "idle" and inp.returning is True
    assert inp.state.language == "tenglish" and inp.state.last_results == [2, 3] and inp.state.selected == 2
    assert inp.state.pending is None and inp.state.expect is None


def test_live_customer_back_after_a_week_starts_fresh(fake_turn, configured):
    db = FakeDb(state="assistant", context=kept_state().model_dump(mode="json"))
    db.session.last_customer_at = datetime.now(UTC) - timedelta(days=8)
    send(db, "hi")
    inp = fake_turn[-1]
    assert inp.stage == "idle" and inp.returning is False
    assert inp.state.language is None and inp.state.last_results == []


def test_live_active_chat_is_not_returning(fake_turn, configured):
    db = FakeDb(state="assistant", context=kept_state().model_dump(mode="json"))
    db.session.last_customer_at = datetime.now(UTC) - timedelta(minutes=2)
    send(db, "more")
    inp = fake_turn[-1]
    assert inp.stage == "assistant" and inp.returning is False and inp.state.expect is not None


def test_live_expired_human_stage_stays_with_the_owner(fake_turn, configured):
    ctx = {"language": "te", "human_note_sent": True}
    db = FakeDb(state="human", context=ctx)
    db.session.last_customer_at = datetime.now(UTC) - timedelta(hours=2)
    send(db, "hello")
    assert db.session.state == "human" and db.session.context["language"] == "te"
    assert fake_turn == []  # the dialogue never runs


class RequestRows:
    def __init__(self, rows):
        self.rows = rows

    def scalars(self):
        return self

    def all(self):
        return self.rows


class Savepoint:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class RequestsDb(FakeDb):
    """FakeDb that also answers the whatsapp_requests query (or fails it: table missing)."""

    def __init__(self, rows=None, fail=False, **kw):
        super().__init__(**kw)
        self.rows = rows or []
        self.fail = fail

    def begin_nested(self):
        return Savepoint()

    async def execute(self, stmt, params=None):
        if "whatsapp_requests" in str(stmt):
            if self.fail:
                raise RuntimeError('relation "whatsapp_requests" does not exist')
            return RequestRows(self.rows)
        return await super().execute(stmt, params)


def request_row(**kw):
    base = dict(id=1, kind="order", status="new", product_id=2, colour_key="blue", size_label="M",
                quantity=2, price=Decimal("86"), note=None, created_at=NOW)
    base.update(kw)
    return SimpleNamespace(**base)


def test_customer_requests_summary_and_failures(monkeypatch):
    from app.whatsapp_types import ProductFacts, Variant

    trunk = ProductFacts(2, "Printed Men Trunk", None, None, None, None, None, Decimal(86), False,
                         (Variant("blue", (("M", 1),)),))

    class Cat:
        def __init__(self, db):
            pass

        async def get(self, ids):
            return [trunk] if 2 in ids else []

    monkeypatch.setattr(agent, "SqlCatalogue", Cat)
    rows = [request_row(), request_row(id=2, kind="service", product_id=None, colour_key=None, size_label=None,
                                       quantity=1, price=None, note="Printing; quantity: 20", status="done")]
    out = asyncio.run(customer_requests(RequestsDb(rows), 1))
    assert out == (
        {"kind": "order", "status": "new", "title": "Printed Men Trunk", "colour": "Blue", "size": "M",
         "quantity": 2, "price": 86.0, "created_at": NOW.isoformat()},
        {"kind": "service", "status": "done", "title": "Printing; quantity: 20", "colour": None, "size": None,
         "quantity": 1, "price": None, "created_at": NOW.isoformat()},
    )
    assert asyncio.run(customer_requests(RequestsDb(fail=True), 1)) == ()  # table not migrated yet
    assert asyncio.run(customer_requests(FakeDb(), 1)) == ()  # anything unexpected: empty

    class Broken(Cat):
        async def get(self, ids):
            raise RuntimeError("catalogue down")

    monkeypatch.setattr(agent, "SqlCatalogue", Broken)
    titles = asyncio.run(customer_requests(RequestsDb(rows), 1))
    assert titles[0]["title"] is None and titles[1]["title"] == "Printing; quantity: 20"


def test_live_turn_receives_the_customers_requests(fake_turn, configured, monkeypatch):
    monkeypatch.setattr(agent, "customer_requests", _fixed_requests)
    db = FakeDb(context=DialogueState(language="en").model_dump(mode="json"))
    send(db, "black shirt unda")  # not an order-status question: requests are not read
    assert fake_turn[-1].customer_requests == ()
    send(db, "where is my order")
    assert fake_turn[-1].customer_requests == FIXED


FIXED = ({"kind": "order", "status": "new", "title": "Printed Men Trunk", "colour": "Blue", "size": "M",
          "quantity": 1, "price": 86.0, "created_at": NOW.isoformat()},)


async def _fixed_requests(db, contact_id, catalogue=None):
    assert contact_id == 1
    return FIXED


def test_live_order_lead_keeps_the_assistant_stage(configured, monkeypatch):
    saved = []

    async def turn(inp, catalogue, interpret):
        state = inp.state.model_copy(deep=True)
        return DialogueOutput(
            reply="Order noted: Printed Men Trunk, Blue, M, ₹86. The owner will confirm.",
            stage="assistant", state=state, action="select", resolved_by="rule",
            leads=[{"kind": "order", "product_id": 2, "colour_key": "blue", "size_label": "M",
                    "price": Decimal("86"), "quantity": 2, "note": None}],
        )

    async def fake_save(db, contact_id, leads, now):
        saved.append(leads)

    monkeypatch.setattr(agent.dialogue, "handle_turn", turn)
    monkeypatch.setattr(agent, "planner", None)
    monkeypatch.setattr(agent, "SqlCatalogue", lambda db: None)
    monkeypatch.setattr(agent, "save_leads", fake_save)
    db = FakeDb(context=DialogueState(language="en").model_dump(mode="json"))
    out = send(db, "I'll take 2")
    assert out["reply"].startswith("Order noted")
    assert db.session.state == "assistant" and db.session.context.get("v") == 2
    assert "human_note_sent" not in db.session.context
    assert saved and saved[0][0]["quantity"] == 2
    assert not waiting_note_due(db.session.state, db.session.context, db.session.messages)
    # The next message goes to the dialogue again, not to the owner-waiting note.
    monkeypatch.setattr(agent.dialogue, "handle_turn", turn)
    again = send(db, "thanks")
    assert again["reply"].startswith("Order noted") and db.session.state == "assistant"
