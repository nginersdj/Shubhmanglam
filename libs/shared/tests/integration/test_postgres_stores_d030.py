"""Integration tests for D-030 Postgres stores (Task 0.2-fix1)."""

from __future__ import annotations

import json
import os

from shared.config_store import PostgresConfigRepository, RuntimeConfigStore
from shared.kv_store import PostgresKeyValueStore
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


async def test_02_fix1_5_postgres_kv_store_no_ttl_raw_jsonb_and_delete() -> None:
    """0.2-fix1#5: PostgresKeyValueStore no-TTL, updated_at, raw JSONB, delete."""
    table_name = "test_shared_kv_store_02_fix1"
    engine = create_async_engine(_postgres_dsn(), pool_size=4)
    try:
        kv = PostgresKeyValueStore(engine, table_name=table_name)
        await kv.ensure_table()

        # (a) Store and read back non-expiring circuit-breaker entry
        await kv.set("cb:openai", '{"state":"OPEN"}', ttl_seconds=None)
        assert await kv.get("cb:openai") == '{"state":"OPEN"}'

        # (b) Inspect expires_at IS NULL and updated_at IS NOT NULL directly in SQL
        async with engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        f"SELECT expires_at, updated_at FROM {table_name} "
                        "WHERE key = :key"
                    ),
                    {"key": "cb:openai"},
                )
            ).one()
        assert row.expires_at is None
        assert row.updated_at is not None

        # (c) Insert raw JSONB object via SQL and verify string decode via get()
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    f"INSERT INTO {table_name} "
                    "(key, value_json, expires_at, updated_at) "
                    "VALUES (:key, CAST(:val AS jsonb), NULL, NOW())"
                ),
                {"key": "raw:obj", "val": '{"raw": 1}'},
            )
        raw_val = await kv.get("raw:obj")
        assert isinstance(raw_val, str)
        assert json.loads(raw_val) == {"raw": 1}

        # (d) Delete removes the row
        await kv.delete("cb:openai")
        assert await kv.get("cb:openai") is None
    finally:
        await _drop_table(engine, table_name)
        await engine.dispose()


async def test_02_fix1_8_postgres_config_upsert_many_none_and_get_all() -> None:
    """0.2-fix1#8: PostgresConfigRepository.upsert_many None & updated_by."""
    table_name = "test_shared_service_config_02_fix1"
    engine = create_async_engine(_postgres_dsn(), pool_size=4)
    try:
        repo = PostgresConfigRepository(engine, table_name=table_name)
        await repo.ensure_table()

        defaults = {
            "existing_key": "initial",
            "optional_webhook": "https://old.example",
        }
        store = RuntimeConfigStore(repo=repo, defaults=defaults)
        await store.startup_seed()
        assert await store.get("existing_key") == "initial"

        # Batch upsert: update existing key + set a None value + add a new key
        upserted = await repo.upsert_many(
            {
                "existing_key": "updated_val",
                "optional_webhook": None,
                "new_flag": True,
            },
            updated_by="op_batch_1",
        )
        assert upserted["existing_key"].value == "updated_val"
        assert upserted["optional_webhook"].value is None
        assert upserted["new_flag"].value is True

        store.invalidate()
        all_values = await store.get_all()
        assert all_values == {
            "existing_key": "updated_val",
            "optional_webhook": None,
            "new_flag": True,
        }

        existing_entry = await store.get_entry("existing_key")
        assert existing_entry.updated_by == "op_batch_1"
        none_entry = await store.get_entry("optional_webhook")
        assert none_entry.value is None
        assert none_entry.updated_by == "op_batch_1"
    finally:
        await _drop_table(engine, table_name)
        await engine.dispose()
