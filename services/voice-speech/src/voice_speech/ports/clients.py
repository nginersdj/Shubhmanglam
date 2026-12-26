"""External service client protocols for voice-speech."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class TempLinkInfo:
    """Response from media-storage POST /v1/media/{id}/temp-link."""

    temp_url: str
    file_type: str


class MediaStorageError(Exception):
    """Typed error raised by MediaStorageClient implementations."""

    def __init__(self, status: str, message: str = "") -> None:
        super().__init__(message or status)
        self.status = status
        self.message = message or status


class MediaStorageClient(Protocol):
    """Port for media-storage HTTP client."""

    async def get_temp_link(
        self,
        media_id: str,
        *,
        trace_id: str,
    ) -> TempLinkInfo: ...

    async def download_bytes(
        self,
        temp_url: str,
        *,
        max_bytes: int,
        trace_id: str,
    ) -> bytes: ...
