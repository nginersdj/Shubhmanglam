"""Repository and UnitOfWork protocols for media-storage."""

from __future__ import annotations

from datetime import datetime
from types import TracebackType
from typing import Protocol, Self

from media_storage.domain.entities import (
    CategoryUsage,
    CleanupRunSummary,
    IdempotencyRecord,
    MediaRecord,
    TempAccessLink,
)
from media_storage.domain.state_machine import MediaLifecycleStatus


class DuplicateIdempotencyKeyError(Exception):
    """Raised when inserting a duplicate idempotency_key concurrently."""


class MediaRepository(Protocol):
    """Persistence protocol for media_records."""

    async def add(self, record: MediaRecord) -> None: ...

    async def get(self, media_id: str) -> MediaRecord | None: ...

    async def get_for_update(self, media_id: str) -> MediaRecord | None: ...

    async def update_status(
        self,
        media_id: str,
        *,
        status: MediaLifecycleStatus,
        deleted_at: datetime,
        updated_at: datetime,
    ) -> None: ...

    async def get_active_usage_by_category(
        self,
        now_utc: datetime,
    ) -> dict[str, CategoryUsage]: ...


class TempLinkRepository(Protocol):
    """Persistence protocol for temp_access_links."""

    async def get_by_media_id(self, media_id: str) -> TempAccessLink | None: ...

    async def upsert(self, link: TempAccessLink) -> None: ...

    async def get_with_media_by_token(
        self,
        token: str,
    ) -> tuple[TempAccessLink, MediaRecord] | None: ...

    async def increment_access_count(self, media_id: str) -> None: ...

    async def count_active(self, now_utc: datetime) -> int: ...

    async def delete_by_media_id(self, media_id: str) -> bool: ...


class IdempotencyRepository(Protocol):
    """Persistence protocol for idempotency_records."""

    async def get(self, idempotency_key: str) -> IdempotencyRecord | None: ...

    async def add(self, record: IdempotencyRecord) -> None: ...


class CleanupRunRepository(Protocol):
    """Read-only persistence protocol for cleanup_runs metrics."""

    async def get_latest(self) -> CleanupRunSummary | None: ...


class MediaUnitOfWork(Protocol):
    """Async UnitOfWork bounding repository operations in one DB transaction."""

    media: MediaRepository
    temp_links: TempLinkRepository
    idempotency: IdempotencyRepository
    cleanup_runs: CleanupRunRepository

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
