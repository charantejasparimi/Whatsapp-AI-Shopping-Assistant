"""Downloads: the six export kinds against the real Neon database and bucket.

Skipped without a database. Everything created (models, orders, export rows, uploaded files)
is removed at the end.
"""

import importlib.util
import io
import secrets
import time
import zipfile
from datetime import UTC, date, datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import text

from tests.conftest import track_owned
from app.config import get_settings
from app.export_data import safe_part, slug
from app.export_files import build_orders_xlsx, build_stock_xlsx, build_zip
from app.exports import content_disposition, filename_for

HAS_PDF = importlib.util.find_spec("app.pdf") is not None
needs_db = pytest.mark.skipif(
    "localhost/test" in get_settings().database_url, reason="needs DATABASE_URL (run `neon deploy`)"
)


# --- fast unit tests -------------------------------------------------------------------------
def test_filenames_are_english_ascii():
    d = date(2026, 12, 3)
    assert filename_for("stock_xlsx", d) == "stock-list-2026-12-03.xlsx"
    assert filename_for("catalogue_pdf", d) == "catalogue-2026-12-03.pdf"
    assert filename_for("catalogue_pdf", d, "Narrow fit joggers") == "catalogue-narrow-fit-joggers-2026-12-03.pdf"
    assert filename_for("photos_zip", d, "నారో ఫిట్") == "photos-model-2026-12-03.zip"
    assert filename_for("orders_xlsx", d, which="all") == "orders-all-2026-12-03.xlsx"


def test_safe_path_parts():
    assert safe_part("RB TEES / S NO 2789", "x") == "RB TEES S NO 2789"
    assert safe_part("పెళ్లి", "No brand") == "No brand"
    assert safe_part(None, "No colour") == "No colour"
    assert slug("Hoodie with print!") == "hoodie-with-print"


def test_content_disposition_is_utf8_safe():
    cd = content_disposition("stock-list-2026-12-03.xlsx")
    assert 'filename="stock-list-2026-12-03.xlsx"' in cd and "filename*=UTF-8''stock-list-2026-12-03.xlsx" in cd


def test_stock_xlsx_marks_uncounted_and_low_and_summarises():
    rows = [
        {"category": "Hoodies", "audience": "Men", "brand": "RB", "code": "1", "title": "Hoodie", "fabric": "Fleece",
         "price": 650.0, "colour": "Grey", "size": "L", "qty": 1, "low": True},
        {"category": "Hoodies", "audience": "Men", "brand": "RB", "code": "1", "title": "Hoodie", "fabric": "Fleece",
         "price": 650.0, "colour": "Black", "size": None, "qty": None, "low": False},
    ]
    wb = load_workbook(io.BytesIO(build_stock_xlsx(rows, "en", "My Shop", datetime(2026, 12, 3))))
    ws = wb["Stock"]
    assert [c.value for c in ws[1]][:3] == ["Clothing type", "Who for", "Brand"]
    assert ws.cell(2, 11).value == "Low stock" and ws.cell(3, 10).value is None
    assert ws.cell(3, 11).value == "Quantity not entered"
    assert ws.freeze_panes == "A2" and ws.auto_filter.ref
    summary = wb["Summary"]
    assert [c.value for c in summary[2]] == ["Hoodies", 1, 1]
    te = load_workbook(io.BytesIO(build_stock_xlsx(rows, "te")))
    assert te.active.cell(1, 1).value == "బట్ట రకం"


def test_orders_xlsx_has_money_and_overdue():
    rows = [{"id": 7, "type_label": "Tailoring", "customer": "Ravi", "phone": "9876543210", "title": "Sherwani",
             "status_label": "New", "due_date": date(2026, 12, 1), "total": 12000.0, "paid": 4000.0,
             "balance": 8000.0, "overdue": True, "created": date(2026, 11, 20)}]
    ws = load_workbook(io.BytesIO(build_orders_xlsx(rows, "en"))).active
    assert [ws.cell(2, c).value for c in (8, 9, 10, 11)] == [12000, 4000, 8000, "Overdue"]


def test_zip_skips_missing_photos():
    def fetch(k):
        if k == "gone":
            raise RuntimeError("An error occurred (NoSuchKey) when calling the GetObject operation")
        return k.encode()

    buf = io.BytesIO()
    assert build_zip([("a.jpg", "k1"), ("b.jpg", "gone")], fetch, buf) == 1
    assert zipfile.ZipFile(io.BytesIO(buf.getvalue())).namelist() == ["a.jpg"]


def test_zip_stores_photos_at_their_paths():
    buf = io.BytesIO()
    build_zip([("A/B/Grey/photo-1.jpg", "k1"), ("A/B/Grey/photo-2.jpg", "k2")], lambda k: k.encode(), buf)
    names = zipfile.ZipFile(io.BytesIO(buf.getvalue())).namelist()
    assert names == ["A/B/Grey/photo-1.jpg", "A/B/Grey/photo-2.jpg"]


# --- database tests --------------------------------------------------------------------------
@pytest.fixture(scope="module")
def client():
    from app.main import app

    tag = f"ExpTest{secrets.token_hex(3)}"
    with TestClient(app) as c:
        c.tag = tag
        owned = track_owned(c)
        yield c

        async def cleanup():
            from app.db import get_engine

            async with get_engine().begin() as conn:
                keys = (
                    await conn.execute(
                        text("SELECT object_key FROM exports WHERE id = ANY(:ids) AND object_key IS NOT NULL"), {"ids": list(owned["exports"])}
                    )
                ).scalars().all()
                await conn.execute(text("DELETE FROM exports WHERE id = ANY(:ids)"), {"ids": list(owned["exports"])})
                await conn.execute(
                    text("DELETE FROM orders WHERE customer_id IN (SELECT id FROM customers WHERE name LIKE :t)"), {"t": f"{tag}%"}
                )
                await conn.execute(text("DELETE FROM customers WHERE name LIKE :t"), {"t": f"{tag}%"})
                await conn.execute(
                    text("DELETE FROM models WHERE brand_id IN (SELECT id FROM brands WHERE name_en = :b)"), {"b": tag}
                )
                await conn.execute(text("DELETE FROM brands WHERE name_en = :b"), {"b": tag})
                keys += (
                    await conn.execute(
                        text("DELETE FROM uploads WHERE id = ANY(:ids) RETURNING object_key"), {"ids": list(owned["uploads"])}
                    )
                ).scalars().all()
            if keys:
                from app.storage import get_s3

                get_s3().delete_objects(
                    Bucket=get_settings().neon_storage_bucket, Delete={"Objects": [{"Key": k} for k in keys]}
                )

        c.portal.call(cleanup)


@pytest.fixture(scope="module")
def data(client):
    """One model (Grey with a photo and sizes, Navy with nothing counted) and one open order."""
    photo, thumb = secrets.token_bytes(2000), secrets.token_bytes(300)
    up = client.post("/uploads/photo", json={"bytes": len(photo), "thumb_bytes": len(thumb)}).json()
    for url, body in ((up["put_url"], photo), (up["thumb_put_url"], thumb)):
        for wait in (1, 2, 4, 8, 15, 30, 0):  # the bucket now and then answers one request with a 500
            status_code = httpx.put(url, content=body, headers={"Content-Type": "image/jpeg"}, timeout=60).status_code
            if status_code < 500 or not wait:
                break
            time.sleep(wait)
        assert status_code == 200
    m = client.post(
        "/stock/models",
        json={
            "brand": client.tag,
            "code": "X 1",
            "title_en": f"{client.tag} joggers",
            "price": "650",
            "colours": [{"key": "grey", "sizes": [{"label": "L", "qty": 6}, {"label": "XL", "qty": 1}]}, {"key": "navy"}],
            "photos": [
                {"upload_id": up["upload_id"], "thumb_upload_id": up["thumb_upload_id"], "width": 1200, "height": 1600,
                 "colour_key": "grey"}
            ],
        },
    )
    assert m.status_code == 201, m.text
    o = client.post(
        "/orders",
        json={"type": "tailoring", "customer": {"name": f"{client.tag} Ravi"}, "title": "Sherwani", "total": 12000, "advance": 4000},
    )
    assert o.status_code == 201, o.text
    return {"model": m.json(), "order": o.json(), "photo": photo}


def _run(client, **body) -> dict:
    r = client.post("/exports", json=body)
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["status"] == "queued"
    deadline = time.monotonic() + 240
    while True:
        e = client.get(f"/exports/{job['id']}").json()
        if e["status"] in ("done", "failed") or time.monotonic() > deadline:
            return e
        time.sleep(1.5)


def _download(e: dict) -> httpx.Response:
    assert e["status"] == "done", e
    for wait in (1, 3, 6, 0):  # the bucket now and then answers one request with a 500
        r = httpx.get(e["url"], timeout=120)
        if r.status_code < 500 or not wait:
            break
        time.sleep(wait)
    assert r.status_code == 200
    assert "attachment" in r.headers.get("content-disposition", "")
    return r


@needs_db
def test_stock_xlsx_has_the_model_rows(client, data):
    e = _run(client, kind="stock_xlsx", lang="en")
    assert e["filename"].startswith("stock-list-") and e["filename"].endswith(".xlsx")
    ws = load_workbook(io.BytesIO(_download(e).content))["Stock"]
    mine = [[c.value for c in row] for row in ws.iter_rows(min_row=2) if row[2].value == client.tag]
    assert [(r[7], r[8], r[9]) for r in mine] == [("Grey", "L", 6), ("Grey", "XL", 1), ("Navy", None, None)]
    assert mine[1][10] == "Low stock" and mine[2][10] == "Quantity not entered"


@needs_db
def test_orders_xlsx_in_telugu(client, data):
    e = _run(client, kind="orders_xlsx", lang="te", orders="open")
    assert e["filename"].startswith("orders-open-")
    ws = load_workbook(io.BytesIO(_download(e).content)).active
    assert ws.cell(1, 3).value == "కస్టమర్"
    row = next(r for r in ws.iter_rows(min_row=2, values_only=True) if r[2] == f"{client.tag} Ravi")
    assert row[5] == "కొత్త" and row[7:10] == (12000, 4000, 8000)


@needs_db
def test_photos_zip_whole_shop_and_one_model(client, data):
    for body in ({}, {"model_id": data["model"]["id"]}):
        e = _run(client, kind="photos_zip", **body)
        z = zipfile.ZipFile(io.BytesIO(_download(e).content))
        path = f"{client.tag}/{client.tag} joggers (X 1)/Grey/photo-1.jpg"
        assert path in z.namelist()
        assert z.read(path) == data["photo"]
        if body:
            assert z.namelist() == [path] and "photos-" in e["filename"] and "joggers" in e["filename"]


@needs_db
@pytest.mark.skipif(not HAS_PDF, reason="app/pdf.py is not written yet (PDF agent)")
@pytest.mark.parametrize("body", [{"kind": "stock_pdf"}, {"kind": "orders_pdf", "orders": "all"}, {"kind": "catalogue_pdf"}])
def test_pdf_kinds(client, data, body):
    for lang in ("en", "te"):
        e = _run(client, lang=lang, **body)
        assert _download(e).content.startswith(b"%PDF"), e


@needs_db
@pytest.mark.skipif(not HAS_PDF, reason="app/pdf.py is not written yet (PDF agent)")
def test_catalogue_for_one_model(client, data):
    e = _run(client, kind="catalogue_pdf", model_id=data["model"]["id"])
    assert e["filename"].startswith("catalogue-") and "joggers" in e["filename"]
    assert _download(e).content.startswith(b"%PDF")


@needs_db
def test_bad_requests(client, data):
    assert client.post("/exports", json={"kind": "everything"}).status_code == 422
    assert client.post("/exports", json={"kind": "stock_xlsx", "lang": "hi"}).status_code == 422
    assert client.post("/exports", json={"kind": "stock_xlsx", "model_id": data["model"]["id"]}).status_code == 422
    assert client.post("/exports", json={"kind": "photos_zip", "model_id": 999999999}).status_code == 404
    assert client.get("/exports/999999999").status_code == 404


@needs_db
def test_failed_job_reports_the_error(client, data, monkeypatch):
    import app.exports as exports

    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(exports, "build_stock_xlsx", boom)
    e = _run(client, kind="stock_xlsx")
    assert e["status"] == "failed" and "disk full" in e["error"] and e["url"] is None


@needs_db
def test_recent_list_is_newest_first(client, data):
    items = client.get("/exports", params={"limit": 3}).json()
    assert len(items) <= 3 and items == sorted(items, key=lambda x: x["created_at"], reverse=True)


def test_bucket_errors_are_retried(monkeypatch):
    from botocore.exceptions import ClientError

    import app.exports as exports

    monkeypatch.setattr(exports, "RETRY_WAITS", (0, 0, 0))
    monkeypatch.setattr(exports.time, "sleep", lambda s: None)
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise ClientError({"Error": {"Code": "InternalError"}, "ResponseMetadata": {"HTTPStatusCode": 500}}, "PutObject")
        return "ok"

    assert exports._with_retries(flaky) == "ok" and len(calls) == 3

    def denied():
        raise ClientError({"Error": {"Code": "AccessDenied"}, "ResponseMetadata": {"HTTPStatusCode": 403}}, "PutObject")

    with pytest.raises(ClientError):
        exports._with_retries(denied)
