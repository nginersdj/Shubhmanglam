"""Shared test fixtures for astrology-kundli (isolated Postgres test DB)."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

SERVICE_ROOT = Path(__file__).resolve().parents[1]


def _pg_base_url() -> str:
    user = os.environ.get("POSTGRES_USER", "postgres")
    password = os.environ.get("POSTGRES_PASSWORD", "postgres")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "5433")
    return f"postgresql+asyncpg://{user}:{password}@{host}:{port}"


async def _create_test_database(base_url: str, db_name: str) -> None:
    engine = create_async_engine(f"{base_url}/postgres", isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as conn:
            await conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    finally:
        await engine.dispose()


async def _drop_test_database(base_url: str, db_name: str) -> None:
    engine = create_async_engine(f"{base_url}/postgres", isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as conn:
            await conn.execute(
                text(
                    "SELECT pg_terminate_backend(pid) "
                    "FROM pg_stat_activity "
                    "WHERE datname = :db_name AND pid <> pg_backend_pid()"
                ),
                {"db_name": db_name},
            )
            await conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
    finally:
        await engine.dispose()


def _targets_live_db_astrology(database_url: str) -> bool:
    db_name = unquote(urlsplit(database_url).path).rstrip("/").rsplit("/", 1)[-1]
    return db_name.lower() == "db_astrology"


def run_alembic_upgrade(database_url: str) -> None:
    """Run Alembic upgrade head against the given isolated database URL."""
    env = os.environ.copy()
    env["DATABASE_URL"] = database_url
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(SERVICE_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"alembic upgrade head failed (rc={result.returncode}):\n"
            f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )


@pytest.fixture(scope="session")
def upgrade_astrology_db() -> Callable[[str], None]:
    """Return helper that runs alembic upgrade head on an isolated DB."""
    return run_alembic_upgrade


@pytest.fixture(scope="session")
def isolated_astrology_test_database() -> Iterator[str]:
    """Provide an isolated Postgres test DB (never mutates live db_astrology)."""
    existing = os.environ.get("ASTROLOGY_TEST_DATABASE_URL", "").strip()
    if existing:
        if (
            _targets_live_db_astrology(existing)
            and os.environ.get("ALLOW_LIVE_DB_ASTROLOGY_TESTS") != "1"
        ):
            raise RuntimeError(
                "Refusing to run destructive tests against live db_astrology; "
                "unset ASTROLOGY_TEST_DATABASE_URL to use an isolated test DB."
            )
        yield existing
        return

    base_url = _pg_base_url()
    db_name = f"db_astrology_test_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    test_url = f"{base_url}/{db_name}"

    asyncio.run(_create_test_database(base_url, db_name))
    prev_value = os.environ.get("ASTROLOGY_TEST_DATABASE_URL")
    os.environ["ASTROLOGY_TEST_DATABASE_URL"] = test_url
    try:
        yield test_url
    finally:
        if prev_value is None:
            os.environ.pop("ASTROLOGY_TEST_DATABASE_URL", None)
        else:
            os.environ["ASTROLOGY_TEST_DATABASE_URL"] = prev_value
        asyncio.run(_drop_test_database(base_url, db_name))
