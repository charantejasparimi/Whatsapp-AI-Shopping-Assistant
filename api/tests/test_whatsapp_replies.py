"""Server-side reply rendering: pure functions, no DB or AI."""

import re
import string
from decimal import Decimal

import pytest

from app.whatsapp_replies import (
    BILINGUAL_KEYS,
    TEMPLATES,
    label,
    price,
    render_clarify,
    render_details,
    render_no_match,
    render_policy,
    render_results,
    render_service,
    t,
)
from app.whatsapp_types import Filters, ProductFacts, ServiceFields, Variant

LANGS = ("en", "te", "tenglish")
TELUGU = re.compile(r"[ఀ-౿]")
RUPEES = re.compile(r"₹[\d,]+(?:\.\d+)?")


def facts(**kw) -> ProductFacts:
    base = dict(
        id=1,
        title_en="Adidas cotton hoodie",
        title_te=None,
        brand="Adidas",
        category="hoodie",
        audience="Men",
        fabric="Cotton",
        price=Decimal("799"),
        archived=False,
        variants=(
            Variant("blue", (("M", 2), ("XL", 1)), "photos/1.jpg"),
            Variant("black", (("L", 3), ("XL", 0)), None),
        ),
    )
    base.update(kw)
    return ProductFacts(**base)


HOODIE = facts()
SHIRT = facts(
    id=2,
    title_en="Puma shirt",
    brand="Puma",
    category="shirt",
    fabric="Cotton",
    price=Decimal("200"),
    variants=(Variant("wine", (("M", 1), ("2XL", 2)), "p/2.jpg"), Variant("teal", (("M", 1),), None)),
)
NO_FABRIC = facts(id=3, fabric=None, title_en="Raincoat", brand=None, category="raincoat")
ARCHIVED = facts(id=4, archived=True)
ZERO = facts(id=5, variants=(Variant("blue", (("M", 0),), None),))
NO_PRICE = facts(id=6, price=None)


def slots(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def all_renders(lang):
    f = Filters(category="hoodie", size="XL", colour="blue", budget=800, brand="Adidas")
    yield render_results([HOODIE, SHIRT], Filters(), lang)
    yield render_results([HOODIE], f, lang)
    for topic in ("general", "price", "fabric", "sizes", "colours", "availability", "photo", "measurements"):
        for p in (HOODIE, NO_FABRIC, ARCHIVED, ZERO, NO_PRICE):
            yield render_details(p, topic, lang)
            yield render_details(p, topic, lang, size="XL")
            yield render_details(p, topic, lang, size="3XL")
    for blocking in (None, "brand", "budget", "colour", "size", "audience", "fabric", "category"):
        yield render_no_match(f, blocking, 0, lang)
    yield render_no_match(f, None, 1, lang)
    yield render_no_match(Filters(), None, 1, lang)
    for reason in ("unclear", "ambiguous_reference", "missing_item", "other"):
        for opts in ([], [HOODIE], [HOODIE, SHIRT], [HOODIE, SHIRT, NO_FABRIC]):
            yield render_clarify(reason, opts, lang)
    yield render_service(None, lang)
    yield render_service(ServiceFields(kind="printing", design="logo", quantity=20), lang)
    yield render_service(
        ServiceFields(kind="custom", design="₹500 design", quantity=2, sizes="M, L", date="Friday"), lang
    )
    for topic in ("discount", "delivery", "returns", "payment", "location", "hours", "other", None):
        yield render_policy(topic, HOODIE, lang)
        yield render_policy(topic, None, lang)


# ---- templates --------------------------------------------------------------------------


REQUIRED_KEYS = """welcome_language language_again choice choice_again open_question handover
greeting_active thanks language_switched no_match no_match_blocking incomplete_metadata
clarify_unclear clarify_which reference_unknown only_one_result no_longer_available missing_fact
discount_unknown policy_unknown unrelated media_photo media_voice media_video media_document
temporary_failure forwarded_unverified""".split()


def test_required_keys_exist_in_every_language():
    for key in REQUIRED_KEYS:
        assert key in TEMPLATES, key
    for key, texts in TEMPLATES.items():
        assert set(texts) == set(LANGS), key
        assert all(texts[lang].strip() for lang in LANGS), key


def test_every_slot_fills_and_languages_share_slots():
    for key, texts in TEMPLATES.items():
        names = slots(texts["en"])
        for lang in LANGS:
            # English may need an extra grammar slot (e.g. "a"/"an"); never the reverse.
            assert slots(texts[lang]) <= names, (key, lang)
            out = t(key, lang, **{n: "X" for n in names})
            assert "{" not in out and "}" not in out


def test_script_per_language():
    for key, texts in TEMPLATES.items():
        if key in BILINGUAL_KEYS:
            assert TELUGU.search(texts["en"])  # fixed bilingual text offers తెలుగు
            continue
        assert TELUGU.search(texts["te"]), key
        assert not TELUGU.search(texts["en"]), key
        assert not TELUGU.search(texts["tenglish"]), key


def test_at_most_one_question_per_template():
    for key, texts in TEMPLATES.items():
        for lang in LANGS:
            assert texts[lang].count("?") <= 1, (key, lang)


def test_choice_identifies_automation_and_handover_promises_nothing():
    assert "automated" in t("choice", "en")
    assert "ఆటోమేటెడ్" in t("choice", "te")
    assert "automated" in t("choice", "tenglish")
    for lang in LANGS:
        text = t("handover", lang).lower()
        for word in ("immediately", "right away", "shortly", "now", "soon", "వెంటనే", "ventane"):
            assert word not in text


# ---- helpers ------------------------------------------------------------------------------


def test_price_formatting():
    assert price(HOODIE) == "₹799"
    assert price(Decimal("799.5")) == "₹799.50"
    assert price(Decimal("1299")) == "₹1,299"
    assert price(800.0) == "₹800"
    with pytest.raises(ValueError):
        price(NO_PRICE)


def test_label_is_short_and_uses_language_colour_names():
    one_colour = facts(variants=(Variant("blue", (("XL", 1),), None),))
    # The product's own name (as in result lists), so one item is never called two things.
    assert label(one_colour, "en") == "Adidas cotton hoodie (blue) ₹799"
    assert label(one_colour, "tenglish") == "Adidas cotton hoodie (blue) ₹799"
    assert label(one_colour, "te").endswith("(నీలం) ₹799")
    assert label(HOODIE, "en") == "Adidas cotton hoodie ₹799"  # two colours: none named
    incomplete = facts(category=None, title_en="item 7", variants=(Variant("blue", (("M", 1),), None),))
    assert label(incomplete, "en") == "Adidas item (blue) ₹799"  # placeholder name is described


# ---- renders ----------------------------------------------------------------------------


@pytest.mark.parametrize("lang", LANGS)
def test_every_render_has_at_most_one_question_and_right_script(lang):
    for text in all_renders(lang):
        assert text.count("?") <= 1, text
        assert "{" not in text, text
        if lang == "te":
            assert TELUGU.search(text), text
        else:
            assert not TELUGU.search(text), text


@pytest.mark.parametrize("lang", LANGS)
def test_result_and_detail_prices_come_only_from_facts(lang):
    known = {"₹799", "₹200"}
    texts = [render_results([HOODIE, SHIRT], Filters(budget=900), lang)]
    texts += [render_details(HOODIE, topic, lang) for topic in ("general", "price", "availability")]
    texts += [render_clarify("ambiguous_reference", [HOODIE, SHIRT], lang)]
    for text in texts:
        assert set(RUPEES.findall(text)) <= known, text
    assert "₹900" not in texts[0]
    no_price = render_details(NO_PRICE, "price", lang)
    assert not RUPEES.search(no_price) and "₹" not in no_price


def test_results_compact_lines_and_next_question():
    products = [HOODIE, SHIRT, NO_FABRIC, facts(id=9, title_en="Fourth")]
    text = render_results(products, Filters(), "en")
    assert len([line for line in text.splitlines() if re.match(r"^\d\. ", line)]) == 3
    assert "(2)" not in text  # no dense quantities in result lists
    assert text.endswith("Which size do you need?")
    assert "Blue: M, XL" in text and "Black: L" in text and "XL (" not in text

    sized = render_results([HOODIE], Filters(size="XL"), "en")
    assert "Black" not in sized  # black has no XL in stock
    assert sized.endswith("Would you like its photo or more details?")

    by_colour = render_results([SHIRT], Filters(size="M"), "en")
    assert by_colour.endswith("Which colour do you like?")

    te = render_results([HOODIE], Filters(size="XL"), "te")
    assert "నీలం" in te and "Blue" not in te
    tg = render_results([HOODIE], Filters(size="XL"), "tenglish")
    assert "Blue" in tg


def test_details_missing_fabric_invents_nothing():
    for lang in LANGS:
        for topic in ("general", "fabric"):
            text = render_details(NO_FABRIC, topic, lang).lower()
            for word in ("cotton", "polyester", "linen", "wool", "silk", "nylon", "rayon"):
                assert word not in text
    fabric = render_details(NO_FABRIC, "fabric", "en")
    assert "don't have the fabric recorded" in fabric and "owner" in fabric
    assert "ఫ్యాబ్రిక్ నమోదు కాలేదు" in render_details(NO_FABRIC, "fabric", "te")
    assert "record cheyyaledu" in render_details(NO_FABRIC, "fabric", "tenglish")


def test_details_topics():
    assert render_details(HOODIE, "fabric", "en").startswith("Adidas cotton hoodie is recorded as Cotton.")
    assert "Cotton ani record chesaru" in render_details(HOODIE, "fabric", "tenglish")
    measurements = render_details(HOODIE, "measurements", "en")
    assert "measurements" in measurements and "owner" in measurements
    avail = render_details(HOODIE, "availability", "en")
    assert "M (2)" in avail and "XL (1)" in avail and "L (3)" in avail
    assert "XL (0)" not in avail
    assert "XL" in render_details(HOODIE, "availability", "en", size="xl")
    no_size = render_details(HOODIE, "availability", "en", size="3XL")
    assert no_size == "Size 3XL isn't in stock — only M, L, XL for Adidas cotton hoodie."
    assert "Blue, Black" in render_details(HOODIE, "colours", "en")
    assert "నీలం" in render_details(HOODIE, "colours", "te")
    assert render_details(HOODIE, "photo", "en") == "Here is the photo of Adidas cotton hoodie."
    no_photo = facts(variants=(Variant("blue", (("M", 1),), None),))
    assert "photo" in render_details(no_photo, "photo", "en")
    assert "owner" in render_details(no_photo, "photo", "en")
    general = render_details(HOODIE, "general", "en")
    assert "₹799" in general and "Cotton" in general and general.endswith("?")
    assert "owner confirms" in render_details(NO_PRICE, "general", "en")


def test_archived_and_zero_stock_are_no_longer_available():
    for p in (ARCHIVED, ZERO):
        for topic in ("general", "price", "availability"):
            text = render_details(p, topic, "en")
            assert "no longer available" in text
            assert "₹" not in text


def test_no_match_variants():
    f = Filters(category="shirt", brand="Adidas", budget=200)
    assert (
        render_no_match(f, "brand", 0, "en")
        == "I couldn't confirm a match. Is Adidas required, or can I show other brands within ₹200?"
    )
    assert "Adidas తప్పనిసరిగా కావాలా, లేక ₹200 లోపు వేరే బ్రాండ్లు చూపించనా?" in render_no_match(
        f, "brand", 0, "te"
    )
    assert "Adidas tappakunda kavala" in render_no_match(f, "brand", 0, "tenglish")
    assert "above ₹200" in render_no_match(f, "budget", 0, "en")
    incomplete = render_no_match(f, "brand", 1, "en")
    assert incomplete == (
        "I have an Adidas-labelled item recorded, but its clothing type is missing. "
        "Would you like the owner to confirm it?"
    )
    plain = render_no_match(Filters(category="hoodie", colour="blue", size="XL", budget=800), None, 0, "en")
    assert "blue hoodie in size XL under ₹800" in plain


def test_clarify_uses_short_product_names():
    text = render_clarify("ambiguous_reference", [HOODIE, SHIRT], "en")
    assert text.startswith("Do you mean 1) Adidas cotton hoodie ₹799 or 2) ") and text.endswith("₹200?")
    assert "లేక" in render_clarify("ambiguous_reference", [HOODIE, SHIRT], "te")
    assert "only one item" in render_clarify("ambiguous_reference", [HOODIE], "en")
    assert render_clarify("missing_item", [], "en") == t("reference_unknown", "en")
    assert render_clarify("unclear", [HOODIE, SHIRT], "en") == t("clarify_unclear", "en")


def test_service_confirms_known_asks_one_and_never_quotes():
    text = render_service(ServiceFields(kind="printing", design="logo", quantity=20), "en")
    assert text == (
        "Noted: printing, design logo, 20 pieces. Which sizes do you need? "
        "The owner confirms the price and date."
    )
    done = render_service(
        ServiceFields(kind="custom", design="₹500 design", quantity=2, sizes="M, L", date="Friday"), "en"
    )
    assert "?" not in done and "₹" not in done and "owner confirms the price and date" in done
    for lang in LANGS:
        assert "₹" not in render_service(ServiceFields(kind="tailoring"), lang)


def test_policy():
    # Bargaining names the product itself and its listed price; the owner confirms a discount.
    assert render_policy("discount", HOODIE, "en") == (
        f"{HOODIE.title_en} is ₹799. The owner confirms any discount — shall I ask them?"
    )
    assert "Discount owner confirm chestaru, adagamantara?" in render_policy("discount", HOODIE, "tenglish")
    assert "₹" not in render_policy("discount", NO_PRICE, "en")
    assert "delivery" in render_policy("delivery", None, "en")
    assert "owner" in render_policy("returns", HOODIE, "en").lower()
    assert "డెలివరీ" in render_policy("delivery", None, "te")
