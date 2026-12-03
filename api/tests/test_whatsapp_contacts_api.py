"""Explicit opt-in integration tests for an isolated, migrated Neon branch.

RUN_WHATSAPP_CONTACT_DB_TESTS=1 is required. Never clears an existing owner's list.
"""

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

import app.db as database
from app.config import get_settings

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_WHATSAPP_CONTACT_DB_TESTS") != "1",
    reason="opt in on an isolated database branch",
)


@pytest.fixture
def client():
    from app.main import app

    database._engine = None
    with TestClient(app, client=("127.0.0.1", 12345)) as c:
        if get_settings().whatsapp_admin_key:
            c.headers["X-WhatsApp-Admin-Key"] = get_settings().whatsapp_admin_key
        ids = []

        async def count():
            async with database.get_engine().connect() as conn:
                return (
                    await conn.execute(
                        text("SELECT count(*) FROM whatsapp_test_contacts")
                    )
                ).scalar_one()

        if c.portal.call(count):
            c.portal.call(database.get_engine().dispose)
            pytest.skip("Existing test contacts present; not modifying the owner list")
        original = c.post

        def post(url, **kwargs):
            result = original(url, **kwargs)
            if url == "/whatsapp/contacts" and result.status_code == 201:
                ids.append(result.json()["id"])
            return result

        c.post = post
        yield c

        async def cleanup():
            async with database.get_engine().begin() as conn:
                await conn.execute(
                    text("DELETE FROM whatsapp_test_contacts WHERE id=ANY(:ids)"),
                    {"ids": ids},
                )
            await database.get_engine().dispose()

        c.portal.call(cleanup)
    database._engine = None


def add(c, n, enabled=True):
    r = c.post(
        "/whatsapp/contacts",
        json={"phone": f"+120255501{n:02d}", "name": f"Test {n}", "enabled": enabled},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_contact_crud_persists_and_duplicates_do_not_create_extra_rows(client):
    c = client
    a = add(c, 1)
    result = c.get("/whatsapp/contacts")
    assert result.headers["cache-control"] == "no-store, private"
    assert result.json()["contacts"] == [a]
    assert result.json()["auto_replies_enabled"] is False
    assert (
        c.post("/whatsapp/contacts", json={"phone": "+1 (202) 555-0101"}).status_code
        == 409
    )
    changed = c.patch(
        f"/whatsapp/contacts/{a['id']}",
        json={"phone": "+12025550102", "name": "Renamed"},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["enabled"] is True
    assert c.get("/whatsapp/contacts").json()["contacts"][0]["phone"] == "+12025550102"
    assert c.delete(f"/whatsapp/contacts/{a['id']}").status_code == 204
    assert c.get("/whatsapp/contacts").json()["contacts"] == []
    assert c.delete(f"/whatsapp/contacts/{a['id']}").status_code == 404


def test_only_three_can_be_enabled_and_disabled_contacts_do_not_consume_slots(client):
    c = client
    a, _b, _d = [add(c, n) for n in (1, 2, 3)]
    rejected = c.post("/whatsapp/contacts", json={"phone": "+12025550104"})
    assert (
        rejected.status_code == 409
        and rejected.json()["detail"] == "test_contact_limit"
    )
    fourth = add(c, 4, False)
    assert (
        c.patch(f"/whatsapp/contacts/{a['id']}", json={"enabled": False}).status_code
        == 200
    )
    assert (
        c.patch(
            f"/whatsapp/contacts/{fourth['id']}", json={"enabled": True}
        ).status_code
        == 200
    )
    assert (
        c.patch(f"/whatsapp/contacts/{a['id']}", json={"enabled": True}).status_code
        == 409
    )
    renamed = c.patch(f"/whatsapp/contacts/{a['id']}", json={"name": "Still disabled"})
    assert renamed.status_code == 200 and renamed.json()["enabled"] is False
    data = c.get("/whatsapp/contacts").json()
    assert sum(row["enabled"] for row in data["contacts"]) == 3
    assert data["max_enabled"] == 3
    assert c.post("/whatsapp/contacts", json={"phone": "invalid"}).status_code == 422
    assert (
        c.patch("/whatsapp/contacts/999999999", json={"enabled": False}).status_code
        == 404
    )
