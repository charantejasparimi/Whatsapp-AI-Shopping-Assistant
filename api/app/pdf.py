"""PDF downloads: stock list, orders list and the photo catalogue, in English or Telugu.

Rendered with WeasyPrint (HTML + CSS). The fonts are bundled in app/fonts so Telugu is
shaped correctly (Pango + HarfBuzz) wherever the server runs; Inter covers Latin and
Noto Sans Telugu covers Telugu in one font stack.
"""

import base64
from collections.abc import Callable
from datetime import date, datetime
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

from weasyprint import HTML

FONTS = Path(__file__).resolve().parent / "fonts"
SHOP_TZ = ZoneInfo("Asia/Kolkata")

LABELS: dict[str, dict[str, str]] = {
    "en": {
        "stock_list": "Stock list",
        "orders_open": "Open orders",
        "orders_all": "All orders",
        "catalogue": "Catalogue",
        "generated": "Made on",
        "page": "Page",
        "of": "of",
        "market_price": "market price",
        "not_entered": "Quantity not entered",
        "colour": "Colour",
        "total": "Total",
        "pieces": "pieces",
        "grand_total": "All stock",
        "models": "models",
        "not_set": "Not set",
        "no_stock": "No stock yet.",
        "no_orders": "No orders.",
        "num": "#",
        "customer": "Customer",
        "item": "Item",
        "type": "Type",
        "status": "Status",
        "due": "Due",
        "paid": "Paid",
        "balance": "Balance",
        "overdue": "Overdue",
        "totals": "Totals",
        "sizes": "Sizes",
        "ask_sizes": "Ask for sizes",
        "more_photos": "More photos",
        "continued": "continued",
        "no_photos": "Photos coming soon",
        "models_in": "{n} models",
        "model_in": "1 model",
        "price": "Price",
    },
    "te": {
        "stock_list": "స్టాక్ జాబితా",
        "orders_open": "జరుగుతున్న ఆర్డర్లు",
        "orders_all": "అన్ని ఆర్డర్లు",
        "catalogue": "కేటలాగ్",
        "generated": "తయారైన తేదీ",
        "page": "పేజీ",
        "of": "/",
        "market_price": "మార్కెట్ ధర",
        "not_entered": "పరిమాణం ఇవ్వలేదు",
        "colour": "రంగు",
        "total": "మొత్తం",
        "pieces": "ముక్కలు",
        "grand_total": "మొత్తం స్టాక్",
        "models": "మోడల్స్",
        "not_set": "ఇవ్వలేదు",
        "no_stock": "ఇంకా స్టాక్ లేదు.",
        "no_orders": "ఆర్డర్లు లేవు.",
        "num": "#",
        "customer": "కస్టమర్",
        "item": "వస్తువు",
        "type": "రకం",
        "status": "స్థితి",
        "due": "గడువు",
        "paid": "చెల్లించింది",
        "balance": "బాకీ",
        "overdue": "గడువు దాటింది",
        "totals": "మొత్తాలు",
        "sizes": "సైజులు",
        "ask_sizes": "సైజుల కోసం అడగండి",
        "more_photos": "మరిన్ని ఫోటోలు",
        "continued": "కొనసాగింపు",
        "no_photos": "ఫోటోలు త్వరలో",
        "models_in": "{n} మోడల్స్",
        "model_in": "1 మోడల్",
        "price": "ధర",
    },
}

MONTHS_TE = ["జనవరి", "ఫిబ్రవరి", "మార్చి", "ఏప్రిల్", "మే", "జూన్", "జులై", "ఆగస్టు", "సెప్టెంబర్", "అక్టోబర్", "నవంబర్", "డిసెంబర్"]
MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

INK = "#1C1B1A"
MUTED = "#6A665E"
LINE = "#E4E0D6"
STOCK = "#B04A00"
ORDERS = "#1F5FA8"
LOW_BG = "#FCEBCB"
LOW_FG = "#7A4300"
RED = "#8E2A21"
RED_BG = "#F8E4E1"


def _l(lang: str) -> dict[str, str]:
    return LABELS["te" if lang == "te" else "en"]


def _e(value: object) -> str:
    return escape("" if value is None else str(value))


# --- money and dates ------------------------------------------------------------------------
def _group_indian(digits: str) -> str:
    """'1240000' -> '12,40,000' (last three digits, then pairs)."""
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    pairs = []
    while len(head) > 2:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    if head:
        pairs.insert(0, head)
    return ",".join(pairs) + "," + tail


def rupees(amount: float | int | None) -> str:
    """Indian money: 1240000 -> '₹12,40,000', 650 -> '₹650', 12.5 -> '₹12.50'. Negative gets a minus."""
    if amount is None:
        return ""
    sign = "-" if amount < 0 else ""
    cents = round(abs(float(amount)) * 100)
    whole, paise = divmod(cents, 100)
    text = _group_indian(str(whole))
    if paise:
        text += f".{paise:02d}"
    return f"{sign}₹{text}"


def _day(d: date | None, lang: str) -> str:
    if d is None:
        return ""
    months = MONTHS_TE if lang == "te" else MONTHS_EN
    return f"{d.day} {months[d.month - 1]} {d.year}"


def _stamp(generated_at: datetime, lang: str) -> str:
    local = generated_at.astimezone(SHOP_TZ) if generated_at.tzinfo else generated_at.replace(tzinfo=SHOP_TZ)
    return f"{_day(local.date(), lang)}, {local:%H:%M}"


# --- shared page frame ------------------------------------------------------------------------
def _font_faces() -> str:
    faces = [
        ("Inter", "Inter_400Regular.ttf", 400),
        ("Inter", "Inter_600SemiBold.ttf", 600),
        ("Inter", "Inter_700Bold.ttf", 700),
        ("Noto Sans Telugu", "NotoSansTelugu_400Regular.ttf", 400),
        ("Noto Sans Telugu", "NotoSansTelugu_700Bold.ttf", 600),
        ("Noto Sans Telugu", "NotoSansTelugu_700Bold.ttf", 700),
    ]
    return "\n".join(
        f"@font-face {{ font-family: '{name}'; src: url('{(FONTS / file).as_uri()}'); font-weight: {weight}; }}"
        for name, file, weight in faces
    )


def _base_css(lang: str, accent: str, title: str, shop_name: str, stamp: str) -> str:
    l = _l(lang)
    left = f"{shop_name} · {title}" if shop_name else title
    # Page counters: "Page 1 of 3" / "పేజీ 1 / 3".
    counter = f'"{l["page"]} " counter(page) " {l["of"]} " counter(pages)'
    return f"""
{_font_faces()}
@page {{
  size: A4 portrait;
  margin: 18mm 14mm 16mm 14mm;
  @top-left {{ content: "{_css_str(left)}"; font: 600 8.5pt 'Inter', 'Noto Sans Telugu'; color: {MUTED}; }}
  @top-right {{ content: "{_css_str(l['generated'])} {_css_str(stamp)}"; font: 400 8.5pt 'Inter', 'Noto Sans Telugu'; color: {MUTED}; }}
  @bottom-center {{ content: {counter}; font: 400 8.5pt 'Inter', 'Noto Sans Telugu'; color: {MUTED}; }}
}}
html {{ font-family: 'Inter', 'Noto Sans Telugu', sans-serif; color: {INK}; font-size: 9.5pt; line-height: 1.4; }}
h1 {{ font-size: 20pt; margin: 0 0 2mm; color: {accent}; letter-spacing: -0.01em; }}
h2 {{ font-size: 12pt; margin: 6mm 0 2mm; color: {INK}; border-bottom: 1.5pt solid {accent}; padding-bottom: 1mm; }}
.muted {{ color: {MUTED}; }}
table {{ border-collapse: collapse; width: 100%; }}
th {{ text-align: left; font-weight: 700; font-size: 8.5pt; color: {MUTED}; border-bottom: 1pt solid {LINE}; padding: 1.5mm 2mm; }}
td {{ padding: 1.5mm 2mm; border-bottom: 0.5pt solid {LINE}; vertical-align: top; }}
td.num, th.num {{ text-align: right; white-space: nowrap; }}
.pill {{ display: inline-block; padding: 0.3mm 2mm; border-radius: 6pt; font-size: 8pt; font-weight: 700; }}
"""


def _css_str(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _pdf(html: str) -> bytes:
    return HTML(string=html, base_url=str(FONTS)).write_pdf()


def _doc(lang: str, css: str, body: str) -> str:
    return f'<!doctype html><html lang="{"te" if lang == "te" else "en"}"><head><meta charset="utf-8"><style>{css}</style></head><body>{body}</body></html>'


# --- stock list -------------------------------------------------------------------------------
def _size_key(label: str) -> tuple[int, int, str]:
    order = ["XXS", "XS", "S", "M", "L", "XL", "2XL", "3XL", "4XL", "5XL", "6XL"]
    if label in order:
        return (0, order.index(label), label)
    if label.isdigit():
        return (1, int(label), label)
    return (2, 0, label)


def render_stock_list(rows: list[dict], lang: str, shop_name: str, generated_at: datetime) -> bytes:
    l = _l(lang)
    title = l["stock_list"]
    css = _base_css(lang, STOCK, title, shop_name, _stamp(generated_at, lang)) + f"""
.model {{ margin: 0 0 4mm; page-break-inside: avoid; }}
.model-head {{ font-weight: 700; font-size: 10.5pt; margin-bottom: 1mm; }}
.model-head .meta {{ font-weight: 400; color: {MUTED}; font-size: 9pt; }}
td.low {{ background: {LOW_BG}; color: {LOW_FG}; font-weight: 700; }}
td.none {{ color: {MUTED}; font-style: italic; }}
.mtotal {{ font-size: 8.5pt; color: {MUTED}; text-align: right; margin-top: 0.5mm; }}
.grand {{ margin-top: 6mm; padding: 3mm 4mm; background: #FBE9DB; border-radius: 6pt; font-weight: 700; font-size: 11pt; color: {STOCK}; }}
"""
    # Group: category -> model (keeping first-seen order) -> colour -> size -> qty.
    categories: dict[str, dict[tuple, dict]] = {}
    for r in rows:
        cat = r.get("category") or l["not_set"]
        key = (r.get("brand"), r.get("code"), r.get("title"), r.get("fabric"), r.get("price"), r.get("audience"))
        model = categories.setdefault(cat, {}).setdefault(key, {"colours": {}, "sizes": set()})
        colour = model["colours"].setdefault(r.get("colour") or "", {})
        if r.get("size") is not None:
            colour[r["size"]] = (r.get("qty"), bool(r.get("low")))
            model["sizes"].add(r["size"])

    parts = [f"<h1>{_e(title)}</h1>"]
    if shop_name:
        parts.append(f'<div class="muted">{_e(shop_name)}</div>')
    grand_pieces = 0
    grand_models = 0
    if not rows:
        parts.append(f'<p class="muted">{_e(l["no_stock"])}</p>')
    for cat, models in categories.items():
        parts.append(f"<h2>{_e(cat)}</h2>")
        for (brand, code, mtitle, fabric, price, audience), m in models.items():
            grand_models += 1
            meta = [x for x in (brand, code, fabric, audience) if x]
            meta.append(rupees(price) if price is not None else l["market_price"])
            sizes = sorted(m["sizes"], key=_size_key)
            head = f'<div class="model-head">{_e(mtitle)} <span class="meta">· {" · ".join(_e(x) for x in meta)}</span></div>'
            total = 0
            if sizes:
                cells_head = "".join(f'<th class="num">{_e(s)}</th>' for s in sizes)
                body_rows = []
                for colour, by_size in m["colours"].items():
                    if not by_size:
                        body_rows.append(
                            f'<tr><td>{_e(colour)}</td><td class="none" colspan="{len(sizes) + 1}">{_e(l["not_entered"])}</td></tr>'
                        )
                        continue
                    cells = []
                    row_total = 0
                    for s in sizes:
                        if s in by_size:
                            qty, low = by_size[s]
                            qty = qty or 0
                            row_total += qty
                            cls = "num low" if low else "num"
                            cells.append(f'<td class="{cls}">{qty}</td>')
                        else:
                            cells.append('<td class="num muted">–</td>')
                    total += row_total
                    body_rows.append(f'<tr><td>{_e(colour)}</td>{"".join(cells)}<td class="num"><b>{row_total}</b></td></tr>')
                table = (
                    f'<table><thead><tr><th>{_e(l["colour"])}</th>{cells_head}<th class="num">{_e(l["total"])}</th></tr></thead>'
                    f'<tbody>{"".join(body_rows)}</tbody></table>'
                )
                footer = f'<div class="mtotal">{total} {_e(l["pieces"])}</div>'
            else:
                colours = ", ".join(_e(c) for c in m["colours"] if c)
                table = f'<div class="muted"><i>{_e(l["not_entered"])}</i>{" · " + colours if colours else ""}</div>'
                footer = ""
            grand_pieces += total
            parts.append(f'<div class="model">{head}{table}{footer}</div>')
    if rows:
        parts.append(
            f'<div class="grand">{_e(l["grand_total"])}: {grand_pieces} {_e(l["pieces"])} · {grand_models} {_e(l["models"])}</div>'
        )
    return _pdf(_doc(lang, css, "".join(parts)))


# --- orders list ------------------------------------------------------------------------------
def render_orders_list(
    rows: list[dict], lang: str, shop_name: str, generated_at: datetime, which: str = "open"
) -> bytes:
    l = _l(lang)
    title = l["orders_all"] if which == "all" else l["orders_open"]
    css = _base_css(lang, ORDERS, title, shop_name, _stamp(generated_at, lang)) + f"""
table {{ font-size: 8.8pt; }}
td.cust b {{ display: block; }}
td.cust span {{ color: {MUTED}; font-size: 8pt; }}
.overdue {{ color: {RED}; background: {RED_BG}; }}
.status {{ background: #E1ECF7; color: #174A85; }}
tr.totals td {{ font-weight: 700; border-top: 1.2pt solid {INK}; border-bottom: 0; }}
td.owed {{ color: {RED}; font-weight: 700; }}
"""
    parts = [f"<h1>{_e(title)}</h1>"]
    if shop_name:
        parts.append(f'<div class="muted">{_e(shop_name)}</div>')
    if not rows:
        parts.append(f'<p class="muted">{_e(l["no_orders"])}</p>')
        return _pdf(_doc(lang, css, "".join(parts)))

    head = "".join(
        f'<th class="{c}">{_e(l[k])}</th>'
        for k, c in [
            ("num", ""),
            ("customer", ""),
            ("item", ""),
            ("type", ""),
            ("status", ""),
            ("due", ""),
            ("total", "num"),
            ("paid", "num"),
            ("balance", "num"),
        ]
    )
    body = []
    t_total = t_paid = t_balance = 0.0
    for r in rows:
        t_total += r.get("total") or 0
        t_paid += r.get("paid") or 0
        t_balance += r.get("balance") or 0
        due = _day(r.get("due_date"), lang)
        if r.get("overdue") and due:
            due = f'<span class="pill overdue">{_e(due)}</span>'
        else:
            due = _e(due)
        phone = f"<span>{_e(r['phone'])}</span>" if r.get("phone") else ""
        balance = r.get("balance") or 0
        body.append(
            "<tr>"
            f"<td>{_e(r.get('id'))}</td>"
            f'<td class="cust"><b>{_e(r.get("customer"))}</b>{phone}</td>'
            f"<td>{_e(r.get('title'))}</td>"
            f"<td>{_e(r.get('type_label'))}</td>"
            f'<td><span class="pill status">{_e(r.get("status_label"))}</span></td>'
            f"<td>{due}</td>"
            f'<td class="num">{rupees(r.get("total"))}</td>'
            f'<td class="num">{rupees(r.get("paid") or 0)}</td>'
            f'<td class="num{" owed" if balance > 0 else ""}">{rupees(balance)}</td>'
            "</tr>"
        )
    body.append(
        f'<tr class="totals"><td colspan="6">{_e(l["totals"])} · {len(rows)}</td>'
        f'<td class="num">{rupees(t_total)}</td><td class="num">{rupees(t_paid)}</td><td class="num">{rupees(t_balance)}</td></tr>'
    )
    parts.append(f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>")
    return _pdf(_doc(lang, css, "".join(parts)))


# --- catalogue --------------------------------------------------------------------------------
def _img_mime(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def render_catalogue(
    models: list[dict], lang: str, shop_name: str, generated_at: datetime, fetch_photo: Callable[[str], bytes]
) -> bytes:
    return _pdf(catalogue_html(models, lang, shop_name, generated_at, fetch_photo))


def catalogue_html(
    models: list[dict], lang: str, shop_name: str, generated_at: datetime, fetch_photo: Callable[[str], bytes]
) -> str:
    """The catalogue as HTML (photos embedded as data URIs); render_catalogue turns it into a PDF."""
    l = _l(lang)
    stamp = _stamp(generated_at, lang)
    css = _base_css(lang, STOCK, l["catalogue"], shop_name, stamp) + f"""
@page :first {{ @top-left {{ content: none; }} @top-right {{ content: none; }} }}
/* When a model's colours spill onto another page, repeat its name at the top: "Joggers (continued)". */
@page {{ @top-center {{ content: string(model, first-except); font: 700 10pt 'Inter', 'Noto Sans Telugu'; color: {INK}; }} }}
.title {{ string-set: model content() " ({_css_str(l['continued'])})"; }}
.cover {{ page-break-after: always; height: 240mm; display: flex; flex-direction: column; justify-content: center; text-align: center; }}
.cover .shop {{ font-size: 30pt; font-weight: 700; color: {INK}; letter-spacing: -0.02em; }}
.cover .word {{ font-size: 18pt; font-weight: 700; color: {STOCK}; margin-top: 4mm; }}
.cover .bar {{ width: 40mm; height: 2.5pt; background: {STOCK}; margin: 8mm auto; border-radius: 2pt; }}
.cover .meta {{ color: {MUTED}; font-size: 11pt; }}
.model {{ page-break-before: always; }}
.model:first-of-type {{ page-break-before: auto; }}
.title {{ font-size: 22pt; font-weight: 700; letter-spacing: -0.01em; margin: 0; line-height: 1.2; }}
.title-other {{ font-size: 13pt; color: {MUTED}; margin-top: 1mm; }}
.line {{ margin-top: 2mm; color: {MUTED}; font-size: 10pt; }}
.price {{ display: inline-block; margin-top: 3mm; background: {STOCK}; color: #fff; font-weight: 700; font-size: 13pt; padding: 1.5mm 4mm; border-radius: 8pt; }}
.price.market {{ background: #FBE9DB; color: {STOCK}; font-size: 11pt; }}
.colour {{ margin-top: 6mm; page-break-inside: auto; }}
/* Keep a colour's heading and sizes on the same page as its first photos. */
.colour-head {{ display: flex; align-items: center; gap: 2.5mm; font-weight: 700; font-size: 12pt; border-bottom: 0.8pt solid {LINE}; padding-bottom: 1.5mm; break-after: avoid; page-break-after: avoid; }}
.dot {{ width: 4.5mm; height: 4.5mm; border-radius: 50%; border: 0.6pt solid rgba(0,0,0,0.25); display: inline-block; }}
.sizes {{ font-size: 9.5pt; color: {MUTED}; margin: 1.5mm 0 2.5mm; break-after: avoid; page-break-after: avoid; }}
.sizes b {{ color: {INK}; }}
.grid {{ display: flex; flex-wrap: wrap; gap: 4mm; }}
.photo {{ width: 85mm; page-break-inside: avoid; }}
.photo img {{ width: 85mm; max-height: 105mm; object-fit: contain; border-radius: 4pt; background: #F5F3EE; display: block; }}
.nophoto {{ color: {MUTED}; font-style: italic; font-size: 9.5pt; }}
"""
    count = l["model_in"] if len(models) == 1 else l["models_in"].format(n=len(models))
    parts = [
        '<section class="cover">'
        + (f'<div class="shop">{_e(shop_name)}</div>' if shop_name else "")
        + f'<div class="word">{_e(l["catalogue"])}</div><div class="bar"></div>'
        + f'<div class="meta">{_e(_day((generated_at.astimezone(SHOP_TZ) if generated_at.tzinfo else generated_at).date(), lang))} · {_e(count)}</div>'
        + "</section>"
    ]
    for m in models:
        line = [x for x in (m.get("brand"), m.get("code"), m.get("fabric"), m.get("category"), m.get("audience")) if x]
        price = m.get("price")
        price_html = (
            f'<div class="price">{rupees(price)}</div>'
            if price is not None
            else f'<div class="price market">{_e(l["market_price"])}</div>'
        )
        block = [
            '<section class="model">',
            f'<div class="title">{_e(m.get("title"))}</div>',
        ]
        if m.get("title_other"):
            block.append(f'<div class="title-other">{_e(m["title_other"])}</div>')
        if line:
            block.append(f'<div class="line">{" · ".join(_e(x) for x in line)}</div>')
        block.append(price_html)
        for c in m.get("colours", []):
            if c.get("untagged"):
                head = f'<div class="colour-head">{_e(l["more_photos"])}</div>'
            else:
                hexv = c.get("hex") or "#999999"
                if not (hexv.startswith("#") and len(hexv) in (4, 7)):
                    hexv = "#999999"
                head = f'<div class="colour-head"><span class="dot" style="background:{hexv}"></span>{_e(c.get("name"))}</div>'
            in_stock = [label for label, qty in c.get("sizes", []) if qty and qty > 0]
            sizes = (
                f'<div class="sizes">{_e(l["sizes"])}: <b>{" · ".join(_e(s) for s in sorted(in_stock, key=_size_key))}</b></div>'
                if in_stock
                else f'<div class="sizes">{_e(l["ask_sizes"])}</div>'
            )
            photos = []
            for key in c.get("photo_keys", []):
                try:
                    data = fetch_photo(key)
                except Exception:  # noqa: BLE001 - a missing photo shouldn't break the catalogue
                    continue
                if not data:
                    continue
                src = f"data:{_img_mime(data)};base64,{base64.b64encode(data).decode('ascii')}"
                photos.append(f'<div class="photo"><img src="{src}" alt=""></div>')
            grid = (
                f'<div class="grid">{"".join(photos)}</div>'
                if photos
                else f'<div class="nophoto">{_e(l["no_photos"])}</div>'
            )
            block.append(f'<div class="colour">{head}{sizes}{grid}</div>')
        block.append("</section>")
        parts.append("".join(block))
    return _doc(lang, css, "".join(parts))
