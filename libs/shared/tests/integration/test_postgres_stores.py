"""Integration tests for Postgres-backed stores in libs/shared (Cases #4b, #5b)."""

from __future__ import annotations

import asyncio
import os

import pytest
from shared.config_store import PostgresConfigRepository, RuntimeConfigStore
from shared.kv_store import PostgresKeyValueStore, PostgresLockStore
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


def _postgres_dsn() -> str:
    user = os.environ.get("POSTGRES_USER", "postgres")
    password = os.environ.get("POSTGRES_PASSWORD", "postgres")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "5433")
    return f"postgresql+asyncpg://{user}:{password}@{host}:{port}/postgres"


async def _drop_table(engine: AsyncEngine, table_name: str) -> None:
    async with engine.begin() as conn:
        await conn.execute(text(f"DROP TABLE IF EXISTS {table_name}"))


async def test_shared_4b_postgres_kv_store_and_advisory_lock_store() -> None:
    """shared#4b: PostgresKeyValueStore TTL/cleanup and PostgresLockStore exclusion."""
    table_name = "test_shared_kv_store_4b"
    engine = create_async_engine(_postgres_dsn(), pool_size=4)
    try:
        kv = PostgresKeyValueStore(engine, table_name=table_name)
        await kv.ensure_table()

        await kv.set("short_key", "ephemeral", ttl_seconds=1)
        await kv.set("long_key", "persistent", ttl_seconds=60)
        assert await kv.get("short_key") == "ephemeral"
        assert await kv.get("long_key") == "persistent"

        await asyncio.sleep(1.2)
        assert await kv.get("short_key") is None
        assert await kv.get("long_key") == "persistent"

        removed = await kv.cleanup_expired()
        assert removed >= 1
        assert await kv.get("long_key") == "persistent"

        # Advisory locks across separate connections
        lock_store = PostgresLockStore(engine)
        lock_key = "test:shared:4b:lock"

        async with lock_store.acquire(lock_key, blocking=False) as acquired_a:
            assert acquired_a is True
            async with lock_store.acquire(lock_key, blocking=False) as acquired_b:
                assert acquired_b is False

        # After A releases, B succeeds
        async with lock_store.acquire(lock_key, blocking=False) as acquired_b_after:
            assert acquired_b_after is True

        # Lock is released even if holder raises an exception
        with pytest.raises(RuntimeError, match="holder_crash"):
            async with lock_store.acquire(lock_key, blocking=False) as acquired_err:
                assert acquired_err is True
                raise RuntimeError("holder_crash")

        async with lock_store.acquire(lock_key, blocking=False) as acquired_recovered:
            assert acquired_recovered is True
    finally:
        await _drop_table(engine, table_name)
        await engine.dispose()


async def test_shared_5b_postgres_runtime_config_persists_across_restart() -> None:
    """shared#5b: RuntimeConfigStore persists overrides across restart and re-seed."""
    table_name = "test_shared_service_config_5b"
    engine = create_async_engine(_postgres_dsn(), pool_size=4)
    try:
        repo_before = PostgresConfigRepository(engine, table_name=table_name)
        await repo_before.ensure_table()

        defaults = {"timeout_sec": 30, "feature_enabled": True}
        store_before = RuntimeConfigStore(repo=repo_before, defaults=defaults)
        await store_before.startup_seed()
        assert await store_before.get("timeout_sec") == 30

        updated = await store_before.set("timeout_sec", 45, updated_by="op_1")
        assert updated.value == 45
        assert updated.updated_by == "op_1"

        # Simulate container restart with a fresh repository + store instance
        repo_after = PostgresConfigRepository(engine, table_name=table_name)
        store_after = RuntimeConfigStore(repo=repo_after, defaults=defaults)
        await store_after.startup_seed()

        assert await store_after.get("timeout_sec") == 45
        entry = await store_after.get_entry("timeout_sec")
        assert entry.updated_by == "op_1"
        assert entry.updated_at.tzinfo is not None
        assert await store_after.get("feature_enabled") is True
    finally:
        await _drop_table(engine, table_name)
        await engine.dispose()
