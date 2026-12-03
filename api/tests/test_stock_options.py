"""Dropdown lifecycle, optional brands and stock classification against Neon."""

import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import get_settings

pytestmark = pytest.mark.skipif(
    "localhost/test" in get_settings().database_url, reason="needs DATABASE_URL"
)


@pytest.fixture(scope="module")
def client():
    from app.main import app

    class TrackedClient(TestClient):
        def post(self, url, **kwargs):
            result = super().post(url, **kwargs)
            if result.status_code == 201:
                if url == "/stock/models":
                    self.model_ids.append(result.json()["id"])
                if url == "/stock/options":
                    self.option_ids.append(result.json()["id"])
            return result

    with TrackedClient(app) as c:
        c.model_ids, c.option_ids = [], []
        c.prefix = f"Options {secrets.token_hex(4)}"
        yield c
        from app.db import get_engine

        async def cleanup():
            async with get_engine().begin() as conn:
                await conn.execute(
                    text("DELETE FROM models WHERE id = ANY(:ids)"),
                    {"ids": c.model_ids},
                )
                await conn.execute(
                    text("DELETE FROM stock_options WHERE id = ANY(:ids)"),
                    {"ids": c.option_ids},
                )
                await conn.execute(
                    text("DELETE FROM brands WHERE name_en = :name"), {"name": c.prefix}
                )

        c.portal.call(cleanup)
        c.portal.call(get_engine().dispose)


def choice(client, kind, suffix, **extra):
    r = client.post(
        "/stock/options",
        json={"kind": kind, "name_en": f"{client.prefix} {suffix}", **extra},
    )
    assert r.status_code == 201, r.text
    return r.json()


def model(client, **extra):
    r = client.post(
        "/stock/models",
        json={"title_en": client.prefix, "brand": client.prefix, **extra},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_unbranded_stock_is_listed_searchable_and_brand_can_be_cleared(client):
    unbranded = model(client, brand="  ", code=" ")
    assert unbranded["brand"] is None and unbranded["code"] is None
    matches = client.get("/stock/models", params={"q": client.prefix}).json()
    assert unbranded["id"] in {row["id"] for row in matches}
    branded = model(client)
    cleared = client.patch(f"/stock/models/{branded['id']}", json={"brand": None})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["brand"] is None
    assert client.get(f"/stock/models/{branded['id']}").json()["brand"] is None


def test_scoped_categories_filter_search_and_reject_incompatible_choices(client):
    men = choice(client, "audience", "Men")
    unisex = choice(client, "audience", "Unisex")
    shirts = choice(client, "category", "Shirts", audience_id=men["id"])
    m = model(client, audience_id=men["id"], category_id=shirts["id"])
    assert m["audience"]["id"] == men["id"] and m["category"]["id"] == shirts["id"]
    found = client.get(
        "/stock/models", params={"audience_id": men["id"], "category_id": shirts["id"]}
    ).json()
    assert [row["id"] for row in found] == [m["id"]]
    assert m["id"] in {
        row["id"]
        for row in client.get("/stock/models", params={"q": shirts["name_en"]}).json()
    }
    r = client.patch(f"/stock/models/{m['id']}", json={"audience_id": unisex["id"]})
    assert r.status_code == 422
    assert (
        client.post(
            "/stock/models",
            json={
                "title_en": "Mismatch",
                "audience_id": unisex["id"],
                "category_id": shirts["id"],
            },
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/stock/models/{m['id']}",
            json={"audience_id": unisex["id"], "category_id": None},
        ).status_code
        == 200
    )
    assert client.get("/stock/models", params={"audience_id": men["id"]}).json() == []


def test_dropdown_rename_hide_preserves_history_but_rejects_new_selection(client):
    audience = choice(client, "audience", "History")
    category = choice(client, "category", "Raincoats", audience_id=audience["id"])
    m = model(client, audience_id=audience["id"], category_id=category["id"])
    renamed = client.patch(
        f"/stock/options/{category['id']}",
        json={"name_en": f"{client.prefix} Coats", "active": False, "sort": 12},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["active"] is False
    historical = client.get(f"/stock/models/{m['id']}").json()
    assert historical["category"]["name_en"] == f"{client.prefix} Coats"
    assert historical["category"]["active"] is False
    assert (
        client.patch(
            f"/stock/models/{m['id']}", json={"title_en": "Existing model edited"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/stock/models",
            json={
                "title_en": "New model",
                "audience_id": audience["id"],
                "category_id": category["id"],
            },
        ).status_code
        == 422
    )
    assert category["id"] in {row["id"] for row in client.get("/stock/options").json()}


def test_dropdown_duplicate_validation_and_custom_fabric(client):
    fabric = choice(client, "fabric", "Cotton")
    assert (
        client.post(
            "/stock/options",
            json={"kind": "fabric", "name_en": fabric["name_en"].upper()},
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/stock/options", json={"kind": "fabric", "name_en": "  "}
        ).status_code
        == 422
    )
    audience = choice(client, "audience", "Fabric scope")
    assert (
        client.post(
            "/stock/options",
            json={
                "kind": "fabric",
                "name_en": "Invalid",
                "audience_id": audience["id"],
            },
        ).status_code
        == 422
    )
    m = model(client, fabric="Special handwoven blend")
    assert m["fabric"] == "Special handwoven blend"
