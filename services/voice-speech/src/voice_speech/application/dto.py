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


@dataclass(frozen=True)
class GenerateVoiceCommand:
    """Input command for GenerateVoiceUseCase."""

    text: str
    language: str
    persona_profile_id: str | None
    priority: str
    extended_mode: bool
    include_final_script: bool
    protected_terms: list[str]
    turn_id: str | None
    part_index: int | None
    trace_id: str


@dataclass(frozen=True)
class GenerateVoiceResult:
    """Output result from GenerateVoiceUseCase."""

    status: VoiceStatus
    audio_media_id: str | None
    audio_duration_sec: float | None
    final_spoken_script: str | None
    turn_id: str | None
    part_index: int | None
