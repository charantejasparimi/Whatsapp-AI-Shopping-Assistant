"""Data for downloads: plain rows the Excel, PDF and ZIP builders can use as they are.

Each loader is one or two SQL round trips. Archived models and orders, removed photos and
removed payments are left out. `lang` picks Telugu names where they exist, else English.
"""

import re
import unicodedata
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.palette import COLOUR_INFO, UNTAGGED, size_sort

SHOP_TZ = ZoneInfo("Asia/Kolkata")

STATUS_LABELS = {
    "en": {
        "new": "New",
        "measuring": "Measuring",
        "stitching": "Stitching",
        "design": "Design",
        "printing": "Printing",
        "ready": "Ready",
        "delivered": "Delivered",
    },
    "te": {
        "new": "కొత్త",
        "measuring": "కొలతలు",
        "stitching": "కుట్టుపని",
        "design": "డిజైన్",
        "printing": "ప్రింటింగ్",
        "ready": "సిద్ధం",
        "delivered": "ఇచ్చేశాం",
    },
}
TYPE_LABELS = {
    "en": {"tailoring": "Tailoring", "printing": "Printing"},
    "te": {"tailoring": "టైలరింగ్", "printing": "ప్రింటింగ్"},
}


def shop_today() -> date:
    return datetime.now(SHOP_TZ).date()


def _pick(lang: str, en: str | None, te: str | None) -> str:
    if lang == "te" and te:
        return te
    return en or ""


def colour_name(key: str, lang: str) -> str:
    en, te, _ = COLOUR_INFO.get(key, (key, key, "#999999"))
    return te if lang == "te" else en


def colour_hex(key: str) -> str:
    return COLOUR_INFO.get(key, (key, key, "#999999"))[2]


def _f(v) -> float | None:
    return None if v is None else float(v)


# --- stock list ------------------------------------------------------------------------------
STOCK_SQL = text(
    """
    SELECT m.id, m.title_en, m.title_te, m.code, m.fabric, m.price, m.low_stock_threshold,
           b.name_en AS brand_en, b.name_te AS brand_te,
           cat.name_en AS cat_en, cat.name_te AS cat_te, cat.sort AS cat_sort,
           aud.name_en AS aud_en, aud.name_te AS aud_te,
           c.id AS colour_id, c.key AS colour_key, c.sort AS colour_sort,
           cs.size_label, cs.qty,
           (SELECT count(*) FROM photos p WHERE p.colour_id = c.id AND p.deleted_at IS NULL) AS photo_count
    FROM models m
    LEFT JOIN brands b ON b.id = m.brand_id
    LEFT JOIN stock_options cat ON cat.id = m.category_id
    LEFT JOIN stock_options aud ON aud.id = m.audience_id
    LEFT JOIN colours c ON c.model_id = m.id
    LEFT JOIN colour_sizes cs ON cs.colour_id = c.id
    WHERE m.archived_at IS NULL
    """
)


async def load_stock_rows(db: AsyncSession, lang: str) -> list[dict]:
    rows = (await db.execute(STOCK_SQL)).mappings().all()
    # A "No colour" group with no photos and no sizes is an empty leftover: leave it out.
    out: list[tuple[tuple, dict]] = []
    for r in rows:
        if r["colour_key"] == UNTAGGED and r["size_label"] is None and not r["photo_count"]:
            continue
        category = _pick(lang, r["cat_en"], r["cat_te"])
        brand = _pick(lang, r["brand_en"], r["brand_te"])
        title = _pick(lang, r["title_en"], r["title_te"])
        qty = r["qty"]
        row = {
            "category": category,
            "audience": _pick(lang, r["aud_en"], r["aud_te"]),
            "brand": brand,
            "code": r["code"] or "",
            "title": title,
            "fabric": r["fabric"] or "",
            "price": _f(r["price"]),
            "colour": colour_name(r["colour_key"], lang) if r["colour_key"] else "",
            "size": r["size_label"],
            "qty": qty,
            "low": qty is not None and qty <= r["low_stock_threshold"],
        }
        key = (
            category == "",  # unclassified last
            r["cat_sort"] if r["cat_sort"] is not None else 0,
            category.lower(),
            brand.lower(),
            title.lower(),
            r["id"],
            -1 if r["colour_key"] == UNTAGGED else (r["colour_sort"] if r["colour_sort"] is not None else 0),
            r["colour_id"] or 0,
            size_sort(r["size_label"]) if r["size_label"] else -1,
            r["size_label"] or "",
        )
        out.append((key, row))
    out.sort(key=lambda kv: kv[0])
    return [row for _, row in out]


# --- orders list -----------------------------------------------------------------------------
ORDERS_SQL = text(
    """
    SELECT o.id, o.type, o.title, o.status, o.due_date, o.total, o.created_at,
           cu.name AS customer, cu.phone,
           coalesce((SELECT sum(p.amount) FROM order_payments p
                     WHERE p.order_id = o.id AND p.removed_at IS NULL), 0) AS paid
    FROM orders o
    JOIN customers cu ON cu.id = o.customer_id
    WHERE o.archived_at IS NULL AND (:all OR o.status <> 'delivered')
    """
)


async def load_order_rows(db: AsyncSession, lang: str, which: str = "open") -> list[dict]:
    today = shop_today()
    rows = (await db.execute(ORDERS_SQL, {"all": which == "all"})).mappings().all()
    labels, types = STATUS_LABELS[lang], TYPE_LABELS[lang]
    out = []
    for r in rows:
        total = _f(r["total"])
        paid = float(r["paid"])
        due = r["due_date"]
        out.append(
            {
                "id": r["id"],
                "type_label": types[r["type"]],
                "customer": r["customer"],
                "phone": r["phone"] or "",
                "title": r["title"],
                "status_label": labels[r["status"]],
                "due_date": due,
                "total": total,
                "paid": paid,
                "balance": (total or 0.0) - paid,
                "overdue": due is not None and due < today and r["status"] != "delivered",
                "created": r["created_at"].astimezone(SHOP_TZ).date(),
            }
        )
    out.sort(key=lambda o: (not o["overdue"], o["due_date"] is None, o["due_date"] or date.max, o["id"]))
    return out


# --- catalogue -------------------------------------------------------------------------------
CATALOGUE_MODELS_SQL = text(
    """
    SELECT m.id, m.title_en, m.title_te, m.code, m.fabric, m.price,
           b.name_en AS brand_en, b.name_te AS brand_te,
           cat.name_en AS cat_en, cat.name_te AS cat_te, cat.sort AS cat_sort,
           aud.name_en AS aud_en, aud.name_te AS aud_te
    FROM models m
    LEFT JOIN brands b ON b.id = m.brand_id
    LEFT JOIN stock_options cat ON cat.id = m.category_id
    LEFT JOIN stock_options aud ON aud.id = m.audience_id
    WHERE m.archived_at IS NULL AND (CAST(:model_id AS integer) IS NULL OR m.id = :model_id)
    """
)
CATALOGUE_COLOURS_SQL = text(
    """
    SELECT c.model_id, c.id, c.key, c.sort,
           coalesce((SELECT json_agg(json_build_array(cs.size_label, cs.qty) ORDER BY cs.sort, cs.size_label)
                     FROM colour_sizes cs WHERE cs.colour_id = c.id), '[]'::json) AS sizes,
           coalesce((SELECT array_agg(p.object_key ORDER BY p.sort, p.id)
                     FROM photos p WHERE p.colour_id = c.id AND p.deleted_at IS NULL), '{}') AS photo_keys
    FROM colours c
    JOIN models m ON m.id = c.model_id
    WHERE m.archived_at IS NULL AND (CAST(:model_id AS integer) IS NULL OR m.id = :model_id)
    """
)


async def load_catalogue(db: AsyncSession, lang: str, model_id: int | None = None) -> list[dict]:
    params = {"model_id": model_id}
    models = (await db.execute(CATALOGUE_MODELS_SQL, params)).mappings().all()
    colours = (await db.execute(CATALOGUE_COLOURS_SQL, params)).mappings().all()
    other = "en" if lang == "te" else "te"
    by_model: dict[int, list] = {}
    for c in colours:
        sizes = sorted(((s[0], s[1]) for s in c["sizes"]), key=lambda s: size_sort(s[0]))
        keys = list(c["photo_keys"] or [])
        if c["key"] == UNTAGGED and not sizes and not keys:
            continue
        by_model.setdefault(c["model_id"], []).append(
            (
                -1 if c["key"] == UNTAGGED else c["sort"],
                c["id"],
                {
                    "name": colour_name(c["key"], lang),
                    "hex": colour_hex(c["key"]),
                    "untagged": c["key"] == UNTAGGED,
                    "sizes": sizes,
                    "photo_keys": keys[:4],
                },
            )
        )
    out = []
    for m in models:
        title = _pick(lang, m["title_en"], m["title_te"])
        title_other = m["title_te"] if other == "te" else m["title_en"]
        category = _pick(lang, m["cat_en"], m["cat_te"])
        brand = _pick(lang, m["brand_en"], m["brand_te"])
        out.append(
            (
                (category == "", m["cat_sort"] or 0, category.lower(), brand.lower(), title.lower(), m["id"]),
                {
                    "id": m["id"],
                    "title": title,
                    "title_other": title_other if title_other and title_other != title else None,
                    "brand": brand,
                    "code": m["code"] or "",
                    "category": category,
                    "audience": _pick(lang, m["aud_en"], m["aud_te"]),
                    "fabric": m["fabric"] or "",
                    "price": _f(m["price"]),
                    "colours": [c for *_, c in sorted(by_model.get(m["id"], []), key=lambda t: (t[0], t[1]))],
                },
            )
        )
    out.sort(key=lambda kv: kv[0])
    return [m for _, m in out]


# --- photos ZIP ------------------------------------------------------------------------------
def safe_part(value: str | None, fallback: str) -> str:
    """A folder/file name that works everywhere: ASCII letters, digits, spaces, - _ ( ) . only."""
    if not value:
        return fallback
    v = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    v = re.sub(r"[^A-Za-z0-9 ()._-]+", " ", v)
    v = re.sub(r"\s+", " ", v).strip(" .")
    return v[:60] or fallback


def slug(value: str | None, fallback: str = "item") -> str:
    v = safe_part(value, fallback).lower()
    v = re.sub(r"[^a-z0-9]+", "-", v).strip("-")
    return v[:40] or fallback


PHOTOS_SQL = text(
    """
    SELECT m.id AS model_id, m.title_en, m.code, b.name_en AS brand_en,
           c.key AS colour_key, c.sort AS colour_sort, p.object_key, p.sort, p.id
    FROM photos p
    JOIN colours c ON c.id = p.colour_id
    JOIN models m ON m.id = c.model_id
    LEFT JOIN brands b ON b.id = m.brand_id
    WHERE p.deleted_at IS NULL AND m.archived_at IS NULL
      AND (CAST(:model_id AS integer) IS NULL OR m.id = :model_id)
    ORDER BY lower(coalesce(b.name_en, '')), lower(m.title_en), m.id,
             CASE WHEN c.key = 'untagged' THEN -1 ELSE c.sort END, c.id, p.sort, p.id
    """
)


async def iter_photos(db: AsyncSession, model_id: int | None = None) -> list[tuple[str, str]]:
    """(path inside the ZIP, bucket key): Brand/Model (code)/Colour/photo-1.jpg, English names only."""
    rows = (await db.execute(PHOTOS_SQL, {"model_id": model_id})).mappings().all()
    out: list[tuple[str, str]] = []
    model_folders: dict[int, str] = {}
    used_model_folders: set[str] = set()
    counters: dict[str, int] = {}
    for r in rows:
        brand = safe_part(r["brand_en"], "No brand")
        if r["model_id"] not in model_folders:
            name = safe_part(r["title_en"], "Model")
            if r["code"]:
                name = f"{name} ({safe_part(r['code'], '')})".replace(" ()", "")
            folder = f"{brand}/{name}"
            if folder in used_model_folders:  # two models with the same name and code
                folder = f"{folder} #{r['model_id']}"
            used_model_folders.add(folder)
            model_folders[r["model_id"]] = folder
        colour = safe_part(COLOUR_INFO.get(r["colour_key"], (r["colour_key"],))[0], "No colour")
        base = f"{model_folders[r['model_id']]}/{colour}"
        counters[base] = counters.get(base, 0) + 1
        out.append((f"{base}/photo-{counters[base]}.jpg", r["object_key"]))
    return out
