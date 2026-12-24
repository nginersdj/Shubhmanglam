"""Internal command and result dataclasses for media-storage use cases."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class StoreMediaCommand:
    """Command for StoreMediaUseCase (direct upload or source_url)."""

    category: str
    source_mode: str  # "direct_upload" | "source_url"
    idempotency_key: str
    caller_service: str
    explicit_file_type: str | None = None
    content_type: str | None = None
    ttl_seconds: int | None = None
    chunks: AsyncIterator[bytes] | None = None
    source_url: str | None = None
    source_auth_header: str | None = None


@dataclass(frozen=True)
class MediaInfoResult:
    """Result of GetMediaInfoUseCase."""

    media_id: str
    availability: str
    category: str
    file_type: str
    size_bytes: int
    created_at: datetime
    expires_at: datetime | None


@dataclass(frozen=True)
class BatchDeleteItemResult:
    """Per-item outcome inside BatchDeleteResult."""

    media_id: str
    status: str


@dataclass(frozen=True)
class UseCaseResponse:
    """Envelope + HTTP status returned by idempotent mutation use cases."""

    http_status: int
    envelope_json: dict[str, Any]


@dataclass(frozen=True)
class TempLinkResult:
    """Result of IssueTempLinkUseCase."""

    media_id: str
    download_url: str
    expires_at: datetime
    file_type: str
    size_bytes: int


@dataclass(frozen=True)
class DownloadMediaResult:
    """Result of DownloadMediaUseCase for streaming binary response."""

    file_type: str
    size_bytes: int
    chunks: AsyncIterator[bytes]
