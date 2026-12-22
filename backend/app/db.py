from __future__ import annotations

import logging
from urllib.parse import urlparse

import asyncpg

from app.config import Settings

logger = logging.getLogger(__name__)

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "postgres", "db"}
_pool: asyncpg.Pool | None = None


def _needs_ssl(database_url: str) -> bool:
    parsed = urlparse(database_url)
    host = (parsed.hostname or "").lower()
    # Local Docker/dev Postgres has no TLS; cloud hosts (Supabase) require it.
    return bool(host) and host not in _LOCAL_HOSTS


async def init_pool(settings: Settings) -> asyncpg.Pool | None:
    global _pool
    if not settings.database_url:
        logger.warning("DATABASE_URL is not set; running without database pool.")
        return None

    # Keep total connections comfortably under Supabase Free's Session pooler limit.
    max_size = 4 if settings.web_concurrency > 1 else 5
    ssl_mode = "require" if _needs_ssl(settings.database_url) else None

    try:
        pool = await asyncpg.create_pool(
            dsn=settings.database_url,
            min_size=1,
            max_size=max_size,
            # Disable prepared statement cache to avoid pooler reset collisions.
            statement_cache_size=0,
            ssl=ssl_mode,
            command_timeout=15,
            timeout=10,
        )
        async with pool.acquire() as conn:
            await conn.fetchval("SELECT 1")
        _pool = pool
        logger.info("Connected to Postgres (max_size=%s, ssl=%s).", max_size, bool(ssl_mode))
        return pool
    except Exception:
        logger.exception("Failed to connect to Postgres on startup.")
        return None


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
        logger.info("Postgres pool closed.")


def get_pool() -> asyncpg.Pool | None:
    return _pool
