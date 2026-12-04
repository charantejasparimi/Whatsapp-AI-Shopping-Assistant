"""Customer requests ("leads"), caption quote fallback and checker id/Tenglish rules.
Offline only: FixtureCatalogue, scripted interpreters/planners, no database and no AI."""

import asyncio
import copy
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

import app.whatsapp_dialogue as dialogue
from app.whatsapp_agent import plan_leads, request_items
from app.whatsapp_catalogue import FixtureCatalogue
from app.whatsapp_checker import check_reply
from app.whatsapp_dialogue import handle_turn
from app.whatsapp_rules import caption_parts, is_caption, resolve_quote
from app.whatsapp_types import (
    DeliveryRef,
    DialogueInput,
    DialogueState,
    InterpretResult,
    Pending,
    PlanOutcome,
    PlanResult,
    ProductFacts,
    Reference,
    ServiceFields,
    Step,
    TurnAction,
    Variant,
)

FIXTURE = Path(__file__).parent / "fixtures" / "whatsapp_conversations.json"


@pytest.fixture(autouse=True)
def no_shop_settings(monkeypatch):
    monkeypatch.setattr(dialogue, "_shop_name", lambda: "")
    monkeypatch.setattr(dialogue, "_shop_info", lambda topic, lang: None)
    monkeypatch.setattr(dialogue, "_asks_for_number", lambda text: False)
    monkeypatch.setattr(dialogue, "_engine", lambda: "v2")


def inventory(extra=()) -> list[dict]:
    rows = copy.deepcopy(json.loads(FIXTURE.read_text())["inventory"])
    for row in rows:
        row.setdefault("photo", f"products/{row['id']}/{row['colour']}.jpg")
    return rows + list(extra)


class Script:
    def __init__(self, *steps):
        self.steps = list(steps)

    async def __call__(self, req):
        if not self.steps:
            raise AssertionError(f"unexpected model call for {req.message!r}")
        return InterpretResult(action=self.steps.pop(0))


def say(text, state, script=None, cat=None, planner=None, **kw):
    inp = DialogueInput(text=text, stage="assistant", state=state, **kw)
    return asyncio.run(handle_turn(inp, cat or FixtureCatalogue(inventory()), script or Script(), planner))


# ---------------------------------------------------------------- dialogue leads


def without_quantity(leads):
    """Lead dicts minus the optional quantity (the dialogue may or may not set it; default 1)."""
    return [{k: v for k, v in lead.items() if k != "quantity"} for lead in leads]


def test_order_emits_an_order_lead():
    # Orders no longer have to hand the chat over; the lead is what reaches the owner.
    out = say("teesukuntanu", DialogueState(language="tenglish", last_results=[2], selected=2))
    assert without_quantity(out.leads) == [{"kind": "order", "product_id": 2, "colour_key": "wine",
                                            "size_label": "M", "price": Decimal("200"), "note": None}]
    assert out.leads[0].get("quantity", 1) == 1


def test_details_of_one_product_emits_an_interest_lead():
    script = Script(TurnAction(action="details", detail_topic="price", reference=Reference(kind="this")))
    out = say("price entha", DialogueState(language="tenglish", last_results=[1], selected=1), script)
    assert len(out.leads) == 1
    lead = out.leads[0]
    assert lead["kind"] == "interest" and lead["product_id"] == 1 and lead["price"] == Decimal("799")


def test_photo_request_emits_an_interest_lead_with_the_photo_colour():
    script = Script(TurnAction(action="details", detail_topic="photo", reference=Reference(kind="this")))
    out = say("photo pampandi", DialogueState(language="tenglish", last_results=[3], selected=3), script)
    assert out.images and out.leads[0]["kind"] == "interest"
    assert out.leads[0]["product_id"] == 3 and out.leads[0]["colour_key"] == "green"


def test_service_handover_emits_a_service_lead_in_english():
    state = DialogueState(language="te", pending=Pending(kind="service"),
                          service=ServiceFields(kind="printing", design="logo", quantity=20, sizes="M", date="Sunday"))
    out = say("ok", state)
    assert out.handover
    assert without_quantity(out.leads) == [{"kind": "service", "product_id": None, "colour_key": None,
                                            "size_label": None, "price": None,
                                            "note": "Printing; design: logo; quantity: 20; sizes: M; date: Sunday"}]


def test_search_results_emit_no_lead():
    from app.whatsapp_types import FilterPatch, TextPatch

    patch = FilterPatch(category=TextPatch(op="set", value="shirt"))
    out = say("shirts", DialogueState(language="en"), Script(TurnAction(action="search", new_request=True, filters=patch)))
    assert out.leads == []


def test_v3_merges_leads_from_steps(monkeypatch):
    monkeypatch.setattr(dialogue, "_engine", lambda: "v3")

    async def planner(req):
        return PlanOutcome(plan=PlanResult(steps=[Step(action="order", product_ids=[2])]))

    out = say("idi teesukuntanu", DialogueState(language="tenglish", last_results=[2]), planner=planner)
    assert [lead["kind"] for lead in out.leads] == ["order"]


# ---------------------------------------------------------------- lead de-duplication

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def lead(kind="interest", pid=1, colour=None, size=None, price=Decimal("80"), note=None, **extra):
    return {"kind": kind, "product_id": pid, "colour_key": colour, "size_label": size, "price": price, "note": note,
            **extra}


def row(id, kind="interest", pid=1, colour=None, size=None, status="new", age=timedelta(hours=1), note=None,
        quantity=1):
    return {"id": id, "kind": kind, "product_id": pid, "colour_key": colour, "size_label": size,
            "status": status, "created_at": NOW - age, "note": note, "quantity": quantity}


def test_new_interest_is_inserted():
    ops = plan_leads([], [lead()], NOW)
    assert ops == [("insert", {"kind": "interest", "product_id": 1, "colour_key": None, "size_label": None,
                               "price": Decimal("80"), "quantity": 1, "note": None})]


def test_interest_skipped_when_new_interest_or_order_exists():
    assert plan_leads([row(5)], [lead()], NOW) == []
    assert plan_leads([row(5, kind="order", size="M")], [lead()], NOW) == []


def test_interest_added_again_after_24h_or_when_done():
    assert plan_leads([row(5, age=timedelta(hours=25))], [lead()], NOW)[0][0] == "insert"
    assert plan_leads([row(5, status="done")], [lead()], NOW)[0][0] == "insert"


def test_same_open_order_within_24h_updates_the_row():
    ops = plan_leads([row(7, kind="order", colour="blue", size="M", status="new")],
                     [lead("order", colour="blue", size="M", price=Decimal("86"))], NOW)
    assert ops == [("update", 7, {"price": Decimal("86"), "quantity": 1, "status": "new", "updated_at": NOW})]


def test_order_quantity_is_stored_and_an_updated_open_order_takes_the_new_quantity():
    ops = plan_leads([], [lead("order", colour="blue", size="M", quantity=3)], NOW)
    assert ops[0][0] == "insert" and ops[0][1]["quantity"] == 3
    ops = plan_leads([row(7, kind="order", colour="blue", size="M", quantity=3)],
                     [lead("order", colour="blue", size="M", price=Decimal("86"), quantity=2)], NOW)
    assert ops == [("update", 7, {"price": Decimal("86"), "quantity": 2, "status": "new", "updated_at": NOW})]


@pytest.mark.parametrize("bad", [0, -1, 10_001, "two", None, True, 2.5])
def test_bad_quantity_falls_back_to_one(bad):
    ops = plan_leads([], [lead("order", size="M", quantity=bad)], NOW)
    assert ops[0][1]["quantity"] == 1


def test_repeat_order_after_owner_marked_done_is_a_new_card():
    ops = plan_leads([row(7, kind="order", colour="blue", size="M", status="done")],
                     [lead("order", colour="blue", size="M", price=Decimal("86"))], NOW)
    assert ops[0][0] == "insert" and ops[0][1]["kind"] == "order"


def test_different_size_order_is_a_new_row_and_order_supersedes_interest():
    ops = plan_leads([row(3), row(7, kind="order", size="M")], [lead("order", size="L")], NOW)
    assert ops[0][0] == "insert" and ops[0][1]["size_label"] == "L"
    assert ("update", 3, {"status": "done", "updated_at": NOW}) in ops


def test_interest_then_order_in_one_turn():
    ops = plan_leads([], [lead(), lead("order", size="M")], NOW)
    kinds = [(op[0], op[1].get("kind"), op[1].get("status")) for op in ops]
    assert kinds == [("insert", "interest", "done"), ("insert", "order", None)]


def test_service_updates_the_open_enquiry():
    ops = plan_leads([row(9, kind="service", pid=None, note="Printing")],
                     [lead("service", pid=None, price=None, note="Printing; quantity: 20")], NOW)
    assert ops == [("update", 9, {"note": "Printing; quantity: 20", "updated_at": NOW})]
    assert plan_leads([], [lead("service", pid=None, note=None)], NOW) == []  # no summary, no row


def test_invalid_leads_are_dropped():
    assert plan_leads([], [{"kind": "spam"}, lead(pid=None), "x"], NOW) == []


# ---------------------------------------------------------------- owner view shape


def test_request_items_shape(monkeypatch):
    import app.uploads as uploads
    import app.whatsapp_agent as agent

    class FakeResult:
        def __init__(self, rows):
            self.rows = rows

        def scalars(self):
            return self

        def all(self):
            return self.rows

    class FakeDb:
        async def execute(self, _query):
            return FakeResult([SimpleNamespace(id=4, name="Ravi", phone="+919800000000")])

    hoodie = ProductFacts(id=1, title_en="Adidas Cotton Hoodie", title_te=None, brand="Adidas", category="Hoodies",
                          audience="Men", fabric="Cotton", price=Decimal("799"), archived=False,
                          variants=(Variant("blue", (("XL", 3),), "products/1/blue.jpg"),))

    class FakeCatalogue:
        def __init__(self, db):
            pass

        async def get(self, ids):
            return [hoodie] if 1 in ids else []

    def boom(key, ttl=900):
        raise RuntimeError("no bucket")

    monkeypatch.setattr(agent, "SqlCatalogue", FakeCatalogue)
    monkeypatch.setattr(uploads, "presign_get", boom)
    rows = [
        SimpleNamespace(id=11, kind="order", status="new", created_at=NOW, contact_id=4, product_id=1,
                        colour_key="blue", size_label="XL", price=Decimal("799"), note=None, quantity=2),
        SimpleNamespace(id=12, kind="service", status="done", created_at=NOW, contact_id=4, product_id=None,
                        colour_key=None, size_label=None, price=None, note="Printing; quantity: 20"),
    ]
    items = asyncio.run(request_items(FakeDb(), rows))
    assert items[0] == {
        "id": 11, "kind": "order", "status": "new", "created_at": NOW.isoformat(),
        "contact": {"id": 4, "name": "Ravi", "phone": "+919800000000"},
        "product": {"id": 1, "title": "Adidas Cotton Hoodie", "brand": "Adidas", "price": 799.0, "thumb_url": None},
        "colour_key": "blue", "colour_name": "Blue", "size_label": "XL", "price": 799.0, "quantity": 2,
        "note": None,
    }
    assert items[1]["product"] is None and items[1]["quantity"] == 1 and items[1]["note"] == "Printing; quantity: 20"


# ---------------------------------------------------------------- caption quote fallback


def test_caption_parts():
    assert caption_parts("Printed Men Trunk (blue) ₹86") == ("Printed Men Trunk", "blue", 86.0)
    assert caption_parts("[Photo] Solid Men Trunk ₹80") == ("Solid Men Trunk", None, 80.0)
    assert caption_parts("Formal Shirt\nmore text") == ("Formal Shirt", None, None)
    assert is_caption("Solid Men Trunk ₹80") and is_caption("[Photo] anything") and not is_caption("hello")


TRUNK_TITLES = {21: "Printed Men Trunk", 22: "Printed Men Trunk", 23: "Solid Men Trunk", 24: "Solid Men Trunk"}
TRUNK_PRICES = {21: 86.0, 22: 95.0, 23: 80.0, 24: 80.0}
TRUNK_COLOURS = {21: ["blue", "Blue"], 22: ["grey", "Grey"], 23: ["black", "Black"], 24: ["navy", "Navy"]}


def test_resolve_quote_caption_with_colour_and_price():
    s = DialogueState(last_results=[21, 22, 23])
    assert resolve_quote(s, None, "Printed Men Trunk (blue) ₹86", TRUNK_TITLES,
                         prices=TRUNK_PRICES, colours=TRUNK_COLOURS) == ("single", [21])
    assert resolve_quote(s, "lost-id", "[Photo] Printed Men Trunk (grey) ₹95", TRUNK_TITLES,
                         prices=TRUNK_PRICES, colours=TRUNK_COLOURS) == ("single", [22])


def test_resolve_quote_caption_price_only_and_colour_tiebreak():
    s = DialogueState(last_results=[23, 21])
    assert resolve_quote(s, None, "Solid Men Trunk ₹80", TRUNK_TITLES, prices=TRUNK_PRICES) == ("single", [23])
    s = DialogueState(last_results=[23, 24])
    assert resolve_quote(s, None, "solid men trunk ₹80", TRUNK_TITLES, prices=TRUNK_PRICES) == ("multi", [23, 24])
    assert resolve_quote(s, None, "Solid Men Trunk (navy) ₹80", TRUNK_TITLES, prices=TRUNK_PRICES,
                         colours=TRUNK_COLOURS) == ("single", [24])


def test_resolve_quote_extra_ids_only_when_chat_has_no_match():
    s = DialogueState(last_results=[23])
    assert resolve_quote(s, None, "Printed Men Trunk (blue) ₹86", TRUNK_TITLES) == ("none", [])
    assert resolve_quote(s, None, "Printed Men Trunk (blue) ₹86", TRUNK_TITLES, prices=TRUNK_PRICES,
                         colours=TRUNK_COLOURS, extra_ids=[21, 22]) == ("single", [21])
    assert resolve_quote(s, None, "Solid Men Trunk ₹80", TRUNK_TITLES, prices=TRUNK_PRICES,
                         extra_ids=[24]) == ("single", [23])


TRUNKS = [
    {"id": 21, "title": "Printed Men Trunk", "brand": None, "audience": "Men", "category": "Trunks",
     "fabric": "Cotton", "price": 86, "colour": "blue", "sizes": {"M": 3}, "photo": "p/21.jpg"},
    {"id": 22, "title": "Printed Men Trunk", "brand": None, "audience": "Men", "category": "Trunks",
     "fabric": "Cotton", "price": 95, "colour": "grey", "sizes": {"L": 2}, "photo": "p/22.jpg"},
    {"id": 23, "title": "Solid Men Trunk", "brand": None, "audience": "Men", "category": "Trunks",
     "fabric": "Cotton", "price": 80, "colour": "black", "sizes": {"M": 1}, "photo": "p/23.jpg"},
]


@pytest.mark.parametrize("caption,pid", [("Printed Men Trunk (grey) ₹95", 22), ("Solid Men Trunk ₹80", 23)])
def test_dialogue_resolves_an_unknown_caption_from_the_shortlist(caption, pid):
    """The bridge lost the message id and the chat state has no such product: the caption's title,
    price and colour still find it in the catalogue shortlist, and an order goes to that one."""
    cat = FixtureCatalogue(inventory(TRUNKS))
    out = say("idi teesukuntanu", DialogueState(language="tenglish", last_results=[1]), cat=cat,
              reply_to_id="wamid.unknown", quoted_text=caption)
    assert out.shown_product_ids == [pid]
    assert out.leads[0]["kind"] == "order" and out.leads[0]["product_id"] == pid


def test_dialogue_caption_matches_this_chats_products_first():
    cat = FixtureCatalogue(inventory(TRUNKS))
    state = DialogueState(language="tenglish", last_results=[21, 22],
                          refs=[DeliveryRef(m="t1", p=[21, 22])])
    out = say("idi teesukuntanu", state, cat=cat, quoted_text="[Photo] Printed Men Trunk (blue) ₹86")
    assert out.shown_product_ids == [21]


# ---------------------------------------------------------------- checker: Tenglish words / ids


def trunk_facts():
    return [ProductFacts(id=131, title_en="Printed Men Trunk", title_te=None, brand=None, category="Trunks",
                         audience="Men", fabric="Cotton", price=Decimal("86"), archived=False,
                         variants=(Variant("blue", (("M", 3), ("L", 2)), "p/131.jpg"),))]


def check(draft, lang="en", **kw):
    return check_reply(draft, lang, trunk_facts(), catalogue_titles={"Printed Men Trunk", "Solid Men Trunk"}, **kw)


@pytest.mark.parametrize("word", ["andi", "undi", "kavala", "ledu", "Undi"])
def test_english_draft_with_tenglish_particle_is_rejected(word):
    result = check(f"Printed Men Trunk is ₹86 {word}.")
    assert not result.ok and any(p.startswith("language:") for p in result.problems)


def test_tenglish_particles_are_fine_in_tenglish_and_inside_words():
    assert check("Printed Men Trunk ₹86 undi andi, M size kavala?", lang="tenglish").ok
    assert check("Printed Men Trunk is ₹86. It is undisputed value.").ok  # not a whole word


@pytest.mark.parametrize("draft", [
    "Printed Men Trunk (ID 131) is ₹86.",
    "Printed Men Trunk ID 131 is ₹86.",
    "Printed Men Trunk, id: 131, is ₹86.",
    "131 Printed Men Trunk is ₹86.",
    "131. Printed Men Trunk is ₹86.",
    "I found items 185, 181 for you.",
    "Options: 185,181,190.",
])
def test_internal_ids_are_rejected(draft):
    result = check(draft)
    assert not result.ok and any(p.startswith("id:") for p in result.problems), result.problems


@pytest.mark.parametrize("draft", [
    "Printed Men Trunk is ₹86, sizes M and L.",
    "1. Printed Men Trunk ₹86",
    "Waist sizes 32, 34 are not available.",
    "Printed Men Trunk is ₹86, ₹86, same price for M and L.",
])
def test_numbers_that_are_not_ids_pass(draft):
    result = check(draft)
    assert not any(p.startswith("id:") for p in result.problems), result.problems


def test_formatted_amount_is_not_an_id_list():
    result = check("Printed Men Trunk total comes to 12,999 for the lot.")
    assert not any(p.startswith("id:") for p in result.problems), result.problems
