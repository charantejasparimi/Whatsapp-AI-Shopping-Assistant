"""Orders API against the real Neon database. Skipped when no database is configured.

Customers are named with a unique tag and use phones from a range nobody real has (6000xxxxxx);
everything created is removed at the end, including uploaded files.
"""

import secrets
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.conftest import track_owned
from app.config import get_settings

pytestmark = pytest.mark.skipif(
    "localhost/test" in get_settings().database_url, reason="needs DATABASE_URL (run `neon deploy`)"
)


@pytest.fixture(scope="module")
def client():
    from app.main import app

    tag = f"OrdTest{secrets.token_hex(3)}"
    with TestClient(app) as c:
        c.tag = tag
        c.phone_base = 6000000000 + secrets.randbelow(900_000) * 100
        owned = track_owned(c)
        yield c

        async def cleanup():
            from app.db import get_engine

            async with get_engine().begin() as conn:
                await conn.execute(
                    text("DELETE FROM orders WHERE customer_id IN (SELECT id FROM customers WHERE name LIKE :t)"), {"t": f"{tag}%"}
                )
                await conn.execute(text("DELETE FROM customers WHERE name LIKE :t"), {"t": f"{tag}%"})
                keys = (
                    await conn.execute(text("DELETE FROM uploads WHERE id = ANY(:ids) RETURNING object_key"), {"ids": list(owned["uploads"])})
                ).scalars().all()
            if keys:
                from app.storage import get_s3

                get_s3().delete_objects(Bucket=get_settings().neon_storage_bucket, Delete={"Objects": [{"Key": k} for k in keys]})

        c.portal.call(cleanup)


def phone(client, n: int) -> str:
    return str(client.phone_base + n)


def new_order(client, **extra):
    body = {
        "type": "tailoring",
        "customer": {"name": f"{client.tag} Ravi", "phone": phone(client, 1), "address": "12/4 Gandhi Road"},
        "title": "Wedding sherwani",
        "due_date": (date.today() + timedelta(days=10)).isoformat(),
        "total": "12000",
        "colour": "Ivory with gold border",
        "measurements": {"Chest": "40", "Waist": "34"},
        "advance": "4000",
    } | extra
    r = client.post("/orders", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_create_tailoring_with_advance_and_measurements(client):
    o = new_order(client)
    assert (o["type"], o["status"], o["steps"][0]) == ("tailoring", "new", "new")
    assert (o["total"], o["paid"], o["balance"]) == (12000.0, 4000.0, 8000.0)
    assert o["payments"][0]["note"] == "Advance"
    assert o["measurements"] == {"Chest": "40", "Waist": "34"} and o["measure_unit"] == "in"
    assert o["customer"]["address"] == "12/4 Gandhi Road"
    assert [h["status"] for h in o["history"]] == ["new"]
    assert o["item_count"] == 0 and o["overdue"] is False


def test_create_printing_with_items(client):
    o = new_order(
        client,
        type="printing",
        customer={"name": f"{client.tag} Sri Sports", "phone": phone(client, 2)},
        title="Sports jerseys",
        measurements=None,
        advance=None,
        items=[{"size_label": "xl", "qty": 20}, {"size_label": "M", "qty": 15}, {"size_label": "XXL", "qty": 5}],
    )
    assert o["items"] == [{"size_label": "M", "qty": 15}, {"size_label": "XL", "qty": 20}, {"size_label": "2XL", "qty": 5}]
    assert o["item_count"] == 40 and o["steps"][1] == "design" and o["payments"] == []


def test_same_phone_reuses_the_customer(client):
    a = new_order(client, customer={"name": f"{client.tag} Anitha", "phone": phone(client, 3)})
    b = new_order(client, customer={"name": f"{client.tag} Anitha S", "phone": f"+91 {phone(client, 3)}"}, title="Blouse")
    assert a["customer"]["id"] == b["customer"]["id"]
    assert b["customer"]["name"] == f"{client.tag} Anitha S"
    found = client.get("/customers", params={"q": phone(client, 3)[:7]}).json()
    assert a["customer"]["id"] in [c["id"] for c in found]
    by_id = new_order(client, customer={"id": a["customer"]["id"]}, title="Alteration")
    assert by_id["customer"]["id"] == a["customer"]["id"]


def test_status_steps_and_invalid_status(client):
    o = new_order(client)
    for s in ("measuring", "stitching", "ready"):
        o = client.post(f"/orders/{o['id']}/status", json={"status": s}).json()
    o = client.post(f"/orders/{o['id']}/status", json={"status": "stitching"}).json()  # back a step
    assert o["status"] == "stitching"
    assert [h["status"] for h in o["history"]] == ["new", "measuring", "stitching", "ready", "stitching"]
    assert client.post(f"/orders/{o['id']}/status", json={"status": "design"}).status_code == 422


def test_payments_and_balance(client):
    o = new_order(client)
    o = client.post(f"/orders/{o['id']}/payments", json={"amount": "3000", "note": "Second"}).json()
    assert (o["paid"], o["balance"]) == (7000.0, 5000.0)
    pid = o["payments"][0]["id"]
    assert o["payments"][0]["note"] == "Second"
    o = client.post(f"/orders/payments/{pid}/remove").json()
    assert (o["paid"], o["balance"], len(o["payments"])) == (4000.0, 8000.0, 1)
    o = client.post(f"/orders/payments/{pid}/restore").json()
    assert o["balance"] == 5000.0
    assert client.post(f"/orders/{o['id']}/payments", json={"amount": "0"}).status_code == 422


def test_patch_items_customer_and_clearing_due_date(client):
    o = new_order(client, type="printing", measurements=None, items=[{"size_label": "L", "qty": 2}])
    o = client.patch(
        f"/orders/{o['id']}",
        json={"due_date": None, "items": [{"size_label": "S", "qty": 4}], "customer": {"address": "New street"}, "total": "500"},
    ).json()
    assert o["due_date"] is None and o["items"] == [{"size_label": "S", "qty": 4}]
    assert o["customer"]["address"] == "New street" and o["total"] == 500.0


def test_list_filters_order_overdue_and_summary(client):
    late = new_order(client, title=f"{client.tag} late", due_date=(date.today() - timedelta(days=2)).isoformat())
    soon = new_order(client, title=f"{client.tag} soon", due_date=(date.today() + timedelta(days=1)).isoformat())
    nodate = new_order(client, title=f"{client.tag} nodate", due_date=None)
    done = new_order(client, title=f"{client.tag} done", due_date=(date.today() - timedelta(days=5)).isoformat())
    client.post(f"/orders/{done['id']}/status", json={"status": "delivered"})

    rows = client.get("/orders", params={"type": "tailoring", "q": client.tag, "open": True}).json()
    ids = [r["id"] for r in rows]
    assert done["id"] not in ids
    assert ids.index(late["id"]) < ids.index(soon["id"]) < ids.index(nodate["id"])
    assert next(r for r in rows if r["id"] == late["id"])["overdue"] is True
    assert next(r for r in rows if r["id"] == soon["id"])["overdue"] is False
    all_rows = client.get("/orders", params={"q": client.tag}).json()
    assert done["id"] in [r["id"] for r in all_rows]
    assert [r["id"] for r in client.get("/orders", params={"q": client.tag, "status": "delivered"}).json()] == [done["id"]]

    s = client.get("/orders/summary").json()
    assert s["tailoring_open"] >= 3 and s["new"] >= 3 and s["due_this_week"] >= 1 and s["to_collect"] >= 24000


def test_archive_and_restore(client):
    o = new_order(client, title=f"{client.tag} archive me")
    assert client.post(f"/orders/{o['id']}/archive").json()["archived"] is True
    assert o["id"] not in [r["id"] for r in client.get("/orders", params={"q": client.tag}).json()]
    assert client.post(f"/orders/{o['id']}/restore").json()["archived"] is False
    assert o["id"] in [r["id"] for r in client.get("/orders", params={"q": client.tag}).json()]


def test_reference_photo_upload_attach_and_remove(client):
    import httpx

    photo, thumb = secrets.token_bytes(2000), secrets.token_bytes(300)
    up = client.post("/uploads/photo", json={"bytes": len(photo), "thumb_bytes": len(thumb)}).json()
    for url, body in ((up["put_url"], photo), (up["thumb_put_url"], thumb)):
        assert httpx.put(url, content=body, headers={"Content-Type": "image/jpeg"}, timeout=60).status_code == 200
    f = {"upload_id": up["upload_id"], "thumb_upload_id": up["thumb_upload_id"], "width": 900, "height": 1200}
    o = new_order(client, files=[f])
    assert len(o["files"]) == 1 and o["cover_thumb_url"]
    assert httpx.get(o["files"][0]["url"], timeout=60).content == photo
    # The same upload can't be attached twice.
    assert client.post(f"/orders/{o['id']}/files", json={"files": [f]}).status_code == 404
    fid = o["files"][0]["id"]
    o = client.post(f"/orders/files/{fid}/remove").json()
    assert o["files"] == [] and o["cover_thumb_url"] is None
    assert len(client.post(f"/orders/files/{fid}/restore").json()["files"]) == 1


def test_unknown_order_and_bad_type(client):
    assert client.get("/orders/999999999").status_code == 404
    assert client.post("/orders", json={"type": "repair", "customer": {"name": "x"}, "title": "x"}).status_code == 422
