"""Pydantic request and response DTOs for media-storage HTTP API."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class StoreSourceUrlRequest(BaseModel):
    """JSON body for POST /v1/media in source_url mode."""

    model_config = ConfigDict(extra="ignore")

    category: str = Field(min_length=1)
    source_url: str = Field(min_length=1)
    source_auth_header: str | None = None
    file_type: str | None = None
    ttl_seconds: int | None = Field(default=None, ge=1)


class MediaInfoData(BaseModel):
    """Response data payload for GET /v1/media/{media_id}."""

    model_config = ConfigDict(extra="ignore")

    media_id: str
    availability: str
    category: str
    file_type: str
    size_bytes: int
    created_at: datetime
    expires_at: datetime | None = None


class BatchDeleteRequest(BaseModel):
    """JSON body for POST /v1/media/batch-delete."""

    model_config = ConfigDict(extra="ignore")

    media_ids: list[str] = Field(min_length=1, max_length=100)


class TempLinkData(BaseModel):
    """Response data payload for POST /v1/media/{media_id}/temp-link."""

    model_config = ConfigDict(extra="ignore")

    media_id: str
    download_url: str
    expires_at: datetime
    file_type: str
    size_bytes: int


class CategoryUsageData(BaseModel):
    """Per-category active file count and bytes for /v1/admin/metrics."""

    model_config = ConfigDict(extra="ignore")

    count: int
    bytes: int


class DiskUsageData(BaseModel):
    """Disk usage metrics for /v1/admin/metrics."""

    model_config = ConfigDict(extra="ignore")

    total_bytes: int
    used_bytes: int
    free_bytes: int
    used_pct: float


class CleanupRunSummaryData(BaseModel):
    """Latest daily cleanup run stats for /v1/admin/metrics."""

    model_config = ConfigDict(extra="ignore")

    run_id: str
    scheduled_for: datetime
    status: str
    files_deleted: int
    bytes_reclaimed: int
    error_count: int
    started_at: datetime | None = None
    finished_at: datetime | None = None
    last_error: str | None = None


class AdminMetricsData(BaseModel):
    """Response data payload for GET /v1/admin/metrics."""

    model_config = ConfigDict(extra="ignore")

    total_bytes: int
    total_active_files: int
    by_category: dict[str, CategoryUsageData]
    active_temp_links: int
    disk_usage: DiskUsageData
    last_cleanup_run: CleanupRunSummaryData | None = None
    storage_error_count_24h: int
