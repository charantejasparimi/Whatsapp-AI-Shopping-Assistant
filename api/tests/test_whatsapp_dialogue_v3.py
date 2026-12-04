"""v3 dialogue path: deterministic gate, one (fake) planner call, steps executed by the existing
renderers, draft checked before it is sent. FixtureCatalogue over the benchmark inventory and
scripted PlanResults: no database, no AI. See docs/whatsapp-agent/v3-design.md."""

import asyncio
import copy
import json
import re
from pathlib import Path

import pytest

import app.whatsapp_dialogue as dialogue
from app.whatsapp_catalogue import FixtureCatalogue
from app.whatsapp_dialogue import handle_turn
from app.whatsapp_replies import t
from app.whatsapp_types import (
    DialogueInput,
    DialogueState,
    Expect,
    FilterPatch,
    Filters,
    InterpretResult,
    NumberPatch,
    PlanOutcome,
    PlanRequest,
    PlanResult,
    Step,
    TextPatch,
    TurnAction,
)

FIXTURE = Path(__file__).parent / "fixtures" / "whatsapp_conversations.json"
TELUGU = re.compile(r"[ఀ-౿]")
SHOP: dict[str, str] = {}


@pytest.fixture(autouse=True)
def v3_settings(monkeypatch):
    """Engine v3; shop facts only from SHOP (empty unless a test fills it)."""
    import app.whatsapp_notes as notes

    SHOP.clear()
    monkeypatch.setattr(dialogue, "_engine", lambda: "v3")
    monkeypatch.setattr(dialogue, "_shop_name", lambda: "")
    monkeypatch.setattr(notes, "_setting", lambda name: SHOP.get(name, ""))


def catalogue() -> FixtureCatalogue:
    rows = copy.deepcopy(json.loads(FIXTURE.read_text())["inventory"])
    for row in rows:
        row.setdefault("photo", f"products/{row['id']}/{row['colour']}.jpg")
    return FixtureCatalogue(rows)


class Plans:
    """Fake planner: pops one scripted PlanResult (or an error string) per call."""

    def __init__(self, *plans):
        self.plans = list(plans)
        self.requests: list[PlanRequest] = []

    async def __call__(self, req: PlanRequest) -> PlanOutcome:
        self.requests.append(req)
        if not self.plans:
            raise AssertionError(f"unexpected planner call for {req.message!r}")
        plan = self.plans.pop(0)
        if isinstance(plan, str):
            return PlanOutcome(plan=None, error=plan)  # type: ignore[arg-type]
        return PlanOutcome(plan=plan)


async def no_model(req):
    raise AssertionError("the v2 interpreter must not run on the v3 path")


def step(action, ids=(), new=False, **sets) -> Step:
    patch = FilterPatch()
    for key, value in sets.items():
        if value is None:
            setattr(patch, key, NumberPatch(op="clear") if key == "budget" else TextPatch(op="clear"))
        else:
            setattr(patch, key, NumberPatch(op="set", value=value) if key == "budget"
                    else TextPatch(op="set", value=value))
    return Step(action=action, product_ids=list(ids), filters=patch, new_request=new)


def plan(*steps, draft=None) -> PlanResult:
    return PlanResult(steps=list(steps), draft_reply=draft)


def turn(text, state, planner, cat=None, interpret=no_model, **kw):
    inp = DialogueInput(text=text, stage="assistant", state=state, **kw)
    return asyncio.run(handle_turn(inp, cat or catalogue(), interpret, planner))


# ---------------------------------------------------------------- steps


def test_order_named_item_with_colour_and_size_asks_quantity_then_summarises():
    planner = Plans(plan(step("order", ids=[1], colour="blue", size="XL"),
                         draft="Adidas Cotton Hoodie blue XL ₹799, owner ki pampanu!"))
    state = DialogueState(language="tenglish", last_results=[1, 2])
    out = turn("adidas hoodie blue XL teesukuntanu", state, planner)
    assert not out.handover and out.stage == "assistant"
    assert "Adidas Cotton Hoodie" in out.reply and "₹799" in out.reply and "XL" in out.reply
    assert "Enni kavali?" in out.reply
    assert not out.draft_used  # never a draft over an order
    assert out.state.expect is not None and out.state.expect.kind == "order" and out.state.expect.field == "quantity"
    out = turn("2 pieces", out.state, Plans())  # answered without the planner
    assert not out.handover and out.stage == "assistant"
    assert out.reply.startswith(t("order_summary", "tenglish", item="X", price="Y").split("X")[0])
    assert "× 2" in out.reply and "Inka emaina kavala?" in out.reply
    assert out.leads[0]["kind"] == "order" and out.leads[0]["quantity"] == 2 and out.leads[0]["size_label"] == "XL"
    assert out.state.expect is None


def test_order_of_missing_colour_asks_the_colour_and_expects_it():
    planner = Plans(plan(step("order", ids=[2], colour="teal", size="M")))
    out = turn("teal M teesukuntanu", DialogueState(language="tenglish", last_results=[2], selected=2), planner)
    assert not out.handover and out.shown_product_ids == [2]
    assert out.state.expect is not None and out.state.expect.kind == "order"
    assert out.state.expect.field == "colour"


def test_browse_clears_filters_and_shows_different_types():
    planner = Plans(plan(step("browse", category=None, size=None)))
    state = DialogueState(language="en", filters=Filters(category="shirt", size="M"), last_results=[2])
    out = turn("anni chupinchu", state, planner)
    assert out.state.filters == Filters()
    cats = {p.category for p in asyncio.run(catalogue().get(out.shown_product_ids))}
    assert len(out.shown_product_ids) == 3 and len(cats) == 3


def test_cheapest_of_shown_results():
    planner = Plans(plan(step("cheapest")))
    out = turn("which is cheapest", DialogueState(language="en", last_results=[1, 2, 3]), planner)
    assert out.reply == t("cheapest_of_shown", "en", name="Classic Formal Shirt", price="₹200")
    assert out.shown_product_ids == [2] and out.state.selected == 2


def test_compare_two_named_products():
    planner = Plans(plan(step("compare", ids=[1, 3])))
    out = turn("hoodie or raincoat, which is better?", DialogueState(language="en", last_results=[1, 3]), planner)
    assert "₹799" in out.reply and "₹650" in out.reply and "Everyday Raincoat" in out.reply
    assert out.shown_product_ids == [1, 3]


def test_search_sets_expect_and_offers_results():
    planner = Plans(plan(step("search", new=True, category="hoodie")))
    out = turn("hoodie unda", DialogueState(language="en"), planner)
    assert out.shown_product_ids == [1] and out.images
    assert out.state.expect is not None
    req = planner.requests[0]
    assert req.shortlist and req.shortlist[0].id == 1 and req.policies["other"]
    assert req.language == "en" and req.message == "hoodie unda"


def test_multi_step_details_and_policy():
    SHOP["shop_address"] = "Near Govt College, Chodavaram"
    planner = Plans(plan(Step(action="details", product_ids=[1], detail_topic="price"),
                         Step(action="policy", policy_topics=["location", "delivery"])))
    out = turn("hoodie price? and where is the shop, do you deliver?", DialogueState(language="en", last_results=[1]),
               planner)
    assert "₹799" in out.reply and "Chodavaram" in out.reply
    assert t("topic_delivery", "en") in out.reply
    assert out.state.expect is not None and out.state.expect.kind == "owner"


def test_hallucinated_product_id_becomes_clarify_and_drops_the_draft():
    planner = Plans(plan(step("details", ids=[999]), draft="Item 999 is ₹10."))
    out = turn("price of that one?", DialogueState(language="en"), planner)
    assert out.action == "clarify" and "₹10" not in out.reply and not out.draft_used


# ---------------------------------------------------------------- deterministic gate


def test_expect_photo_haa_sends_photo_without_planner():
    state = DialogueState(language="tenglish", last_results=[2], selected=2,
                          expect=Expect(kind="photo", product_ids=[2]))
    out = turn("haa", state, Plans())
    assert [img.product_id for img in out.images] == [2]
    assert out.state.expect is None or out.state.expect.kind != "photo"


def test_expect_size_answer_is_applied_without_planner():
    state = DialogueState(language="en", filters=Filters(category="shirt"), last_results=[2, 1],
                          expect=Expect(kind="size", product_ids=[2, 1]))
    out = turn("M", state, Plans())
    assert out.state.filters.size == "M"
    assert out.shown_product_ids == [2]


def test_size_colour_order_after_a_question_goes_to_the_planner():
    """'teal M teesukuntanu' carries a size, but it is an order, not a bare answer."""
    planner = Plans(plan(step("order", ids=[2], colour="teal", size="M")))
    state = DialogueState(language="tenglish", last_results=[2], selected=2,
                          expect=Expect(kind="more", product_ids=[2], field="details"))
    out = turn("teal M teesukuntanu", state, planner)
    assert len(planner.requests) == 1 and planner.requests[0].expect["kind"] == "more"
    assert out.state.expect is not None and out.state.expect.kind == "order"


def test_phone_and_sunday_answered_by_the_gate():
    SHOP.update(shop_phone="90000 00000", shop_hours="10am-9pm")
    out = turn("phone number ivvandi, sunday open aa?", DialogueState(language="tenglish"), Plans())
    assert "90000 00000" in out.reply and "10am-9pm" in out.reply
    assert "Sunday" in out.reply and out.action == "policy"


def test_greeting_and_owner_and_language_need_no_planner():
    state = DialogueState(language="en")
    assert turn("hi", state, Plans()).reply == t("greeting_active", "en")
    assert turn("owner tho matladali", state, Plans()).handover
    out = turn("telugu lo cheppandi", state, Plans())
    assert out.state.language == "te" and out.reply == t("language_switched", "te")


# ---------------------------------------------------------------- drafts


def test_draft_accepted_when_every_claim_is_backed():
    draft = "Adidas Cotton Hoodie ₹799 andi, blue colour XL size undi. Photo pampanu, nachindha?"
    planner = Plans(plan(step("search", new=True, category="hoodie"), draft=draft))
    out = turn("hoodie kavali", DialogueState(language="tenglish"), planner)
    assert out.draft_used, out.draft_problems
    assert out.reply == draft and out.images and out.shown_product_ids == [1]
    assert out.state.expect is not None


def test_draft_without_a_question_expects_nothing():
    """The template asked 'more details?', but the customer saw the draft: 'haa' next is an ack."""
    planner = Plans(plan(step("search", new=True, category="hoodie"), draft="Adidas Cotton Hoodie ₹799 andi."))
    out = turn("hoodie kavali", DialogueState(language="tenglish"), planner)
    assert out.draft_used and out.state.expect is None and out.state.pending is None
    assert turn("haa", out.state, Plans()).reply == t("ack", "tenglish")


def test_draft_with_invented_price_falls_back_to_templates():
    draft = "Adidas Cotton Hoodie ₹499 matrame andi!"
    planner = Plans(plan(step("search", new=True, category="hoodie"), draft=draft))
    out = turn("hoodie kavali", DialogueState(language="tenglish"), planner)
    assert not out.draft_used and out.draft_problems
    assert "₹499" not in out.reply and "₹799" in out.reply


def test_draft_in_the_wrong_script_is_rejected():
    planner = Plans(plan(step("search", new=True, category="hoodie"), draft="Adidas Cotton Hoodie ₹799 undi andi."))
    out = turn("హూడీ కావాలి", DialogueState(language="te"), planner)
    assert not out.draft_used
    assert TELUGU.search(out.reply)


def test_template_reply_respects_language_script():
    for lang, telugu in (("te", True), ("tenglish", False), ("en", False)):
        planner = Plans(plan(step("search", new=True, category="hoodie")))
        out = turn("hoodie", DialogueState(language=lang), planner)
        assert bool(TELUGU.search(out.reply)) is telugu, (lang, out.reply)


# ---------------------------------------------------------------- outage and engine switch


def test_planner_failure_uses_keyword_fallback_then_honest_failure():
    out = turn("hoodie XL", DialogueState(language="en"), Plans("provider"))
    assert out.resolved_by == "fallback" and out.provider_error == "provider" and out.shown_product_ids == [1]
    out = turn("zzzz qqq", DialogueState(language="en"), Plans("timeout"))
    assert out.reply == t("temporary_failure", "en") and out.provider_error == "timeout"


def test_planner_exception_is_an_outage_not_a_crash():
    async def broken(req):
        raise RuntimeError("boom")

    out = turn("zzzz qqq", DialogueState(language="en"), broken)
    assert out.reply == t("temporary_failure", "en") and out.provider_error == "provider"


def test_engine_v2_keeps_the_v2_interpreter_path(monkeypatch):
    monkeypatch.setattr(dialogue, "_engine", lambda: "v2")
    calls = []

    async def interpret(req):
        calls.append(req.message)
        return InterpretResult(action=TurnAction(action="search", new_request=True,
                                                 filters=FilterPatch(category=TextPatch(op="set", value="hoodie"))))

    out = turn("hoodie", DialogueState(language="en"), Plans(), interpret=interpret)
    assert calls == ["hoodie"] and out.shown_product_ids == [1]
    assert out.state.expect is None and not out.draft_used


def test_no_planner_keeps_v2_even_when_engine_is_v3():
    async def interpret(req):
        return InterpretResult(action=TurnAction(action="greeting"))

    inp = DialogueInput(text="hmm hello there friend", stage="assistant", state=DialogueState(language="en"))
    out = asyncio.run(handle_turn(inp, catalogue(), interpret))
    assert out.action == "greeting"


def test_adapter_passes_the_planner_only_for_v3(monkeypatch):
    from types import SimpleNamespace

    import app.whatsapp_agent as agent

    sentinel = object()
    monkeypatch.setattr(agent, "planner", sentinel)
    monkeypatch.setattr(agent, "get_settings", lambda: SimpleNamespace(whatsapp_engine="v3"))
    assert agent.planner_kwargs() == {"planner": sentinel}
    monkeypatch.setattr(agent, "get_settings", lambda: SimpleNamespace(whatsapp_engine="v2"))
    assert agent.planner_kwargs() == {}


def test_cheapest_step_respects_the_customers_constraints():
    """'Anything under 300 for men?' must never name an item with unknown audience (fixture 8)."""
    import asyncio

    from app.whatsapp_catalogue import FixtureCatalogue
    from app.whatsapp_dialogue import _cheapest_step
    from app.whatsapp_types import DialogueState, FilterPatch, Filters, NumberPatch, Step, TextPatch

    cat = catalogue()
    state = DialogueState(language="en", last_results=[8, 2, 7], filters=Filters())
    step = Step(action="cheapest", product_ids=[8, 2, 7],
                filters=FilterPatch(audience=TextPatch(op="set", value="men"), budget=NumberPatch(op="set", value=300)))
    out = asyncio.run(_cheapest_step(step, state, cat, "en", "Anything under 300 for men?"))
    assert 8 not in out.shown_product_ids


def test_order_never_swaps_a_colour_the_customer_named():
    """We asked the size for the shirt (wine only); 'teal M' must not become a wine order."""
    from app.whatsapp_types import Pending

    planner = Plans(plan(step("order", ids=[2], size="M")))  # the model dropped "teal"
    state = DialogueState(language="tenglish", last_results=[2], selected=2,
                          pending=Pending(kind="owner_offer", field="size"))
    out = turn("teal M teesukuntanu", state, planner)
    assert not out.handover
    assert "ledu" in out.reply and "Wine" in out.reply


def test_position_is_not_consent_to_hand_over():
    """'modatidi' after an owner offer picks the first item; it is not a 'yes'."""
    planner = Plans(plan(Step(action="answer_expect", answer="yes")))
    from app.whatsapp_types import Expect, Pending

    state = DialogueState(language="tenglish", last_results=[5, 1], pending=Pending(kind="owner_offer"),
                          expect=Expect(kind="owner"))
    out = turn("modatidi", state, planner)
    assert not out.handover and out.stage == "assistant"


def test_accepted_draft_records_the_products_it_names():
    """A checked draft that talks about a shortlisted product makes it the shown/selected item."""
    planner = Plans(plan(step("details", ids=[7]), draft="Training Jersey white S size ₹349 andi."))
    out = turn("S size saripotunda", DialogueState(language="tenglish", last_results=[1]), planner)
    assert out.draft_used
    assert 7 in out.shown_product_ids
    assert out.state.selected == 7 and 7 in out.state.last_results


def test_search_draft_cannot_name_products_the_search_excluded():
    """'Anything under 300 for men?': item 8 has no audience, so the search drops it; a draft that
    names it must be rejected even if the model listed it on the step."""
    planner = Plans(plan(step("search", ids=[8, 2], audience="men", budget=300),
                         draft="Under ₹300 we have Uncategorized Adidas Item — ₹200 and Classic Formal Shirt — ₹200."))
    out = turn("Anything under 300 for men?", DialogueState(language="en"), planner)
    assert not out.draft_used
    assert 8 not in out.shown_product_ids


def test_waist_size_after_a_list_is_a_size_not_item_32():
    """'32' after 'Which size do you need?' crashed (position 32). It must be read as waist 32."""
    from app.whatsapp_types import Pending

    state = DialogueState(language="en", last_results=[1, 2, 3], pending=Pending(kind="question", field="size", options=[1, 2, 3]))
    out = turn("32", state, Plans(plan(step("search", size="32"))))
    assert out.reply  # no crash


def test_search_draft_that_names_no_product_is_not_used():
    """'Sare, inko shirt chupisthanu' hid the real list: the template list must be sent."""
    planner = Plans(plan(step("search", category="shirt"), draft="Sare andi, inko shirt chupisthanu."))
    out = turn("inko shirt chupinchu", DialogueState(language="tenglish"), planner)
    assert not out.draft_used and out.shown_product_ids
    assert "no_products_named" in out.draft_problems


# ---------------------------------------------------------------- order slots without the planner


def two_size_catalogue() -> FixtureCatalogue:
    """One shirt in blue and black, sizes M and L (both colours)."""
    return FixtureCatalogue([{
        "id": 50, "title": "Linen Shirt", "brand": "Acme", "audience": "Men", "category": "Shirts",
        "fabric": "Linen", "price": 500,
        "colours": [{"key": "blue", "sizes": {"M": 5, "L": 5}, "photo": "products/50/blue.jpg"},
                    {"key": "black", "sizes": {"M": 5, "L": 5}, "photo": "products/50/black.jpg"}],
    }])


class Raises:
    """A planner that must not run: records the call, then raises."""

    def __init__(self):
        self.calls = 0

    async def __call__(self, req):
        self.calls += 1
        raise RuntimeError(f"planner called for {req.message!r}")


def test_size_and_quantity_in_one_answer_to_the_size_question():
    from app.whatsapp_types import Pending

    planner = Raises()
    state = DialogueState(language="en", last_results=[50], selected=50, selected_colour="blue",
                          pending=Pending(kind="owner_offer", field="size"))
    out = turn("M size i want 10 quantity", state, planner, cat=two_size_catalogue())
    assert planner.calls == 0 and out.resolved_by == "rule"
    assert "× 10" in out.reply and "M" in out.reply
    assert out.leads[0]["kind"] == "order" and out.leads[0]["quantity"] == 10


def test_size_and_quantity_answer_via_expect_only():
    planner = Raises()
    state = DialogueState(language="en", last_results=[50], selected=50, selected_colour="blue",
                          expect=Expect(kind="order", field="size", product_ids=[50]))
    out = turn("L 3 pieces", state, planner, cat=two_size_catalogue())
    assert planner.calls == 0 and out.resolved_by == "rule"
    assert "× 3" in out.reply and out.leads[0]["size_label"] == "L"


def test_quantity_question_accepts_size_and_count_together():
    from app.whatsapp_types import Pending

    planner = Raises()
    state = DialogueState(language="en", last_results=[50], selected=50, selected_colour="blue",
                          pending=Pending(kind="quantity", size="M"))
    out = turn("M size i want 10 quantity", state, planner, cat=two_size_catalogue())
    assert planner.calls == 0 and "× 10" in out.reply


def test_new_size_while_quantity_pending_changes_the_size_and_asks_again():
    from app.whatsapp_types import Pending

    planner = Raises()
    state = DialogueState(language="en", last_results=[50], selected=50, selected_colour="blue",
                          pending=Pending(kind="quantity", size="M"))
    out = turn("L", state, planner, cat=two_size_catalogue())
    assert planner.calls == 0
    assert "L" in out.reply and "×" not in out.reply
    assert out.state.pending is not None and out.state.pending.kind == "quantity" and out.state.pending.size == "L"
    out = turn("2", out.state, planner, cat=two_size_catalogue())
    assert "× 2" in out.reply and out.leads[0]["size_label"] == "L"


def test_new_colour_while_quantity_pending_changes_the_colour():
    from app.whatsapp_types import Pending

    planner = Raises()
    state = DialogueState(language="en", last_results=[50], selected=50, selected_colour="blue",
                          pending=Pending(kind="quantity", size="M"))
    out = turn("black", state, planner, cat=two_size_catalogue())
    assert planner.calls == 0
    assert out.state.selected_colour == "black"
    assert out.state.pending is not None and out.state.pending.kind == "quantity" and out.state.pending.size == "M"


@pytest.mark.parametrize("text", ["that's it", "thats it thank you", "nothing", "no thanks", "ok bye",
                                  "inka emi vaddu", "chaalu", "ఇంకేమీ వద్దు", "సరిపోతుంది"])
def test_closing_phrases_get_a_thanks_without_the_planner(text):
    from app.whatsapp_types import Pending

    for pending in (Pending(kind="quantity", size="M"), Pending(kind="owner_offer", field="size"), None):
        planner = Raises()
        state = DialogueState(language="en", last_results=[50], selected=50, pending=pending)
        out = turn(text, state, planner, cat=two_size_catalogue())
        assert planner.calls == 0 and out.resolved_by == "rule", (text, pending)
        assert out.reply == t("thanks", "en") or out.reply == t("thanks", "te"), (text, out.reply)
        assert out.state.pending is None
