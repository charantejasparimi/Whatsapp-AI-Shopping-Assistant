"""Async SQLAlchemy engine on Neon's pooled connection string.

The API is a long-running server, so it uses asyncpg over TCP. Neon's pooler runs
PgBouncer in transaction mode, which can't keep server-side prepared statements,
so asyncpg's statement cache is turned off.
"""

from typing import Annotated
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings

# libpq options asyncpg doesn't understand; TLS is requested with connect_args instead.
_LIBPQ_ONLY = {"sslmode", "channel_binding"}


def to_asyncpg_url(url: str) -> str:
    """Turn a Neon `postgresql://…?sslmode=require` URL into a SQLAlchemy asyncpg URL."""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k not in _LIBPQ_ONLY]
    scheme = "postgresql+asyncpg"
    return urlunsplit((scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


_engine: AsyncEngine | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            to_asyncpg_url(settings.database_url),
            connect_args={"ssl": True, "statement_cache_size": 0},
            pool_pre_ping=True,  # the compute scales to zero; drop dead connections
            pool_size=5,
            max_overflow=5,
        )
    return _engine


def get_sessionmaker() -> async_sessionmaker:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_db():
    async with get_sessionmaker()() as session:
        yield session


Db = Annotated[AsyncSession, Depends(get_db)]
