"""Check /stats/orders and /stats/stock against hand-written SQL.

    cd api && uv run python -m scripts.check_stats [YYYY-MM]

Every number is recomputed here with plain, separate queries (not the endpoint's SQL),
then compared with what the API returns. Prints PASS/FAIL per number.
"""

import asyncio
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import get_engine

TZ = "Asia/Kolkata"


def _bounds(month: str) -> tuple[datetime, datetime]:
    y, m = map(int, month.split("-"))
    start = datetime(y, m, 1)
    end = datetime(y + 1, 1, 1) if m == 12 else datetime(y, m + 1, 1)
    return start, end


async def expected(month: str, today: date, dispose: bool = True) -> dict:
    start, end = _bounds(month)
    e: dict = {}
    async with get_engine().connect() as c:
        async def one(sql: str, **p):
            return (await c.execute(text(sql), p)).scalar()

        # Orders --------------------------------------------------------------------------
        live = "orders o WHERE o.archived_at IS NULL"
        paid = "(SELECT coalesce(sum(amount),0) FROM order_payments p WHERE p.order_id = o.id AND p.removed_at IS NULL)"
        e["to_collect.amount"] = float(await one(
            f"SELECT coalesce(sum(coalesce(total,0) - {paid}),0) FROM {live} AND status <> 'delivered' "
            f"AND coalesce(total,0) - {paid} > 0"))
        e["to_collect.orders"] = await one(
            f"SELECT count(*) FROM {live} AND status <> 'delivered' AND coalesce(total,0) - {paid} > 0")
        local = f"(o.created_at AT TIME ZONE '{TZ}')"
        e["orders_created"] = await one(f"SELECT count(*) FROM {live} AND {local} >= :s AND {local} < :e", s=start, e=end)
        e["order_value"] = float(await one(
            f"SELECT coalesce(sum(total),0) FROM {live} AND {local} >= :s AND {local} < :e", s=start, e=end))
        e["received"] = float(await one(
            f"SELECT coalesce(sum(p.amount),0) FROM order_payments p JOIN orders o ON o.id = p.order_id "
            f"WHERE o.archived_at IS NULL AND p.removed_at IS NULL "
            f"AND (p.paid_at AT TIME ZONE '{TZ}') >= :s AND (p.paid_at AT TIME ZONE '{TZ}') < :e", s=start, e=end))
        e["by_status.new"] = await one(f"SELECT count(*) FROM {live} AND status = 'new'")
        e["by_status.in_work"] = await one(
            f"SELECT count(*) FROM {live} AND status IN ('measuring','stitching','design','printing')")
        e["by_status.ready"] = await one(f"SELECT count(*) FROM {live} AND status = 'ready'")
        e["by_status.delivered"] = await one(
            f"SELECT count(*) FROM {live} AND EXISTS (SELECT 1 FROM order_status_history h WHERE h.order_id = o.id "
            f"AND h.status = 'delivered' AND (h.at AT TIME ZONE '{TZ}') >= :s AND (h.at AT TIME ZONE '{TZ}') < :e)",
            s=start, e=end)
        for t in ("tailoring", "printing"):
            e[f"by_type.{t}.orders"] = await one(
                f"SELECT count(*) FROM {live} AND type = :t AND {local} >= :s AND {local} < :e", t=t, s=start, e=end)
            e[f"by_type.{t}.value"] = float(await one(
                f"SELECT coalesce(sum(total),0) FROM {live} AND type = :t AND {local} >= :s AND {local} < :e",
                t=t, s=start, e=end))
        ids = (await c.execute(text(
            f"SELECT id FROM {live} AND status <> 'delivered' AND due_date IS NOT NULL AND due_date <= :d "
            f"ORDER BY due_date, id LIMIT 10"), {"d": today + timedelta(days=7)})).scalars().all()
        e["due_soon.ids"] = list(ids)
        e["due_soon.overdue"] = [
            bool(x) for x in (await c.execute(text(
                "SELECT due_date < :t FROM orders WHERE id = ANY(:i) ORDER BY due_date, id"),
                {"t": today, "i": list(ids)})).scalars().all()
        ]

        # Stock -----------------------------------------------------------------------------
        am = "models m WHERE m.archived_at IS NULL"
        sizes = "colour_sizes cs JOIN colours c ON c.id = cs.colour_id JOIN models m ON m.id = c.model_id WHERE m.archived_at IS NULL"
        e["stock.models"] = await one(f"SELECT count(*) FROM {am}")
        e["stock.pieces"] = await one(f"SELECT coalesce(sum(cs.qty),0) FROM {sizes}")
        e["stock.uncounted_models"] = await one(
            f"SELECT count(*) FROM {am} AND NOT EXISTS (SELECT 1 FROM colours c JOIN colour_sizes cs "
            f"ON cs.colour_id = c.id WHERE c.model_id = m.id)")
        e["stock.low_models"] = await one(f"SELECT count(DISTINCT m.id) FROM {sizes} AND cs.qty <= m.low_stock_threshold")
        e["stock.stock_value"] = float(await one(f"SELECT coalesce(sum(cs.qty * m.price),0) FROM {sizes} AND m.price IS NOT NULL"))
        e["stock.unpriced_pieces"] = await one(f"SELECT coalesce(sum(cs.qty),0) FROM {sizes} AND m.price IS NULL")
        e["stock.by_category"] = {
            r[0]: (r[1], r[2]) for r in (await c.execute(text(
                f"SELECT m.category_id, count(DISTINCT m.id), coalesce(sum(cs.qty),0) FROM models m "
                f"LEFT JOIN colours c ON c.model_id = m.id LEFT JOIN colour_sizes cs ON cs.colour_id = c.id "
                f"WHERE m.archived_at IS NULL GROUP BY m.category_id"))).all()
        }
        e["stock.low_count"] = min(20, await one(f"SELECT count(*) FROM {sizes} AND cs.qty <= m.low_stock_threshold"))
    if dispose:
        await get_engine().dispose()
    return e


def actual(client: TestClient, month: str) -> dict:
    o = client.get("/stats/orders", params={"month": month}).json()
    s = client.get("/stats/stock").json()
    a = {
        "to_collect.amount": float(o["to_collect"]["amount"]),
        "to_collect.orders": o["to_collect"]["orders"],
        "orders_created": o["orders_created"],
        "order_value": float(o["order_value"]),
        "received": float(o["received"]),
        **{f"by_status.{k}": v for k, v in o["by_status"].items()},
        "due_soon.ids": [x["id"] for x in o["due_soon"]],
        "due_soon.overdue": [x["overdue"] for x in o["due_soon"]],
        "stock.models": s["models"],
        "stock.pieces": s["pieces"],
        "stock.uncounted_models": s["uncounted_models"],
        "stock.low_models": s["low_models"],
        "stock.stock_value": float(s["stock_value"]),
        "stock.unpriced_pieces": s["unpriced_pieces"],
        "stock.by_category": {c["category_id"]: (c["models"], c["pieces"]) for c in s["by_category"]},
        "stock.low_count": len(s["low"]),
    }
    for t in o["by_type"]:
        a[f"by_type.{t['type']}.orders"] = t["orders"]
        a[f"by_type.{t['type']}.value"] = float(t["value"])
    return a


def run(month: str | None = None) -> int:
    from app.main import app

    today = datetime.now(ZoneInfo(TZ)).date()
    month = month or f"{today:%Y-%m}"
    with TestClient(app) as client:
        got = actual(client, month)
        want = client.portal.call(expected, month, today)
    failed = 0
    for k, v in want.items():
        ok = got.get(k) == v
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {k}: api={got.get(k)!r}" + ("" if ok else f" sql={v!r}"))
    print(f"\n{len(want) - failed}/{len(want)} numbers match for {month}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else None))
