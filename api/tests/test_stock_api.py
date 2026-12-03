"""Stock API against the real Neon database. Skipped when no database is configured.

Each run uses a unique brand name and removes everything it created.
"""

import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import get_settings

pytestmark = pytest.mark.skipif(
    "localhost/test" in get_settings().database_url, reason="needs DATABASE_URL (run `neon deploy`)"
)


@pytest.fixture(scope="module")
def client():
    from app.main import app

    brand = f"Test Brand {secrets.token_hex(4)}"
    class TrackedClient(TestClient):
        def post(self, url, **kwargs):
            response = super().post(url, **kwargs)
            if url == "/uploads/photo" and response.status_code == 201:
                up = response.json()
                self.upload_ids.extend([up["upload_id"], up["thumb_upload_id"]])
            return response

    with TrackedClient(app) as c:
        c.upload_ids = []
        c.brand = brand
        yield c
        # Clean up: models cascade to colours, sizes and movements.
        from app.db import get_engine

        async def cleanup():
            async with get_engine().begin() as conn:
                # Delete only files owned by this test run, including generated crops.
                keys = (await conn.execute(text("""
                    DELETE FROM uploads WHERE id = ANY(:ids) OR object_key IN (
                        SELECT p.object_key FROM photos p JOIN colours c ON c.id = p.colour_id
                        JOIN models m ON m.id = c.model_id JOIN brands b ON b.id = m.brand_id WHERE b.name_en = :b
                        UNION ALL
                        SELECT p.thumb_key FROM photos p JOIN colours c ON c.id = p.colour_id
                        JOIN models m ON m.id = c.model_id JOIN brands b ON b.id = m.brand_id WHERE b.name_en = :b
                    ) RETURNING object_key
                """), {"ids": c.upload_ids, "b": brand})).scalars().all()
                await conn.execute(
                    text("DELETE FROM models WHERE brand_id IN (SELECT id FROM brands WHERE name_en = :b)"), {"b": brand}
                )
                await conn.execute(text("DELETE FROM brands WHERE name_en = :b"), {"b": brand})
            if keys:
                from app.storage import get_s3

                get_s3().delete_objects(
                    Bucket=get_settings().neon_storage_bucket, Delete={"Objects": [{"Key": k} for k in keys]}
                )

        c.portal.call(cleanup)
        # TestClient fixtures use separate event loops; do not reuse old asyncpg connections.
        c.portal.call(get_engine().dispose)


def new_model(client, **extra):
    body = {
        "brand": client.brand,
        "code": f"F {secrets.randbelow(10**6)}",
        "title_en": "Narrow fit joggers",
        "fabric": "Loop knit",
        "price": "650",
        "colours": [
            {"key": "grey", "sizes": [{"label": "L", "qty": 6}, {"label": "XL", "qty": 5}, {"label": "xxl", "qty": 1}]},
            {"key": "black", "sizes": [{"label": "L", "qty": 7}, {"label": "XL", "qty": 6}, {"label": "2XL", "qty": 4}]},
            {"key": "navy", "sizes": [{"label": "L", "qty": 0}]},
        ],
    } | extra
    r = client.post("/stock/models", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_create_model_with_three_colours(client):
    m = new_model(client)
    assert [c["key"] for c in m["colours"]] == ["grey", "black", "navy"]
    grey = m["colours"][0]
    assert [s["label"] for s in grey["sizes"]] == ["L", "XL", "2XL"]  # "xxl" normalised
    assert grey["name_te"] == "బూడిద"
    assert m["pieces"] == 29
    assert m["low"] is True  # grey 2XL = 1 and navy L = 0 are at or below 2
    assert m["sizes"] == ["L", "XL", "2XL"]


def test_plus_minus_persists_and_never_goes_below_zero(client):
    m = new_model(client)
    navy = m["colours"][2]
    r = client.post("/stock/adjust", json={"colour_id": navy["id"], "size_label": "L", "delta": 1})
    assert r.json()["qty"] == 1
    r = client.post("/stock/adjust", json={"colour_id": navy["id"], "size_label": "l", "delta": -1})
    assert r.json()["qty"] == 0
    r = client.post("/stock/adjust", json={"colour_id": navy["id"], "size_label": "L", "delta": -1})
    assert r.status_code == 409
    # Read back from the database, as a reload would.
    again = client.get(f"/stock/models/{m['id']}").json()
    assert again["colours"][2]["sizes"][0]["qty"] == 0


def test_adjustments_are_logged(client):
    m = new_model(client)
    grey = m["colours"][0]
    client.post("/stock/adjust", json={"colour_id": grey["id"], "size_label": "L", "delta": -2})

    async def movements():
        from app.db import get_engine

        async with get_engine().connect() as conn:
            rows = await conn.execute(
                text("SELECT delta, qty_after, reason FROM stock_movements WHERE colour_id = :c AND size_label = 'L' ORDER BY id"),
                {"c": grey["id"]},
            )
            return [tuple(r) for r in rows]

    assert client.portal.call(movements) == [(6, 6, "initial"), (-2, 4, "adjust")]


def test_duplicate_code_in_same_brand_is_refused(client):
    m = new_model(client)
    r = client.post("/stock/models", json={"brand": client.brand.upper(), "code": m["code"].lower(), "title_en": "Other"})
    assert r.status_code == 409


def test_search_brand_filter_low_filter_and_archive(client):
    m = new_model(client, title_en="Hoodie with print", colours=[{"key": "maroon", "sizes": [{"label": "M", "qty": 20}]}])
    brand_id = m["brand"]["id"]

    found = client.get("/stock/models", params={"q": "hoodie", "brand_id": brand_id}).json()
    assert [x["id"] for x in found] == [m["id"]]
    assert m["id"] not in [x["id"] for x in client.get("/stock/models", params={"low": True, "brand_id": brand_id}).json()]

    client.post(f"/stock/models/{m['id']}/archive")
    assert m["id"] not in [x["id"] for x in client.get("/stock/models", params={"brand_id": brand_id}).json()]
    client.post(f"/stock/models/{m['id']}/restore")
    assert m["id"] in [x["id"] for x in client.get("/stock/models", params={"brand_id": brand_id}).json()]


def test_add_colour_and_size_then_edit(client):
    m = new_model(client, colours=[])
    m = client.post(f"/stock/models/{m['id']}/colours", json={"key": "olive", "sizes": [{"label": "M", "qty": 3}]}).json()
    olive = m["colours"][0]
    assert client.post(f"/stock/models/{m['id']}/colours", json={"key": "olive"}).status_code == 409
    m = client.post(f"/stock/colours/{olive['id']}/sizes", json={"label": "s", "qty": 2}).json()
    assert [s["label"] for s in m["colours"][0]["sizes"]] == ["S", "M"]
    m = client.patch(f"/stock/models/{m['id']}", json={"title_en": "Joggers", "title_te": "జాగర్స్", "price": None}).json()
    assert (m["title_en"], m["title_te"], m["price"]) == ("Joggers", "జాగర్స్", None)


def test_bad_input_is_rejected(client):
    assert client.post("/stock/models", json={"brand": client.brand, "title_en": "X", "colours": [{"key": "rainbow"}]}).status_code == 422
    assert client.post("/stock/models", json={"brand": " ", "title_en": " "}).status_code == 422
    assert client.post("/stock/adjust", json={"colour_id": 1, "size_label": "L", "delta": 0}).status_code == 422


def _upload_photo(client, photo: bytes, thumb: bytes):
    import httpx

    r = client.post("/uploads/photo", json={"bytes": len(photo), "thumb_bytes": len(thumb)})
    assert r.status_code == 201, r.text
    up = r.json()
    for url, body in ((up["put_url"], photo), (up["thumb_put_url"], thumb)):
        put = httpx.put(url, content=body, headers={"Content-Type": "image/jpeg"}, timeout=60)
        assert put.status_code == 200, put.text
    return up


def test_photo_upload_attach_view_remove_restore(client):
    import httpx

    m = new_model(client)
    grey = m["colours"][0]
    photo, thumb = secrets.token_bytes(3000), secrets.token_bytes(500)
    up = _upload_photo(client, photo, thumb)

    r = client.post(
        f"/stock/colours/{grey['id']}/photos",
        json={"upload_id": up["upload_id"], "thumb_upload_id": up["thumb_upload_id"], "width": 1200, "height": 1600},
    )
    assert r.status_code == 201, r.text
    m = r.json()
    p = m["colours"][0]["photos"][0]
    assert m["cover"]["id"] == p["id"]
    # The signed links serve exactly what was uploaded; the bucket itself stays private.
    assert httpx.get(p["url"], timeout=60).content == photo
    assert httpx.get(p["thumb_url"], timeout=60).content == thumb
    assert httpx.get(p["url"].split("?")[0], timeout=60).status_code in (401, 403)

    # An upload can only be attached once.
    again = client.post(
        f"/stock/colours/{grey['id']}/photos",
        json={"upload_id": up["upload_id"], "thumb_upload_id": up["thumb_upload_id"], "width": 1, "height": 1},
    )
    assert again.status_code == 404

    m = client.post(f"/stock/photos/{p['id']}/remove").json()
    assert m["colours"][0]["photos"] == [] and m["cover"] is None
    m = client.post(f"/stock/photos/{p['id']}/restore").json()
    assert [x["id"] for x in m["colours"][0]["photos"]] == [p["id"]]


def test_attach_refuses_missing_or_wrong_size_files(client):
    import httpx

    m = new_model(client)
    cid = m["colours"][0]["id"]
    # Presigned but never uploaded.
    up = client.post("/uploads/photo", json={"bytes": 1000, "thumb_bytes": 100}).json()
    r = client.post(f"/stock/colours/{cid}/photos", json={"upload_id": up["upload_id"], "thumb_upload_id": up["thumb_upload_id"], "width": 1, "height": 1})
    assert r.status_code == 409
    # The signed URL only accepts the exact size that was declared.
    put = httpx.put(up["put_url"], content=b"x" * 999, headers={"Content-Type": "image/jpeg"}, timeout=60)
    assert put.status_code >= 400


def test_upload_size_limits(client):
    assert client.post("/uploads/photo", json={"bytes": 2_000_000, "thumb_bytes": 100}).status_code == 422
    assert client.post("/uploads/photo", json={"bytes": 1000, "thumb_bytes": 300_000}).status_code == 422


def test_collage_four_crops_original_retry_and_quantities(client, monkeypatch):
    from io import BytesIO
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    import httpx
    from PIL import Image
    import app.collages as collages

    m = new_model(client)
    image = Image.new('RGB', (400, 400))
    keys = ['red', 'blue', 'green', 'yellow']
    boxes = []
    for i, key in enumerate(keys):
        x, y = i % 2 * 200, i // 2 * 200
        image.paste(key, (x, y, x + 200, y + 200))
        boxes.append({'x': x / 400, 'y': y / 400, 'width': 0.5, 'height': 0.5, 'colour': key})
    buf = BytesIO()
    image.save(buf, 'JPEG', quality=90)
    photo = buf.getvalue()
    up = _upload_photo(client, photo, photo)
    # Deterministic provider response exercises the vision route without a paid AI call.
    import json
    completion = AsyncMock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({'boxes': boxes})))]))
    monkeypatch.setattr(collages, 'get_ai', lambda: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=completion))))
    suggested = client.post('/collages/suggest', json={'upload_id': up['upload_id']})
    assert suggested.status_code == 200, suggested.text
    assert suggested.json()['boxes'] == boxes
    completion.side_effect = RuntimeError('provider unavailable')
    assert client.post('/collages/suggest', json={'upload_id': up['upload_id']}).status_code == 503

    body = {'upload_id': up['upload_id'], 'thumb_upload_id': up['thumb_upload_id'], 'boxes': boxes}
    path = f"/collages/models/{m['id']}/split"
    assert client.post(path, json=body | {'boxes': [boxes[0] | {'width': 2}]}).status_code == 422
    r = client.post(path, json=body)
    assert r.status_code == 201, r.text
    result = r.json()
    assert result['pieces'] == m['pieces']
    for key in keys:
        colour = next(c for c in result['colours'] if c['key'] == key)
        assert len(colour['photos']) == 1
        p = colour['photos'][0]
        assert (p['width'], p['height'], p['source_collage_id']) == (200, 200, up['upload_id'])
        with Image.open(BytesIO(httpx.get(p['url'], timeout=60).content)) as cropped:
            expected = Image.new('RGB', (1, 1), key).getpixel((0, 0))
            assert max(abs(a - b) for a, b in zip(cropped.getpixel((100, 100)), expected)) < 8
    original = client.get(f"/collages/sources/{up['upload_id']}")
    assert original.status_code == 200
    assert httpx.get(original.json()['url'], timeout=60).content == photo
    assert client.post(path, json=body).status_code == 404  # Already claimed: no duplicate photos.
    again = client.get(f"/stock/models/{m['id']}").json()
    assert sum(len(c['photos']) for c in again['colours']) == 4
