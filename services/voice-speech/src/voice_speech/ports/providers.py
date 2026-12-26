"""Speech provider and audio processor protocols."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ProviderSttOutput:
    """Output returned by an STT provider adapter."""

    transcript: str
    detected_language: str | None
    audio_duration_sec: float | None = None
    estimated_cost_usd_micros: int = 0


class SttProviderError(Exception):
    """Transient or permanent error from an STT provider."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code


class SttProvider(Protocol):
    """Port for STT speech vendors."""

    provider_id: str

    async def transcribe(
        self,
        audio_bytes: bytes,
        mime_type: str,
        language_hint: str | None,
        noise_filter: bool,
        timeout_sec: float,
    ) -> ProviderSttOutput: ...


class AudioProcessor(Protocol):
    """Port for audio probing and segment concatenation."""

    def probe_duration_sec(
        self,
        audio_bytes: bytes,
        mime_type: str,
    ) -> float | None: ...


class SttProviderRegistry(Protocol):
    """Port for resolving STT provider adapters by ID."""

    def get_stt(self, provider_id: str) -> SttProvider: ...

    def list_stt_ids(self) -> list[str]: ...
