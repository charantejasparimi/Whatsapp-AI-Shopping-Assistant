"""Neon AI Gateway via its OpenAI-compatible chat completions endpoint.

No provider keys: the gateway takes the branch-scoped Neon token.
"""

from functools import lru_cache

from openai import AsyncOpenAI

from app.config import get_settings


@lru_cache
def get_ai() -> AsyncOpenAI:
    s = get_settings()
    if not (s.neon_ai_gateway_token and s.neon_ai_gateway_base_url):
        raise RuntimeError("AI Gateway is not configured: run `neon deploy` to pull its token")
    return AsyncOpenAI(
        api_key=s.neon_ai_gateway_token,
        base_url=f"{s.neon_ai_gateway_base_url.rstrip('/')}/v1",
        timeout=60,
    )
