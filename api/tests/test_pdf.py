"""PDF downloads render in English and Telugu (no database needed)."""

import base64
import io
from datetime import UTC, date, datetime

import pytest
from pypdf import PdfReader

from app.pdf import catalogue_html, render_catalogue, render_orders_list, render_stock_list, rupees

# A 60x80 green JPEG, made once with ffmpeg; no image library needed at test time.
TINY_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAgAAAQABAAD//gARTGF2YzU4LjEzNC4xMDAA/9sAQwAIBAQEBAQFBQUFBQUGBgYGBgYGBgYGBgYGBwcHCAgIBwcHBgYHBwgICAgJCQkICAgICQkKCgoMDAsLDg4OEREU/8QATAABAQAAAAAAAAAAAAAAAAAAAAYBAQEAAAAAAAAAAAAAAAAAAAAGEAEAAAAAAAAAAAAAAAAAAAAAEQEAAAAAAAAAAAAAAAAAAAAA/8AAEQgAUAA8AwEiAAIRAAMRAP/aAAwDAQACEQMRAD8AiwEqiQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAH/9k="
)
WHEN = datetime(2026, 12, 3, 9, 30, tzinfo=UTC)  # 15:00 in shop time

STOCK_ROWS = [
    {"category": "Tracks", "audience": "Men", "brand": "PUMA", "code": "F 192", "title": "Narrow fit joggers",
     "fabric": "Loop knit", "price": 650.0, "colour": "Grey", "size": "L", "qty": 6, "low": False},
    {"category": "Tracks", "audience": "Men", "brand": "PUMA", "code": "F 192", "title": "Narrow fit joggers",
     "fabric": "Loop knit", "price": 650.0, "colour": "Grey", "size": "2XL", "qty": 1, "low": True},
    {"category": "Tracks", "audience": "Men", "brand": "PUMA", "code": "F 192", "title": "Narrow fit joggers",
     "fabric": "Loop knit", "price": 650.0, "colour": "Navy", "size": None, "qty": None, "low": False},
    {"category": None, "audience": None, "brand": None, "code": None, "title": "Hoodie with print",
     "fabric": None, "price": None, "colour": "Tan", "size": None, "qty": None, "low": False},
]
STOCK_ROWS_TE = [
    {**r, "title": "నారో ఫిట్ జాగర్స్", "category": "ట్రాక్ ప్యాంట్లు", "colour": "బూడిద"} if r["title"].startswith("Narrow") else r
    for r in STOCK_ROWS
]

ORDER_ROWS = [
    {"id": 7, "type_label": "Tailoring", "customer": "Ravi Kumar", "phone": "9876543210", "title": "Wedding sherwani",
     "status_label": "Stitching", "due_date": date(2026, 12, 18), "total": 12000.0, "paid": 4000.0, "balance": 8000.0,
     "overdue": False, "created": date(2026, 12, 1)},
    {"id": 9, "type_label": "Printing", "customer": "Sri Sports Club", "phone": None, "title": "T-shirt printing",
     "status_label": "New", "due_date": date(2026, 11, 30), "total": None, "paid": 1600.0, "balance": -1600.0,
     "overdue": True, "created": date(2026, 11, 20)},
]
ORDER_ROWS_TE = [
    {**ORDER_ROWS[0], "type_label": "టైలరింగ్", "title": "పెళ్లి షేర్వానీ", "status_label": "కుట్టుపని"},
    {**ORDER_ROWS[1], "type_label": "ప్రింటింగ్", "status_label": "కొత్త"},
]

CATALOGUE = [
    {"id": 1, "title": "Narrow fit joggers", "title_other": "నారో ఫిట్ జాగర్స్", "brand": "PUMA", "code": "F 192",
     "category": "Tracks", "audience": "Men", "fabric": "Loop knit", "price": 650.0,
     "colours": [
         {"name": "Grey", "hex": "#BDBDBD", "untagged": False, "sizes": [("L", 6), ("XL", 0), ("2XL", 1)], "photo_keys": ["a", "b"]},
         {"name": "No colour", "hex": "#D8D3C7", "untagged": True, "sizes": [], "photo_keys": ["c"]},
     ]},
    {"id": 2, "title": "Hoodie with print", "title_other": None, "brand": None, "code": None, "category": None,
     "audience": None, "fabric": None, "price": None,
     "colours": [{"name": "Tan", "hex": "#A35A17", "untagged": False, "sizes": [], "photo_keys": []}]},
]


def fetch(key: str) -> bytes:
    if key == "missing":
        raise FileNotFoundError(key)
    return TINY_JPEG


def text_of(pdf: bytes) -> str:
    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf)).pages)


def font_names(pdf: bytes) -> set[str]:
    names: set[str] = set()
    for page in PdfReader(io.BytesIO(pdf)).pages:
        fonts = page.get("/Resources", {}).get("/Font", {})
        for ref in fonts.values():
            names.add(str(ref.get_object().get("/BaseFont", "")))
    return names


def has_telugu(pdf: bytes) -> bool:
    # pypdf can't reliably turn shaped Telugu glyphs (conjuncts, vowel signs) back into text, so check
    # that the Telugu font was embedded and used. WeasyPrint names it e.g. "/ABCDEF+Noto-Sans-Telugu".
    return any("Noto-Sans-Telugu" in n for n in font_names(pdf))


def image_count(html: str) -> int:
    # Counted in the HTML: WeasyPrint stores identical images once and draws them inside nested
    # XObjects, so the PDF itself can't tell us how many photos were placed.
    return html.count('<div class="photo"><img src="data:image/jpeg;base64,')


@pytest.mark.parametrize(
    ("amount", "expected"),
    [(1240000, "₹12,40,000"), (650, "₹650"), (12.5, "₹12.50"), (124000, "₹1,24,000"), (0, "₹0"), (-1600, "-₹1,600"), (999, "₹999"), (1000, "₹1,000")],
)
def test_rupees_use_indian_grouping(amount, expected):
    assert rupees(amount) == expected


def test_stock_list_english():
    pdf = render_stock_list(STOCK_ROWS, "en", "Sri Textiles", WHEN)
    assert pdf.startswith(b"%PDF")
    text = text_of(pdf)
    for s in ("Stock list", "Narrow fit joggers", "PUMA", "₹650", "market price", "Quantity not entered", "Page 1 of 1", "Sri Textiles", "3 Dec 2026, 15:00"):
        assert s in text, s
    assert "All stock: 7 pieces · 2 models" in text


def test_stock_list_telugu_embeds_telugu_font():
    pdf = render_stock_list(STOCK_ROWS_TE, "te", "", WHEN)
    assert pdf.startswith(b"%PDF")
    assert has_telugu(pdf)
    assert "PUMA" in text_of(pdf)


def test_orders_list_english_totals_and_overdue():
    pdf = render_orders_list(ORDER_ROWS, "en", "Sri Textiles", WHEN, "open")
    text = text_of(pdf)
    assert pdf.startswith(b"%PDF")
    for s in ("Open orders", "Ravi Kumar", "9876543210", "Wedding sherwani", "₹12,000", "₹8,000", "-₹1,600", "Totals · 2", "30 Nov 2026"):
        assert s in text, s
    assert "₹5,600" in text  # paid total 4000 + 1600


def test_orders_list_all_and_empty():
    assert "All orders" in text_of(render_orders_list(ORDER_ROWS, "en", "", WHEN, "all"))
    assert "No orders." in text_of(render_orders_list([], "en", "", WHEN))


def test_orders_list_telugu():
    pdf = render_orders_list(ORDER_ROWS_TE, "te", "", WHEN, "open")
    assert pdf.startswith(b"%PDF") and has_telugu(pdf)
    assert "Ravi Kumar" in text_of(pdf)


def test_catalogue_with_photos_and_without():
    pdf = render_catalogue(CATALOGUE, "en", "Sri Textiles", WHEN, fetch)
    assert pdf.startswith(b"%PDF")
    reader = PdfReader(io.BytesIO(pdf))
    assert len(reader.pages) >= 3  # cover, then each model starts on a new page
    text = text_of(pdf)
    for s in ("Catalogue", "2 models", "Narrow fit joggers", "₹650", "Sizes: L · 2XL", "More photos", "Hoodie with print",
              "market price", "Ask for sizes", "Photos coming soon"):
        assert s in text, s
    assert image_count(catalogue_html(CATALOGUE, "en", "Sri Textiles", WHEN, fetch)) == 3  # two Grey + one untagged
    assert any(ref.get_object().get("/Subtype") == "/Image"
               for p in reader.pages for ref in p.get("/Resources", {}).get("/XObject", {}).values())
    assert has_telugu(pdf)  # title_other is Telugu


def test_catalogue_skips_missing_photos_and_telugu_labels():
    models = [{**CATALOGUE[0], "colours": [{**CATALOGUE[0]["colours"][0], "photo_keys": ["missing", "a"]}]}]
    assert image_count(catalogue_html(models, "te", "", WHEN, fetch)) == 1
    pdf = render_catalogue(models, "te", "", WHEN, fetch)
    assert pdf.startswith(b"%PDF") and has_telugu(pdf)


def test_text_is_escaped():
    rows = [{**STOCK_ROWS[0], "title": "<b>Bold</b> & co"}]
    assert "<b>Bold</b> & co" in text_of(render_stock_list(rows, "en", "", WHEN))
