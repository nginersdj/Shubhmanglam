"""Unit tests for D-030 store behaviors in libs/shared (Task 0.2-fix1)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, cast

import pytest
from shared.config_store import ConfigEntry, RuntimeConfigStore
from shared.kv_store import InMemoryKeyValueStore, PostgresLockStore
from sqlalchemy.ext.asyncio import AsyncEngine


class _FakeScalarResult:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar_one(self) -> Any:
        return self._value


class _FakeUnlockFailingConnection:
    def __init__(self) -> None:
        self.executed_sql: list[str] = []
        self.invalidated = False

    async def execute(
        self,
        statement: Any,
        params: dict[str, Any] | None = None,
    ) -> _FakeScalarResult:
        sql = str(statement)
        self.executed_sql.append(sql)
        if "pg_advisory_unlock" in sql:
            raise OSError("connection dropped during unlock")
        return _FakeScalarResult(True)

    async def invalidate(self) -> None:
        self.invalidated = True


class _FakeAsyncEngine:
    def __init__(self, conn: _FakeUnlockFailingConnection) -> None:
        self._conn = conn

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[_FakeUnlockFailingConnection]:
        yield self._conn


class _FakeConfigRepository:
    def __init__(self, initial: dict[str, Any]) -> None:
        now = datetime(2026, 12, 24, 0, 0, 0, tzinfo=UTC)
        self.rows: dict[str, ConfigEntry] = {
            k: ConfigEntry(key=k, value=v, updated_at=now, updated_by="seed")
            for k, v in initial.items()
        }
        self.get_all_calls = 0

    async def get_all(self) -> dict[str, ConfigEntry]:
        self.get_all_calls += 1
        return dict(self.rows)

    async def seed_missing(
        self,
        defaults: dict[str, Any],
        *,
        updated_by: str = "system",
    ) -> None:
        now = datetime.now(UTC)
        for key, value in defaults.items():
            if key not in self.rows:
                self.rows[key] = ConfigEntry(
                    key=key,
                    value=value,
                    updated_at=now,
                    updated_by=updated_by,
                )

    async def upsert(
        self,
        key: str,
        value: Any,
        *,
        updated_by: str,
    ) -> ConfigEntry:
        entry = ConfigEntry(
            key=key,
            value=value,
            updated_at=datetime.now(UTC),
            updated_by=updated_by,
        )
        self.rows[key] = entry
        return entry


async def test_02_fix1_4_in_memory_kv_store_no_ttl_and_delete() -> None:
    """0.2-fix1#4: InMemoryKeyValueStore supports ttl_seconds=None and delete()."""
    now = 100.0
    store = InMemoryKeyValueStore(clock=lambda: now)

    await store.set("k_persist", "val", ttl_seconds=None)
    assert await store.get("k_persist") == "val"

    # Advance clock far into the future and run cleanup; non-expiring key remains
    now = 999_999.0
    assert await store.cleanup_expired() == 0
    assert await store.get("k_persist") == "val"

    # Deleting existing key removes it; deleting missing key does not raise
    await store.delete("k_persist")
    assert await store.get("k_persist") is None
    await store.delete("missing_key")


async def test_02_fix1_6_postgres_lock_store_invalidates_on_unlock_error() -> None:
    """0.2-fix1#6: PostgresLockStore invalidates connection on unlock error."""
    fake_conn = _FakeUnlockFailingConnection()
    fake_engine = _FakeAsyncEngine(fake_conn)
    lock_store = PostgresLockStore(cast(AsyncEngine, fake_engine))

    with pytest.raises(OSError, match="connection dropped during unlock"):
        async with lock_store.acquire("lock:tainted", blocking=False) as acquired:
            assert acquired is True

    assert fake_conn.invalidated is True
    assert any("pg_advisory_unlock" in sql for sql in fake_conn.executed_sql)


async def test_02_fix1_7_runtime_config_get_all_invalidate_and_unknown_key() -> None:
    """0.2-fix1#7: RuntimeConfigStore get_all(), invalidate(), and KeyError."""
    now = 200.0
    repo = _FakeConfigRepository({"alpha": 1, "beta": "two"})
    store = RuntimeConfigStore(
        repo=repo,
        defaults={"alpha": 0, "beta": "default"},
        ttl_seconds=30.0,
        clock=lambda: now,
    )

    # (a) get_all() returns both keys
    all_values = await store.get_all()
    assert all_values == {"alpha": 1, "beta": "two"}
    assert repo.get_all_calls == 1

    # (b) Underlying change + invalidate() immediately reloads without waiting 30s
    repo.rows["alpha"] = ConfigEntry(
        key="alpha",
        value=99,
        updated_at=datetime.now(UTC),
        updated_by="external_op",
    )
    now = 205.0
    assert await store.get("alpha") == 1
    assert repo.get_all_calls == 1

    store.invalidate()
    assert await store.get("alpha") == 99
    assert repo.get_all_calls == 2

    # (c) Unknown key raises KeyError
    with pytest.raises(KeyError):
        await store.get("unknown_key")
