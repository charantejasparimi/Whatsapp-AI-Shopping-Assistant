"""Groq for every AI feature. The key stays on the server; the app never sees it."""

from functools import lru_cache

from groq import AsyncGroq

from app.config import get_settings


@lru_cache
def get_ai() -> AsyncGroq:
    key = get_settings().groq_api_key
    if not key:
        raise RuntimeError("GROQ_API_KEY is not set")
    return AsyncGroq(api_key=key, timeout=60, max_retries=2)
