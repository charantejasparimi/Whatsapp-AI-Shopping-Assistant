"""Styles within a clothing type ("banian" = vest, "formal shirt", "checks shirt"), "show more"
staying in the same type, and "cheapest" saying what it is the cheapest of."""

import asyncio
from decimal import Decimal

from app.whatsapp_catalogue import FixtureCatalogue, canonical_style, style_in, style_matches
from app.whatsapp_dialogue import _cheapest_step, _more_request
from app.whatsapp_types import DialogueState, FilterPatch, Filters, ProductFacts, Step, TextPatch, Variant


def _p(pid: int, title: str, category: str, price: int) -> ProductFacts:
    return ProductFacts(
        id=pid, title_en=title, title_te=None, brand="B", category=category, audience="Men", fabric=None,
        price=Decimal(price), archived=False,
        variants=(Variant(colour_key="black", sizes=(("M", 2),)),),
    )


ROWS = [
    _p(1, "Solid Men Trunk", "Inners", 80),
    _p(2, "Printed Men Trunk", "Inners", 86),
    _p(3, "Men Vest", "Inners", 98),
    _p(4, "by Dollar Solid Innerwear White Colour Men Vest", "Inners", 63),
    _p(5, "Men Regular Fit Checkered Spread Collar Casual Shirt", "Shirts", 499),
    _p(6, "Men Regular Fit Solid Casual Shirt", "Shirts", 353),
]


class Cat(FixtureCatalogue):
    def __init__(self):
        self.products = list(ROWS)
        self._by_id = {p.id: p for p in self.products}


def test_style_words():
    assert style_in("banian kavali") == "vest"
    assert style_in("బనియన్ ఉందా") == "vest"
    assert style_in("formal shirt chupinchu") == "formal"
    assert style_in("any checks shirt?") == "checked"
    assert style_in("plain tshirt") == "solid"
    # weak words need a clothing type in the same message
    assert style_in("check stock please") is None
    assert style_in("plain question") is None
    assert canonical_style("Checks") == "checked" and canonical_style("nonsense") is None


def test_vest_search_skips_trunks():
    hits = asyncio.run(Cat().search(Filters(category="inners", style="vest"), 10))
    assert {p.id for p in hits} == {3, 4}
    assert style_matches(ROWS[4], "checked") and not style_matches(ROWS[5], "checked")


def test_cheapest_vest_names_its_scope_and_ignores_copied_facts():
    # trunks on screen; the model copied the answer's facts into the filters
    state = DialogueState(language="en", last_results=[1, 2], filters=Filters(category="inners"))
    step = Step(action="cheapest", product_ids=[1, 2], filters=FilterPatch(
        style=TextPatch(op="set", value="vest"), size=TextPatch(op="set", value="M"),
        brand=TextPatch(op="set", value="RKG")))
    out = asyncio.run(_cheapest_step(step, state, Cat(), "en", "What's the cheapest vest you have?"))
    assert out.shown_product_ids == [4]
    assert "cheapest vest" in out.reply.lower()


def test_show_more_is_next_page_of_same_type():
    state = DialogueState(language="en", last_results=[5, 6], filters=Filters(category="shirt"))
    assert _more_request("show more", state)
    assert _more_request("inka chupinchu", state)
    assert _more_request("any more?", state)
    assert not _more_request("anni chupinchu", state)  # everything: a fresh browse
    assert not _more_request("show more jeans", state)  # another clothing type
    assert not _more_request("show more", DialogueState(language="en"))  # nothing shown yet
