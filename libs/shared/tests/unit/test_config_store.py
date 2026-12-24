"""Unit tests for shared.config_store (Case shared#5)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from shared.config_store import ConfigEntry, RuntimeConfigStore


class FakeConfigRepository:
    """In-memory fake implementing ConfigRepository protocol."""

    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        now = datetime(2026, 12, 24, 0, 0, 0, tzinfo=UTC)
        self.rows: dict[str, ConfigEntry] = {
            k: ConfigEntry(key=k, value=v, updated_at=now, updated_by="seed_override")
            for k, v in (initial or {}).items()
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


async def test_shared_5_runtime_config_seed_cache_ttl_and_invalidation() -> None:
    """shared#5: Seed preserves overrides; 30s cache hits; set/patch invalidates."""
    now = 500.0
    repo = FakeConfigRepository(initial={"max_retries": 9})
    store = RuntimeConfigStore(
        repo=repo,
        defaults={"max_retries": 3, "feature_enabled": True},
        ttl_seconds=30.0,
        clock=lambda: now,
    )

    # (1) Startup seed preserves existing DB override and adds missing defaults
    await store.startup_seed()
    assert repo.rows["max_retries"].value == 9
    assert repo.rows["feature_enabled"].value is True

    # (2) Two reads within 30s hit memory cache (only 1 repo.get_all call)
    assert await store.get("max_retries") == 9
    now = 515.0
    assert await store.get("feature_enabled") is True
    assert repo.get_all_calls == 1

    # (3) External DB mutation is invisible before 30s, visible after 30s
    repo.rows["max_retries"] = ConfigEntry(
        key="max_retries",
        value=12,
        updated_at=datetime.now(UTC),
        updated_by="external_op",
    )
    now = 525.0
    assert await store.get("max_retries") == 9
    assert repo.get_all_calls == 1

    now = 531.0
    assert await store.get("max_retries") == 12
    assert repo.get_all_calls == 2

    # (4) set() and patch() invalidate cache immediately and record audit fields
    updated_entry = await store.set("max_retries", 20, updated_by="op_1")
    assert updated_entry.value == 20
    assert updated_entry.updated_by == "op_1"
    assert updated_entry.updated_at.tzinfo is not None
    assert await store.get("max_retries") == 20

    patched = await store.patch({"feature_enabled": False}, updated_by="op_2")
    assert patched["feature_enabled"].value is False
    assert patched["feature_enabled"].updated_by == "op_2"
    assert await store.get("feature_enabled") is False
    entry = await store.get_entry("feature_enabled")
    assert entry.updated_by == "op_2"
