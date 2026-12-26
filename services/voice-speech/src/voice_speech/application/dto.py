"""Internal command and result DTOs for voice-speech use cases."""

from __future__ import annotations

from dataclasses import dataclass

from voice_speech.domain.state_machine import VoiceStatus


@dataclass(frozen=True)
class TranscribeVoiceCommand:
    """Input command for TranscribeVoiceUseCase."""

    audio_media_id: str
    language_hint: str | None
    turn_id: str | None
    part_index: int | None
    trace_id: str


@dataclass(frozen=True)
class TranscribeVoiceResult:
    """Output result from TranscribeVoiceUseCase."""

    status: VoiceStatus
    transcript: str
    detected_language: str | None
    audio_duration_sec: float | None
    from_cache: bool
    turn_id: str | None
    part_index: int | None
