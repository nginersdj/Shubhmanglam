"""Admin /v1/admin/* routes for media-storage."""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from shared.auth import verify_admin_api_key
from shared.envelope import ApiResponse
from shared.logging import bind_log_context

from media_storage.api.router import resolve_trace_id
from media_storage.api.schemas import (
    AdminMetricsData,
    CategoryUsageData,
    CleanupRunSummaryData,
    DiskUsageData,
)
from media_storage.application.admin_use_case import AdminUseCase
from media_storage.domain.errors import InvalidFileError

admin_router = APIRouter(prefix="/v1/admin", tags=["admin"])


@admin_router.get("/config")
async def get_admin_config(
    request: Request,
    operator_id: Annotated[str, Depends(verify_admin_api_key)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> JSONResponse:
    """Return all current runtime service_config keys."""
    trace_id = resolve_trace_id(x_trace_id)
    use_case: AdminUseCase = request.app.state.admin_use_case
    with bind_log_context(trace_id=trace_id, operator_id=operator_id):
        config = await use_case.get_config()
    envelope = ApiResponse[dict[str, Any]](
        status="Success",
        data=config,
        error=None,
        trace_id=trace_id,
    )
    return JSONResponse(status_code=200, content=envelope.model_dump(mode="json"))


@admin_router.patch("/config")
async def patch_admin_config(
    request: Request,
    operator_id: Annotated[str, Depends(verify_admin_api_key)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> JSONResponse:
    """Validate and persist partial runtime service_config updates."""
    trace_id = resolve_trace_id(x_trace_id)
    try:
        raw_body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
        raise InvalidFileError(
            "Malformed JSON request body",
            http_status=422,
        ) from exc

    if not isinstance(raw_body, dict):
        raise InvalidFileError(
            "Config patch payload must be a JSON object",
            http_status=400,
        )

    use_case: AdminUseCase = request.app.state.admin_use_case
    with bind_log_context(trace_id=trace_id, operator_id=operator_id):
        updated = await use_case.patch_config(raw_body, operator_id=operator_id)
    envelope = ApiResponse[dict[str, Any]](
        status="Success",
        data=updated,
        error=None,
        trace_id=trace_id,
    )
    return JSONResponse(status_code=200, content=envelope.model_dump(mode="json"))


@admin_router.get("/metrics")
async def get_admin_metrics(
    request: Request,
    operator_id: Annotated[str, Depends(verify_admin_api_key)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> JSONResponse:
    """Return storage volume, per-category counts, active links, and 24h errors."""
    trace_id = resolve_trace_id(x_trace_id)
    use_case: AdminUseCase = request.app.state.admin_use_case
    with bind_log_context(trace_id=trace_id, operator_id=operator_id):
        metrics = await use_case.get_metrics()

    last_cleanup = (
        CleanupRunSummaryData(
            run_id=metrics.last_cleanup_run.run_id,
            scheduled_for=metrics.last_cleanup_run.scheduled_for,
            status=metrics.last_cleanup_run.status,
            files_deleted=metrics.last_cleanup_run.files_deleted,
            bytes_reclaimed=metrics.last_cleanup_run.bytes_reclaimed,
            error_count=metrics.last_cleanup_run.error_count,
            started_at=metrics.last_cleanup_run.started_at,
            finished_at=metrics.last_cleanup_run.finished_at,
            last_error=metrics.last_cleanup_run.last_error,
        )
        if metrics.last_cleanup_run is not None
        else None
    )
    data = AdminMetricsData(
        total_bytes=metrics.total_bytes,
        total_active_files=metrics.total_active_files,
        by_category={
            cat: CategoryUsageData(count=usage.count, bytes=usage.bytes)
            for cat, usage in metrics.by_category.items()
        },
        active_temp_links=metrics.active_temp_links,
        disk_usage=DiskUsageData(
            total_bytes=metrics.disk_usage.total_bytes,
            used_bytes=metrics.disk_usage.used_bytes,
            free_bytes=metrics.disk_usage.free_bytes,
            used_pct=metrics.disk_usage.used_pct,
        ),
        last_cleanup_run=last_cleanup,
        storage_error_count_24h=metrics.storage_error_count_24h,
    )
    envelope = ApiResponse[AdminMetricsData](
        status="Success",
        data=data,
        error=None,
        trace_id=trace_id,
    )
    return JSONResponse(status_code=200, content=envelope.model_dump(mode="json"))
