"""Repository and UnitOfWork protocols for media-storage."""

from __future__ import annotations

from datetime import datetime
from types import TracebackType
from typing import Protocol, Self

from media_storage.domain.entities import (
    CategoryUsage,
    CleanupRun,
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

    async def list_expired_active(
        self,
        now_utc: datetime,
        *,
        limit: int = 100,
        exclude_ids: frozenset[str] = frozenset(),
    ) -> list[MediaRecord]: ...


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

    async def delete_expired_before(self, cutoff_utc: datetime) -> int: ...


class IdempotencyRepository(Protocol):
    """Persistence protocol for idempotency_records."""

    async def get(self, idempotency_key: str) -> IdempotencyRecord | None: ...

    async def add(self, record: IdempotencyRecord) -> None: ...

    async def delete_created_before(self, cutoff_utc: datetime) -> int: ...


class CleanupRunRepository(Protocol):
    """Persistence protocol for cleanup_runs durable job table."""

    async def get_latest(self) -> CleanupRunSummary | None: ...

    async def get_by_id(self, run_id: str) -> CleanupRun | None: ...

    async def ensure_scheduled_run(
        self,
        *,
        run_id: str,
        scheduled_for: datetime,
    ) -> CleanupRun | None: ...

    async def claim_due_run(
        self,
        *,
        now_utc: datetime,
        lease_until: datetime,
        max_attempts: int = 3,
    ) -> CleanupRun | None: ...

    async def extend_lease(
        self,
        run_id: str,
        *,
        locked_until: datetime,
    ) -> None: ...

    async def mark_completed(
        self,
        run_id: str,
        *,
        files_deleted: int,
        bytes_reclaimed: int,
        error_count: int,
        finished_at: datetime,
    ) -> None: ...

    async def mark_failed_attempt(
        self,
        run_id: str,
        *,
        status: str,
        last_error: str,
        finished_at: datetime | None = None,
        files_deleted: int | None = None,
        bytes_reclaimed: int | None = None,
        error_count: int | None = None,
    ) -> None: ...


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
