from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from signalbot.core.config import Settings, get_settings, load_settings
from signalbot.core.db import create_engine

ROOT = Path(__file__).resolve().parents[2]
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

pytestmark = pytest.mark.integration


@pytest.fixture(scope="session")
def db_settings() -> Settings:
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set")
    schema = f"test_{uuid.uuid4().hex[:10]}"
    return load_settings(database_url=TEST_DATABASE_URL, db_schema=schema, _env_file=None)


@pytest.fixture(scope="session")
def migrated(db_settings: Settings) -> Iterator[Settings]:
    """Run real Alembic migrations into a throwaway schema, drop it afterwards."""
    mp = pytest.MonkeyPatch()
    mp.setenv("DATABASE_URL", TEST_DATABASE_URL or "")
    mp.setenv("DB_SCHEMA", db_settings.db_schema)
    get_settings.cache_clear()
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    try:
        command.upgrade(cfg, "head")
        yield db_settings
    finally:

        async def _drop() -> None:
            engine = create_engine(db_settings)
            async with engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{db_settings.db_schema}" CASCADE'))
            await engine.dispose()

        asyncio.run(_drop())
        mp.undo()


@pytest.fixture
async def engine(migrated: Settings) -> AsyncIterator[AsyncEngine]:
    eng = create_engine(migrated)
    yield eng
    await eng.dispose()
