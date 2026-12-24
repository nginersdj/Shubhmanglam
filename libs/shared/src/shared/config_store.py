"""RuntimeConfigStore with 30s in-memory cache and Postgres repository."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable

from sqlalchemy import Column, DateTime, MetaData, Table, Text, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine


@dataclass(frozen=True)
class ConfigEntry:
    """Single runtime configuration entry."""

    key: str
    value: Any
    updated_at: datetime
    updated_by: str


class ConfigRepository(Protocol):
    """Persistence protocol for service_config table."""

    async def get_all(self) -> dict[str, ConfigEntry]: ...

    async def seed_missing(
        self,
        defaults: dict[str, Any],
        *,
        updated_by: str = "system",
    ) -> None: ...

    async def upsert(
        self,
        key: str,
        value: Any,
        *,
        updated_by: str,
    ) -> ConfigEntry: ...


@runtime_checkable
class _BatchUpsertRepository(Protocol):
    """Optional atomic batch upsert extension for ConfigRepository."""

    async def upsert_many(
        self,
        updates: dict[str, Any],
        *,
        updated_by: str,
    ) -> dict[str, ConfigEntry]: ...


class PostgresConfigRepository:
    """PostgreSQL implementation of ConfigRepository for service_config."""

    def __init__(
        self,
        engine: AsyncEngine,
        *,
        table_name: str = "service_config",
    ) -> None:
        self._engine = engine
        self._metadata = MetaData()
        self._table = Table(
            table_name,
            self._metadata,
            Column("key", Text, primary_key=True),
            Column("value_json", JSONB, nullable=False),
            Column("updated_at", DateTime(timezone=True), nullable=False),
            Column("updated_by", Text, nullable=False),
        )

    async def ensure_table(self) -> None:
        async with self._engine.begin() as conn:
            await conn.run_sync(self._metadata.create_all)

    async def get_all(self) -> dict[str, ConfigEntry]:
        stmt = select(
            self._table.c.key,
            self._table.c.value_json,
            self._table.c.updated_at,
            self._table.c.updated_by,
        )
        async with self._engine.connect() as conn:
            result = await conn.execute(stmt)
            rows = result.all()
        return {
            str(row.key): ConfigEntry(
                key=str(row.key),
                value=row.value_json,
                updated_at=row.updated_at,
                updated_by=str(row.updated_by),
            )
            for row in rows
        }

    async def seed_missing(
        self,
        defaults: dict[str, Any],
        *,
        updated_by: str = "system",
    ) -> None:
        if not defaults:
            return
        now = datetime.now(UTC)
        rows = [
            {
                "key": key,
                "value_json": value,
                "updated_at": now,
                "updated_by": updated_by,
            }
            for key, value in defaults.items()
        ]
        stmt = (
            pg_insert(self._table)
            .values(rows)
            .on_conflict_do_nothing(index_elements=["key"])
        )
        async with self._engine.begin() as conn:
            await conn.execute(stmt)

    async def upsert(
        self,
        key: str,
        value: Any,
        *,
        updated_by: str,
    ) -> ConfigEntry:
        entries = await self.upsert_many({key: value}, updated_by=updated_by)
        return entries[key]

    async def upsert_many(
        self,
        updates: dict[str, Any],
        *,
        updated_by: str,
    ) -> dict[str, ConfigEntry]:
        if not updates:
            return {}
        now = datetime.now(UTC)
        rows = [
            {
                "key": key,
                "value_json": value,
                "updated_at": now,
                "updated_by": updated_by,
            }
            for key, value in updates.items()
        ]
        insert_stmt = pg_insert(self._table).values(rows)
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["key"],
            set_={
                "value_json": insert_stmt.excluded.value_json,
                "updated_at": insert_stmt.excluded.updated_at,
                "updated_by": insert_stmt.excluded.updated_by,
            },
        )
        async with self._engine.begin() as conn:
            await conn.execute(stmt)
        return {
            key: ConfigEntry(
                key=key,
                value=value,
                updated_at=now,
                updated_by=updated_by,
            )
            for key, value in updates.items()
        }


class RuntimeConfigStore:
    """Cached runtime configuration store with 30s TTL and immediate invalidation."""

    def __init__(
        self,
        repo: ConfigRepository,
        defaults: dict[str, Any],
        *,
        ttl_seconds: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._repo = repo
        self._defaults = dict(defaults)
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._cache: dict[str, ConfigEntry] | None = None
        self._cache_expires_at: float = 0.0
        self._cache_version: int = 0

    def invalidate(self) -> None:
        """Clear the in-memory cache immediately."""
        self._cache = None
        self._cache_expires_at = 0.0
        self._cache_version += 1

    async def _load_entries(self) -> dict[str, ConfigEntry]:
        now = self._clock()
        if self._cache is not None and now < self._cache_expires_at:
            return self._cache
        version = self._cache_version
        loaded = await self._repo.get_all()
        if self._cache_version == version:
            self._cache = loaded
            self._cache_expires_at = self._clock() + self._ttl_seconds
        return loaded

    async def startup_seed(self) -> None:
        await self._repo.seed_missing(self._defaults, updated_by="system")
        self.invalidate()

    async def get(self, key: str) -> Any:
        entries = await self._load_entries()
        if key in entries:
            return entries[key].value
        if key in self._defaults:
            return self._defaults[key]
        raise KeyError(f"Unknown config key: {key!r}")

    async def get_entry(self, key: str) -> ConfigEntry:
        entries = await self._load_entries()
        if key in entries:
            return entries[key]
        raise KeyError(f"Unknown config key: {key!r}")

    async def get_all(self) -> dict[str, Any]:
        entries = await self._load_entries()
        merged = dict(self._defaults)
        for key, entry in entries.items():
            merged[key] = entry.value
        return merged

    async def set(self, key: str, value: Any, *, updated_by: str) -> ConfigEntry:
        entry = await self._repo.upsert(key, value, updated_by=updated_by)
        self.invalidate()
        return entry

    async def patch(
        self,
        updates: dict[str, Any],
        *,
        updated_by: str,
    ) -> dict[str, ConfigEntry]:
        if isinstance(self._repo, _BatchUpsertRepository):
            results = await self._repo.upsert_many(updates, updated_by=updated_by)
            self.invalidate()
            return results
        results = {}
        try:
            for key, value in updates.items():
                results[key] = await self._repo.upsert(
                    key,
                    value,
                    updated_by=updated_by,
                )
        finally:
            self.invalidate()
        return results
