"""Excel and ZIP downloads. (PDFs are made in app/pdf.py.)"""

import io
import zipfile
from collections.abc import Callable
from datetime import datetime
from typing import IO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

RUPEES = '"₹"#,##0.##'
HEADER_FONT = Font(bold=True)
HEADER_FILL = PatternFill("solid", fgColor="EDE9DF")
LOW_FILL = PatternFill("solid", fgColor="FCEBCB")
OVERDUE_FILL = PatternFill("solid", fgColor="F8E4E1")

STOCK_HEADERS = {
    "en": ["Clothing type", "Who for", "Brand", "Code", "Model", "Fabric", "Price", "Colour", "Size", "Pieces", "Note"],
    "te": ["బట్ట రకం", "ఎవరికి", "బ్రాండ్", "కోడ్", "మోడల్", "ఫాబ్రిక్", "ధర", "రంగు", "సైజు", "ముక్కలు", "గమనిక"],
}
STOCK_NOTES = {
    "en": {"uncounted": "Quantity not entered", "low": "Low stock", "market": "Market price"},
    "te": {"uncounted": "పరిమాణం ఇవ్వలేదు", "low": "తక్కువ స్టాక్", "market": "మార్కెట్ ధర"},
}
SUMMARY = {
    "en": {"sheet": "Summary", "headers": ["Clothing type", "Models", "Pieces"], "none": "Not set", "total": "Total"},
    "te": {"sheet": "సారాంశం", "headers": ["బట్ట రకం", "మోడల్స్", "ముక్కలు"], "none": "ఇవ్వలేదు", "total": "మొత్తం"},
}
STOCK_SHEET = {"en": "Stock", "te": "స్టాక్"}
ORDER_HEADERS = {
    "en": ["Order", "Type", "Customer", "Phone", "Item", "Status", "Due", "Total", "Paid", "Balance", "Note", "Created"],
    "te": ["ఆర్డర్", "రకం", "కస్టమర్", "ఫోన్", "వస్తువు", "దశ", "గడువు", "మొత్తం", "చెల్లించింది", "బాకీ", "గమనిక", "నమోదు"],
}
ORDER_NOTES = {"en": {"overdue": "Overdue"}, "te": {"overdue": "గడువు దాటింది"}}
ORDERS_SHEET = {"en": "Orders", "te": "ఆర్డర్లు"}


def _header(ws, headers: list[str]) -> None:
    ws.append(headers)
    for cell in ws[1]:
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(vertical="center")
    ws.freeze_panes = "A2"


def _widths(ws, minimum: int = 8, maximum: int = 40) -> None:
    for i, column in enumerate(ws.columns, start=1):
        longest = max((len(str(c.value)) for c in column if c.value is not None), default=0)
        ws.column_dimensions[get_column_letter(i)].width = max(minimum, min(maximum, longest + 2))


def _save(wb: Workbook) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_stock_xlsx(rows: list[dict], lang: str, shop_name: str = "", generated_at: datetime | None = None) -> bytes:
    notes = STOCK_NOTES[lang]
    wb = Workbook()
    ws = wb.active
    ws.title = STOCK_SHEET[lang]
    _header(ws, STOCK_HEADERS[lang])
    for r in rows:
        note = notes["uncounted"] if r["qty"] is None else notes["low"] if r["low"] else ""
        if r["price"] is None:
            note = f"{note}; {notes['market']}" if note else notes["market"]
        ws.append(
            [r["category"], r["audience"], r["brand"], r["code"], r["title"], r["fabric"], r["price"],
             r["colour"], r["size"], r["qty"], note]
        )
        row = ws.max_row
        ws.cell(row, 7).number_format = RUPEES
        if r["low"]:
            for cell in ws[row]:
                cell.fill = LOW_FILL
    ws.auto_filter.ref = ws.dimensions
    _widths(ws)

    # Pieces per clothing type.
    s = SUMMARY[lang]
    sm = wb.create_sheet(s["sheet"])
    _header(sm, s["headers"])
    by_cat: dict[str, tuple[set, int]] = {}
    for r in rows:
        key = r["category"] or s["none"]
        models, pieces = by_cat.get(key, (set(), 0))
        models.add((r["brand"], r["code"], r["title"]))
        by_cat[key] = (models, pieces + (r["qty"] or 0))
    for name, (models, pieces) in sorted(by_cat.items(), key=lambda kv: -kv[1][1]):
        sm.append([name, len(models), pieces])
    sm.append([s["total"], sum(len(m) for m, _ in by_cat.values()), sum(p for _, p in by_cat.values())])
    for cell in sm[sm.max_row]:
        cell.font = HEADER_FONT
    if shop_name or generated_at:
        sm.append([])
        sm.append([" · ".join(x for x in (shop_name, generated_at.strftime("%d %b %Y %H:%M") if generated_at else "") if x)])
    _widths(sm)
    return _save(wb)


def build_orders_xlsx(rows: list[dict], lang: str, shop_name: str = "", generated_at: datetime | None = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = ORDERS_SHEET[lang]
    _header(ws, ORDER_HEADERS[lang])
    for r in rows:
        ws.append(
            [r["id"], r["type_label"], r["customer"], r["phone"], r["title"], r["status_label"], r["due_date"],
             r["total"], r["paid"], r["balance"], ORDER_NOTES[lang]["overdue"] if r["overdue"] else "", r["created"]]
        )
        row = ws.max_row
        for col in (8, 9, 10):
            ws.cell(row, col).number_format = RUPEES
        for col in (7, 12):
            ws.cell(row, col).number_format = "DD MMM YYYY"
        if r["overdue"]:
            for cell in ws[row]:
                cell.fill = OVERDUE_FILL
    ws.auto_filter.ref = ws.dimensions
    _widths(ws)
    for col in ("G", "L"):
        ws.column_dimensions[col].width = 13
    return _save(wb)


def build_zip(items: list[tuple[str, str]], fetch: Callable[[str], bytes], out: IO[bytes]) -> int:
    """Write the photos into `out` (a file opened for writing). JPEGs are stored, not recompressed.

    A photo whose file is missing from the bucket is skipped rather than failing the whole ZIP.
    Returns how many photos were written.
    """
    written = 0
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_STORED) as zf:
        for path, key in items:
            try:
                data = fetch(key)
            except Exception as exc:  # noqa: BLE001
                if "NoSuchKey" in type(exc).__name__ or "NoSuchKey" in str(exc) or "404" in str(exc):
                    continue
                raise
            zf.writestr(path, data)
            written += 1
    return written
