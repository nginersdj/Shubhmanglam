"""Admin HTTP controller routes for conversation-brain (/v1/admin/*)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request
from shared.auth import verify_admin_api_key
from shared.envelope import ApiResponse
from shared.ids import generate_id
from shared.logging import bind_log_context

from conversation_brain.api.schemas import (
    DeleteUserData,
    ResumeUserData,
    UpdateRoutingData,
    UpdateRoutingRequest,
)
from conversation_brain.application.admin_user_use_case import AdminUserUseCase

admin_router = APIRouter(prefix="/v1/admin", tags=["admin"])


def _get_admin_use_case(request: Request) -> AdminUserUseCase:
    uc: AdminUserUseCase = request.app.state.container.admin_user_use_case
    return uc


@admin_router.post(
    "/users/{user_id}/resume",
    response_model=ApiResponse[ResumeUserData],
)
async def resume_user(
    user_id: str,
    operator_id: Annotated[str, Depends(verify_admin_api_key)],
    use_case: Annotated[AdminUserUseCase, Depends(_get_admin_use_case)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> ApiResponse[ResumeUserData]:
    trace_id = x_trace_id or generate_id("trc_")
    with bind_log_context(trace_id=trace_id, user_id=user_id, operator_id=operator_id):
        result = await use_case.resume(
            user_id=user_id,
            operator_id=operator_id,
            trace_id=trace_id,
        )
    return ApiResponse[ResumeUserData](
        schema_version="1.0",
        status="Success",
        data=ResumeUserData(
            user_id=result.user_id,
            abuse_paused=result.abuse_paused,
            is_underage_blocked=result.is_underage_blocked,
        ),
        error=None,
        trace_id=trace_id,
    )


@admin_router.patch(
    "/users/{user_id}/routing",
    response_model=ApiResponse[UpdateRoutingData],
)
async def update_user_routing(
    user_id: str,
    body: UpdateRoutingRequest,
    operator_id: Annotated[str, Depends(verify_admin_api_key)],
    use_case: Annotated[AdminUserUseCase, Depends(_get_admin_use_case)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> ApiResponse[UpdateRoutingData]:
    trace_id = x_trace_id or generate_id("trc_")
    with bind_log_context(trace_id=trace_id, user_id=user_id, operator_id=operator_id):
        result = await use_case.update_routing(
            user_id=user_id,
            tester_group=body.tester_group,
            flow_override=body.flow_override,
            operator_id=operator_id,
            trace_id=trace_id,
            update_tester_group="tester_group" in body.model_fields_set,
            update_flow_override="flow_override" in body.model_fields_set,
        )
    return ApiResponse[UpdateRoutingData](
        schema_version="1.0",
        status="Success",
        data=UpdateRoutingData(
            user_id=result.user_id,
            tester_group=result.tester_group,
            flow_override=result.flow_override,
        ),
        error=None,
        trace_id=trace_id,
    )


@admin_router.delete(
    "/users/{user_id}",
    response_model=ApiResponse[DeleteUserData],
)
async def delete_user(
    user_id: str,
    operator_id: Annotated[str, Depends(verify_admin_api_key)],
    use_case: Annotated[AdminUserUseCase, Depends(_get_admin_use_case)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> ApiResponse[DeleteUserData]:
    trace_id = x_trace_id or generate_id("trc_")
    with bind_log_context(trace_id=trace_id, user_id=user_id, operator_id=operator_id):
        result = await use_case.delete(
            user_id=user_id,
            operator_id=operator_id,
            trace_id=trace_id,
        )
    return ApiResponse[DeleteUserData](
        schema_version="1.0",
        status="Success",
        data=DeleteUserData(
            user_id=result.user_id,
            media_deleted_count=result.media_deleted_count,
        ),
        error=None,
        trace_id=trace_id,
    )


@admin_router.get(
    "/config",
    response_model=ApiResponse[dict[str, Any]],
)
async def get_config(
    operator_id: Annotated[str, Depends(verify_admin_api_key)],
    use_case: Annotated[AdminUserUseCase, Depends(_get_admin_use_case)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> ApiResponse[dict[str, Any]]:
    trace_id = x_trace_id or generate_id("trc_")
    with bind_log_context(trace_id=trace_id, operator_id=operator_id):
        data = await use_case.get_config()
    return ApiResponse[dict[str, Any]](
        schema_version="1.0",
        status="Success",
        data=data,
        error=None,
        trace_id=trace_id,
    )


@admin_router.patch(
    "/config",
    response_model=ApiResponse[dict[str, Any]],
)
async def patch_config(
    updates: dict[str, Any],
    operator_id: Annotated[str, Depends(verify_admin_api_key)],
    use_case: Annotated[AdminUserUseCase, Depends(_get_admin_use_case)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> ApiResponse[dict[str, Any]]:
    trace_id = x_trace_id or generate_id("trc_")
    with bind_log_context(trace_id=trace_id, operator_id=operator_id):
        updated = await use_case.patch_config(
            updates=updates,
            operator_id=operator_id,
            trace_id=trace_id,
        )
    return ApiResponse[dict[str, Any]](
        schema_version="1.0",
        status="Success",
        data=updated,
        error=None,
        trace_id=trace_id,
    )


@admin_router.get(
    "/metrics",
    response_model=ApiResponse[dict[str, Any]],
)
async def get_metrics(
    operator_id: Annotated[str, Depends(verify_admin_api_key)],
    use_case: Annotated[AdminUserUseCase, Depends(_get_admin_use_case)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> ApiResponse[dict[str, Any]]:
    trace_id = x_trace_id or generate_id("trc_")
    with bind_log_context(trace_id=trace_id, operator_id=operator_id):
        metrics = await use_case.get_metrics()
    return ApiResponse[dict[str, Any]](
        schema_version="1.0",
        status="Success",
        data=metrics,
        error=None,
        trace_id=trace_id,
    )
