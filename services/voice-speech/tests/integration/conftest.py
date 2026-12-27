"""Session-scoped isolated Postgres test DB fixture for voice-speech."""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import Iterator
from urllib.parse import unquote, urlsplit

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

_DB_SPECS: tuple[tuple[str, str, str], ...] = (
    ("VOICE_TEST_DATABASE_URL", "db_voice", "ALLOW_LIVE_DB_VOICE_TESTS"),
    ("MEDIA_TEST_DATABASE_URL", "db_media", "ALLOW_LIVE_DB_MEDIA_TESTS"),
    ("LLM_TEST_DATABASE_URL", "db_llm", "ALLOW_LIVE_DB_LLM_TESTS"),
)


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


def _targets_live_db(database_url: str, live_db_name: str) -> bool:
    db_name = unquote(urlsplit(database_url).path).rstrip("/").rsplit("/", 1)[-1]
    return db_name.lower() == live_db_name.lower()


@pytest.fixture(scope="session", autouse=True)
def isolated_voice_test_databases() -> Iterator[dict[str, str]]:
    """Ensure integration tests never truncate or mutate live db_voice/media/llm."""
    base_url = _pg_base_url()
    resolved: dict[str, str] = {}
    created: list[str] = []
    previous_env: dict[str, str | None] = {}

    try:
        for env_var, live_db, allow_env in _DB_SPECS:
            existing = os.environ.get(env_var, "").strip()
            if existing:
                if (
                    _targets_live_db(existing, live_db)
                    and os.environ.get(allow_env) != "1"
                ):
                    raise RuntimeError(
                        "Refusing to run destructive integration tests against "
                        f"live {live_db}; unset {env_var} to use an isolated test DB."
                    )
                resolved[env_var] = existing
                continue

            db_name = f"{live_db}_test_{os.getpid()}_{uuid.uuid4().hex[:8]}"
            test_url = f"{base_url}/{db_name}"
            asyncio.run(_create_test_database(base_url, db_name))
            created.append(db_name)
            previous_env[env_var] = os.environ.get(env_var)
            os.environ[env_var] = test_url
            resolved[env_var] = test_url
    except BaseException:
        for env_var, prev_value in previous_env.items():
            if prev_value is None:
                os.environ.pop(env_var, None)
            else:
                os.environ[env_var] = prev_value
        for db_name in reversed(created):
            asyncio.run(_drop_test_database(base_url, db_name))
        raise

    try:
        yield resolved
    finally:
        for env_var, prev_value in previous_env.items():
            if prev_value is None:
                os.environ.pop(env_var, None)
            else:
                os.environ[env_var] = prev_value
        for db_name in reversed(created):
            asyncio.run(_drop_test_database(base_url, db_name))
