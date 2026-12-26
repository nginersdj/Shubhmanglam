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


@dataclass(frozen=True)
class ProviderTtsOutput:
    """Output returned by a TTS provider adapter."""

    audio_bytes: bytes
    mime_type: str = "audio/wav"
    audio_duration_sec: float | None = None
    estimated_cost_usd_micros: int = 0


@dataclass(frozen=True)
class ConcatAudioResult:
    """Output returned by AudioProcessor.concat_with_pauses."""

    audio_bytes: bytes
    mime_type: str = "audio/ogg; codecs=opus"
    audio_duration_sec: float = 0.0


class SttProviderError(Exception):
    """Transient or permanent error from an STT provider."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code


class TtsProviderError(Exception):
    """Transient or permanent error from a TTS provider."""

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


class TtsProvider(Protocol):
    """Port for TTS speech vendors."""

    provider_id: str

    async def synthesize(
        self,
        text: str,
        *,
        language: str,
        voice_id: str | None,
        speaking_pace: float,
        timeout_sec: float,
    ) -> ProviderTtsOutput: ...


class AudioProcessor(Protocol):
    """Port for audio probing and segment concatenation."""

    def probe_duration_sec(
        self,
        audio_bytes: bytes,
        mime_type: str,
    ) -> float | None: ...

    def concat_with_pauses(
        self,
        segments: list[tuple[bytes, float]],
    ) -> ConcatAudioResult: ...


class SttProviderRegistry(Protocol):
    """Port for resolving STT provider adapters by ID."""

    def get_stt(self, provider_id: str) -> SttProvider: ...

    def list_stt_ids(self) -> list[str]: ...


class TtsProviderRegistry(Protocol):
    """Port for resolving TTS provider adapters by ID."""

    def get_tts(self, provider_id: str) -> TtsProvider: ...

    def list_tts_ids(self) -> list[str]: ...
