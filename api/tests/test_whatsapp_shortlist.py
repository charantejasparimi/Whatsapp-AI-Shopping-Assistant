"""v3 planner shortlist on the synthetic fixture inventory (no database, no AI)."""

import asyncio
import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.whatsapp_catalogue import FixtureCatalogue, shortlist, short_item
from app.whatsapp_types import DeliveryRef, DialogueState, Filters, ProductFacts, Variant

FIXTURE = Path(__file__).parent / "fixtures" / "whatsapp_conversations.json"
INVENTORY = json.loads(FIXTURE.read_text())["inventory"]
# Fixture facts: 4 is out of stock, 6 archived; every other item is in stock.
STOCKED = {1, 2, 3, 5, 7, 8}


def run(coro):
    return asyncio.run(coro)


@pytest.fixture()
def cat():
    return FixtureCatalogue(INVENTORY)


def ids(products):
    return [p.id for p in products]


def sl(cat, text, state=None, limit=8):
    return ids(run(shortlist(cat, text, state or DialogueState(), limit=limit)))


def test_only_stocked_real_products(cat):
    out = sl(cat, "anni chupinchu")
    assert set(out) == STOCKED
    assert 4 not in out and 6 not in out


def test_category_word_comes_first(cat):
    assert sl(cat, "raincoat teesukuntanu")[0] == 3
    assert sl(cat, "రెయిన్ కోట్ కావాలి")[0] == 3  # Telugu script bigram
    assert sl(cat, "shrt kavali")[0] == 2  # typo


def test_need_words_map_to_warm_clothes(cat):
    assert set(sl(cat, "chali ki batalu kavali")[:2]) == {1, 5}


def test_colour_size_and_typo_category(cat):
    assert sl(cat, "blue hudi XL")[0] == 1


def test_brand_word(cat):
    assert set(sl(cat, "adidas unda")[:2]) == {1, 8}


def test_context_first_and_out_of_stock_context_dropped(cat):
    state = DialogueState(last_results=[7, 4, 2], selected=7)
    out = sl(cat, "which is cheapest", state)
    assert out[:2] == [7, 2]
    assert 4 not in out


def test_refs_newest_first(cat):
    state = DialogueState(refs=[DeliveryRef(m="a", p=[3]), DeliveryRef(m="b", p=[5])])
    assert sl(cat, "idi entha", state)[:2] == [5, 3]


def test_current_filter_category_when_text_names_none(cat):
    state = DialogueState(filters=Filters(category="t-shirt"))
    assert sl(cat, "cheaper unnaya", state)[0] == 7


def test_limit(cat):
    assert len(sl(cat, "anni", limit=3)) == 3


def test_short_item_facts():
    p = ProductFacts(
        id=9, title_en="Cotton Shirt", title_te="కాటన్ షర్ట్", brand=None, category="Shirts", audience="Men",
        fabric=None, price=Decimal("450"), archived=False,
        variants=(Variant("blue", (("M", 2), ("XL", 0)), "k.jpg"), Variant("red", (("L", 0),))),
    )
    item = short_item(p, "te")
    assert item.name == "కాటన్ షర్ట్"
    assert item.category == "shirt"
    assert item.price == 450.0
    assert item.stock == {"blue": ["M"]}
    assert item.has_photo is True and item.fabric is None
    assert short_item(p, "tenglish").name == "Cotton Shirt"
