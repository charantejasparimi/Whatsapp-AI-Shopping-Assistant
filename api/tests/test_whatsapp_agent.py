"""Deterministic controls, bounded history, the adapter and the offline simulator.
No WhatsApp network calls, no Groq calls and no database."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app import whatsapp_agent as agent
from app.whatsapp import owner_access
from app.whatsapp_agent import (
    Delivery,
    Event,
    append_message,
    delivered_state,
    history_lines,
    history_message,
    internal,
    owner_choice,
)
from app.whatsapp_catalogue import SqlCatalogue, build_search_query
from app.whatsapp_replies import render_results
from app.whatsapp_types import (
    DeliveryRef,
    DialogueOutput,
    DialogueState,
    Filters,
    OutgoingImage,
    ProductFacts,
    Variant,
    load_state,
)

JID = "12025550190@s.whatsapp.net"


def test_history_keeps_latest_ten_in_timestamp_order():
    session = SimpleNamespace(messages=[], seen_ids=[])
    for n in reversed(range(15)):
        append_message(
            session,
            {
                "id": str(n),
                "text": str(n),
                "created_at": datetime.fromtimestamp(1900000000 + n, UTC).isoformat(),
            },
        )
    assert [m["id"] for m in session.messages] == [str(n) for n in range(5, 15)]
    append_message(
        session,
        {
            "id": "14",
            "text": "updated",
            "created_at": datetime.fromtimestamp(1900000014, UTC).isoformat(),
        },
    )
    assert len(session.messages) == 10 and session.messages[-1]["text"] == "updated"


def test_choices_are_contextual_and_numeric_size_is_not_owner():
    assert owner_choice("2", "choice")
    assert not owner_choice("2", "assistant")
    assert not owner_choice("2", "language")
    assert owner_choice("owner", "assistant")
    assert not owner_choice("XL hoodie", "assistant")


def test_internal_requires_bridge_secret_before_database(monkeypatch):
    monkeypatch.setattr(
        "app.whatsapp_agent.get_settings",
        lambda: SimpleNamespace(whatsapp_bridge_secret="bridge-test"),
    )
    app = FastAPI()
    app.include_router(internal)
    with TestClient(app) as c:
        for path, method, body in [
            ("/config", "GET", None),
            ("/event", "POST", {}),
            ("/permit", "POST", {}),
            ("/delivery", "POST", {}),
        ]:
            result = c.request(method, "/whatsapp/internal" + path, json=body)
            assert result.status_code == 401


# --- bridge payloads ---------------------------------------------------------------------------


def old_event(**kw):
    return {
        "message_id": "m1",
        "chat_jid": JID,
        "sender_phone": "+12025550190",
        "text": "hi",
        "timestamp": 1900000000,
        **kw,
    }


def test_event_accepts_old_bridge_payload_and_bounds_new_fields():
    e = Event.model_validate(old_event())
    assert e.reply_to_id is None and e.quoted_text is None and e.is_forwarded is False
    e = Event.model_validate(
        old_event(reply_to_id="ABC", quoted_text="[Photo] Hoodie", is_forwarded=True)
    )
    assert (e.reply_to_id, e.quoted_text, e.is_forwarded) == ("ABC", "[Photo] Hoodie", True)
    with pytest.raises(ValidationError):
        Event.model_validate(old_event(reply_to_id="x" * 151))
    with pytest.raises(ValidationError):
        Event.model_validate(old_event(quoted_text="x" * 1001))


def test_delivery_accepts_old_payload_and_bounds_references():
    base = {"reply_token": "t", "chat_jid": JID, "message_id": "W1", "status": "sent"}
    assert Delivery.model_validate(base).references == []
    ref = {"message_id": "W2", "product_id": 3, "colour_key": "blue"}
    d = Delivery.model_validate({**base, "references": [ref]})
    assert d.references[0].product_id == 3
    for bad in (
        [ref] * 5,
        [{**ref, "product_id": 0}],
        [{**ref, "colour_key": "Blue!"}],
        [{**ref, "message_id": "x" * 151}],
    ):
        with pytest.raises(ValidationError):
            Delivery.model_validate({**base, "references": bad})


# --- delivery refs (pure) ------------------------------------------------------------------------


def test_delivery_refs_are_recorded_only_for_sent_assistant_v2_messages(monkeypatch):
    calls = []

    def fake_record(state, **kw):
        calls.append(kw)
        return state.model_copy(update={"refs": [DeliveryRef(m=kw["text_message_id"], p=kw["shown_ids"])]})

    monkeypatch.setattr(agent.dialogue, "record_delivery", fake_record)
    state = DialogueState(language="en")
    session = SimpleNamespace(state="assistant", context=state.model_dump(mode="json"))
    item = {"id": "tok", "product_ids": [7], "colour_key": "red", "epoch": state.epoch}
    ref = {"message_id": "IMG", "product_id": 7, "colour_key": "red"}
    body = Delivery.model_validate(
        {"reply_token": "tok", "chat_jid": JID, "message_id": "W1", "status": "sent", "references": [ref]}
    )
    context = delivered_state(session, item, body)
    assert load_state(context).refs == [DeliveryRef(m="W1", p=[7])]
    assert calls == [
        {
            "epoch": state.epoch,
            "shown_ids": [7],
            "colour": "red",
            "text_message_id": "W1",
            "references": [ref],
        }
    ]
    failed = body.model_copy(update={"status": "failed"})
    assert delivered_state(session, item, failed) is None
    assert delivered_state(SimpleNamespace(state="human", context={}), item, body) is None
    legacy = {"id": "tok"}  # written before v2: no epoch
    assert delivered_state(session, legacy, body) is None
    assert len(calls) == 1


def test_history_message_hides_bookkeeping_and_adds_v2_keys():
    m = history_message({"id": "1", "direction": "out", "text": "x", "revision": 3, "epoch": "e"})
    assert "revision" not in m and "epoch" not in m
    assert m["quoted_text"] is None and m["is_forwarded"] is False
    assert m["product_ids"] == [] and m["self_chat"] is False
    kept = history_message({"id": "2", "direction": "in", "text": "y", "quoted_text": "q", "self_chat": True})
    assert kept["quoted_text"] == "q" and kept["self_chat"] is True


def test_history_lines_exclude_current_message_and_are_bounded():
    messages = [
        {"id": str(n), "direction": d, "text": "t" * 400}
        for n, d in enumerate(["in", "out", "owner"] * 4)
    ]
    lines = history_lines(messages, exclude_id="11")
    assert len(lines) == 10 and all(len(line.text) == 300 for line in lines)
    # Messages 1..10 remain (0 is oldest beyond the bound, 11 is the current one).
    assert [line.role for line in lines[:3]] == ["assistant", "owner", "customer"]


def output(**kw):
    base = {"reply": "r", "stage": "assistant", "state": DialogueState(), "action": "search", "resolved_by": "model"}
    base.update(kw)
    return DialogueOutput(**base)


def test_images_tolerate_a_failed_presign_and_colour_needs_one_product(monkeypatch):
    def presign(key, ttl=3600):
        if key == "bad":
            raise RuntimeError("storage down")
        return "https://example.test/" + key

    monkeypatch.setattr("app.uploads.presign_get", presign)
    out = output(
        shown_product_ids=[1, 2],
        images=[
            OutgoingImage(1, "blue", "good", "Hoodie"),
            OutgoingImage(2, "red", "bad", "Shirt"),
        ],
    )
    assert agent.presigned_images(out) == [
        {"url": "https://example.test/good", "caption": "Hoodie", "product_id": 1, "colour_key": "blue"}
    ]
    assert agent.shown_colour(out) is None
    assert agent.shown_colour(output(shown_product_ids=[2], images=out.images)) == "red"
    selected = DialogueState(selected=5, selected_colour="green")
    assert agent.shown_colour(output(shown_product_ids=[5], state=selected)) == "green"


# --- catalogue query + rendering (replaces the v1 shopping_reply stock test) ---------------------


def test_stock_query_filters_before_limit_and_reply_uses_current_quantity_and_price():
    f = Filters(category="hoodie", size="XL", colour="red", budget=1000, audience="Men")
    statement = build_search_query(f)
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "EXISTS" in sql and "colour_sizes.qty" in sql and "stock_options.name_en" in sql
    assert "archived_at IS NULL" in sql and "price <=" in sql

    size = SimpleNamespace(size_label="XL", qty=2)
    colour = SimpleNamespace(key="red", sizes=[size], photos=[])
    model = SimpleNamespace(
        id=1,
        title_en="Cotton hoodie",
        title_te=None,
        brand=None,
        audience=SimpleNamespace(name_en="Men"),
        category=SimpleNamespace(name_en="Hoodies"),
        fabric="Cotton",
        price=Decimal(799),
        archived_at=None,
        colours=[colour],
    )

    class DB:
        async def execute(self, statement):
            return self

        def scalars(self):
            return self

        def unique(self):
            return self

        def all(self):
            return [model]

    catalogue = SqlCatalogue(DB())
    hits = asyncio.run(catalogue.search(f))
    assert [p.id for p in hits] == [1]
    reply = render_results(hits, f, "en")
    assert "₹799" in reply and "₹799.00" not in reply and "Cotton hoodie" in reply
    size.qty = 0  # stock sold after the first reply: never a stale match
    assert asyncio.run(catalogue.search(f)) == []


# --- offline simulator -----------------------------------------------------------------------


def facts(pid, title):
    return ProductFacts(pid, title, None, None, None, None, None, Decimal(500), False, (Variant("blue", (("M", 1),)),))


@pytest.fixture()
def sim(monkeypatch):
    """The owner router alone, owner access overridden, the dialogue faked, no database."""
    seen = []

    def no_db():
        raise AssertionError("the synthetic simulator must not open the database")

    async def no_model(req):
        raise AssertionError("no live model calls in tests")

    async def fake_turn(inp, catalogue, interpret):
        seen.append(inp)
        assert interpret is no_model
        state = inp.state.model_copy(deep=True)
        if inp.stage == "idle":
            return output(reply="Choose a language: 1 Telugu 2 English", stage="language", state=state, action="greeting", resolved_by="rule")
        if inp.stage == "language":
            state.language = "en"
            return output(reply="Assistant or owner?", stage="choice", state=state, action="language_choice", resolved_by="rule")
        if inp.stage == "choice":
            return output(reply="What are you looking for?", stage="assistant", state=state, action="assistant_choice", resolved_by="rule")
        if inp.text == "owner":
            return output(reply="I’ll leave this with the owner.", stage="human", state=state, action="owner_choice", resolved_by="rule", handover=True)
        if inp.reply_to_id:
            ref = next((r for r in state.refs if r.m == inp.reply_to_id), None)
            assert ref is not None, "quote must resolve through the recorded sim ids"
            return output(reply=f"Details for {ref.p[0]}", state=state, action="details", shown_product_ids=ref.p[:1])
        hits = await catalogue.search(Filters(category="hoodie"))
        state.last_results = [p.id for p in hits]
        return output(
            reply="Hoodies in stock",
            state=state,
            action="search",
            shown_product_ids=state.last_results,
            images=[OutgoingImage(p.id, "blue", "synthetic/key", p.title_en) for p in hits[:1]],
        )

    def fake_record(state, *, epoch, shown_ids, colour, text_message_id, references):
        refs = list(state.refs)
        if text_message_id:
            refs.append(DeliveryRef(m=text_message_id, p=shown_ids[:3]))
        refs += [DeliveryRef(m=r["message_id"], p=[r["product_id"]]) for r in references]
        return state.model_copy(update={"refs": refs[-10:]})

    monkeypatch.setattr(agent, "get_sessionmaker", no_db)
    monkeypatch.setattr(agent, "groq_interpret", no_model)
    monkeypatch.setattr(agent, "planner", None)  # never the real v3 planner (no AI calls)
    monkeypatch.setattr(agent.dialogue, "handle_turn", fake_turn)
    monkeypatch.setattr(agent.dialogue, "record_delivery", fake_record)
    app = FastAPI()
    app.include_router(agent.owner)
    app.dependency_overrides[owner_access] = lambda: None
    with TestClient(app) as c:
        c.seen = seen
        yield c


def turn(c, text, prev=None, **kw):
    body = {"text": text, "catalogue": "synthetic", **kw}
    if prev:
        body.update(stage=prev["stage"], state=prev["state"], messages=prev["messages"])
    r = c.post("/whatsapp/agent/simulate", json=body)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store, private"
    return r.json()


def test_simulator_language_choice_search_and_quote_by_sim_id(sim):
    first = turn(sim, "hi")
    assert first["stage"] == "language" and first["action"] == "greeting"
    assert [m["direction"] for m in first["messages"]] == ["in", "out"]
    assert all(m["id"].startswith("sim-") for m in first["messages"])
    second = turn(sim, "English", first)
    assert second["stage"] == "choice" and second["state"]["language"] == "en"
    third = turn(sim, "1", second)
    assert third["stage"] == "assistant"
    found = turn(sim, "blue hoodie", third)
    assert found["shown_product_ids"] and found["state"]["last_results"] == found["shown_product_ids"]
    assert found["handover"] is False and found["provider_error"] is None
    assert len(found["messages"]) == 9  # 4 inputs, 4 text replies, 1 photo
    photo = found["messages"][-1]
    assert photo["image"]["url"] is None  # synthetic inventory has no stored photos
    assert photo["image"]["product_id"] == found["shown_product_ids"][0]
    assert photo["product_ids"] == [photo["image"]["product_id"]]
    text_reply = found["messages"][-2]
    refs = {r["m"]: r["p"] for r in found["state"]["refs"]}
    assert refs[text_reply["id"]] == found["shown_product_ids"] and photo["id"] in refs

    quoted = turn(sim, "price?", found, reply_to_id=photo["id"])
    assert quoted["action"] == "details"
    assert quoted["shown_product_ids"] == [photo["image"]["product_id"]]
    last_input = sim.seen[-1]
    assert last_input.reply_to_id == photo["id"]
    assert last_input.quoted_text.startswith("[Photo] ")
    assert [line.role for line in last_input.history][:2] == ["customer", "assistant"]
    assert len(quoted["messages"]) == 10


def test_simulator_handover_note_ack_then_silence_and_menu(sim, monkeypatch):
    from app import whatsapp_notes

    monkeypatch.setattr(
        whatsapp_notes,
        "get_settings",
        lambda: SimpleNamespace(shop_hours="", shop_phone="", shop_address="", shop_maps_url=""),
    )
    prev = {"stage": "assistant", "state": DialogueState(language="te").model_dump(mode="json"), "messages": []}
    out = turn(sim, "owner", prev)
    assert out["handover"] is True and out["stage"] == "human"
    assert out["state"] == {"language": "te", "human_note_sent": False}
    calls = len(sim.seen)
    noted = turn(sim, "hello?", out)
    assert noted["stage"] == "human" and len(sim.seen) == calls
    assert noted["messages"][-2]["text"] == "hello?"
    assert noted["messages"][-1]["direction"] == "out" and "ఓనర్‌కి" in noted["messages"][-1]["text"]
    assert noted["state"] == {"language": "te", "human_note_sent": True}
    acked = turn(sim, "anyone?", noted)  # one short acknowledgement per 10 minutes
    assert acked["messages"][-1]["direction"] == "out" and "'menu'" in acked["messages"][-1]["text"]
    assert acked["state"]["human_note_sent"] is True and acked["state"]["ack_at"]
    silent = turn(sim, "still there?", acked)
    assert silent["messages"][-1]["direction"] == "in" and silent["messages"][-1]["text"] == "still there?"
    assert silent["state"] == acked["state"] and silent["stage"] == "human"
    assert len(sim.seen) == calls  # the dialogue never ran
    back = turn(sim, "menu", silent)
    assert back["stage"] == "assistant" and back["state"]["language"] == "te" and back["state"]["v"] == 2
    assert back["messages"][-1]["direction"] == "out" and len(sim.seen) == calls
    # An old client that sends {} for the human stage stays silent (no handover flag).
    legacy = turn(sim, "hi", {"stage": "human", "state": {}, "messages": []})
    assert legacy["messages"][-1]["direction"] == "in" and legacy["state"] == {}


def test_simulator_bounds_input(sim):
    too_many = [
        {"id": f"sim-{n}", "direction": "in", "text": "x", "created_at": "2026-01-01T00:00:00+00:00"}
        for n in range(11)
    ]
    for body in (
        {"text": ""},
        {"text": "x" * 1001},
        {"text": "x", "messages": too_many},
        {"text": "x", "catalogue": "live"},
        {"text": "x", "stage": "unknown"},
    ):
        assert sim.post("/whatsapp/agent/simulate", json=body).status_code == 422
    # A forged state is bounded, not trusted.
    forged = turn(sim, "hi", {"stage": "idle", "state": {"v": 2, "refs": "nonsense"}, "messages": []})
    assert forged["stage"] == "language"


def test_simulator_without_synthetic_inventory_is_404(sim, monkeypatch, tmp_path):
    monkeypatch.setattr(agent, "SYNTHETIC_FIXTURE", tmp_path / "missing.json")
    prev = {"stage": "assistant", "state": DialogueState().model_dump(mode="json"), "messages": []}
    r = sim.post(
        "/whatsapp/agent/simulate",
        json={"text": "hoodie", "catalogue": "synthetic", **prev},
    )
    assert r.status_code == 404 and r.json()["detail"] == "synthetic_catalogue_unavailable"


def test_simulator_human_stage_answers_every_shop_question(sim, monkeypatch):
    from app import whatsapp_notes

    monkeypatch.setattr(
        whatsapp_notes,
        "get_settings",
        lambda: SimpleNamespace(
            shop_name="", shop_hours="10am to 9pm", shop_phone="9876543210", shop_address="Main Road", shop_maps_url=""
        ),
    )
    prev = {"stage": "human", "state": {"language": "tenglish", "human_note_sent": True}, "messages": []}
    out = turn(sim, "adress ekkada, timings and fone nambar?", prev)
    text = out["messages"][-1]["text"]
    assert out["stage"] == "human" and out["messages"][-1]["direction"] == "out"
    assert "Main Road" in text and "10am to 9pm" in text and "9876543210" in text
    assert out["state"] == prev["state"]  # facts do not use up the acknowledgement


def test_simulator_passes_returning_and_synthetic_has_no_requests(sim):
    prev = {"stage": "idle", "state": DialogueState(language="en").model_dump(mode="json"), "messages": []}
    turn(sim, "hi", prev, returning=True, contact_id=5)
    assert sim.seen[-1].returning is True and sim.seen[-1].customer_requests == ()
    turn(sim, "hi", prev)
    assert sim.seen[-1].returning is False
    assert sim.post("/whatsapp/agent/simulate", json={"text": "x", "contact_id": 0}).status_code == 422


def test_simulator_shop_reads_the_contacts_requests(sim, monkeypatch):
    rolled = []

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def rollback(self):
            rolled.append(True)

    asked = []
    found = ({"kind": "order", "status": "new", "title": "Hoodie", "colour": "Blue", "size": "M",
              "quantity": 2, "price": 799.0, "created_at": "2026-12-04T12:00:00+00:00"},)

    async def fake_requests(db, contact_id, catalogue=None):
        asked.append(contact_id)
        return found

    monkeypatch.setattr(agent, "get_sessionmaker", lambda: FakeSession)
    monkeypatch.setattr(agent, "SqlCatalogue", lambda db: None)
    monkeypatch.setattr(agent, "customer_requests", fake_requests)
    prev = {"stage": "idle", "state": {}, "messages": []}
    turn(sim, "hi", prev, catalogue="shop", contact_id=7)  # not an order-status question: not read
    assert asked == [] and sim.seen[-1].customer_requests == () and rolled
    turn(sim, "naa order emaindi", prev, catalogue="shop", contact_id=7)
    assert asked == [7] and sim.seen[-1].customer_requests == found
    turn(sim, "naa order emaindi", prev, catalogue="shop")  # no contact: nothing read
    assert asked == [7] and sim.seen[-1].customer_requests == ()
