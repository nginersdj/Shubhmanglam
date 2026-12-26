"""Session-scoped isolated Postgres test DB fixture for orders-payments."""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import Iterator
from urllib.parse import unquote, urlsplit

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine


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


def _targets_live_db_orders(database_url: str) -> bool:
    db_name = unquote(urlsplit(database_url).path).rstrip("/").rsplit("/", 1)[-1]
    return db_name.lower() == "db_orders"


@pytest.fixture(scope="session", autouse=True)
def isolated_orders_test_database() -> Iterator[str]:
    """Ensure integration tests never truncate or mutate live db_orders."""
    existing = os.environ.get("ORDERS_TEST_DATABASE_URL", "").strip()
    if existing:
        if (
            _targets_live_db_orders(existing)
            and os.environ.get("ALLOW_LIVE_DB_ORDERS_TESTS") != "1"
        ):
            raise RuntimeError(
                "Refusing to run destructive integration tests against live db_orders; "
                "unset ORDERS_TEST_DATABASE_URL to use an isolated test DB."
            )
        yield existing
        return

    base_url = _pg_base_url()
    db_name = f"db_orders_test_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    test_url = f"{base_url}/{db_name}"

    asyncio.run(_create_test_database(base_url, db_name))
    prev_value = os.environ.get("ORDERS_TEST_DATABASE_URL")
    os.environ["ORDERS_TEST_DATABASE_URL"] = test_url
    try:
        yield test_url
    finally:
        if prev_value is None:
            os.environ.pop("ORDERS_TEST_DATABASE_URL", None)
        else:
            os.environ["ORDERS_TEST_DATABASE_URL"] = prev_value
        asyncio.run(_drop_test_database(base_url, db_name))
