"""Downloads: stock list, catalogue with photos, all photos as a ZIP, orders list.

POST /exports queues a job and returns at once; the file is built in the background, put in
the bucket under exports/YYYY/MM/<token>/<filename>, and GET /exports/{id} then gives a signed
download link (1 hour). The app polls GET /exports/{id} every couple of seconds.
"""

import asyncio
import logging
import secrets
import tempfile
import time
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import quote

from botocore.exceptions import ClientError
from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from app.config import get_settings
from app.db import Db, get_sessionmaker
from app.export_data import (
    SHOP_TZ,
    iter_photos,
    load_catalogue,
    load_order_rows,
    load_stock_rows,
    shop_today,
    slug,
)
from app.export_files import build_orders_xlsx, build_stock_xlsx, build_zip
from app.models import EXPORT_KINDS, Export, Model
from app.storage import get_s3

log = logging.getLogger("shop.exports")
router = APIRouter(prefix="/exports", tags=["exports"])

Kind = Literal["stock_xlsx", "stock_pdf", "catalogue_pdf", "photos_zip", "orders_xlsx", "orders_pdf"]
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CONTENT_TYPES = {"xlsx": XLSX, "pdf": "application/pdf", "zip": "application/zip"}
ONE_MODEL_KINDS = {"catalogue_pdf", "photos_zip"}
ORDER_KINDS = {"orders_xlsx", "orders_pdf"}
URL_TTL = 3600
STALE_AFTER = timedelta(minutes=15)  # a job still "running" after this was cut off by a restart

# Running jobs are kept here so asyncio doesn't garbage-collect them mid-way.
_jobs: set[asyncio.Task] = set()


class ExportIn(BaseModel):
    kind: Kind
    lang: Literal["en", "te"] = "en"
    model_id: int | None = Field(default=None, gt=0)
    orders: Literal["open", "all"] = "open"

    @model_validator(mode="after")
    def _fits_kind(self):
        if self.model_id is not None and self.kind not in ONE_MODEL_KINDS:
            raise ValueError("model_id is only for catalogue_pdf and photos_zip")
        return self


def filename_for(kind: str, day, model_title: str | None = None, which: str = "open") -> str:
    """English ASCII names, e.g. stock-list-2026-12-03.xlsx or catalogue-narrow-fit-joggers-2026-12-03.pdf."""
    d = day.isoformat()
    one = f"-{slug(model_title, 'model')}" if model_title is not None else ""
    return {
        "stock_xlsx": f"stock-list-{d}.xlsx",
        "stock_pdf": f"stock-list-{d}.pdf",
        "catalogue_pdf": f"catalogue{one}-{d}.pdf",
        "photos_zip": f"photos{one}-{d}.zip",
        "orders_xlsx": f"orders-{which}-{d}.xlsx",
        "orders_pdf": f"orders-{which}-{d}.pdf",
    }[kind]


def content_disposition(filename: str) -> str:
    ascii_name = filename.encode("ascii", "replace").decode().replace('"', "")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


def _signed(e: Export) -> str:
    return get_s3().generate_presigned_url(
        "get_object",
        Params={
            "Bucket": get_settings().neon_storage_bucket,
            "Key": e.object_key,
            "ResponseContentDisposition": content_disposition(e.filename or "download"),
            "ResponseContentType": e.content_type or "application/octet-stream",
        },
        ExpiresIn=URL_TTL,
    )


def _out(e: Export) -> dict:
    return {
        "id": e.id,
        "kind": e.kind,
        "lang": e.lang,
        "params": e.params or {},
        "status": e.status,
        "filename": e.filename,
        "bytes": e.bytes,
        "error": e.error,
        "created_at": e.created_at.isoformat() if e.created_at else None,
        "finished_at": e.finished_at.isoformat() if e.finished_at else None,
        "url": _signed(e) if e.status == "done" and e.object_key else None,
    }


def _expire_stale(e: Export) -> bool:
    """A job left queued/running by a server restart never finishes: show it as failed."""
    if e.status in ("queued", "running") and e.created_at and datetime.now(UTC) - e.created_at > STALE_AFTER:
        e.status, e.error, e.finished_at = "failed", "Interrupted. Please try again.", datetime.now(UTC)
        return True
    return False


# --- building --------------------------------------------------------------------------------
# Object storage sometimes answers a single request with a short-lived "InternalError"; a whole
# download shouldn't fail for that, so bucket reads and writes are retried with growing waits.
RETRY_WAITS = (1, 2, 4, 8, 15)


def _with_retries(action):
    for wait in (*RETRY_WAITS, None):
        try:
            return action()
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            status_code = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
            if wait is None or not (code in ("InternalError", "SlowDown", "ServiceUnavailable") or status_code >= 500):
                raise
            log.warning("bucket %s, retrying in %ss", code or status_code, wait)
            time.sleep(wait)


def _fetch_photo(key: str) -> bytes:
    bucket = get_settings().neon_storage_bucket
    return _with_retries(lambda: get_s3().get_object(Bucket=bucket, Key=key)["Body"].read())


def _put(key: str, body, content_type: str, filename: str) -> None:
    extra = {"ContentType": content_type, "ContentDisposition": content_disposition(filename)}
    bucket = get_settings().neon_storage_bucket

    def once():
        if isinstance(body, bytes):
            get_s3().put_object(Bucket=bucket, Key=key, Body=body, **extra)
        else:
            body.seek(0)
            get_s3().upload_fileobj(body, bucket, key, ExtraArgs=extra)

    _with_retries(once)


async def _build(e: Export) -> tuple[object, int]:
    """Return (bytes or a file object, size)."""
    s = get_settings()
    now = datetime.now(SHOP_TZ)
    params = e.params or {}
    async with get_sessionmaker()() as db:
        if e.kind in ("stock_xlsx", "stock_pdf"):
            rows = await load_stock_rows(db, e.lang)
        elif e.kind in ORDER_KINDS:
            rows = await load_order_rows(db, e.lang, params.get("orders", "open"))
        elif e.kind == "catalogue_pdf":
            rows = await load_catalogue(db, e.lang, params.get("model_id"))
        else:
            rows = await iter_photos(db, params.get("model_id"))

    if e.kind == "stock_xlsx":
        data = await asyncio.to_thread(build_stock_xlsx, rows, e.lang, s.shop_name, now)
    elif e.kind == "orders_xlsx":
        data = await asyncio.to_thread(build_orders_xlsx, rows, e.lang, s.shop_name, now)
    elif e.kind == "stock_pdf":
        from app import pdf

        data = await asyncio.to_thread(pdf.render_stock_list, rows, e.lang, s.shop_name, now)
    elif e.kind == "orders_pdf":
        from app import pdf

        data = await asyncio.to_thread(pdf.render_orders_list, rows, e.lang, s.shop_name, now, params.get("orders", "open"))
    elif e.kind == "catalogue_pdf":
        from app import pdf

        data = await asyncio.to_thread(pdf.render_catalogue, rows, e.lang, s.shop_name, now, _fetch_photo)
    else:  # photos_zip: written to a temporary file, since all photos can be large
        tmp = tempfile.TemporaryFile()
        await asyncio.to_thread(build_zip, rows, _fetch_photo, tmp)
        size = tmp.tell()
        return tmp, size
    return data, len(data)


async def run_export(export_id: int) -> None:
    async with get_sessionmaker()() as db:
        e = await db.get(Export, export_id)
        if e is None:
            return
        e.status = "running"
        await db.commit()
        try:
            body, size = await _build(e)
            key = f"exports/{datetime.now(SHOP_TZ):%Y/%m}/{secrets.token_hex(8)}/{e.filename}"
            try:
                await asyncio.to_thread(_put, key, body, e.content_type, e.filename)
            finally:
                if hasattr(body, "close"):
                    body.close()
            e.status, e.object_key, e.bytes = "done", key, size
        except Exception as exc:  # noqa: BLE001 - any failure is shown on the job
            log.exception("export %s (%s) failed", e.id, e.kind)
            await db.rollback()
            e = await db.get(Export, export_id)
            e.status, e.error = "failed", f"{type(exc).__name__}: {str(exc)[:200]}"
        e.finished_at = datetime.now(UTC)
        await db.commit()


def _start(export_id: int) -> None:
    task = asyncio.get_running_loop().create_task(run_export(export_id))
    _jobs.add(task)
    task.add_done_callback(_jobs.discard)


# --- routes ----------------------------------------------------------------------------------
@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def create_export(body: ExportIn, db: Db):
    title = None
    if body.model_id is not None:
        m = await db.get(Model, body.model_id)
        if m is None or m.archived_at is not None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Model not found")
        title = m.title_en
    params: dict = {}
    if body.model_id is not None:
        params["model_id"] = body.model_id
    if body.kind in ORDER_KINDS:
        params["orders"] = body.orders
    filename = filename_for(body.kind, shop_today(), title, body.orders)
    e = Export(
        kind=body.kind,
        lang=body.lang,
        params=params,
        status="queued",
        filename=filename,
        content_type=CONTENT_TYPES[filename.rsplit(".", 1)[1]],
    )
    db.add(e)
    await db.commit()
    _start(e.id)
    return {"id": e.id, "kind": e.kind, "status": e.status}


@router.get("")
async def list_exports(db: Db, limit: int = Query(default=10, ge=1, le=50)):
    rows = (await db.execute(select(Export).order_by(Export.created_at.desc(), Export.id.desc()).limit(limit))).scalars().all()
    if any([_expire_stale(e) for e in rows]):
        await db.commit()
    return [_out(e) for e in rows]


@router.get("/{export_id}")
async def get_export(export_id: int, db: Db):
    e = await db.get(Export, export_id)
    if e is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Download not found")
    if _expire_stale(e):
        await db.commit()
    return _out(e)


assert set(EXPORT_KINDS) == set(Kind.__args__), "export kinds out of step with the database check"  # noqa: S101
