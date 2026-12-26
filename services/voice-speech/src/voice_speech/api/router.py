"""Core STT/TTS API router for voice-speech."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Request
from shared.auth import verify_internal_api_key
from shared.envelope import ApiResponse
from shared.ids import generate_id

from voice_speech.api.schemas import SttData, SttRequest, TtsData, TtsRequest
from voice_speech.application.dto import GenerateVoiceCommand, TranscribeVoiceCommand
from voice_speech.application.generate_voice_use_case import GenerateVoiceUseCase
from voice_speech.application.transcribe_voice_use_case import TranscribeVoiceUseCase

router = APIRouter(prefix="/v1", tags=["voice"])


def resolve_trace_id(header_value: str | None) -> str:
    """Propagate caller X-Trace-Id or mint a new trc_* ID."""
    if header_value and header_value.strip():
        return header_value.strip()
    return generate_id("trc_")


@router.post("/stt", response_model=ApiResponse[SttData])
async def transcribe_voice(
    body: SttRequest,
    request: Request,
    _caller: str = Depends(verify_internal_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
) -> ApiResponse[SttData]:
    """Transcribe a voice note by opaque audio_media_id."""
    trace_id = resolve_trace_id(x_trace_id)
    use_case: TranscribeVoiceUseCase = request.app.state.transcribe_voice_use_case
    result = await use_case.execute(
        TranscribeVoiceCommand(
            audio_media_id=body.audio_media_id,
            language_hint=body.language_hint,
            turn_id=body.turn_id,
            part_index=body.part_index,
            trace_id=trace_id,
        )
    )
    return ApiResponse[SttData](
        status=result.status.value,
        data=SttData(
            transcript=result.transcript,
            detected_language=result.detected_language,
            audio_duration_sec=result.audio_duration_sec,
            from_cache=result.from_cache,
            turn_id=result.turn_id,
            part_index=result.part_index,
        ),
        error=None,
        trace_id=trace_id,
    )


@router.post("/tts", response_model=ApiResponse[TtsData])
async def generate_voice(
    body: TtsRequest,
    request: Request,
    _caller: str = Depends(verify_internal_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
) -> ApiResponse[TtsData]:
    """Synthesize a voice note and return opaque audio_media_id."""
    trace_id = resolve_trace_id(x_trace_id)
    use_case: GenerateVoiceUseCase = request.app.state.generate_voice_use_case
    result = await use_case.execute(
        GenerateVoiceCommand(
            text=body.text,
            language=body.language,
            persona_profile_id=body.persona_profile_id,
            priority=body.priority,
            extended_mode=body.extended_mode,
            include_final_script=body.include_final_script,
            protected_terms=body.protected_terms,
            turn_id=body.turn_id,
            part_index=body.part_index,
            trace_id=trace_id,
        )
    )
    return ApiResponse[TtsData](
        status=result.status.value,
        data=TtsData(
            audio_media_id=result.audio_media_id,
            audio_duration_sec=result.audio_duration_sec,
            final_spoken_script=result.final_spoken_script,
            turn_id=result.turn_id,
            part_index=result.part_index,
        ),
        error=None,
        trace_id=trace_id,
    )
