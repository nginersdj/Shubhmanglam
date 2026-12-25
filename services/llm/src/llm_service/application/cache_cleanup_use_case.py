"""CacheCleanupUseCase for pruning expired KeyValueStore cache rows."""

from __future__ import annotations

from shared.kv_store import KeyValueStore


class CacheCleanupUseCase:
    """Prunes expired response cache entries from KeyValueStore."""

    def __init__(self, kv_store: KeyValueStore) -> None:
        self._kv_store = kv_store

    async def execute(self) -> int:
        """Delete expired rows from KeyValueStore and return deleted count."""
        return await self._kv_store.cleanup_expired()
