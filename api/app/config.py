"""Server settings. Every secret lives here, never in the app.

`neon deploy` writes the Neon variables to the repo root's `.env.local` (or `.env`);
on Render the same names are set as environment variables.
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ROOT / ".env", ROOT / ".env.local", ROOT / "api" / ".env"),
        extra="ignore",
    )

    # Postgres: pooled for the app, direct for Alembic migrations.
    database_url: str
    database_url_unpooled: str | None = None

    # Neon Object Storage (S3-compatible).
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    aws_endpoint_url_s3: str | None = None
    aws_region: str = "us-east-2"
    neon_storage_bucket: str = "uploads"

    # Groq. Text: WhatsApp post parsing and English/Telugu translation.
    # Vision: reading photos. Speech: Telugu voice notes.
    groq_api_key: str | None = None
    ai_model: str = "openai/gpt-oss-120b"
    ai_vision_model: str = "qwen/qwen3.8-27b"
    ai_speech_model: str = "whisper-large-v3"
    # Backup AI for the WhatsApp assistant when Groq fails or is rate limited.
    # OpenAI-compatible; requests ask for zero data retention.
    isoquant_api_key: str | None = None
    ai_primary: str = "isoquant"
    ai_reasoning_effort: str = "low"  # planner thinking: low (~3 s, more accurate) | none (~1.6 s) | high  # "isoquant" (paid) or "groq" (free tier, ~8k tokens/min)
    fallback_ai_url: str = "https://api.isoquant.ai/v1/chat/completions"
    fallback_ai_model: str = "deepseek-v4.1-flash-1017-fast"
    # WhatsApp assistant engine: "v3" (one planner call + checked draft) or "v2" (interpreter
    # + templates). See docs/whatsapp-agent/v3-design.md. Env: WHATSAPP_ENGINE.
    whatsapp_engine: str = "v3"

    # Shop name printed on downloads (stock list, catalogue, orders list). Empty = no name line.
    shop_name: str = ""
    # Shop facts the WhatsApp assistant may tell customers (app/whatsapp_notes.py).
    # Empty = not configured: the assistant says it does not have them recorded.
    shop_address: str = ""
    shop_phone: str = ""
    shop_hours: str = ""
    shop_maps_url: str = ""

    # Isolated QR-only bridge; keys stay server-side.
    whatsapp_bridge_url: str = "http://127.0.0.1:3002"
    whatsapp_bridge_secret: str = ""
    whatsapp_admin_key: str = ""

    # "production" hides the /checks endpoints used to prove each service works.
    app_env: str = "development"

    # Comma-separated origins allowed to call the API from a browser.
    cors_origins: str = "http://localhost:8081,http://localhost:19006"


@lru_cache
def get_settings() -> Settings:
    return Settings()
