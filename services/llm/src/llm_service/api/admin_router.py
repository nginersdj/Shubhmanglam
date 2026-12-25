"""Admin HTTP router (/v1/admin/config, /v1/admin/provider-keys, /v1/admin/metrics)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query, Request
from shared.auth import verify_admin_api_key
from shared.envelope import ApiResponse
from shared.logging import bind_log_context

from llm_service.api.router import resolve_trace_id
from llm_service.api.schemas import (
    AdminConfigPatchRequest,
    AdminConfigResponse,
    LlmMetricsResponse,
    ProviderKeyMetadataResponse,
    ProviderKeyUpsertRequest,
)
from llm_service.application.dto import (
    AdminConfigPatchCommand,
    AdminConfigSnapshot,
    UpsertProviderKeyCommand,
)
from llm_service.bootstrap import LlmContainer
from llm_service.domain.entities import LlmStatus

admin_router = APIRouter(prefix="/v1/admin")


def _to_admin_config_response(snapshot: AdminConfigSnapshot) -> AdminConfigResponse:
    return AdminConfigResponse(
        service_config=snapshot.service_config,
        task_profiles=snapshot.task_profiles,
        budget_policies=snapshot.budget_policies,
        provider_keys=[
            ProviderKeyMetadataResponse(
                provider_name=k.provider_name,
                key_fingerprint=k.key_fingerprint,
                status=k.status,
                rotated_at=k.rotated_at,
            )
            for k in snapshot.provider_keys
        ],
    )


@admin_router.get("/config", response_model=ApiResponse[AdminConfigResponse])
async def get_admin_config(
    request: Request,
    operator_id: str = Depends(verify_admin_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
) -> ApiResponse[AdminConfigResponse]:
    """Get LLM config, task profiles, budgets, kill switches, and key metadata."""
    trace_id = resolve_trace_id(x_trace_id)
    with bind_log_context(trace_id=trace_id, operator_id=operator_id):
        container: LlmContainer = request.app.state.container
        snapshot = await container.admin_config_use_case.get_config()
        return ApiResponse[AdminConfigResponse](
            status=LlmStatus.SUCCESS,
            data=_to_admin_config_response(snapshot),
            error=None,
            trace_id=trace_id,
        )


@admin_router.patch("/config", response_model=ApiResponse[AdminConfigResponse])
async def patch_admin_config(
    payload: AdminConfigPatchRequest,
    request: Request,
    operator_id: str = Depends(verify_admin_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
) -> ApiResponse[AdminConfigResponse]:
    """Atomically update kill switches, routing, circuits, budgets, and pricing."""
    trace_id = resolve_trace_id(x_trace_id)
    with bind_log_context(trace_id=trace_id, operator_id=operator_id):
        container: LlmContainer = request.app.state.container
        command = AdminConfigPatchCommand(
            operator_id=operator_id,
            global_enabled=payload.global_enabled,
            offline_mode_enabled=payload.offline_mode_enabled,
            disabled_providers=(
                tuple(payload.disabled_providers)
                if payload.disabled_providers is not None
                else None
            ),
            circuit_breaker_failure_threshold=payload.circuit_breaker_failure_threshold,
            circuit_breaker_cooldown_sec=payload.circuit_breaker_cooldown_sec,
            task_profiles=(
                tuple(payload.task_profiles)
                if payload.task_profiles is not None
                else None
            ),
            budget_policies=(
                tuple(payload.budget_policies)
                if payload.budget_policies is not None
                else None
            ),
            model_pricing_usd_per_1m_tokens=payload.model_pricing_usd_per_1m_tokens,
        )
        snapshot = await container.admin_config_use_case.patch_config(command)
        return ApiResponse[AdminConfigResponse](
            status=LlmStatus.SUCCESS,
            data=_to_admin_config_response(snapshot),
            error=None,
            trace_id=trace_id,
        )


@admin_router.put(
    "/provider-keys",
    response_model=ApiResponse[ProviderKeyMetadataResponse],
)
async def upsert_provider_key(
    payload: ProviderKeyUpsertRequest,
    request: Request,
    operator_id: str = Depends(verify_admin_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
) -> ApiResponse[ProviderKeyMetadataResponse]:
    """Add, rotate, or disable an encrypted external provider API key."""
    trace_id = resolve_trace_id(x_trace_id)
    with bind_log_context(trace_id=trace_id, operator_id=operator_id):
        container: LlmContainer = request.app.state.container
        result = await container.manage_keys_use_case.upsert_key(
            UpsertProviderKeyCommand(
                provider_name=payload.provider_name,
                api_key=payload.api_key,
                status=payload.status,
                operator_id=operator_id,
            )
        )
        return ApiResponse[ProviderKeyMetadataResponse](
            status=LlmStatus.SUCCESS,
            data=ProviderKeyMetadataResponse(
                provider_name=result.provider_name,
                key_fingerprint=result.key_fingerprint,
                status=result.status,
                rotated_at=result.rotated_at,
            ),
            error=None,
            trace_id=trace_id,
        )


@admin_router.get("/metrics", response_model=ApiResponse[LlmMetricsResponse])
async def get_admin_metrics(
    request: Request,
    operator_id: str = Depends(verify_admin_api_key),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
    window_hours: int = Query(default=24, ge=1, le=720),
) -> ApiResponse[LlmMetricsResponse]:
    """Return PII-safe usage, spend, cache hit rate, latency, and circuit health."""
    trace_id = resolve_trace_id(x_trace_id)
    with bind_log_context(trace_id=trace_id, operator_id=operator_id):
        container: LlmContainer = request.app.state.container
        metrics = await container.metrics_use_case.get_metrics(
            window_hours=window_hours
        )
        return ApiResponse[LlmMetricsResponse](
            status=LlmStatus.SUCCESS,
            data=LlmMetricsResponse(
                window_hours=metrics.window_hours,
                total_calls=metrics.total_calls,
                total_spend_usd_micros=metrics.total_spend_usd_micros,
                cache_hit_rate=metrics.cache_hit_rate,
                backup_failover_rate=metrics.backup_failover_rate,
                latency_p50_ms=metrics.latency_p50_ms,
                latency_p95_ms=metrics.latency_p95_ms,
                by_task_type=metrics.by_task_type,
                by_status=metrics.by_status,
                circuit_breakers=metrics.circuit_breakers,
            ),
            error=None,
            trace_id=trace_id,
        )
