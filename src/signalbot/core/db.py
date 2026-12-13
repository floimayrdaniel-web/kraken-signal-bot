"""Async database engine and session handling (PostgreSQL / Supabase, server-side only)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from signalbot.core.config import ConfigError, Settings


def to_async_url(url: str) -> str:
    """Normalise a Postgres URL to the asyncpg driver (Supabase hands out ``postgresql://``)."""
    parsed = make_url(url)
    if parsed.drivername in {"postgres", "postgresql", "postgresql+psycopg2", "postgresql+psycopg"}:
        parsed = parsed.set(drivername="postgresql+asyncpg")
    if parsed.drivername != "postgresql+asyncpg":
        raise ConfigError(
            f"DATABASE_URL must be a PostgreSQL URL, got driver {parsed.drivername!r}"
        )
    return parsed.render_as_string(hide_password=False)


def create_engine(settings: Settings) -> AsyncEngine:
    if settings.database_url is None:
        raise ConfigError("DATABASE_URL is not configured")
    return create_async_engine(
        to_async_url(settings.database_url.get_secret_value()),
        pool_size=settings.db_pool_size,
        pool_pre_ping=True,
        echo=False,
        connect_args={
            "server_settings": {
                "search_path": f"{settings.db_schema},public",
                "application_name": "signalbot",
                "timezone": "UTC",
            },
            # Supabase's transaction pooler (port 6543) does not support prepared statements.
            "statement_cache_size": 0,
        },
    )


def create_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


@asynccontextmanager
async def session_scope(
    factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """Transaction scope: commit on success, roll back on any error."""
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except BaseException:
            await session.rollback()
            raise


async def ping(engine: AsyncEngine) -> bool:
    async with engine.connect() as conn:
        result = await conn.execute(text("SELECT 1"))
        return bool(result.scalar_one() == 1)
