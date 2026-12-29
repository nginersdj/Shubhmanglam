"""Admin endpoints for messaging-gateway runtime config, blocklist, and allowlist."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from shared.auth import verify_admin_api_key
from shared.envelope import ApiResponse

from messaging_gateway.api.dependencies import resolve_trace_id
from messaging_gateway.api.schemas import (
    AdminAllowlistRequest,
    AdminBlocklistRequest,
    AdminMetricsData,
)
from messaging_gateway.application.dto import AllowlistCommand, BlocklistCommand

router = APIRouter(prefix="/v1/admin", tags=["admin"])


@router.get("/metrics", response_model=ApiResponse[AdminMetricsData])
async def get_metrics(
    request: Request,
    operator_id: str = Depends(verify_admin_api_key),
) -> ApiResponse[AdminMetricsData]:
    _ = operator_id
    metrics_data = await request.app.state.container.get_metrics.execute()
    return ApiResponse(
        status="Success",
        data=AdminMetricsData(**metrics_data),
        trace_id=resolve_trace_id(request),
    )


@router.get("/config", response_model=ApiResponse[dict[str, Any]])
async def get_config(
    request: Request,
    operator_id: str = Depends(verify_admin_api_key),
) -> ApiResponse[dict[str, Any]]:
    _ = operator_id
    data = await request.app.state.container.get_config.execute()
    return ApiResponse(
        status="Success",
        data=data,
        trace_id=resolve_trace_id(request),
    )


@router.patch("/config", response_model=ApiResponse[dict[str, Any]])
async def patch_config(
    request: Request,
    payload: dict[str, Any],
    operator_id: str = Depends(verify_admin_api_key),
) -> ApiResponse[dict[str, Any]]:
    data = await request.app.state.container.patch_config.execute(
        payload, operator_id=operator_id
    )
    return ApiResponse(
        status="Success",
        data=data,
        trace_id=resolve_trace_id(request),
    )


@router.post("/blocklist", response_model=ApiResponse[dict[str, Any]])
async def manage_blocklist(
    request: Request,
    payload: AdminBlocklistRequest,
    operator_id: str = Depends(verify_admin_api_key),
) -> ApiResponse[dict[str, Any]]:
    data = await request.app.state.container.manage_blocklist.execute(
        BlocklistCommand(
            action=payload.action,
            channel_user_id=payload.channel_user_id,
            operator_id=operator_id,
            reason=payload.reason,
            channel=payload.channel,
        )
    )
    return ApiResponse(
        status="Success",
        data=data,
        trace_id=resolve_trace_id(request),
    )


@router.post("/allowlist", response_model=ApiResponse[dict[str, Any]])
async def manage_allowlist(
    request: Request,
    payload: AdminAllowlistRequest,
    operator_id: str = Depends(verify_admin_api_key),
) -> ApiResponse[dict[str, Any]]:
    data = await request.app.state.container.manage_allowlist.execute(
        AllowlistCommand(
            action=payload.action,
            channel_user_id=payload.channel_user_id,
            operator_id=operator_id,
            is_tester=payload.is_tester,
            note=payload.note,
            channel=payload.channel,
        )
    )
    return ApiResponse(
        status="Success",
        data=data,
        trace_id=resolve_trace_id(request),
    )
