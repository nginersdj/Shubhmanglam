"""Admin routes (/v1/admin/config, /v1/admin/metrics) protected by X-Admin-Api-Key."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from shared.auth import verify_admin_api_key
from shared.envelope import ApiResponse
from shared.errors import DomainError
from shared.logging import bind_log_context, get_logger

from astrology_kundli.api.router import _get_container, _resolve_trace_id
from astrology_kundli.api.schemas import AdminMetricsDataResponse
from astrology_kundli.application.admin_use_case import validate_admin_config_patch
from astrology_kundli.domain.errors import AstrologyStatus
from astrology_kundli.settings import DEFAULT_RUNTIME_CONFIG

admin_router = APIRouter(prefix="/v1/admin", tags=["admin"])
logger = get_logger("astrology_kundli.admin")


async def require_admin_auth(
    x_admin_api_key: str | None = Header(default=None, alias="X-Admin-Api-Key"),
    x_operator_id: str | None = Header(default=None, alias="X-Operator-Id"),
) -> str:
    """Validate admin headers and map failures into AstrologyStatus vocabulary."""
    try:
        return await verify_admin_api_key(
            x_admin_api_key=x_admin_api_key,
            x_operator_id=x_operator_id,
        )
    except DomainError as exc:
        raise DomainError(
            http_status=exc.http_status,
            domain_status=AstrologyStatus.INVALID_INPUT.value,
            message=exc.message,
            code=exc.code,
        ) from exc


def _public_config_snapshot(raw: dict[str, Any]) -> dict[str, Any]:
    """Return only documented runtime config keys (never secrets)."""
    return {k: raw.get(k, default) for k, default in DEFAULT_RUNTIME_CONFIG.items()}


@admin_router.get(
    "/config",
    response_model=ApiResponse[dict[str, Any]],
)
async def get_admin_config(
    request: Request,
    _operator_id: str = Depends(require_admin_auth),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
) -> ApiResponse[dict[str, Any]]:
    trace_id = _resolve_trace_id(x_trace_id)
    container = _get_container(request)
    raw = await container.config_store.get_all()
    return ApiResponse[dict[str, Any]](
        status=AstrologyStatus.SUCCESS.value,
        data=_public_config_snapshot(raw),
        error=None,
        trace_id=trace_id,
    )


@admin_router.patch(
    "/config",
    response_model=ApiResponse[dict[str, Any]],
)
async def patch_admin_config(
    body: dict[str, Any],
    request: Request,
    operator_id: str = Depends(require_admin_auth),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
) -> ApiResponse[dict[str, Any]]:
    trace_id = _resolve_trace_id(x_trace_id)
    container = _get_container(request)
    validated = validate_admin_config_patch(body)

    with bind_log_context(trace_id=trace_id):
        await container.config_store.patch(validated, updated_by=operator_id)
        updated = await container.config_store.get_all()
        logger.info(
            "admin_config_updated",
            operator_id=operator_id,
            keys=sorted(validated.keys()),
        )

    return ApiResponse[dict[str, Any]](
        status=AstrologyStatus.SUCCESS.value,
        data=_public_config_snapshot(updated),
        error=None,
        trace_id=trace_id,
    )


@admin_router.get(
    "/metrics",
    response_model=ApiResponse[AdminMetricsDataResponse],
)
async def get_admin_metrics(
    request: Request,
    _operator_id: str = Depends(require_admin_auth),
    x_trace_id: str | None = Header(default=None, alias="X-Trace-Id"),
) -> ApiResponse[AdminMetricsDataResponse]:
    trace_id = _resolve_trace_id(x_trace_id)
    container = _get_container(request)
    metrics = await container.get_admin_metrics_use_case.execute()

    return ApiResponse[AdminMetricsDataResponse](
        status=AstrologyStatus.SUCCESS.value,
        data=AdminMetricsDataResponse(
            total_kundlis=metrics.total_kundlis,
            cache_hit_rate=metrics.cache_hit_rate,
            prokerala_calls_today=metrics.prokerala_calls_today,
            prokerala_calls_month=metrics.prokerala_calls_month,
            fallback_count_today=metrics.fallback_count_today,
            fallback_rate_today=metrics.fallback_rate_today,
            provider_error_rate_today=metrics.provider_error_rate_today,
            daily_transit_cache_date=(
                metrics.daily_transit_cache_date.isoformat()
                if metrics.daily_transit_cache_date is not None
                else None
            ),
        ),
        error=None,
        trace_id=trace_id,
    )
