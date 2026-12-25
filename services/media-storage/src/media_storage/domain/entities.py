"""Domain entities and value objects for media-storage."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from media_storage.domain.state_machine import MediaLifecycleStatus


@dataclass(frozen=True)
class CategoryRule:
    """Per-category media retention and validation policy."""

    enabled: bool = True
    ttl_seconds: int | None = None
    max_size_bytes: int | None = None
    allowed_mime_types: tuple[str, ...] = ()


@dataclass(frozen=True)
class MediaRecord:
    """Durable metadata record for a stored binary media object."""

    media_id: str
    category: str
    status: MediaLifecycleStatus
    file_type: str
    size_bytes: int
    sha256: str
    storage_backend: str
    storage_key: str
    source_mode: str
    ttl_seconds: int | None
    expires_at: datetime | None
    created_at: datetime
    deleted_at: datetime | None
    updated_at: datetime


@dataclass(frozen=True)
class TempAccessLink:
    """Single active temporary internal download link per media_id."""

    media_id: str
    token: str
    issued_at: datetime
    expires_at: datetime
    last_extended_at: datetime
    access_count: int = 0


@dataclass(frozen=True)
class IdempotencyRecord:
    """Stored mutation response for at-most-once idempotency replay."""

    idempotency_key: str
    operation: str
    request_hash: str
    http_status: int
    response_json: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True)
class StorageHealthInfo:
    """Underlying storage health and disk capacity snapshot."""

    available: bool
    total_bytes: int
    used_bytes: int
    free_bytes: int
    used_pct: float


@dataclass(frozen=True)
class CategoryUsage:
    """Active file count and total byte usage for one media category."""

    count: int
    bytes: int


@dataclass(frozen=True)
class CleanupRunSummary:
    """Summary of a daily media TTL cleanup run."""

    run_id: str
    scheduled_for: datetime
    status: str
    files_deleted: int
    bytes_reclaimed: int
    error_count: int
    started_at: datetime | None
    finished_at: datetime | None
    last_error: str | None


@dataclass(frozen=True)
class CleanupRun:
    """Full durable cleanup_runs row including lease and retry metadata."""

    run_id: str
    scheduled_for: datetime
    status: str
    locked_until: datetime | None
    attempts: int
    files_deleted: int
    bytes_reclaimed: int
    error_count: int
    started_at: datetime | None
    finished_at: datetime | None
    last_error: str | None


@dataclass(frozen=True)
class StorageMetrics:
    """Aggregated storage usage and operational health metrics."""

    total_bytes: int
    total_active_files: int
    by_category: dict[str, CategoryUsage]
    active_temp_links: int
    disk_usage: StorageHealthInfo
    last_cleanup_run: CleanupRunSummary | None
    storage_error_count_24h: int
