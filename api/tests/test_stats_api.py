"""Stats against Neon with a known set of orders, payments and stock.

Month numbers use orders backdated into March 2001, a month nothing else touches, so they
are exact. "Right now" numbers (to collect, open by status, stock totals) are checked as the
change between before and after. Everything created is removed afterwards.
"""

import secrets
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import get_settings
from app.stats import shop_today

pytestmark = pytest.mark.skipif(
    "localhost/test" in get_settings().database_url, reason="needs DATABASE_URL (run `neon deploy`)"
)

MONTH = "2001-03"


@pytest.fixture(scope="module")
def client():
    from app.db import get_engine
    from app.main import app

    tag = f"ZZ Stats {secrets.token_hex(4)}"
    with TestClient(app) as c:
        c.tag = tag
        yield c

        async def cleanup():
            async with get_engine().begin() as conn:
                await conn.execute(
                    text("DELETE FROM orders WHERE customer_id IN (SELECT id FROM customers WHERE name LIKE :t)"),
                    {"t": f"{tag}%"},
                )
                await conn.execute(text("DELETE FROM customers WHERE name LIKE :t"), {"t": f"{tag}%"})
                await conn.execute(text("DELETE FROM models WHERE title_en LIKE :t"), {"t": f"{tag}%"})
                await conn.execute(text("DELETE FROM brands WHERE name_en LIKE :t"), {"t": f"{tag}%"})

        c.portal.call(cleanup)


def _sql(client, sql: str, **params):
    from app.db import get_engine

    async def run():
        async with get_engine().begin() as conn:
            await conn.execute(text(sql), params)

    client.portal.call(run)


def _order(client, name: str, type_: str, total: float, **extra) -> dict:
    body = {"type": type_, "customer": {"name": f"{client.tag} {name}"}, "title": f"{name} item", "total": total} | extra
    r = client.post("/orders", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_order_stats(client):
    today = shop_today()
    before = client.get("/stats/orders").json()

    a = _order(client, "A", "tailoring", 1000, advance=300, due_date=str(today - timedelta(days=1)))  # overdue
    b = _order(client, "B", "printing", 500, due_date=str(today + timedelta(days=3)))
    c = _order(client, "C", "tailoring", 800, advance=800)
    d = _order(client, "D", "tailoring", 999, advance=100)  # archived: never counts
    e = _order(client, "E", "printing", 200)
    r = client.post(f"/orders/{e['id']}/payments", json={"amount": 50})
    removed_payment = r.json()["payments"][0]["id"]
    client.post(f"/orders/payments/{removed_payment}/remove")  # removed: never counts
    client.post(f"/orders/{c['id']}/status", json={"status": "delivered"})  # delivered this month
    client.post(f"/orders/{d['id']}/archive")

    ids = [a["id"], b["id"], c["id"], d["id"], e["id"]]
    # Backdate creation into March 2001 (shop time); A's advance stays in March, C's moves to February.
    _sql(client, "UPDATE orders SET created_at = '2001-03-15 12:00+05:30' WHERE id = ANY(:i)", i=ids)
    _sql(client, "UPDATE order_payments SET paid_at = '2001-03-15 12:00+05:30' WHERE order_id = ANY(:i)", i=ids)
    _sql(client, "UPDATE order_payments SET paid_at = '2001-02-28 23:30+05:30' WHERE order_id = :c", c=c["id"])
    # Edge of the month in shop time: 31 Mar 23:30 IST is still March (it is 18:00 UTC).
    _sql(client, "UPDATE orders SET created_at = '2001-03-31 23:30+05:30' WHERE id = :e", e=e["id"])

    m = client.get("/stats/orders", params={"month": MONTH}).json()
    assert m["month"] == MONTH
    assert m["orders_created"] == 4  # A, B, C, E
    assert m["order_value"] == 2500  # 1000 + 500 + 800 + 200
    assert m["received"] == 300  # A's advance; C's is in February; E's payment was removed; D archived
    assert m["by_type"] == [
        {"type": "tailoring", "orders": 2, "value": 1800},
        {"type": "printing", "orders": 2, "value": 700},
    ]
    assert m["by_status"]["delivered"] == 0  # C was delivered today, not in March 2001
    assert "2001-03" in m["months"] and "2001-02" in m["months"]

    feb = client.get("/stats/orders", params={"month": "2001-02"}).json()
    assert (feb["orders_created"], feb["received"]) == (0, 800)

    now = client.get("/stats/orders").json()
    assert now["months"][0] == f"{today:%Y-%m}"
    assert round(now["to_collect"]["amount"] - before["to_collect"]["amount"], 2) == 700 + 500 + 200
    assert now["to_collect"]["orders"] - before["to_collect"]["orders"] == 3
    assert now["by_status"]["new"] - before["by_status"]["new"] == 3  # A, B, E
    assert now["by_status"]["delivered"] - before["by_status"]["delivered"] == 1  # C
    due = {x["id"]: x for x in now["due_soon"]}
    if len(now["due_soon"]) < 10:
        assert due[a["id"]]["overdue"] is True and due[a["id"]]["balance"] == 700
        assert due[b["id"]]["overdue"] is False
        assert c["id"] not in due and d["id"] not in due and e["id"] not in due  # delivered / archived / no date


def test_order_stats_rejects_bad_month(client):
    for bad in ("2026-13", "26-12", "2026-1", "december"):
        assert client.get("/stats/orders", params={"month": bad}).status_code == 422


def test_stock_stats(client):
    before = client.get("/stats/stock").json()

    def model(name, price, sizes):
        colours = [{"key": "grey", "sizes": sizes}] if sizes else []
        r = client.post(
            "/stock/models",
            json={"brand": f"{client.tag} brand", "title_en": f"{client.tag} {name}", "price": price, "colours": colours},
        )
        assert r.status_code == 201, r.text
        return r.json()

    priced = model("priced", "100", [{"label": "M", "qty": 5}, {"label": "L", "qty": 1}])  # L is low (<= 2)
    model("market price", None, [{"label": "M", "qty": 4}])
    model("uncounted", "300", [])
    archived = model("archived", "999", [{"label": "S", "qty": 50}])
    client.post(f"/stock/models/{archived['id']}/archive")

    s = client.get("/stats/stock").json()
    assert s["models"] - before["models"] == 3
    assert s["pieces"] - before["pieces"] == 10
    assert s["uncounted_models"] - before["uncounted_models"] == 1
    assert s["low_models"] - before["low_models"] == 1
    assert round(s["stock_value"] - before["stock_value"], 2) == 600  # 6 pieces x 100
    assert s["unpriced_pieces"] - before["unpriced_pieces"] == 4

    def not_set(stats):
        return next((c for c in stats["by_category"] if c["category_id"] is None), {"models": 0, "pieces": 0})

    assert not_set(s)["models"] - not_set(before)["models"] == 3
    assert not_set(s)["pieces"] - not_set(before)["pieces"] == 10
    assert not_set(s)["name_en"] == "Not set"
    if len(s["low"]) < 20:
        low = [x for x in s["low"] if x["model_id"] == priced["id"]]
        assert [(x["size_label"], x["qty"], x["colour_key"]) for x in low] == [("L", 1, "grey")]
    assert s["pieces"] == sum(c["pieces"] for c in s["by_category"])


def test_check_script_agrees_with_test_data_present(client):
    """Run the independent SQL from scripts/check_stats.py while this module's data exists."""
    from scripts.check_stats import actual, expected

    today = shop_today()
    for month in (MONTH, "2001-02", f"{today:%Y-%m}"):
        want = client.portal.call(expected, month, today, False)
        got = actual(client, month)
        assert {k: got.get(k) for k in want} == want, month
