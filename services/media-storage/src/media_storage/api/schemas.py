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
