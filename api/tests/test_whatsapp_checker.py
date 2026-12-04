"""v3 reply fact checker: drafted replies must be backed by this turn's facts. Pure, no DB or AI."""

from decimal import Decimal

import pytest

from app.whatsapp_checker import CheckResult, check_reply
from app.whatsapp_types import ProductFacts, Variant


def facts(**kw) -> ProductFacts:
    base = dict(
        id=1,
        title_en="Adidas cotton hoodie",
        title_te="అడిడాస్ కాటన్ హూడీ",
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
    title_en="Puma polo shirt",
    title_te=None,
    brand="Puma",
    category="shirt",
    fabric="Polyester",
    price=Decimal("1299"),
    variants=(Variant("wine", (("M", 1), ("2XL", 2)), "p/2.jpg"), Variant("sky-blue", (("S", 4),), None)),
)
JEANS = facts(
    id=3,
    title_en="Levis slim jeans",
    title_te=None,
    brand="Levis",
    category="jeans",
    fabric="Denim",
    price=Decimal("1499.50"),
    variants=(Variant("navy", (("32", 2), ("34", 1)), None),),
)
NO_PRICE = facts(id=4, title_en="Woollen sweater", title_te=None, brand=None, category="sweater", fabric=None, price=None)

TITLES = {
    "Adidas cotton hoodie",
    "Puma polo shirt",
    "Levis slim jeans",
    "Woollen sweater",
    "Nike running tee",
    "Allen Solly formal shirt",
    "Raymond silk kurta",
}
SHOP = {
    "phone": "+91 98480 12345",
    "address": "12 Main Road, Gandhi Nagar, Vijayawada 520003",
    "hours": "10am to 9pm, Monday to Saturday",
    "maps": "https://maps.app.goo.gl/AbCd123",
}


def check(draft, lang="tenglish", fs=(HOODIE,), **kw) -> CheckResult:
    kw.setdefault("catalogue_titles", TITLES)
    kw.setdefault("shop_facts", SHOP)
    return check_reply(draft, lang, list(fs), **kw)


def codes(r: CheckResult) -> set[str]:
    return {p.split(":", 1)[0] for p in r.problems}


# --------------------------------------------------------------------------- true positives

GOOD = [
    # Tenglish
    ("tenglish", (HOODIE,), "Adidas cotton hoodie ₹799 andi. Blue lo M, XL sizes unnayi, black lo L undi. Photo kavala?"),
    ("tenglish", (HOODIE,), "Avunu andi, blue colour lo M size 2 pieces unnayi. Price ₹799."),
    ("tenglish", (HOODIE,), "Sorry andi, red colour ledu. Blue and black unnayi, chudandi?"),
    ("tenglish", (HOODIE,), "XXL ledu andi, kaani L and XL unnayi. Meeku edi kavali?"),
    ("tenglish", (HOODIE, SHIRT), "Mee budget ₹1000 lopu Adidas cotton hoodie ₹799 undi andi. Puma polo shirt ₹1,299."),
    ("tenglish", (HOODIE,), "Idi cotton fabric andi, chala soft ga untundi."),
    ("tenglish", (SHIRT,), "Puma polo shirt wine colour lo M, 2XL unnayi andi. Rate Rs. 1299/-"),
    ("tenglish", (HOODIE,), "Discount gurinchi owner cheptaru andi. Hoodie price ₹799."),
    ("tenglish", (HOODIE,), "Reserve cheyyalante owner confirm chestaru andi."),
    ("tenglish", (JEANS,), "Levis slim jeans navy lo 32, 34 waist sizes unnayi andi, ₹1,499.50."),
    ("tenglish", (HOODIE,), "Shop address: 12 Main Road, Gandhi Nagar. Timings 10am to 9pm andi. https://maps.app.goo.gl/AbCd123"),
    ("tenglish", (HOODIE,), "Phone cheyyandi: +91 98480 12345 andi."),
    ("tenglish", (NO_PRICE,), "Woollen sweater price owner cheptaru andi. Black lo L undi."),
    ("tenglish", (HOODIE,), "Free size ledu andi, M, L, XL matrame."),
    ("tenglish", (HOODIE,), "Ok andi"),
    # English
    ("en", (HOODIE,), "The Adidas cotton hoodie is ₹799. Available in blue (M, XL) and black (L). Want a photo?"),
    ("en", (HOODIE,), "Sorry, we don't have it in red. It comes in blue and black."),
    ("en", (HOODIE,), "XXL is not available right now; M, L and XL are in stock."),
    ("en", (HOODIE, SHIRT), "Under your ₹1000 budget: Adidas cotton hoodie at ₹799. The Puma polo shirt is ₹1,299."),
    ("en", (HOODIE,), "The owner will confirm exchange and delivery details for you."),
    ("en", (HOODIE,), "We have 3 pieces in black, size L."),
    ("en", (SHIRT,), "Yes, the Puma polo shirt comes in sky blue, size S. It is polyester."),
    ("en", (HOODIE,), "We're open 10am to 9pm, Monday to Saturday. Call us on 9848012345."),
    # Telugu
    ("te", (HOODIE,), "అడిడాస్ కాటన్ హూడీ ధర ₹799. నీలం రంగులో M, XL సైజులు ఉన్నాయి. ఫోటో కావాలా?"),
    ("te", (HOODIE,), "క్షమించండి, ఎరుపు రంగు లేదు. నీలం, నలుపు ఉన్నాయి."),
    ("te", (HOODIE,), "Adidas cotton hoodie ₹799 అండి. నలుపులో L సైజు ఉంది."),
    ("te", (HOODIE,), "ఇది కాటన్ బట్ట అండి, చాలా మెత్తగా ఉంటుంది."),
    ("te", (HOODIE,), "డిస్కౌంట్ గురించి యజమాని చెప్తారు అండి."),
    ("te", (HOODIE,), "నమస్కారం! అడిడాస్ కాటన్ హూడీ నీలం, నలుపు రంగుల్లో ఉంది. మీకు ఏ సైజు కావాలి?"),
    ("te", (HOODIE,), "హూడీ ₹799 అండి. M సైజు నీలం రంగులో 2 ఉన్నాయి."),
    ("tenglish", (HOODIE, SHIRT), "Rendu options unnayi andi: 1) Adidas cotton hoodie ₹799 2) Puma polo shirt ₹1,299. Edi chupinchamantara?"),
    ("tenglish", (HOODIE,), "Black lo L size matrame undi andi, M ledu."),
    ("tenglish", (HOODIE,), "Sure andi, owner tho matladi cheptanu. Konchem wait cheyyandi."),
    ("en", (JEANS,), "The Levis slim jeans are ₹1,499.50, in navy, waist 32 and 34."),
    ("en", (HOODIE,), "Thanks for messaging! Let me know if you need anything else."),
]


@pytest.mark.parametrize("lang,fs,draft", GOOD)
def test_natural_correct_replies_pass(lang, fs, draft):
    r = check(draft, lang, fs, budget=1000 if "1000" in draft else None)
    assert r.ok, r.problems


def test_budget_from_customer_text_is_allowed():
    r = check("₹1500 lopu Adidas cotton hoodie ₹799 undi andi.", customer_text="1500 lopu hoodie unda?")
    assert r.ok, r.problems


# --------------------------------------------------------------------------- price


@pytest.mark.parametrize(
    "draft",
    [
        "Adidas cotton hoodie ₹699 andi.",
        "Hoodie Rs. 899 undi andi.",
        "Price 650 rupees andi.",
        "Rate 750/- andi.",
        "Price ₹1,999 andi.",
        "Price INR 500 andi.",
    ],
)
def test_invented_price_rejected(draft):
    r = check(draft)
    assert not r.ok and "price" in codes(r)


def test_price_with_no_recorded_price_rejected():
    r = check("Woollen sweater ₹999 andi.", fs=(NO_PRICE,))
    assert "price" in codes(r)


def test_budget_presented_as_product_price_rejected():
    r = check("Adidas cotton hoodie ₹1000 andi.", budget=1000)
    assert "price" in codes(r)
    r = check("Adidas cotton hoodie ₹1000 andi.", customer_text="1000 ki hoodie unda")
    assert "price" in codes(r)


def test_decimal_and_comma_prices_match():
    assert check("Levis slim jeans ₹1,499.50 andi.", fs=(JEANS,)).ok
    assert check("Puma polo shirt ₹1299 andi.", fs=(SHIRT,)).ok


# --------------------------------------------------------------------------- product


def test_other_catalogue_product_rejected():
    r = check("Nike running tee kuda undi andi, ₹799.")
    assert "product" in codes(r)
    r = check("Allen Solly formal shirt chudandi.", fs=(HOODIE, SHIRT))
    assert "product" in codes(r)


def test_category_not_in_facts_with_stock_claim_rejected():
    r = check("Sarees kuda unnayi andi.")
    assert "product" in codes(r)
    r = check("We also have kurtas in stock.", "en")
    assert "product" in codes(r)
    r = check("షర్ట్‌లు కూడా ఉన్నాయి.", "te")
    assert "product" in codes(r)


def test_category_negated_or_without_claim_passes():
    assert check("Sarees ledu andi, hoodies matrame unnayi.").ok
    assert check("Sorry, we don't have sarees. The hoodie is ₹799.", "en").ok


def test_title_of_fact_in_telugu_masks_words():
    assert check("అడిడాస్ కాటన్ హూడీ ఉంది అండి.", "te").ok


# --------------------------------------------------------------------------- colour


@pytest.mark.parametrize(
    "lang,draft",
    [
        ("tenglish", "Red colour lo undi andi."),
        ("tenglish", "Erra rangu lo M undi andi."),
        ("en", "Yes, it comes in green and blue."),
        ("te", "ఎరుపు రంగులో ఉంది అండి."),
        ("en", "Available in navy blue."),
    ],
)
def test_wrong_colour_rejected(lang, draft):
    r = check(draft, lang)
    assert "colour" in codes(r), r.problems


def test_brand_with_colour_word_is_not_a_colour():
    red_tape = facts(id=9, title_en="Red Tape shirt", brand="Red Tape", category="shirt")
    assert check("Red Tape shirt blue lo undi andi.", fs=(red_tape,)).ok


def test_colour_family_match():
    assert check("Blue lo S size undi andi.", fs=(SHIRT,)).ok  # sky-blue


# --------------------------------------------------------------------------- size


@pytest.mark.parametrize(
    "lang,draft",
    [
        ("tenglish", "XXL size undi andi."),
        ("en", "Yes, S is available."),
        ("tenglish", "3XL kuda undi andi."),
        ("en", "We have size 36 in stock."),
    ],
)
def test_wrong_size_rejected(lang, draft):
    r = check(draft, lang, fs=(HOODIE, JEANS))
    assert "size" in codes(r), r.problems


def test_size_negation_allowed():
    assert check("XXL ledu andi, L undi.").ok
    assert check("Sorry, S and XXL are not available.", "en").ok
    assert check("M, L sizes ledu andi.", fs=(SHIRT,)).ok


def test_out_of_stock_size_not_claimed():
    # black XL has quantity 0, but XL exists in blue: union is fine.
    assert check("XL undi andi.").ok
    only_black = facts(variants=(Variant("black", (("L", 3), ("XL", 0)), None),))
    assert "size" in codes(check("XL undi andi.", fs=(only_black,)))


# --------------------------------------------------------------------------- fabric


def test_wrong_fabric_rejected():
    assert "fabric" in codes(check("Idi silk andi."))
    assert "fabric" in codes(check("It's 100 linen.", "en"))
    assert "fabric" in codes(check("ఇది పాలిస్టర్ అండి.", "te"))
    assert "fabric" in codes(check("Idi wool andi.", fs=(NO_PRICE,)))


def test_fabric_negation_allowed():
    assert check("Idi silk kaadu andi, cotton.").ok


# --------------------------------------------------------------------------- quantity


def test_quantity_must_match_stock():
    assert "quantity" in codes(check("Blue lo 10 pieces unnayi andi."))
    assert check("Blue lo M 2 pieces unnayi andi.").ok
    assert check("Black lo 3 undi andi.").ok
    assert check("Total 6 pieces unnayi andi.").ok  # 2+1+3


# --------------------------------------------------------------------------- promises


@pytest.mark.parametrize(
    "lang,draft",
    [
        ("en", "Get 50% off today!"),
        ("tenglish", "10 percent discount istam andi."),
        ("en", "Free delivery for you."),
        ("tenglish", "Repu delivery chestam andi."),
        ("en", "We will deliver it tomorrow."),
        ("en", "I have reserved the hoodie for you."),
        ("tenglish", "Mee kosam book chesanu andi."),
        ("en", "Full refund if you don't like it."),
        ("en", "Quality guaranteed."),
        ("te", "రేపు డెలివరీ చేస్తాము."),
    ],
)
def test_promises_rejected(lang, draft):
    r = check(draft, lang)
    assert "promise" in codes(r), r.problems


# --------------------------------------------------------------------------- shop facts


def test_fake_phone_rejected():
    r = check("Call cheyyandi 9876543210 andi.")
    assert "shop" in codes(r)
    r = check("WhatsApp us on +91 90000 11111.", "en")
    assert "shop" in codes(r)


def test_wrong_hours_and_address_rejected():
    assert "shop" in codes(check("We are open 9am to 10pm.", "en"))
    assert "shop" in codes(check("Shop MG Road lo undi andi."))
    assert "shop" in codes(check("Pincode 500001 andi."))


def test_size_list_is_not_a_phone_number():
    r = check("Waist sizes 32 34 unnayi andi.", fs=(JEANS,))
    assert r.ok, r.problems


def test_phone_without_shop_facts_rejected():
    r = check_reply("Call 9848012345.", "en", [HOODIE], catalogue_titles=TITLES)
    assert "shop" in codes(r)


# --------------------------------------------------------------------------- language


def test_telugu_requested_but_english_draft_rejected():
    r = check("The hoodie is available in blue and black.", "te")
    assert "language" in codes(r)
    r = check("Hoodie blue lo undi andi, chala bagundi.", "te")
    assert "language" in codes(r)


def test_english_or_tenglish_with_telugu_script_rejected():
    assert "language" in codes(check("Hoodie ₹799 ఉంది.", "en"))
    assert "language" in codes(check("Hoodie ₹799 ఉంది andi.", "tenglish"))


def test_tenglish_that_is_plain_english_rejected():
    r = check("The hoodie is available in blue and black colours today.", "tenglish")
    assert "language" in codes(r)
    assert check("Blue and black.", "tenglish").ok  # short: not judged


# --------------------------------------------------------------------------- shape


def test_shape_rules():
    assert codes(check("")) == {"shape"}
    assert codes(check("   ")) == {"shape"}
    assert "shape" in codes(check("Blue kavala? Black kavala?"))
    assert "shape" in codes(check("Blue kavala？ Black kavala?"))
    assert "shape" in codes(check("Andi " * 130))
    assert "shape" in codes(check("# Hoodie\nBlue undi andi."))
    assert "shape" in codes(check("[Hoodie](https://x.com) chudandi."))
    assert "shape" in codes(check("Chudandi https://evil.example.com/x andi."))
    assert check("Location: https://maps.app.goo.gl/AbCd123 andi.").ok


def test_problems_are_coded_strings():
    r = check("Nike running tee 50% off, red lo XXL undi! Call 9876543210?? ₹99", "en")
    assert not r.ok
    assert {"product", "promise", "colour", "size", "shop", "shape", "price"} <= codes(r)
    assert all(": " in p for p in r.problems)
