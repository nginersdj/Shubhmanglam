"""Admin /v1/admin REST routes for orders-payments."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Header, Query
from shared.envelope import ApiResponse, Money

from orders_payments.api._deps import (
    AdminOperatorDep,
    ContainerDep,
    IdempotencyKeyHeader,
    TraceIdHeader,
    resolve_claim_decision_operator,
    traced_request,
)
from orders_payments.api.schemas import (
    AdminAdjustCreditsData,
    AdminAdjustCreditsRequest,
    AdminConfigPatchRequest,
    AdminMetricsData,
    AdminRefundOrderData,
    AdminRefundOrderRequest,
    AdminReverseServiceOrderData,
    AdminReverseServiceOrderRequest,
    ApproveManualClaimData,
    ManualClaimDecisionRequest,
    RejectManualClaimData,
)
from orders_payments.application.dto import (
    AdjustCreditsCommand,
    ApproveManualClaimCommand,
    PatchConfigCommand,
    RefundPaymentOrderCommand,
    RejectManualClaimCommand,
    ReverseServiceOrderCommand,
)
from orders_payments.domain.entities import OrdersStatus

admin_router = APIRouter(prefix="/v1/admin", tags=["orders-payments-admin"])

OptionalAdminKeyHeader = Annotated[str | None, Header(alias="X-Admin-Api-Key")]
OptionalOperatorIdHeader = Annotated[str | None, Header(alias="X-Operator-Id")]
OptionalTokenQuery = Annotated[str | None, Query()]


@admin_router.post(
    "/manual-claims/{claim_id}/approve",
    response_model=ApiResponse[ApproveManualClaimData],
)
async def approve_manual_claim(
    claim_id: str,
    container: ContainerDep,
    body: ManualClaimDecisionRequest | None = None,
    token: OptionalTokenQuery = None,
    x_admin_api_key: OptionalAdminKeyHeader = None,
    x_operator_id: OptionalOperatorIdHeader = None,
    x_trace_id: TraceIdHeader = None,
) -> ApiResponse[ApproveManualClaimData]:
    operator_id = await resolve_claim_decision_operator(
        claim_id=claim_id,
        action="approve",
        token=token,
        x_admin_api_key=x_admin_api_key,
        x_operator_id=x_operator_id,
        container=container,
    )
    with traced_request(
        endpoint="/v1/admin/manual-claims/{claim_id}/approve",
        x_trace_id=x_trace_id,
        claim_id=claim_id,
    ) as ctx:
        result = await container.approve_manual_claim.execute(
            ApproveManualClaimCommand(
                claim_id=claim_id,
                operator_id=operator_id,
                note=body.note if body is not None else None,
                trace_id=ctx.trace_id,
            )
        )
        ctx.order_id = result.order_id
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=ApproveManualClaimData(
                claim_id=result.claim_id,
                order_id=result.order_id,
                status=result.status,
                credits_granted=result.credits_granted,
                new_available_balance=result.new_available_balance,
            ),
            trace_id=ctx.trace_id,
        )


@admin_router.post(
    "/manual-claims/{claim_id}/reject",
    response_model=ApiResponse[RejectManualClaimData],
)
async def reject_manual_claim(
    claim_id: str,
    container: ContainerDep,
    body: ManualClaimDecisionRequest | None = None,
    token: OptionalTokenQuery = None,
    x_admin_api_key: OptionalAdminKeyHeader = None,
    x_operator_id: OptionalOperatorIdHeader = None,
    x_trace_id: TraceIdHeader = None,
) -> ApiResponse[RejectManualClaimData]:
    operator_id = await resolve_claim_decision_operator(
        claim_id=claim_id,
        action="reject",
        token=token,
        x_admin_api_key=x_admin_api_key,
        x_operator_id=x_operator_id,
        container=container,
    )
    with traced_request(
        endpoint="/v1/admin/manual-claims/{claim_id}/reject",
        x_trace_id=x_trace_id,
        claim_id=claim_id,
    ) as ctx:
        result = await container.reject_manual_claim.execute(
            RejectManualClaimCommand(
                claim_id=claim_id,
                operator_id=operator_id,
                note=body.note if body is not None else None,
                trace_id=ctx.trace_id,
            )
        )
        ctx.order_id = result.order_id
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=RejectManualClaimData(
                claim_id=result.claim_id,
                order_id=result.order_id,
                status=result.status,
            ),
            trace_id=ctx.trace_id,
        )


@admin_router.post(
    "/orders/{order_id}/refund",
    response_model=ApiResponse[AdminRefundOrderData],
)
async def refund_payment_order(
    order_id: str,
    body: AdminRefundOrderRequest,
    container: ContainerDep,
    operator_id: AdminOperatorDep,
    x_idempotency_key: IdempotencyKeyHeader,
    x_trace_id: TraceIdHeader = None,
) -> ApiResponse[AdminRefundOrderData]:
    with traced_request(
        endpoint="/v1/admin/orders/{order_id}/refund",
        x_trace_id=x_trace_id,
        order_id=order_id,
    ) as ctx:
        result = await container.refund_payment_order.execute(
            RefundPaymentOrderCommand(
                order_id=order_id,
                reason=body.reason,
                operator_id=operator_id,
                idempotency_key=x_idempotency_key,
                trace_id=ctx.trace_id,
            )
        )
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=AdminRefundOrderData(
                order_id=result.order_id,
                status=result.status,
                credits_revoked=result.credits_revoked,
                available_credits=result.available_credits,
                ledger_entry_id=result.ledger_entry_id,
            ),
            trace_id=ctx.trace_id,
        )


@admin_router.post(
    "/service-orders/{service_order_id}/reverse",
    response_model=ApiResponse[AdminReverseServiceOrderData],
)
async def reverse_service_order(
    service_order_id: str,
    body: AdminReverseServiceOrderRequest,
    container: ContainerDep,
    operator_id: AdminOperatorDep,
    x_idempotency_key: IdempotencyKeyHeader,
    x_trace_id: TraceIdHeader = None,
) -> ApiResponse[AdminReverseServiceOrderData]:
    with traced_request(
        endpoint="/v1/admin/service-orders/{service_order_id}/reverse",
        x_trace_id=x_trace_id,
    ) as ctx:
        result = await container.reverse_service_order.execute(
            ReverseServiceOrderCommand(
                service_order_id=service_order_id,
                reason=body.reason,
                operator_id=operator_id,
                idempotency_key=x_idempotency_key,
                emit_released_signal=body.emit_released_signal,
                trace_id=ctx.trace_id,
            )
        )
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=AdminReverseServiceOrderData(
                service_order_id=result.service_order_id,
                status=result.status,
                credits_restored=result.credits_restored,
                available_credits=result.available_credits,
                ledger_entry_id=result.ledger_entry_id,
            ),
            trace_id=ctx.trace_id,
        )


@admin_router.post(
    "/credits/adjust",
    response_model=ApiResponse[AdminAdjustCreditsData],
)
async def adjust_credits(
    body: AdminAdjustCreditsRequest,
    container: ContainerDep,
    operator_id: AdminOperatorDep,
    x_idempotency_key: IdempotencyKeyHeader,
    x_trace_id: TraceIdHeader = None,
) -> ApiResponse[AdminAdjustCreditsData]:
    with traced_request(
        endpoint="/v1/admin/credits/adjust",
        x_trace_id=x_trace_id,
        user_id=body.user_id,
    ) as ctx:
        result = await container.adjust_credits.execute(
            AdjustCreditsCommand(
                user_id=body.user_id,
                credits_delta=body.credits_delta,
                reason=body.reason,
                operator_id=operator_id,
                idempotency_key=x_idempotency_key,
                reference_id=body.reference_id,
                emit_released_signal=body.emit_released_signal,
                trace_id=ctx.trace_id,
            )
        )
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=AdminAdjustCreditsData(
                ledger_entry_id=result.ledger_entry_id,
                available_credits=result.available_credits,
                held_credits=result.held_credits,
            ),
            trace_id=ctx.trace_id,
        )


@admin_router.get(
    "/config",
    response_model=ApiResponse[dict[str, Any]],
)
async def get_admin_config(
    container: ContainerDep,
    _operator_id: AdminOperatorDep,
    x_trace_id: TraceIdHeader = None,
) -> ApiResponse[dict[str, Any]]:
    with traced_request(
        endpoint="/v1/admin/config",
        x_trace_id=x_trace_id,
    ) as ctx:
        data = await container.config_use_case.get_config()
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=data,
            trace_id=ctx.trace_id,
        )


@admin_router.patch(
    "/config",
    response_model=ApiResponse[dict[str, Any]],
)
async def patch_admin_config(
    body: AdminConfigPatchRequest,
    container: ContainerDep,
    operator_id: AdminOperatorDep,
    x_trace_id: TraceIdHeader = None,
) -> ApiResponse[dict[str, Any]]:
    with traced_request(
        endpoint="/v1/admin/config",
        x_trace_id=x_trace_id,
    ) as ctx:
        updates = body.model_dump(exclude_none=True)
        data = await container.config_use_case.patch_config(
            PatchConfigCommand(updates=updates, operator_id=operator_id)
        )
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=data,
            trace_id=ctx.trace_id,
        )


@admin_router.get(
    "/metrics",
    response_model=ApiResponse[AdminMetricsData],
)
async def get_admin_metrics(
    container: ContainerDep,
    _operator_id: AdminOperatorDep,
    x_trace_id: TraceIdHeader = None,
) -> ApiResponse[AdminMetricsData]:
    with traced_request(
        endpoint="/v1/admin/metrics",
        x_trace_id=x_trace_id,
    ) as ctx:
        result = await container.get_metrics.execute()
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=AdminMetricsData(
                total_revenue=Money(
                    amount_minor=result.total_revenue.amount_minor,
                    currency=result.total_revenue.currency,
                ),
                pending_claims_count=result.pending_claims_count,
                active_holds_count=result.active_holds_count,
                credits_granted=result.credits_granted,
                credits_spent=result.credits_spent,
                credits_released=result.credits_released,
                credits_refunded=result.credits_refunded,
            ),
            trace_id=ctx.trace_id,
        )
