"""Catalogue tools without a database: FixtureCatalogue for behaviour, compiled SQL for the query."""

import asyncio
import json
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.dialects import postgresql

from app.whatsapp_catalogue import (
    CATEGORY_ALIASES,
    FixtureCatalogue,
    build_search_query,
    canonical_category,
    category_matches,
    diagnose_no_match,
    eligible,
    facts_from_fixture,
    facts_from_model,
    is_placeholder_title,
    missing_fields,
)
from app.whatsapp_types import Filters, ProductFacts, Variant

FIXTURE = Path(__file__).parent / "fixtures" / "whatsapp_conversations.json"
INVENTORY = json.loads(FIXTURE.read_text())["inventory"]


def run(coro):
    return asyncio.run(coro)


@pytest.fixture()
def cat():
    return FixtureCatalogue(INVENTORY)


def ids(products):
    return [p.id for p in products]


def facts(**kw):
    base = {
        "id": 1, "title_en": "Item", "title_te": None, "brand": None, "category": None,
        "audience": None, "fabric": None, "price": None, "archived": False,
        "variants": (Variant("blue", (("M", 1),)),),
    }
    base.update(kw)
    return ProductFacts(**base)


# --- fixture parity -------------------------------------------------------------------------


def test_hoodie_xl_blue_under_800(cat):
    f = Filters(category="hoodie", brand="Adidas", size="XL", colour="blue", budget=800, audience="Men")
    assert ids(run(cat.search(f))) == [1]
    assert ids(run(cat.search(f.model_copy(update={"size": "M"})))) == []


def test_shirt_m_under_300_excludes_tshirt_and_archived(cat):
    found = ids(run(cat.search(Filters(category="shirt", size="M", budget=300))))
    assert found == [2]
    assert ids(run(cat.search(Filters(category="shirts")))) == [2]  # not 7 (T-shirt) or 6 (archived)


def test_tshirt_and_jersey(cat):
    assert ids(run(cat.search(Filters(category="t-shirt")))) == [7]
    assert ids(run(cat.search(Filters(category="tee")))) == [7]


def test_sweater_with_budget_has_unknown_price(cat):
    assert ids(run(cat.search(Filters(category="sweater", budget=5000)))) == []
    assert ids(run(cat.search(Filters(category="sweater")))) == [5]


def test_raincoat_l_green(cat):
    assert ids(run(cat.search(Filters(category="raincoat", size="L", colour="green")))) == [3]


def test_out_of_stock_jeans_hidden(cat):
    assert ids(run(cat.search(Filters(category="jeans")))) == []


def test_missing_metadata_is_incomplete_not_a_match(cat):
    f = Filters(category="shirt", brand="Adidas", size="M", colour="wine")
    assert ids(run(cat.search(f))) == []
    assert run(cat.incomplete_matches(f)) == 1
    assert run(cat.incomplete_matches(Filters(brand="Adidas", size="M", colour="wine"))) == 0


def test_newest_first_and_limit(cat):
    found = ids(run(cat.search(Filters(), limit=3)))
    assert found == [8, 7, 5]  # id 6 archived, 4 out of stock


def test_get_keeps_order_and_includes_archived(cat):
    got = run(cat.get([6, 99, 2]))
    assert ids(got) == [6, 2]
    assert got[0].archived


def test_fixture_facts_normalise():
    p = facts_from_fixture(INVENTORY[7])
    assert p.category is None and p.audience is None and p.brand == "Adidas"
    assert p.price == Decimal(200)
    assert facts_from_fixture(INVENTORY[4]).price is None


# --- categories -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,canon",
    [
        ("Hoodies", "hoodie"),
        ("హూడీ", "hoodie"),
        ("chokka", "shirt"),
        ("చొక్కా", "shirt"),
        ("T-shirts", "t-shirt"),
        ("tshirt", "t-shirt"),
        ("Jersey", "t-shirt"),
        ("pant", "trousers"),
        ("cheera", "saree"),
        ("kurti", "kurta"),
        ("rain coat", "raincoat"),
        ("socks", None),
        ("", None),
    ],
)
def test_canonical_category(raw, canon):
    assert canonical_category(raw) == canon


def test_aliases_cover_plan_examples():
    for c in ("hoodie", "shirt", "t-shirt", "jeans", "raincoat", "sweater", "saree", "kurta"):
        assert c in CATEGORY_ALIASES


def test_shirt_does_not_match_tshirt():
    assert not category_matches(facts(category="T-shirts"), "shirt")
    assert not category_matches(facts(title_en="Printed T-Shirt"), "shirt")
    assert not category_matches(facts(title_en="Grey Tshirt"), "shirt")
    assert not category_matches(facts(title_te="టీ షర్ట్"), "షర్ట్")
    assert category_matches(facts(category="T-shirts"), "t-shirt")
    assert category_matches(facts(title_en="Formal Shirt"), "shirt")
    assert category_matches(facts(category="Shirts"), "chokka")
    assert category_matches(facts(title_te="కాటన్ చొక్కా"), "shirt")
    assert category_matches(facts(category="Hoodies"), "hoodie")
    assert not category_matches(facts(title_en="Teen jacket"), "tee")


def test_unknown_category_uses_raw_word():
    assert category_matches(facts(title_en="Wool Socks"), "socks")
    assert not category_matches(facts(title_en="Wool Scarf"), "socks")


# --- eligible -------------------------------------------------------------------------------


def test_eligible_rules():
    p = facts(brand="Adidas Originals", audience="Men", fabric="Cotton blend", price=Decimal(500))
    assert eligible(p, Filters(brand="adidas", audience="men", fabric="cotton", budget=500))
    assert not eligible(p, Filters(budget=499))
    assert not eligible(p, Filters(audience="Women"))
    assert not eligible(facts(audience=None), Filters(audience="Men"))
    assert not eligible(p, Filters(size="L"))
    assert not eligible(p, Filters(colour="red"))
    assert not eligible(facts(archived=True), Filters())
    assert not eligible(facts(variants=(Variant("blue", (("M", 0),)),)), Filters())


def test_eligible_size_normalised():
    p = facts(variants=(Variant("black", (("2XL", 2),)),))
    assert eligible(p, Filters(size="XXL"))


# --- SQL ------------------------------------------------------------------------------------


def compiled(f: Filters) -> str:
    q = build_search_query(f)
    return str(q.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


def test_sql_mirrors_constraints():
    sql = compiled(Filters(category="shirt", brand="Adidas", size="XXL", colour="blue", budget=800, audience="Men"))
    assert "colour_sizes.qty" in sql
    assert "archived_at IS NULL" in sql
    assert "brands.name_en" in sql
    assert "price <=" in sql
    assert "colours.key = 'blue'" in sql
    assert "'2XL'" in sql and "'XXL'" in sql
    assert "stock_options.name_en" in sql
    assert "models.updated_at DESC" in sql and "THEN 0 ELSE 1 END" in sql  # exact clothing type first
    assert "LIMIT 20" in sql
    assert "%t-shirt%" not in sql  # coarse prefilter uses only shirt aliases


def test_sql_escapes_like_wildcards():
    params = build_search_query(Filters(brand="50%_off")).compile(dialect=postgresql.dialect()).params
    assert "%50\\%\\_off%" in params.values()


def test_sql_minimal():
    sql = compiled(Filters())
    # brands is joined for loading (brands_1); no brand *filter* without a brand.
    assert "price <=" not in sql and "brands.name_en ILIKE" not in sql
    assert "colour_sizes.qty > 0" in sql


def test_facts_from_model_without_db():
    from types import SimpleNamespace as O

    m = O(
        id=9, title_en=" Polo ", title_te="", brand=O(name_en="Puma"), category=None, audience=O(name_en=""),
        fabric="", price=Decimal("10.50"), archived_at=None,
        colours=[O(key="red", sizes=[O(size_label="xxl", qty=2)], photos=[O(object_key="a.jpg")])],
    )
    p = facts_from_model(m)
    assert (p.title_en, p.title_te, p.brand, p.category, p.audience, p.fabric) == ("Polo", None, "Puma", None, None, None)
    assert p.variants[0].sizes == (("2XL", 2),) and p.variants[0].photo_key == "a.jpg"


# --- diagnosis and readiness ----------------------------------------------------------------


def test_diagnose_brand(cat):
    f = Filters(brand="Adidas", budget=200, category="shirt")
    assert run(cat.search(f)) == []
    assert run(diagnose_no_match(cat, f)) == "brand"


def test_diagnose_none(cat):
    assert run(diagnose_no_match(cat, Filters(category="saree"))) is None


@pytest.mark.parametrize("title", ["item", "Product", "new item", "UNTITLED", "test", "---", "123", "ab", "  ", None])
def test_placeholder_titles(title):
    assert is_placeholder_title(title)


@pytest.mark.parametrize("title", ["Formal Shirt", "Tee", "Item 42 hoodie"])
def test_real_titles(title):
    assert not is_placeholder_title(title)


def test_missing_fields():
    assert missing_fields(facts_from_fixture(INVENTORY[7])) == ["category", "audience", "photo"]
    assert missing_fields(facts_from_fixture(INVENTORY[4])) == ["price", "photo", "fabric"]
    assert "sizes" in missing_fields(facts_from_fixture(INVENTORY[3]))
    assert "title" in missing_fields(facts(title_en="item"))


# --- customer-testing fixes -----------------------------------------------------------------

PLACEHOLDERS = [
    {"id": 20, "title": "sdf", "brand": None, "category": "", "colour": "blue", "sizes": {"M": 2}, "price": 100},
    {"id": 21, "title": "yiu", "brand": "Adidas", "category": "", "colour": "wine", "sizes": {"M": 1}, "price": 100},
    {"id": 22, "title": "test", "brand": None, "category": "Shirts", "colour": "blue", "sizes": {"M": 1}, "price": 100},
]


@pytest.mark.parametrize("title", ["sdf", "yiu", "asdf", "qwer", "SDF", "zxcv"])
def test_keyboard_mash_titles_are_placeholders(title):
    assert is_placeholder_title(title)


@pytest.mark.parametrize("title", ["Top", "Tie", "Tee", "Polo", "Sari", "Kurti", "Sash"])
def test_short_real_titles_are_not_placeholders(title):
    assert not is_placeholder_title(title)


@pytest.mark.parametrize(
    "f",
    [Filters(category="saree"), Filters(category="jeans"), Filters(category="kurta"),
     Filters(category="pants"), Filters(category="shirt", audience="Kids"), Filters(size="M", colour="wine")],
)
def test_no_incomplete_noise_without_a_brand(f):
    cat = FixtureCatalogue(INVENTORY + PLACEHOLDERS)
    assert run(cat.incomplete_matches(f)) == 0


def test_incomplete_needs_matching_brand_and_real_title():
    cat = FixtureCatalogue(INVENTORY + PLACEHOLDERS)
    f = Filters(category="shirt", brand="Adidas", size="M", colour="wine")
    assert run(cat.incomplete_matches(f)) == 1  # id 8 only; "yiu" (also Adidas, wine) is a placeholder
    assert run(cat.incomplete_matches(f.model_copy(update={"brand": "Puma"}))) == 0


def test_search_never_shows_placeholders_but_get_does():
    cat = FixtureCatalogue(INVENTORY + PLACEHOLDERS)
    assert not {20, 21, 22} & set(ids(run(cat.search(Filters(), limit=20))))
    assert ids(run(cat.search(Filters(category="shirt"), limit=20))) == [2]
    assert ids(run(cat.get([20, 22]))) == [20, 22]


def test_sql_search_drops_placeholders(monkeypatch):
    from app.whatsapp_catalogue import SqlCatalogue

    rows = [facts_from_fixture(r) for r in PLACEHOLDERS] + [facts_from_fixture(INVENTORY[1])]

    async def fake_facts(self, query):
        return rows

    monkeypatch.setattr(SqlCatalogue, "_facts", fake_facts)
    sql = SqlCatalogue(None)
    assert ids(run(sql.search(Filters(), limit=10))) == [2]
    assert run(sql.incomplete_matches(Filters(category="saree"))) == 0
    assert run(sql.incomplete_matches(Filters(category="shirt", brand="Adidas", colour="wine"))) == 0


def test_placeholders_still_listed_for_owner_readiness():
    assert "title" in missing_fields(facts_from_fixture(PLACEHOLDERS[0]))


# --- round 2: typo-tolerant categories, needs, no cross-category fallback ----------------------


@pytest.mark.parametrize(
    ("raw", "canon"),
    [
        *[(w, "shirt") for w in ("shrt", "sirt", "shrit", "shirtu", "చొక్కా", "షర్ట్", "షర్టు", "SHRT")],
        *[(w, "t-shirt") for w in ("tshrt", "t shrt")],
        *[(w, "hoodie") for w in ("hudi", "hoody", "hudie", "హుడీ")],
        *[(w, "jeans") for w in ("jens", "jeens", "జీన్స్")],
        *[(w, "trousers") for w in ("pant", "pants", "pyant", "ప్యాంట్", "ఫ్యాంట్")],
        *[(w, "tracks") for w in ("track pant", "joggers", "lower", "ట్రాక్")],
        *[(w, "shorts") for w in ("shorts", "nikkar", "half pant")],
        *[(w, "inners") for w in ("banian", "vest", "trunks", "బనియన్")],
        *[(w, "raincoat") for w in ("రెయిన్ కోట్", "రైన్ కోట్")],
        *[(w, "sweater") for w in ("sweter", "swetar", "sweatr")],
        *[(w, "kurta") for w in ("కుర్తా", "kurti", "kurtis")],
        *[(w, "saree") for w in ("saree", "sari", "చీర", "చీరలు", "sareee")],
        *[(w, "chudidar") for w in ("chudidar", "చుడిదార్", "churidar")],
        *[(w, "blouse") for w in ("blouse", "బ్లౌజ్")],
        ("uniform", "uniform"),
        ("hoodiee", "hoodie"),  # 7 letters: distance 1 of "hoodie"
    ],
)
def test_category_typos_and_transliterations(raw, canon):
    assert canonical_category(raw) == canon


@pytest.mark.parametrize(
    "word",
    ["unda", "undi", "kavali", "kaavali", "enti", "skirt", "sweet", "sheet", "red",
     "black", "white", "medium", "large", "cotton", "sare", "a shirt", "chudi", "want", "paint", "hood"],
)
def test_no_fuzzy_category_for_everyday_words(word):
    assert canonical_category(word) is None


def test_fuzzy_category_never_for_multi_word_or_ambiguous():
    assert canonical_category("t shirt") == "t-shirt"  # exact alias
    assert canonical_category("x shirt") is None  # no fuzzing across words
    assert canonical_category("shrt2") is None


def test_categories_for_need():
    from app.whatsapp_catalogue import NEED_ALIASES, categories_for_need

    warm = {"sweater", "hoodie"}
    assert set(NEED_ALIASES) >= {"chali", "చలి", "winter", "cold"}
    assert categories_for_need("chali ga undi") == warm
    assert categories_for_need("చలి ఎక్కువ ఉంది") == warm
    assert categories_for_need("Winter kosam emaina") == warm
    assert categories_for_need("it's cold") == warm
    assert categories_for_need("colder shirt") == set()
    assert categories_for_need("") == set() and categories_for_need(None) == set()


def test_typo_category_searches_the_right_items(cat):
    assert ids(run(cat.search(Filters(category="shrt")))) == [2]
    assert ids(run(cat.search(Filters(category="hudi")))) == ids(run(cat.search(Filters(category="hoodie"))))
    assert ids(run(cat.search(Filters(category="sweter")))) == [5]
    assert ids(run(cat.search(Filters(category="tshrt")))) == [7]


@pytest.mark.parametrize("category", ["kurti", "saree", "chudidar", "blouse", "uniform", "lehenga", "సారీ"])
def test_named_category_without_stock_never_falls_back(cat, category):
    assert run(cat.search(Filters(category=category), limit=10)) == []
    assert run(cat.search(Filters(category=category, size="M"), limit=10)) == []


@pytest.mark.parametrize("category", ["kurti", "saree", "lehenga"])
def test_sql_named_category_without_stock_never_falls_back(monkeypatch, category):
    from app.whatsapp_catalogue import SqlCatalogue

    rows = [facts_from_fixture(r) for r in INVENTORY]  # coarse candidates: shirts, hoodies, ...

    async def fake_facts(self, query):
        return rows

    monkeypatch.setattr(SqlCatalogue, "_facts", fake_facts)
    assert run(SqlCatalogue(None).search(Filters(category=category), limit=10)) == []
    sql = compiled(Filters(category=category))
    assert category.rstrip("s").lower()[:4] in sql.lower()  # the named category is in the WHERE


def test_sql_typo_category_uses_canonical_terms():
    sql = compiled(Filters(category="shrt")).lower()
    assert "%shirt%" in sql and "%chokka%" in sql


def test_recorded_clothing_type_beats_title_words():
    """'Men Solid Black Track Pants' is a Track: a jeans or trousers search must not return it."""
    from decimal import Decimal

    from app.whatsapp_catalogue import category_matches
    from app.whatsapp_types import ProductFacts, Variant

    track = ProductFacts(1, "Men Solid Black Track Pants", None, "X", "Tracks", "Men", None, Decimal(599), False,
                         (Variant("black", (("32", 2),)),))
    assert category_matches(track, "tracks")
    assert not category_matches(track, "jeans")
    assert not category_matches(track, "pants")  # pants = trousers
    untyped = ProductFacts(2, "Blue Denim Jeans", None, "X", None, None, None, Decimal(500), False,
                           (Variant("blue", (("32", 1),)),))
    assert category_matches(untyped, "jeans")  # no recorded type: the title decides
