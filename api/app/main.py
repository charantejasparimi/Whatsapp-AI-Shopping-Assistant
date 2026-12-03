import logging
import secrets

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.ai_routes import router as ai_router
from app.config import get_settings
from app.db import get_engine
from app.exports import router as exports_router
from app.options import router as options_router
from app.orders import router as orders_router
from app.stats import router as stats_router
from app.stock import router as stock_router
from app.uploads import router as uploads_router
from app.whatsapp import router as whatsapp_router
from app.whatsapp_contacts import router as whatsapp_contacts_router
from app.whatsapp_agent import owner as whatsapp_agent_router, internal as whatsapp_internal_router

log = logging.getLogger("shop.api")
settings = get_settings()

app = FastAPI(title="Shop API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(stock_router)
app.include_router(stats_router)
app.include_router(options_router)
app.include_router(orders_router)
app.include_router(uploads_router)
app.include_router(ai_router)
app.include_router(whatsapp_router)
app.include_router(whatsapp_contacts_router)
app.include_router(whatsapp_agent_router)
app.include_router(whatsapp_internal_router)
app.include_router(exports_router)


def _fail(service: str, error: Exception) -> HTTPException:
    # Log the detail server-side; never echo connection strings or keys to the client.
    log.exception("%s check failed", service)
    return HTTPException(status_code=503, detail=f"{service} unavailable: {type(error).__name__}")


@app.get("/health")
async def health():
    """The app calls this on launch. It reads the database, so "ok" means Neon answered."""
    try:
        async with get_engine().connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT (SELECT version_num FROM alembic_version LIMIT 1) AS rev, version() AS pg")
                )
            ).one()
    except Exception as e:  # noqa: BLE001
        raise _fail("database", e) from e
    return {"status": "ok", "database": "ok", "migration": row.rev, "postgres": row.pg.split(" ")[1]}


if settings.app_env != "production":

    @app.post("/checks/storage")
    async def check_storage():
        """Write, read back and delete one object in the Neon bucket."""
        from fastapi.concurrency import run_in_threadpool

        from app.storage import get_s3

        bucket = settings.neon_storage_bucket
        key = f"checks/{secrets.token_hex(8)}.txt"
        body = secrets.token_bytes(32)

        def roundtrip() -> bool:
            s3 = get_s3()
            s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType="application/octet-stream")
            try:
                return s3.get_object(Bucket=bucket, Key=key)["Body"].read() == body
            finally:
                s3.delete_object(Bucket=bucket, Key=key)

        try:
            same = await run_in_threadpool(roundtrip)
        except Exception as e:  # noqa: BLE001
            raise _fail("storage", e) from e
        if not same:
            raise HTTPException(503, "storage returned different bytes")
        return {"status": "ok", "bucket": bucket, "bytes": len(body), "roundtrip": "put/get/delete"}

    @app.post("/checks/ai")
    async def check_ai():
        """One tiny completion through Groq."""
        from app.ai import get_ai

        try:
            res = await get_ai().chat.completions.create(
                model=settings.ai_model,
                messages=[{"role": "user", "content": "Translate to Telugu, reply with only the word: Shirt"}],
            )
        except Exception as e:  # noqa: BLE001
            raise _fail("ai", e) from e
        return {"status": "ok", "model": res.model, "reply": (res.choices[0].message.content or "").strip()}
