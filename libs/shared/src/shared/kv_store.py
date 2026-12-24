"""KeyValueStore and LockStore protocols plus InMemory and Postgres implementations."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import (
    Column,
    DateTime,
    MetaData,
    Table,
    Text,
    delete,
    or_,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine


class KeyValueStore(Protocol):
    """TTL-aware key-value store protocol (Postgres in v1, Redis-ready)."""

    async def get(self, key: str) -> str | None: ...

    async def set(
        self,
        key: str,
        value: str,
        ttl_seconds: int | None = None,
    ) -> None: ...

    async def delete(self, key: str) -> None: ...

    async def cleanup_expired(self) -> int: ...


class LockStore(Protocol):
    """Distributed lock protocol (Postgres advisory locks in v1, Redis-ready)."""

    def acquire(
        self,
        key: str,
        *,
        blocking: bool = False,
    ) -> AbstractAsyncContextManager[bool]: ...


class InMemoryKeyValueStore:
    """In-memory KeyValueStore for unit testing."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._entries: dict[str, tuple[str, float | None]] = {}

    async def get(self, key: str) -> str | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if expires_at is not None and self._clock() >= expires_at:
            return None
        return value

    async def set(
        self,
        key: str,
        value: str,
        ttl_seconds: int | None = None,
    ) -> None:
        expires_at = None if ttl_seconds is None else self._clock() + ttl_seconds
        self._entries[key] = (value, expires_at)

    async def delete(self, key: str) -> None:
        self._entries.pop(key, None)

    async def cleanup_expired(self) -> int:
        now = self._clock()
        expired_keys = [
            key
            for key, (_, expires_at) in self._entries.items()
            if expires_at is not None and now >= expires_at
        ]
        for key in expired_keys:
            del self._entries[key]
        return len(expired_keys)


class InMemoryLockStore:
    """In-memory LockStore for unit testing."""

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}

    @asynccontextmanager
    async def acquire(
        self,
        key: str,
        *,
        blocking: bool = False,
    ) -> AsyncIterator[bool]:
        lock = self._locks.setdefault(key, asyncio.Lock())
        acquired = False
        if blocking or not lock.locked():
            await lock.acquire()
            acquired = True
        try:
            yield acquired
        finally:
            if acquired:
                lock.release()


def _advisory_lock_id(key: str) -> int:
    """Hash a string lock key to a deterministic signed 64-bit integer."""
    digest = hashlib.blake2b(key.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, byteorder="big", signed=True)


class PostgresKeyValueStore:
    """PostgreSQL-backed TTL KeyValueStore aligned with D-004 and D-030."""

    def __init__(self, engine: AsyncEngine, *, table_name: str = "kv_store") -> None:
        self._engine = engine
        self._metadata = MetaData()
        self._table = Table(
            table_name,
            self._metadata,
            Column("key", Text, primary_key=True),
            Column("value_json", JSONB, nullable=False),
            Column("expires_at", DateTime(timezone=True), nullable=True),
            Column("updated_at", DateTime(timezone=True), nullable=False),
        )

    async def ensure_table(self) -> None:
        async with self._engine.begin() as conn:
            await conn.run_sync(self._metadata.create_all)

    async def get(self, key: str) -> str | None:
        now = datetime.now(UTC)
        stmt = select(self._table.c.value_json).where(
            self._table.c.key == key,
            or_(
                self._table.c.expires_at.is_(None),
                self._table.c.expires_at > now,
            ),
        )
        async with self._engine.connect() as conn:
            result = await conn.execute(stmt)
            value = result.scalar_one_or_none()
        if value is None:
            return None
        if isinstance(value, str):
            return value
        return json.dumps(value)

    async def set(
        self,
        key: str,
        value: str,
        ttl_seconds: int | None = None,
    ) -> None:
        now = datetime.now(UTC)
        expires_at = (
            None if ttl_seconds is None else now + timedelta(seconds=ttl_seconds)
        )
        stmt = (
            pg_insert(self._table)
            .values(
                key=key,
                value_json=value,
                expires_at=expires_at,
                updated_at=now,
            )
            .on_conflict_do_update(
                index_elements=["key"],
                set_={
                    "value_json": value,
                    "expires_at": expires_at,
                    "updated_at": now,
                },
            )
        )
        async with self._engine.begin() as conn:
            await conn.execute(stmt)

    async def delete(self, key: str) -> None:
        stmt = delete(self._table).where(self._table.c.key == key)
        async with self._engine.begin() as conn:
            await conn.execute(stmt)

    async def cleanup_expired(self) -> int:
        now = datetime.now(UTC)
        stmt = delete(self._table).where(
            self._table.c.expires_at.is_not(None),
            self._table.c.expires_at <= now,
        )
        async with self._engine.begin() as conn:
            result = await conn.execute(stmt)
            return int(result.rowcount or 0)


class PostgresLockStore:
    """PostgreSQL advisory-lock backed LockStore."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @asynccontextmanager
    async def acquire(
        self,
        key: str,
        *,
        blocking: bool = False,
    ) -> AsyncIterator[bool]:
        lock_id = _advisory_lock_id(key)
        async with self._engine.connect() as conn:
            acquired = False
            if blocking:
                await conn.execute(
                    text("SELECT pg_advisory_lock(:lock_id)"),
                    {"lock_id": lock_id},
                )
                acquired = True
            else:
                result = await conn.execute(
                    text("SELECT pg_try_advisory_lock(:lock_id)"),
                    {"lock_id": lock_id},
                )
                acquired = bool(result.scalar_one())
            active_exc: BaseException | None = None
            try:
                yield acquired
            except BaseException as exc:
                active_exc = exc
                raise
            finally:
                if acquired:
                    try:
                        await conn.execute(
                            text("SELECT pg_advisory_unlock(:lock_id)"),
                            {"lock_id": lock_id},
                        )
                    except BaseException:
                        await conn.invalidate()
                        if active_exc is None:
                            raise
