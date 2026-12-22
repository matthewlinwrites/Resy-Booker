"""Integration tests run against a real Postgres (the docker compose `db` service by default).

The test database is dropped and recreated once per session, migrated with Alembic (so the
migrations themselves are under test), and truncated before each test.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.infra.db import make_sessionmaker

API_DIR = Path(__file__).resolve().parents[1]
TEST_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://resy:resy@localhost:5433/resy_booker_test"
)
TABLES = (
    "venues, venue_external_ids, sources, claims, resolved_fields, discrepancies, jobs, audit_log, "
    "google_tokens, users, bookings, venue_submissions, "
    "lists, list_members, list_picks"
)


async def _recreate_database(url: str) -> bool:
    parsed = make_url(url)
    admin = create_async_engine(
        parsed.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    try:
        async with admin.connect() as conn:
            await conn.execute(text(f'DROP DATABASE IF EXISTS "{parsed.database}" WITH (FORCE)'))
            await conn.execute(text(f'CREATE DATABASE "{parsed.database}"'))
        return True
    except (OSError, ConnectionError):
        return False
    finally:
        await admin.dispose()


@pytest.fixture(scope="session")
def migrated_db() -> str:
    if not asyncio.run(_recreate_database(TEST_URL)):
        pytest.skip(f"Postgres not reachable at {TEST_URL} (run `make db`)")
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_DIR / "alembic"))
    cfg.attributes["database_url"] = TEST_URL
    command.upgrade(cfg, "head")
    return TEST_URL


@pytest.fixture
async def engine(migrated_db: str) -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(migrated_db, poolclass=NullPool)
    async with eng.begin() as conn:
        await conn.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
    yield eng
    await eng.dispose()


@pytest.fixture
def sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return make_sessionmaker(engine)
