"""Unit tests for shared.kv_store (Case shared#4)."""

from __future__ import annotations

import pytest
from shared.kv_store import InMemoryKeyValueStore, InMemoryLockStore


async def test_shared_4_kv_store_ttl_overwrite_and_cleanup() -> None:
    """shared#4: KeyValueStore expires keys past TTL, overwrites cleanly, cleans up."""
    now = 1000.0
    store = InMemoryKeyValueStore(clock=lambda: now)

    await store.set("short_key", "v1", ttl_seconds=10)
    await store.set("long_key", "stay", ttl_seconds=100)

    # Read before expiry
    now = 1005.0
    assert await store.get("short_key") == "v1"
    assert await store.get("long_key") == "stay"

    # Advance past expiry -> None even before cleanup_expired()
    now = 1011.0
    assert await store.get("short_key") is None
    assert await store.get("long_key") == "stay"

    # Cleanup removes expired entry and keeps live entry
    removed = await store.cleanup_expired()
    assert removed == 1
    assert await store.get("long_key") == "stay"

    # Overwrite refreshes value and TTL
    await store.set("long_key", "updated", ttl_seconds=50)
    now = 1055.0
    assert await store.get("long_key") == "updated"

    # After refreshed TTL expires
    now = 1062.0
    assert await store.get("long_key") is None


async def test_shared_4_in_memory_lock_store_mutual_exclusion() -> None:
    """shared#4: LockStore enforces mutual exclusion and releases on exception."""
    locks = InMemoryLockStore()

    async with locks.acquire("user:usr_1", blocking=False) as first_acquired:
        assert first_acquired is True
        async with locks.acquire("user:usr_1", blocking=False) as second_acquired:
            assert second_acquired is False

    # Released after exiting context
    async with locks.acquire("user:usr_1", blocking=False) as reacquired:
        assert reacquired is True

    # Released on exception
    with pytest.raises(RuntimeError, match="boom"):
        async with locks.acquire("user:usr_2", blocking=False) as acquired:
            assert acquired is True
            raise RuntimeError("boom")

    async with locks.acquire("user:usr_2", blocking=False) as after_err:
        assert after_err is True
