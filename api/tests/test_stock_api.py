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


def _photo(up, colour_key=None):
    return {"upload_id": up["upload_id"], "thumb_upload_id": up["thumb_upload_id"], "width": 1200, "height": 1600, "colour_key": colour_key}


def test_create_model_with_photos_grouped_by_colour(client):
    # White 2 photos, green 1, and 1 with no colour, all in one request.
    ups = [_upload_photo(client, secrets.token_bytes(800), secrets.token_bytes(100)) for _ in range(4)]
    r = client.post(
        "/stock/models",
        json={
            "brand": client.brand,
            "title_en": "Hoodie",
            "colours": [{"key": "white", "sizes": [{"label": "M", "qty": 3}]}],
            "photos": [_photo(ups[0], "white"), _photo(ups[1], None), _photo(ups[2], "green"), _photo(ups[3], "white")],
        },
    )
    assert r.status_code == 201, r.text
    m = r.json()
    by_key = {c["key"]: c for c in m["colours"]}
    assert [c["key"] for c in m["colours"]] == ["untagged", "white", "green"]  # "No colour" first
    assert by_key["untagged"]["untagged"] is True and by_key["untagged"]["name_en"] == "No colour"
    assert len(by_key["white"]["photos"]) == 2 and len(by_key["green"]["photos"]) == 1
    assert by_key["green"]["sizes"] == [] and by_key["white"]["pieces"] == 3
    assert all("source_collage_id" not in p for c in m["colours"] for p in c["photos"])


def test_create_with_a_missing_upload_saves_nothing(client):
    ok = _upload_photo(client, secrets.token_bytes(800), secrets.token_bytes(100))
    missing = client.post("/uploads/photo", json={"bytes": 900, "thumb_bytes": 90}).json()  # never PUT
    title = f"Rollback {secrets.token_hex(3)}"
    r = client.post(
        "/stock/models",
        json={"brand": client.brand, "title_en": title, "photos": [_photo(ok, "red"), _photo(missing, "red")]},
    )
    assert r.status_code == 409
    assert client.get("/stock/models", params={"q": title}).json() == []
    # The good upload was not used up, so it can still be attached.
    m = new_model(client, colours=[])
    assert client.post(f"/stock/models/{m['id']}/photos", json={"photos": [_photo(ok)]}).status_code == 201
    bad = client.post("/stock/models", json={"brand": client.brand, "title_en": "X", "photos": [_photo(ok, "rainbow")]})
    assert bad.status_code == 422


def test_add_photos_later_and_move_between_colours(client):
    m = new_model(client, colours=[{"key": "red", "sizes": [{"label": "L", "qty": 2}]}])
    up1, up2 = (_upload_photo(client, secrets.token_bytes(700), secrets.token_bytes(90)) for _ in range(2))
    m = client.post(f"/stock/models/{m['id']}/photos", json={"photos": [_photo(up1), _photo(up2, "red")]}).json()
    untagged = next(c for c in m["colours"] if c["key"] == "untagged")
    pid = untagged["photos"][0]["id"]

    # Tag the "No colour" photo as blue: blue is created and the empty "No colour" group goes away.
    r = client.post(f"/stock/photos/{pid}/colour", json={"key": "blue"})
    assert r.status_code == 200, r.text
    m = r.json()
    keys = [c["key"] for c in m["colours"]]
    assert "untagged" not in keys and "blue" in keys
    blue = next(c for c in m["colours"] if c["key"] == "blue")
    assert [p["id"] for p in blue["photos"]] == [pid] and blue["sizes"] == []

    # Move it onto red: it is appended after red's photo, stock is untouched.
    m = client.post(f"/stock/photos/{pid}/colour", json={"key": "red"}).json()
    red = next(c for c in m["colours"] if c["key"] == "red")
    assert red["photos"][-1]["id"] == pid and len(red["photos"]) == 2 and red["pieces"] == 2
    assert client.post(f"/stock/photos/{pid}/colour", json={"key": "rainbow"}).status_code == 422
    assert client.post("/stock/photos/999999999/colour", json={"key": "red"}).status_code == 404


def _rows(client, sql: str, **params):
    async def run():
        from app.db import get_engine

        async with get_engine().connect() as conn:
            return [tuple(r) for r in await conn.execute(text(sql), params)]

    return client.portal.call(run)


def test_no_colour_with_stock_history_is_kept_when_its_last_photo_moves(client):
    # fix.md #2: No colour had M=3, went to 0, then its last photo moves to Green.
    up = _upload_photo(client, secrets.token_bytes(700), secrets.token_bytes(90))
    m = new_model(client, colours=[{"key": "untagged", "sizes": [{"label": "M", "qty": 3}]}], photos=[_photo(up)])
    nc = next(c for c in m["colours"] if c["key"] == "untagged")
    assert client.post("/stock/adjust", json={"colour_id": nc["id"], "size_label": "M", "delta": -3}).json()["qty"] == 0

    m = client.post(f"/stock/photos/{nc['photos'][0]['id']}/colour", json={"key": "green"}).json()
    kept = next((c for c in m["colours"] if c["id"] == nc["id"]), None)
    assert kept is not None and kept["untagged"] is True
    assert kept["pieces"] == 0 and kept["photos"] == [] and kept["sizes"] == [{"label": "M", "qty": 0, "low": True}]
    assert [len(c["photos"]) for c in m["colours"] if c["key"] == "green"] == [1]
    # History and the size row survive, still on the No colour group (never relabelled).
    assert _rows(
        client, "SELECT delta, qty_after, reason FROM stock_movements WHERE colour_id = :c ORDER BY id", c=nc["id"]
    ) == [(3, 3, "initial"), (-3, 0, "adjust")]
    assert _rows(client, "SELECT size_label, qty FROM colour_sizes WHERE colour_id = :c", c=nc["id"]) == [("M", 0)]


def test_unused_no_colour_group_is_still_cleaned_up(client):
    up = _upload_photo(client, secrets.token_bytes(700), secrets.token_bytes(90))
    m = new_model(client, colours=[], photos=[_photo(up)])
    nc = next(c for c in m["colours"] if c["key"] == "untagged")
    m = client.post(f"/stock/photos/{nc['photos'][0]['id']}/colour", json={"key": "green"}).json()
    assert [c["key"] for c in m["colours"]] == ["green"]
    assert _rows(client, "SELECT id FROM colours WHERE id = :c", c=nc["id"]) == []


def test_remove_and_restore_photos_that_were_in_no_colour(client):
    a, b = (_upload_photo(client, secrets.token_bytes(700), secrets.token_bytes(90)) for _ in range(2))
    m = new_model(client, colours=[], photos=[_photo(a), _photo(b)])
    nc = next(c for c in m["colours"] if c["key"] == "untagged")
    pa, pb = (p["id"] for p in nc["photos"])

    # A removed photo still belongs to No colour, so moving the last visible one keeps the group.
    client.post(f"/stock/photos/{pa}/remove")
    m = client.post(f"/stock/photos/{pb}/colour", json={"key": "green"}).json()
    assert any(c["id"] == nc["id"] for c in m["colours"])
    m = client.post(f"/stock/photos/{pa}/restore").json()
    assert [p["id"] for p in next(c for c in m["colours"] if c["id"] == nc["id"])["photos"]] == [pa]

    # A photo that was moved out of No colour can be removed and restored in its new colour.
    m = client.post(f"/stock/photos/{pb}/remove").json()
    assert all(p["id"] != pb for c in m["colours"] for p in c["photos"])
    m = client.post(f"/stock/photos/{pb}/restore").json()
    assert [p["id"] for p in next(c for c in m["colours"] if c["key"] == "green")["photos"]] == [pb]


def test_upload_preview_for_drafts(client):
    import httpx

    up = client.post("/uploads/photo", json={"bytes": 1000, "thumb_bytes": 100}).json()
    body = secrets.token_bytes(1000)
    assert httpx.put(up["put_url"], content=body, headers={"Content-Type": "image/jpeg"}, timeout=60).status_code == 200
    used = _upload_photo(client, secrets.token_bytes(700), secrets.token_bytes(90))
    new_model(client, colours=[], photos=[_photo(used)])  # attached: must be left out

    ids = f"{up['upload_id']},{up['thumb_upload_id']},{used['upload_id']},999999999"
    r = client.get("/uploads/preview", params={"ids": ids})
    assert r.status_code == 200, r.text
    got = r.json()
    assert [(x["upload_id"], x["exists"]) for x in got] == [(up["upload_id"], True), (up["thumb_upload_id"], False)]
    assert httpx.get(got[0]["url"], timeout=60).content == body

    assert client.get("/uploads/preview", params={"ids": "a,b"}).status_code == 422
    assert client.get("/uploads/preview", params={"ids": ",".join(str(i) for i in range(1, 62))}).status_code == 422
