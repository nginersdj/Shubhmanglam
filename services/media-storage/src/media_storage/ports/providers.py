"""Provider protocols (StorageAdapter, SourceFetcher)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

from media_storage.domain.entities import StorageHealthInfo


@dataclass
class FetchedSourceStream:
    """Result of SourceFetcher.fetch()."""

    content_type: str | None
    chunks: AsyncIterator[bytes]


class StorageAdapter(Protocol):
    """Pluggable binary storage backend interface."""

    backend_name: str

    async def put_stream(
        self,
        storage_key: str,
        chunks: AsyncIterator[bytes],
    ) -> int:
        """Atomically persist bytes under storage_key and return total size_bytes."""
        ...

    def open_stream(self, storage_key: str) -> AsyncIterator[bytes]:
        """Yield file chunks for streaming download."""
        ...

    async def delete(self, storage_key: str) -> None:
        """Idempotently delete object (no error if already absent)."""
        ...

    async def check_health(self) -> StorageHealthInfo:
        """Return availability and disk usage metrics."""
        ...


class SourceFetcher(Protocol):
    """External temporary source URL downloader."""

    async def fetch(
        self,
        source_url: str,
        auth_header: str | None,
        timeout_seconds: float,
        max_retries: int,
    ) -> FetchedSourceStream:
        """Download external source URL with transient retry."""
        ...
