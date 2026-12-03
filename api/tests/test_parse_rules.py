"""The safety net after the AI: values not in the post are dropped, so missing stays empty."""

from app.ai_routes import clean_draft

POST = "PUMA\nNarrow fit joggers\nLoop knit\nL XL 2XL\nRate 650\nF 192"


def raw(**kw):
    base = {"brand": None, "code": None, "title_en": None, "fabric": None, "price": None,
            "market_price": False, "sizes": [], "colours": [], "min_order": None}
    return base | kw


def test_values_in_the_post_are_kept_and_marked_filled():
    d = clean_draft(raw(brand="PUMA", code="F-192", fabric="loop knit", price=650, sizes=["l", "xl", "XXL"], title_en="Narrow fit joggers"), POST)
    assert (d["brand"], d["code"], d["fabric"], d["price"]) == ("PUMA", "F-192", "loop knit", 650.0)
    assert d["sizes"] == ["L", "XL", "2XL"]
    assert d["filled"] == ["brand", "code", "fabric", "price", "title_en"]


def test_invented_values_are_dropped():
    d = clean_draft(raw(brand="Nike", code="S NO 9", fabric="Cotton", price=700, sizes=["S", "M", "L"]), POST)
    assert (d["brand"], d["code"], d["fabric"], d["price"]) == (None, None, None, None)
    assert d["sizes"] == ["L"]  # S and M are not in the post
    assert d["filled"] == []


def test_market_price_needs_the_words_and_no_price():
    assert clean_draft(raw(market_price=True), "Hoodie\nMarket price")["market_price"] is True
    assert clean_draft(raw(market_price=True), "Hoodie\nRate 300")["market_price"] is False


def test_unknown_colours_and_repeats_are_dropped():
    assert clean_draft(raw(colours=["navy", "rainbow", "navy", "black"]), "navy black")["colours"] == ["navy", "black"]


def test_size_ranges_in_the_post_count():
    d = clean_draft(raw(sizes=["M", "L", "XL", "XXL", "3XL"]), "Sizes M to XXL")
    assert d["sizes"] == ["M", "L", "XL", "2XL"]


def test_free_size_is_kept():
    assert clean_draft(raw(), "Unstitched, free size")["sizes"] == ["FREE SIZE"]
