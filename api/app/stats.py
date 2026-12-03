"""Statistics for the Order statistics screen and the stock overview.

Dates are shop time (Asia/Kolkata). Archived orders and removed payments never count.
Each endpoint is one SQL statement that builds the whole answer as JSON, because every
round trip to Neon is slow from a laptop in India.
"""

import json
import re
from datetime import date, datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import text

from app.db import Db

router = APIRouter(prefix="/stats", tags=["stats"])

SHOP_TZ = ZoneInfo("Asia/Kolkata")
_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
IN_WORK = ("measuring", "stitching", "design", "printing")


def shop_today() -> date:
    return datetime.now(SHOP_TZ).date()


def month_bounds(month: str) -> tuple[date, date]:
    """First day of the month and first day of the next month, as shop-local dates."""
    m = _MONTH.match(month)
    if not m:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "month must look like 2026-12")
    y, mo = int(m.group(1)), int(m.group(2))
    start = date(y, mo, 1)
    end = date(y + 1, 1, 1) if mo == 12 else date(y, mo + 1, 1)
    return start, end


# "local(x)" = the timestamp as a wall-clock time in the shop, so it compares with local dates.
ORDERS_SQL = text(
    """
    WITH live AS (
        SELECT o.*, (o.created_at AT TIME ZONE 'Asia/Kolkata') AS created_local
        FROM orders o WHERE o.archived_at IS NULL
    ),
    pay AS (
        SELECT p.order_id, p.amount, (p.paid_at AT TIME ZONE 'Asia/Kolkata') AS paid_local
        FROM order_payments p JOIN live o ON o.id = p.order_id
        WHERE p.removed_at IS NULL
    ),
    bal AS (
        SELECT o.id, coalesce(o.total, 0) - coalesce(sum(p.amount), 0) AS balance
        FROM live o LEFT JOIN pay p ON p.order_id = o.id
        GROUP BY o.id, o.total
    ),
    months AS (
        SELECT to_char(created_local, 'YYYY-MM') AS m FROM live
        UNION SELECT to_char(paid_local, 'YYYY-MM') FROM pay
        UNION SELECT :this_month
    ),
    in_month AS (
        SELECT * FROM live WHERE created_local >= :start AND created_local < :end
    ),
    delivered AS (
        SELECT count(DISTINCT h.order_id) AS n
        FROM order_status_history h JOIN live o ON o.id = h.order_id
        WHERE h.status = 'delivered'
          AND (h.at AT TIME ZONE 'Asia/Kolkata') >= :start
          AND (h.at AT TIME ZONE 'Asia/Kolkata') < :end
    ),
    due AS (
        SELECT o.id, o.type, o.title, c.name AS customer_name, o.due_date, b.balance,
               (o.due_date < :today) AS overdue
        FROM live o JOIN customers c ON c.id = o.customer_id JOIN bal b ON b.id = o.id
        WHERE o.status <> 'delivered' AND o.due_date IS NOT NULL AND o.due_date <= :due_end
        ORDER BY o.due_date, o.id
        LIMIT 10
    )
    SELECT json_build_object(
        'months', (SELECT json_agg(m ORDER BY m DESC) FROM months),
        'collect_amount', (SELECT coalesce(sum(b.balance), 0) FROM bal b JOIN live o ON o.id = b.id
                           WHERE o.status <> 'delivered' AND b.balance > 0),
        'collect_orders', (SELECT count(*) FROM bal b JOIN live o ON o.id = b.id
                           WHERE o.status <> 'delivered' AND b.balance > 0),
        'orders_created', (SELECT count(*) FROM in_month),
        'order_value', (SELECT coalesce(sum(total), 0) FROM in_month),
        'received', (SELECT coalesce(sum(amount), 0) FROM pay WHERE paid_local >= :start AND paid_local < :end),
        'new', (SELECT count(*) FROM live WHERE status = 'new'),
        'in_work', (SELECT count(*) FROM live WHERE status = ANY(:in_work)),
        'ready', (SELECT count(*) FROM live WHERE status = 'ready'),
        'delivered', (SELECT n FROM delivered),
        'by_type', (SELECT json_object_agg(type, json_build_object('orders', n, 'value', v))
                    FROM (SELECT type, count(*) AS n, coalesce(sum(total), 0) AS v FROM in_month GROUP BY type) t),
        'due_soon', (SELECT coalesce(json_agg(due ORDER BY due_date, id), '[]'::json) FROM due)
    ) AS out
    """
)

STOCK_SQL = text(
    """
    WITH m AS (SELECT * FROM models WHERE archived_at IS NULL),
    sz AS (
        SELECT m.id AS model_id, m.price, m.low_stock_threshold, c.key AS colour_key, cs.size_label, cs.qty, cs.sort
        FROM m JOIN colours c ON c.model_id = m.id JOIN colour_sizes cs ON cs.colour_id = c.id
    ),
    cat AS (
        SELECT m.category_id, count(*) AS models,
               coalesce(sum((SELECT sum(qty) FROM sz WHERE sz.model_id = m.id)), 0) AS pieces
        FROM m GROUP BY m.category_id
    ),
    low AS (
        SELECT sz.model_id, m.title_en, m.title_te, sz.colour_key, sz.size_label, sz.qty
        FROM sz JOIN m ON m.id = sz.model_id
        WHERE sz.qty <= sz.low_stock_threshold
        ORDER BY sz.qty, m.title_en, sz.model_id, sz.colour_key, sz.sort
        LIMIT 20
    )
    SELECT json_build_object(
        'models', (SELECT count(*) FROM m),
        'pieces', (SELECT coalesce(sum(qty), 0) FROM sz),
        'uncounted_models', (SELECT count(*) FROM m WHERE NOT EXISTS (SELECT 1 FROM sz WHERE sz.model_id = m.id)),
        'low_models', (SELECT count(DISTINCT model_id) FROM sz WHERE qty <= low_stock_threshold),
        'stock_value', (SELECT coalesce(sum(qty * price), 0) FROM sz WHERE price IS NOT NULL),
        'unpriced_pieces', (SELECT coalesce(sum(qty), 0) FROM sz WHERE price IS NULL),
        'by_category', (SELECT coalesce(json_agg(json_build_object(
                            'category_id', cat.category_id, 'name_en', o.name_en, 'name_te', o.name_te,
                            'models', cat.models, 'pieces', cat.pieces)
                          ORDER BY cat.pieces DESC, cat.models DESC, o.name_en NULLS LAST), '[]'::json)
                        FROM cat LEFT JOIN stock_options o ON o.id = cat.category_id),
        'low', (SELECT coalesce(json_agg(low), '[]'::json) FROM low)
    ) AS out
    """
)


def _num(v) -> float | int:
    """JSON numerics from Postgres arrive as int or float; money keeps cents."""
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


@router.get("/orders")
async def order_stats(db: Db, month: Annotated[str | None, Query(max_length=7)] = None):
    today = shop_today()
    this_month = f"{today:%Y-%m}"
    month = month or this_month
    start, end = month_bounds(month)
    row = (
        await db.execute(
            ORDERS_SQL,
            {
                "start": datetime.combine(start, datetime.min.time()),
                "end": datetime.combine(end, datetime.min.time()),
                "this_month": this_month,
                "today": today,
                "due_end": today + timedelta(days=7),
                "in_work": list(IN_WORK),
            },
        )
    ).one()
    d = row.out if isinstance(row.out, dict) else json.loads(row.out)
    by_type = d.get("by_type") or {}
    return {
        "month": month,
        "months": d["months"],
        "to_collect": {"amount": _num(d["collect_amount"]), "orders": d["collect_orders"]},
        "orders_created": d["orders_created"],
        "order_value": _num(d["order_value"]),
        "received": _num(d["received"]),
        "by_status": {"new": d["new"], "in_work": d["in_work"], "ready": d["ready"], "delivered": d["delivered"]},
        "by_type": [
            {"type": t, "orders": by_type.get(t, {}).get("orders", 0), "value": _num(by_type.get(t, {}).get("value", 0))}
            for t in ("tailoring", "printing")
        ],
        "due_soon": [
            {
                "id": x["id"],
                "type": x["type"],
                "title": x["title"],
                "customer_name": x["customer_name"],
                "due_date": x["due_date"],
                "balance": _num(x["balance"]),
                "overdue": bool(x["overdue"]),
            }
            for x in d["due_soon"]
        ],
    }


@router.get("/stock")
async def stock_stats(db: Db):
    row = (await db.execute(STOCK_SQL)).one()
    d = row.out if isinstance(row.out, dict) else json.loads(row.out)
    return {
        "models": d["models"],
        "pieces": d["pieces"],
        "uncounted_models": d["uncounted_models"],
        "low_models": d["low_models"],
        "stock_value": _num(d["stock_value"]),
        "unpriced_pieces": d["unpriced_pieces"],
        "by_category": [
            {
                "category_id": c["category_id"],
                "name_en": c["name_en"] if c["category_id"] is not None else "Not set",
                "name_te": c["name_te"] if c["category_id"] is not None else "ఇవ్వలేదు",
                "models": c["models"],
                "pieces": c["pieces"],
            }
            for c in d["by_category"]
        ],
        "low": [
            {k: x[k] for k in ("model_id", "title_en", "title_te", "colour_key", "size_label", "qty")} for x in d["low"]
        ],
    }
