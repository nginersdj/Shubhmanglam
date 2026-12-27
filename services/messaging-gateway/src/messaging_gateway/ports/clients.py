"""Cross-service client protocols and result types for messaging-gateway."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(slots=True)
class MediaStoreResult:
    """Outcome of POST /v1/media (source URL relay)."""

    status: str
    media_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(slots=True)
class MediaTempLinkResult:
    """Outcome of POST /v1/media/{media_id}/temp-link."""

    status: str
    download_url: str | None = None
    file_type: str | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(slots=True)
class MediaDownloadResult:
    """Outcome of GET {download_url} ephemeral media download."""

    ok: bool
    data: bytes | None = None
    content_type: str | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(slots=True)
class SttResult:
    """Outcome of POST /v1/stt."""

    status: str
    transcript: str | None = None
    detected_language: str | None = None
    audio_duration_sec: float | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(slots=True)
class BrainDeliveryResult:
    """Outcome of delivering a SignalEnvelope to conversation-brain."""

    status_code: int
    ok: bool
    permanent_error: bool = False
    error_message: str | None = None


class MediaStorageClient(Protocol):
    """HTTP client protocol for media-storage (:8007)."""

    async def store_media_from_url(
        self,
        *,
        category: str,
        source_url: str,
        source_auth_header: str | None,
        file_type: str | None,
        idempotency_key: str,
        trace_id: str,
    ) -> MediaStoreResult: ...

    async def get_temp_link(
        self,
        *,
        media_id: str,
        trace_id: str,
    ) -> MediaTempLinkResult: ...

    async def download_temp_bytes(
        self,
        *,
        download_url: str,
        trace_id: str,
    ) -> MediaDownloadResult: ...


class VoiceSpeechClient(Protocol):
    """HTTP client protocol for voice-speech (:8002)."""

    async def transcribe(
        self,
        *,
        audio_media_id: str,
        turn_id: str,
        part_index: int,
        trace_id: str,
        language_hint: str | None = None,
    ) -> SttResult: ...


class ConversationBrainClient(Protocol):
    """HTTP client protocol for conversation-brain (:8004)."""

    async def deliver_signal(
        self,
        *,
        target_path: str,
        payload_json: dict[str, Any],
        event_id: str,
        trace_id: str,
        turn_id: str | None = None,
    ) -> BrainDeliveryResult: ...
