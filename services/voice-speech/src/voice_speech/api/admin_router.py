"""Admin API router for voice-speech (/v1/admin/*)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from shared.auth import verify_admin_api_key
from shared.envelope import ApiResponse

from voice_speech.api.router import resolve_trace_id
from voice_speech.api.schemas import (
    PersonaProfileInput,
    VoiceConfigPatch,
    VoiceMetricsData,
)
from voice_speech.application.get_metrics_use_case import GetMetricsUseCase
from voice_speech.application.manage_config_use_case import ManageConfigUseCase
from voice_speech.application.manage_personas_use_case import ManagePersonasUseCase
from voice_speech.domain.entities import PersonaProfile
from voice_speech.domain.state_machine import VoiceStatus

admin_router = APIRouter(prefix="/v1/admin", tags=["admin"])


def _persona_to_dto(profile: PersonaProfile) -> PersonaProfileInput:
    return PersonaProfileInput(
        persona_id=profile.persona_id,
        display_name=profile.display_name,
        is_default=profile.is_default,
        is_active=profile.is_active,
        tone_description=profile.tone_description,
        speaking_pace=float(profile.speaking_pace),
        pronunciation_dict_json=dict(profile.pronunciation_dict_json),
        pause_timings_json=dict(profile.pause_timings_json),
        language_rules_json=dict(profile.language_rules_json),
        provider_voice_map_json=dict(profile.provider_voice_map_json),
    )


@admin_router.get("/config", response_model=ApiResponse[dict[str, Any]])
async def get_admin_config(
    request: Request,
    _admin: str = Depends(verify_admin_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
) -> ApiResponse[dict[str, Any]]:
    """Return current non-secret runtime configuration."""
    trace_id = resolve_trace_id(x_trace_id)
    use_case: ManageConfigUseCase = request.app.state.manage_config_use_case
    data = await use_case.get_config()
    return ApiResponse[dict[str, Any]](
        status=VoiceStatus.SUCCESS.value,
        data=data,
        error=None,
        trace_id=trace_id,
    )


@admin_router.patch("/config", response_model=ApiResponse[dict[str, Any]])
async def patch_admin_config(
    body: VoiceConfigPatch,
    request: Request,
    operator_id: str = Depends(verify_admin_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
) -> ApiResponse[dict[str, Any]]:
    """Patch runtime configuration and immediately invalidate cache."""
    trace_id = resolve_trace_id(x_trace_id)
    use_case: ManageConfigUseCase = request.app.state.manage_config_use_case
    patch = body.model_dump(exclude_none=True)
    data = await use_case.patch_config(patch, operator_id=operator_id)
    return ApiResponse[dict[str, Any]](
        status=VoiceStatus.SUCCESS.value,
        data=data,
        error=None,
        trace_id=trace_id,
    )


@admin_router.get("/personas", response_model=ApiResponse[list[PersonaProfileInput]])
async def list_admin_personas(
    request: Request,
    _admin: str = Depends(verify_admin_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
) -> ApiResponse[list[PersonaProfileInput]]:
    """List all persona profiles."""
    trace_id = resolve_trace_id(x_trace_id)
    use_case: ManagePersonasUseCase = request.app.state.manage_personas_use_case
    profiles = await use_case.list_personas()
    return ApiResponse[list[PersonaProfileInput]](
        status=VoiceStatus.SUCCESS.value,
        data=[_persona_to_dto(p) for p in profiles],
        error=None,
        trace_id=trace_id,
    )


@admin_router.put("/personas", response_model=ApiResponse[PersonaProfileInput])
async def upsert_admin_persona(
    body: PersonaProfileInput,
    request: Request,
    operator_id: str = Depends(verify_admin_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
) -> ApiResponse[PersonaProfileInput]:
    """Create or update a persona profile."""
    trace_id = resolve_trace_id(x_trace_id)
    use_case: ManagePersonasUseCase = request.app.state.manage_personas_use_case
    profile = PersonaProfile(
        persona_id=body.persona_id.strip(),
        display_name=body.display_name.strip(),
        is_default=body.is_default,
        is_active=body.is_active,
        tone_description=body.tone_description,
        speaking_pace=Decimal(str(round(body.speaking_pace, 2))),
        pronunciation_dict_json=dict(body.pronunciation_dict_json),
        pause_timings_json=dict(body.pause_timings_json),
        language_rules_json=dict(body.language_rules_json),
        provider_voice_map_json=dict(body.provider_voice_map_json),
        updated_by=operator_id,
    )
    saved = await use_case.upsert_persona(profile, operator_id=operator_id)
    return ApiResponse[PersonaProfileInput](
        status=VoiceStatus.SUCCESS.value,
        data=_persona_to_dto(saved),
        error=None,
        trace_id=trace_id,
    )


@admin_router.get("/metrics", response_model=ApiResponse[VoiceMetricsData])
async def get_admin_metrics(
    request: Request,
    _admin: str = Depends(verify_admin_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
) -> ApiResponse[VoiceMetricsData]:
    """Return today's STT/TTS usage, remaining budgets, cost, and provider health."""
    trace_id = resolve_trace_id(x_trace_id)
    use_case: GetMetricsUseCase = request.app.state.get_metrics_use_case
    data = await use_case.execute()
    return ApiResponse[VoiceMetricsData](
        status=VoiceStatus.SUCCESS.value,
        data=VoiceMetricsData(**data),
        error=None,
        trace_id=trace_id,
    )
