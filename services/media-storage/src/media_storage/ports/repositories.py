"""Repository and UnitOfWork protocols for media-storage."""

from __future__ import annotations

from datetime import datetime
from types import TracebackType
from typing import Protocol, Self

from media_storage.domain.entities import (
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


class TempLinkRepository(Protocol):
    """Persistence protocol for temp_access_links."""

    async def get_by_media_id(self, media_id: str) -> TempAccessLink | None: ...

    async def delete_by_media_id(self, media_id: str) -> bool: ...


class IdempotencyRepository(Protocol):
    """Persistence protocol for idempotency_records."""

    async def get(self, idempotency_key: str) -> IdempotencyRecord | None: ...

    async def add(self, record: IdempotencyRecord) -> None: ...


class MediaUnitOfWork(Protocol):
    """Async UnitOfWork bounding repository operations in one DB transaction."""

    media: MediaRepository
    temp_links: TempLinkRepository
    idempotency: IdempotencyRepository

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
