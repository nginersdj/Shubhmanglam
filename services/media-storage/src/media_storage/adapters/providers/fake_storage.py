"""In-memory fake StorageAdapter for deterministic unit and contract tests."""

from __future__ import annotations

from collections.abc import AsyncIterator

from media_storage.domain.entities import StorageHealthInfo
from media_storage.domain.errors import (
    StorageObjectMissingError,
    StorageUnavailableError,
)


class FakeStorageAdapter:
    """In-memory StorageAdapter with programmable failure injection."""

    backend_name: str = "fake"

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.put_calls: list[str] = []
        self.delete_calls: list[str] = []
        self.fail_put: bool = False
        self.fail_delete_keys: set[str] = set()
        self.fail_delete_once_keys: set[str] = set()
        self.healthy: bool = True
        self.used_pct: float = 10.0

    async def put_stream(
        self,
        storage_key: str,
        chunks: AsyncIterator[bytes],
    ) -> int:
        if self.fail_put:
            raise StorageUnavailableError("Simulated storage write failure")
        buf = bytearray()
        async for chunk in chunks:
            buf.extend(chunk)
        self.objects[storage_key] = bytes(buf)
        self.put_calls.append(storage_key)
        return len(buf)

    async def open_stream(self, storage_key: str) -> AsyncIterator[bytes]:
        if storage_key not in self.objects:
            raise StorageObjectMissingError(storage_key)
        yield self.objects[storage_key]

    async def delete(self, storage_key: str) -> None:
        self.delete_calls.append(storage_key)
        if storage_key in self.fail_delete_once_keys:
            self.fail_delete_once_keys.remove(storage_key)
            raise StorageUnavailableError("Simulated transient storage delete failure")
        if storage_key in self.fail_delete_keys:
            raise StorageUnavailableError("Simulated storage delete failure")
        self.objects.pop(storage_key, None)

    async def check_health(self) -> StorageHealthInfo:
        total = 1_000_000_000
        used = int(total * (self.used_pct / 100.0))
        return StorageHealthInfo(
            available=self.healthy,
            total_bytes=total,
            used_bytes=used,
            free_bytes=total - used,
            used_pct=self.used_pct,
        )
