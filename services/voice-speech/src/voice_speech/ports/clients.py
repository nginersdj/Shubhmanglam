"""External service client protocols for voice-speech."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class TempLinkInfo:
    """Response from media-storage POST /v1/media/{id}/temp-link."""

    temp_url: str
    file_type: str


@dataclass(frozen=True)
class MediaUploadResult:
    """Response from media-storage POST /v1/media."""

    media_id: str
    file_type: str
    size_bytes: int | None = None


@dataclass(frozen=True)
class LlmRewriteResult:
    """Outcome from llm POST /v1/generate for task_type=script_rewrite."""

    status: str
    text: str | None = None
    error_message: str | None = None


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

    async def store_media(
        self,
        data: bytes,
        *,
        category: str,
        file_type: str,
        filename: str,
        idempotency_key: str,
        trace_id: str,
    ) -> MediaUploadResult: ...


class LlmClient(Protocol):
    """Port for llm service HTTP client (script_rewrite)."""

    async def rewrite_script(
        self,
        *,
        instructions: str,
        source_text: str,
        trace_id: str,
        turn_id: str | None = None,
        timeout_sec: int = 45,
        max_output_length: int = 2500,
    ) -> LlmRewriteResult: ...
