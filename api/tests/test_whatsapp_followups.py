"""Follow-ups found in the owner's WhatsApp test: returning customers ("continue or start new?"),
order status, orders that keep the assistant on, the quantity question, and "White 32 kavali".
Offline only: FixtureCatalogue, scripted fake interpreters/planners; no database and no AI."""

import asyncio
from decimal import Decimal

import pytest

import app.whatsapp_dialogue as dialogue
from app.whatsapp_catalogue import FixtureCatalogue
from app.whatsapp_dialogue import handle_turn
from app.whatsapp_replies import render_order_status, t
from app.whatsapp_rules import is_purchase_intent, order_intent, order_status_question, quantity_in, resume_choice
from app.whatsapp_types import (
    DeliveryRef,
    DialogueInput,
    DialogueState,
    Filters,
    InterpretResult,
    Pending,
    PlanOutcome,
    PlanResult,
    Step,
)

SHORTS = [
    {"id": 31, "title": "Cotton Shorts", "brand": None, "audience": "Men", "category": "Shorts", "fabric": "Cotton",
     "price": 350, "colours": [{"key": "white", "sizes": {"32": 2, "34": 1}, "photo": "p/31w.jpg"},
                               {"key": "black", "sizes": {"30": 1}, "photo": "p/31b.jpg"}]},
    {"id": 32, "title": "Cargo Shorts", "brand": None, "audience": "Men", "category": "Shorts", "fabric": "Cotton",
     "price": 399, "colours": [{"key": "white", "sizes": {"30": 3}, "photo": "p/32w.jpg"},
                               {"key": "black", "sizes": {"32": 2}, "photo": "p/32b.jpg"}]},
    {"id": 33, "title": "Denim Shorts", "brand": None, "audience": "Men", "category": "Shorts", "fabric": "Denim",
     "price": 380, "colour": "black", "sizes": {"32": 1, "M": 2}, "photo": "p/33.jpg"},
    {"id": 34, "title": "Plain Tee", "brand": None, "audience": "Men", "category": "T-shirts", "fabric": "Cotton",
     "price": 250, "colour": "blue", "sizes": {"M": 4}, "photo": "p/34.jpg"},
]


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(dialogue, "_shop_name", lambda: "")
    monkeypatch.setattr(dialogue, "_shop_info", lambda topic, lang: None)
    monkeypatch.setattr(dialogue, "_asks_for_number", lambda text: False)
    monkeypatch.setattr(dialogue, "_engine", lambda: "v2")


class NoModel:
    """Fails the test on any interpreter call: these turns are all deterministic."""

    def __init__(self, *actions):
        self.actions = list(actions)

    async def __call__(self, req):
        if not self.actions:
            raise AssertionError(f"unexpected model call for {req.message!r}")
        return InterpretResult(action=self.actions.pop(0))


class Plans:
    def __init__(self, *plans):
        self.plans = list(plans)
        self.calls = 0

    async def __call__(self, req):
        self.calls += 1
        if not self.plans:
            raise AssertionError(f"unexpected planner call for {req.message!r}")
        return PlanOutcome(plan=self.plans.pop(0))


def turn(text, state, stage="assistant", planner=None, interpret=None, cat=None, **kw):
    before = state.model_dump()
    inp = DialogueInput(text=text, stage=stage, state=state, **kw)
    out = asyncio.run(handle_turn(inp, cat or FixtureCatalogue(SHORTS), interpret or NoModel(), planner))
    assert state.model_dump() == before, "input state was mutated"
    return out


def old_state(**kw) -> DialogueState:
    base = dict(language="tenglish", filters=Filters(category="shorts", budget=400), last_results=[31, 32, 33],
                refs=[DeliveryRef(m="wamid.list", p=[31, 32, 33]), DeliveryRef(m="wamid.p31", p=[31], c="white")])
    base.update(kw)
    return DialogueState(**base)


# ---------------------------------------------------------------- 1. returning customer


def test_returning_customer_gets_continue_or_new_in_their_language_without_the_language_question():
    out = turn("hi", old_state(), stage="idle", returning=True)
    assert out.stage == "assistant" and not out.handover
    assert "Welcome back" in out.reply and "1 — Continue" in out.reply and "2 — Kotha" in out.reply
    assert "shorts" in out.reply and "₹400" in out.reply
    assert "Reply 1, 2 or 3" not in out.reply and "తెలుగు" not in out.reply
    assert out.state.pending.kind == "resume" and out.state.pending_enquiry is None
    assert out.state.last_results == [31, 32, 33] and out.state.filters.category == "shorts"


def test_returning_summary_prefers_the_selected_product():
    out = turn("hello", old_state(language="en", selected=32), stage="idle", returning=True)
    assert "(Cargo Shorts)" in out.reply


def test_returning_quote_of_a_product_photo_still_asks_but_names_the_product():
    out = turn("idi unda?", old_state(), stage="idle", returning=True, reply_to_id="wamid.p31",
               quoted_text="Cotton Shorts (white) ₹350")
    assert "Cotton Shorts gurinchi" in out.reply and "1 — Continue" in out.reply
    assert out.shown_product_ids == [31]
    p = out.state.pending
    assert p.kind == "resume" and p.reply_to == "wamid.p31" and p.quoted.startswith("Cotton Shorts")
    assert out.state.pending_enquiry == "idi unda?"


@pytest.mark.parametrize("answer", ["1", "continue", "haa", "continue cheyyi", "కొనసాగించు"])
def test_continue_keeps_the_old_state_and_answers_the_kept_quote(answer):
    first = turn("idi kavali", old_state(), stage="idle", returning=True, reply_to_id="wamid.p31",
                 quoted_text="Cotton Shorts (white) ₹350")
    out = turn(answer, first.state)
    # The original quote ("idi kavali" on the Cotton Shorts photo) is now an order: sizes asked.
    assert out.stage == "assistant" and out.shown_product_ids == [31]
    assert "Cotton Shorts" in out.reply and "32" in out.reply and "34" in out.reply
    assert out.state.pending.kind == "owner_offer" and out.state.pending.field == "size"
    assert out.state.filters.category == "shorts" and out.state.pending_enquiry is None


def test_continue_without_an_enquiry_just_continues():
    first = turn("hi", old_state(), stage="idle", returning=True)
    out = turn("1", first.state)
    assert out.reply == t("resume_continue", "tenglish") and out.state.last_results == [31, 32, 33]
    assert out.state.pending is None


@pytest.mark.parametrize("answer", ["2", "new", "kotha", "కొత్త", "new search"])
def test_new_keeps_language_and_refs_and_asks_the_open_question(answer):
    first = turn("hi", old_state(selected=31), stage="idle", returning=True)
    out = turn(answer, first.state)
    assert out.reply == t("open_question", "tenglish") and out.stage == "assistant"
    s = out.state
    assert s.language == "tenglish" and [r.m for r in s.refs] == ["wamid.list", "wamid.p31"]
    assert s.filters.is_empty() and s.last_results == [] and s.selected is None and s.pending is None


def test_new_with_a_clothing_enquiry_searches_it_fresh():
    first = turn("naku t-shirts kavali", old_state(), stage="idle", returning=True)
    assert first.state.pending_enquiry == "naku t-shirts kavali"
    from app.whatsapp_types import FilterPatch, TextPatch, TurnAction

    model = NoModel(TurnAction(action="search", new_request=True,
                               filters=FilterPatch(category=TextPatch(op="set", value="t-shirt"))))
    out = turn("kotha", first.state, interpret=model)
    assert out.shown_product_ids == [34] and out.state.filters.budget is None


def test_returning_owner_request_hands_over():
    out = turn("owner tho matladali", old_state(), stage="idle", returning=True)
    assert out.handover and out.stage == "human"


def test_not_returning_without_language_is_the_normal_welcome():
    out = turn("hi", DialogueState(), stage="idle", returning=True)
    assert out.stage == "language"


def test_v3_resume_new_needs_no_planner(monkeypatch):
    monkeypatch.setattr(dialogue, "_engine", lambda: "v3")
    first = turn("hi", old_state(), stage="idle", returning=True, planner=Plans())
    planner = Plans()
    out = turn("2", first.state, planner=planner)
    assert out.reply == t("open_question", "tenglish") and planner.calls == 0


def test_resume_other_text_answers_it_with_the_old_context():
    first = turn("hi", old_state(), stage="idle", returning=True)
    out = turn("White 32 kavali", first.state)
    assert "Cotton Shorts" in out.reply and out.state.pending.kind == "quantity"


# ---------------------------------------------------------------- 2. order status

REQUESTS = (
    {"kind": "order", "status": "new", "title": "Cotton Shorts", "colour": "White", "size": "32", "quantity": 2,
     "price": "350", "created_at": "2026-12-04T10:00:00+00:00"},
    {"kind": "interest", "status": "new", "title": "Plain Tee", "colour": None, "size": None, "quantity": 1,
     "price": "250", "created_at": "2026-12-04T09:00:00+00:00"},
    {"kind": "service", "status": "done", "title": "Printing; design: logo", "colour": None, "size": None,
     "quantity": 1, "price": None, "created_at": "2026-12-03T09:00:00+00:00"},
    {"kind": "order", "status": "done", "title": "Cargo Shorts", "colour": None, "size": "30", "quantity": 1,
     "price": "399", "created_at": "2026-12-02T09:00:00+00:00"},
    {"kind": "order", "status": "done", "title": "Denim Shorts", "colour": None, "size": "M", "quantity": 1,
     "price": "380", "created_at": "2026-12-01T09:00:00+00:00"},
)


@pytest.mark.parametrize("text", ["order status", "naa order emaindi", "na order enti", "order confirm ayyinda",
                                  "ఆర్డర్ స్టేటస్", "నా ఆర్డర్ ఏమైంది", "where is my order"])
def test_order_status_phrases(text):
    assert order_status_question(text)
    assert not order_intent(text)


@pytest.mark.parametrize("text", ["order cheyyandi", "confirm my order", "place the order", "teesukuntanu",
                                  "shirt order kavali"])
def test_new_orders_are_not_status_questions(text):
    assert not order_status_question(text)


def test_order_status_lists_up_to_three_orders_and_services_from_facts():
    out = turn("naa order emaindi", DialogueState(language="en", last_results=[31]),
               customer_requests=REQUESTS)
    lines = out.reply.split("\n")
    assert lines[0] == t("order_status_head", "en")
    assert lines[1] == "1. Cotton Shorts, colour White, size 32 × 2 — ₹350: waiting for the owner to confirm"
    assert lines[2] == "2. Printing; design: logo: confirmed/handled by the owner"
    assert lines[3].startswith("3. Cargo Shorts, size 30 — ₹399: confirmed")
    assert "Plain Tee" not in out.reply and "Denim Shorts" not in out.reply  # interest; 4th order
    assert lines[-1] == t("anything_else", "en")
    assert out.stage == "assistant" and not out.handover and out.state.last_results == [31]


def test_order_status_without_orders_never_invents_one():
    out = turn("where is my order", DialogueState(language="en"), customer_requests=REQUESTS[1:2])
    assert out.reply == t("order_status_none", "en")


def test_order_status_on_return_answers_in_the_saved_language():
    out = turn("నా ఆర్డర్ ఏమైంది", old_state(language="te"), stage="idle", returning=True,
               customer_requests=REQUESTS[:1])
    assert out.reply.startswith(t("order_status_head", "te")) and out.stage == "assistant"
    assert "Welcome back" not in out.reply and out.state.pending is None
    assert out.state.filters.category == "shorts"


def test_order_status_at_the_language_stage_still_asks_the_language():
    out = turn("order status", DialogueState(pending=Pending(kind="language")), stage="language")
    assert out.reply.startswith(t("order_status_none", "en")) and out.stage == "language"


def test_order_status_on_a_fresh_chat_then_the_welcome():
    out = turn("where is my order", DialogueState(), stage="idle", customer_requests=REQUESTS[:1])
    assert out.reply.startswith(t("order_status_head", "en")) and out.stage == "language"


def test_render_order_status_telugu_status_words():
    text = render_order_status(REQUESTS[:1], "te")
    assert t("order_status_new", "te") in text and "× 2" in text


# ---------------------------------------------------------------- 3. orders keep the assistant on


def test_second_item_by_quote_adds_another_order_lead():
    state = old_state(language="tenglish", refs=[DeliveryRef(m="wamid.p33", p=[33], c="black"),
                                                 DeliveryRef(m="wamid.p34", p=[34], c="blue")])
    out = turn("idi kavali", state, reply_to_id="wamid.p34")
    assert "Enni kavali?" in out.reply
    out = turn("1", out.state)
    assert out.stage == "assistant" and not out.handover and "Inka emaina kavala?" in out.reply
    assert out.leads[0]["product_id"] == 34 and out.leads[0]["kind"] == "order"
    out = turn("idhi kuda kavali", out.state, reply_to_id="wamid.p33")
    assert not out.handover and "e size kavali: M, 32?" in out.reply  # Denim Shorts has two sizes
    out = turn("32", out.state)
    assert "Enni kavali?" in out.reply and out.leads[0]["kind"] == "order" and out.leads[0]["product_id"] == 33
    out = turn("rendu", out.state)
    assert not out.handover and out.leads == [{"kind": "order", "product_id": 33, "colour_key": "black",
                                               "size_label": "32", "price": Decimal("380"), "quantity": 2,
                                               "note": None}]


@pytest.mark.parametrize("text", ["idhi kuda kavali", "this also", "inkoti kavali", "ఇది కూడా కావాలి"])
def test_another_item_phrases_are_purchases(text):
    assert is_purchase_intent(text) and order_intent(text)


def test_only_an_explicit_owner_request_hands_over_after_an_order():
    out = turn("teesukuntanu 2 pieces", DialogueState(language="tenglish", last_results=[34], selected=34))
    assert not out.handover and "× 2" in out.reply
    out = turn("owner tho matladali", out.state)
    assert out.handover and out.stage == "human"


# ---------------------------------------------------------------- 4. quantity


@pytest.mark.parametrize("text,qty", [("2", None), ("2 pieces", 2), ("rendu", 2), ("రెండు", 2), ("three", 3),
                                      ("x2", 2), ("×3", 3), ("2 kavali", 2), ("white 32 kavali", None),
                                      ("32 kavali", None)])
def test_quantity_in_a_message(text, qty):
    assert quantity_in(text) == qty


@pytest.mark.parametrize("text,qty", [("2", 2), ("10", 10), ("5 pcs", 5), ("okati", 1), ("M", None)])
def test_quantity_as_an_answer(text, qty):
    assert quantity_in(text, answer=True) == qty


def test_bare_number_after_the_quantity_question_is_the_quantity_not_a_position():
    state = DialogueState(language="en", last_results=[31, 32, 33], selected=33,
                          pending=Pending(kind="quantity", size="M"), selected_colour="black")
    out = turn("3", state)
    assert "Denim Shorts" in out.reply and "× 3" in out.reply and "size M" in out.reply
    assert out.leads[0]["quantity"] == 3 and out.leads[0]["size_label"] == "M"


def test_waist_size_answer_is_the_size_not_the_quantity():
    state = DialogueState(language="en", last_results=[31], selected=31, selected_colour="white",
                          pending=Pending(kind="owner_offer", field="size"))
    out = turn("32", state)
    assert "How many" in out.reply and out.state.pending.kind == "quantity" and out.state.pending.size == "32"
    out = turn("2", out.state)
    assert "size 32" in out.reply and "× 2" in out.reply and "₹350 each" in out.reply


def test_quantity_question_then_no():
    state = DialogueState(language="en", selected=31, pending=Pending(kind="quantity", size="32"))
    out = turn("no", state)
    assert out.reply == t("ack", "en") and out.state.pending is None


def test_v3_quantity_answer_without_planner(monkeypatch):
    monkeypatch.setattr(dialogue, "_engine", lambda: "v3")
    planner = Plans(PlanResult(steps=[Step(action="order", product_ids=[34])]))
    out = turn("idi teesukuntanu", DialogueState(language="tenglish", last_results=[34]), planner=planner)
    assert out.state.expect.kind == "order" and out.state.expect.field == "quantity"
    out = turn("rendu", out.state, planner=planner)
    assert "× 2" in out.reply and out.leads[0]["quantity"] == 2 and planner.calls == 1
    assert out.leads[0]["price"] == Decimal("250")


# ---------------------------------------------------------------- 5. "White 32 kavali"


def test_colour_size_picks_the_one_shown_product_and_asks_quantity():
    out = turn("White 32 kavali", DialogueState(language="tenglish", last_results=[31, 32, 33]))
    assert "Cotton Shorts" in out.reply and "Enni kavali?" in out.reply
    assert out.state.selected == 31 and out.state.selected_colour == "white"
    assert out.state.pending.kind == "quantity" and out.state.pending.size == "32"
    out = turn("1", out.state)
    assert out.leads[0] == {"kind": "order", "product_id": 31, "colour_key": "white", "size_label": "32",
                            "price": Decimal("350"), "quantity": 1, "note": None}


def test_colour_size_with_several_matches_asks_which():
    out = turn("black 32 kavali", DialogueState(language="en", last_results=[31, 32, 33]))
    assert out.option_product_ids == [32, 33] and out.state.pending.kind == "reference"


def test_colour_size_with_no_match_says_what_exists():
    out = turn("white 36 kavali", DialogueState(language="en", last_results=[31, 32]))
    assert out.reply.startswith("None of these has White, size 36.")
    assert "Cotton Shorts: White (32, 34), Black (30)" in out.reply
    assert "Cargo Shorts: White (30), Black (32)" in out.reply
    assert out.leads == []


def test_colour_size_question_is_not_a_pick():
    out = turn("white 32 unda?", DialogueState(language="en", last_results=[31, 32, 33]),
               interpret=NoModel(None))
    assert out.state.pending is None or out.state.pending.kind != "quantity"


def test_resume_choice_words():
    assert resume_choice("1") == "continue" and resume_choice("2") == "new"
    assert resume_choice("shorts kavali") is None


def test_bare_colour_size_stays_a_refinement():
    from app.whatsapp_dialogue import _colour_size_said

    assert _colour_size_said("white 32") is None
    assert _colour_size_said("White 32 kavali") == ("white", "32")
    assert _colour_size_said("black M kavali") == ("black", "M")
