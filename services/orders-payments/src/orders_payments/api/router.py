"""Internal /v1 REST routes for orders-payments."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query
from pydantic import StringConstraints
from shared.auth import verify_internal_api_key
from shared.envelope import ApiResponse, Money
from shared.errors import DomainError
from shared.logging import bind_log_context, get_logger

from orders_payments.api._deps import (
    ContainerDep,
    TraceIdHeader,
    TurnIdHeader,
    resolve_trace_id,
)
from orders_payments.api.schemas import (
    ActionOfferSchema,
    BalanceHistoryData,
    CatalogOffersData,
    CommitHoldData,
    DirectSpendData,
    DirectSpendRequest,
    EntitlementCheckData,
    EntitlementCheckRequest,
    HeartbeatHoldData,
    LedgerEntrySchema,
    PackOfferSchema,
    ReleaseHoldData,
    ReleaseHoldRequest,
    ReserveHoldData,
    ReserveHoldRequest,
    StartPaymentData,
    StartPaymentRequest,
    WalletSummarySchema,
)
from orders_payments.application.dto import (
    CheckEntitlementCommand,
    CommitHoldCommand,
    DirectSpendCommand,
    HeartbeatHoldCommand,
    ReleaseHoldCommand,
    ReserveHoldCommand,
    StartPaymentCommand,
)
from orders_payments.domain.entities import ActionType, OrdersStatus

router = APIRouter(prefix="/v1", tags=["orders-payments"])

CallerServiceDep = Annotated[str, Depends(verify_internal_api_key)]
IdempotencyKeyHeader = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
    Header(alias="X-Idempotency-Key"),
]


@dataclass(slots=True)
class _TraceContext:
    trace_id: str
    hold_id: str | None = None
    order_id: str | None = None


@contextmanager
def _traced_request(
    *,
    endpoint: str,
    x_trace_id: str | None,
    x_turn_id: str | None,
    user_id: str | None = None,
    hold_id: str | None = None,
    order_id: str | None = None,
) -> Iterator[_TraceContext]:
    trace_id = resolve_trace_id(x_trace_id)
    ctx = _TraceContext(trace_id=trace_id, hold_id=hold_id, order_id=order_id)
    start = time.perf_counter()
    status = OrdersStatus.SUCCESS.value
    with bind_log_context(
        trace_id=trace_id,
        turn_id=x_turn_id,
        user_id=user_id,
    ):
        try:
            yield ctx
        except DomainError as exc:
            status = exc.domain_status
            raise
        finally:
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            log_fields: dict[str, object] = {
                "service": "orders-payments",
                "endpoint": endpoint,
                "trace_id": trace_id,
                "turn_id": x_turn_id,
                "latency_ms": latency_ms,
                "status": status,
            }
            if user_id is not None:
                log_fields["user_id"] = user_id
            if ctx.hold_id is not None:
                log_fields["hold_id"] = ctx.hold_id
            if ctx.order_id is not None:
                log_fields["order_id"] = ctx.order_id
            get_logger("orders_payments.api").info(
                "orders_request_completed",
                **log_fields,
            )


@router.post(
    "/entitlements/check",
    response_model=ApiResponse[EntitlementCheckData],
)
async def check_entitlement(
    body: EntitlementCheckRequest,
    container: ContainerDep,
    caller_service: CallerServiceDep,
    x_trace_id: TraceIdHeader = None,
    x_turn_id: TurnIdHeader = None,
) -> ApiResponse[EntitlementCheckData]:
    with _traced_request(
        endpoint="/v1/entitlements/check",
        x_trace_id=x_trace_id,
        x_turn_id=x_turn_id,
        user_id=body.user_id,
    ) as ctx:
        result = await container.check_entitlement.execute(
            CheckEntitlementCommand(
                user_id=body.user_id,
                action_type=body.action_type,
                profile_id=body.profile_id,
                caller_service=caller_service,
            )
        )
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=EntitlementCheckData(
                eligible=result.eligible,
                credits_required=result.credits_required,
                available_credits=result.available_credits,
                held_credits=result.held_credits,
                shortfall_credits=result.shortfall_credits,
                resolved_action_type=result.resolved_action_type,
                is_free_allowance=result.is_free_allowance,
                welcome_just_granted=result.welcome_just_granted,
                profile_already_unlocked=result.profile_already_unlocked,
            ),
            trace_id=ctx.trace_id,
        )


@router.post(
    "/holds",
    response_model=ApiResponse[ReserveHoldData],
)
async def reserve_hold(
    body: ReserveHoldRequest,
    container: ContainerDep,
    caller_service: CallerServiceDep,
    x_idempotency_key: IdempotencyKeyHeader,
    x_trace_id: TraceIdHeader = None,
    x_turn_id: TurnIdHeader = None,
) -> ApiResponse[ReserveHoldData]:
    with _traced_request(
        endpoint="/v1/holds",
        x_trace_id=x_trace_id,
        x_turn_id=x_turn_id,
        user_id=body.user_id,
    ) as ctx:
        result = await container.reserve_hold.execute(
            ReserveHoldCommand(
                user_id=body.user_id,
                action_type=ActionType(body.action_type),
                idempotency_key=x_idempotency_key,
                profile_id=body.profile_id,
                turn_id=body.turn_id or x_turn_id,
                caller_service=caller_service,
                trace_id=ctx.trace_id,
            )
        )
        ctx.hold_id = result.hold_id
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=ReserveHoldData(
                hold_id=result.hold_id,
                service_order_id=result.service_order_id,
                credits_held=result.credits_held,
                available_credits=result.available_credits,
                held_credits=result.held_credits,
                expires_at=result.expires_at,
                orphan_timeout_sec=result.orphan_timeout_sec,
            ),
            trace_id=ctx.trace_id,
        )


@router.post(
    "/holds/{hold_id}/heartbeat",
    response_model=ApiResponse[HeartbeatHoldData],
)
async def heartbeat_hold(
    hold_id: str,
    container: ContainerDep,
    caller_service: CallerServiceDep,
    x_trace_id: TraceIdHeader = None,
    x_turn_id: TurnIdHeader = None,
) -> ApiResponse[HeartbeatHoldData]:
    with _traced_request(
        endpoint="/v1/holds/{hold_id}/heartbeat",
        x_trace_id=x_trace_id,
        x_turn_id=x_turn_id,
        hold_id=hold_id,
    ) as ctx:
        result = await container.heartbeat_hold.execute(
            HeartbeatHoldCommand(
                hold_id=hold_id,
                caller_service=caller_service,
            )
        )
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=HeartbeatHoldData(
                hold_id=result.hold_id,
                status=result.status,
                last_heartbeat_at=result.last_heartbeat_at,
                expires_at=result.expires_at,
                remaining_ceiling_sec=result.remaining_ceiling_sec,
            ),
            trace_id=ctx.trace_id,
        )


@router.post(
    "/holds/{hold_id}/commit",
    response_model=ApiResponse[CommitHoldData],
)
async def commit_hold(
    hold_id: str,
    container: ContainerDep,
    caller_service: CallerServiceDep,
    x_idempotency_key: IdempotencyKeyHeader,
    x_trace_id: TraceIdHeader = None,
    x_turn_id: TurnIdHeader = None,
) -> ApiResponse[CommitHoldData]:
    with _traced_request(
        endpoint="/v1/holds/{hold_id}/commit",
        x_trace_id=x_trace_id,
        x_turn_id=x_turn_id,
        hold_id=hold_id,
    ) as ctx:
        result = await container.commit_hold.execute(
            CommitHoldCommand(
                hold_id=hold_id,
                idempotency_key=x_idempotency_key,
                caller_service=caller_service,
                trace_id=ctx.trace_id,
                turn_id=x_turn_id,
            )
        )
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=CommitHoldData(
                hold_id=result.hold_id,
                service_order_id=result.service_order_id,
                status=result.status,
                credits_committed=result.credits_committed,
                available_credits=result.available_credits,
                held_credits=result.held_credits,
            ),
            trace_id=ctx.trace_id,
        )


@router.post(
    "/holds/{hold_id}/release",
    response_model=ApiResponse[ReleaseHoldData],
)
async def release_hold(
    hold_id: str,
    container: ContainerDep,
    caller_service: CallerServiceDep,
    x_idempotency_key: IdempotencyKeyHeader,
    body: ReleaseHoldRequest | None = None,
    x_trace_id: TraceIdHeader = None,
    x_turn_id: TurnIdHeader = None,
) -> ApiResponse[ReleaseHoldData]:
    with _traced_request(
        endpoint="/v1/holds/{hold_id}/release",
        x_trace_id=x_trace_id,
        x_turn_id=x_turn_id,
        hold_id=hold_id,
    ) as ctx:
        result = await container.release_hold.execute(
            ReleaseHoldCommand(
                hold_id=hold_id,
                idempotency_key=x_idempotency_key,
                reason=body.reason if body is not None else None,
                caller_service=caller_service,
                trace_id=ctx.trace_id,
                turn_id=x_turn_id,
            )
        )
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=ReleaseHoldData(
                hold_id=result.hold_id,
                service_order_id=result.service_order_id,
                status=result.status,
                credits_released=result.credits_released,
                available_credits=result.available_credits,
                held_credits=result.held_credits,
            ),
            trace_id=ctx.trace_id,
        )


@router.post(
    "/credits/spend",
    response_model=ApiResponse[DirectSpendData],
)
async def direct_spend_credits(
    body: DirectSpendRequest,
    container: ContainerDep,
    caller_service: CallerServiceDep,
    x_idempotency_key: IdempotencyKeyHeader,
    x_trace_id: TraceIdHeader = None,
    x_turn_id: TurnIdHeader = None,
) -> ApiResponse[DirectSpendData]:
    with _traced_request(
        endpoint="/v1/credits/spend",
        x_trace_id=x_trace_id,
        x_turn_id=x_turn_id,
        user_id=body.user_id,
    ) as ctx:
        result = await container.direct_spend.execute(
            DirectSpendCommand(
                user_id=body.user_id,
                action_type=ActionType(body.action_type),
                idempotency_key=x_idempotency_key,
                profile_id=body.profile_id,
                caller_service=caller_service,
            )
        )
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=DirectSpendData(
                service_order_id=result.service_order_id,
                credits_spent=result.credits_spent,
                is_free_allowance=result.is_free_allowance,
                available_credits=result.available_credits,
                held_credits=result.held_credits,
            ),
            trace_id=ctx.trace_id,
        )


@router.get(
    "/catalog/offers",
    response_model=ApiResponse[CatalogOffersData],
)
async def get_catalog_offers(
    user_id: Annotated[str, Query(min_length=1)],
    container: ContainerDep,
    _caller_service: CallerServiceDep,
    promo_code: Annotated[str | None, Query()] = None,
    x_trace_id: TraceIdHeader = None,
    x_turn_id: TurnIdHeader = None,
) -> ApiResponse[CatalogOffersData]:
    with _traced_request(
        endpoint="/v1/catalog/offers",
        x_trace_id=x_trace_id,
        x_turn_id=x_turn_id,
        user_id=user_id,
    ) as ctx:
        result = await container.get_offers.execute(
            user_id=user_id,
            promo_code=promo_code,
        )
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=CatalogOffersData(
                packs=[
                    PackOfferSchema(
                        id=p.id,
                        display_name=p.display_name,
                        description=p.description,
                        badge=p.badge,
                        display_order=p.display_order,
                        credits_amount=p.credits_amount,
                        original_amount=Money(
                            amount_minor=p.original_amount.amount_minor,
                            currency=p.original_amount.currency,
                        ),
                        discount_amount=Money(
                            amount_minor=p.discount_amount.amount_minor,
                            currency=p.discount_amount.currency,
                        ),
                        final_amount=Money(
                            amount_minor=p.final_amount.amount_minor,
                            currency=p.final_amount.currency,
                        ),
                        applied_discounts=list(p.applied_discounts),
                    )
                    for p in result.packs
                ],
                actions=[
                    ActionOfferSchema(
                        id=a.id,
                        display_name=a.display_name,
                        description=a.description,
                        display_order=a.display_order,
                        original_credits=a.original_credits,
                        discount_credits=a.discount_credits,
                        final_credits=a.final_credits,
                        discount_amount=Money(
                            amount_minor=a.discount_amount.amount_minor,
                            currency=a.discount_amount.currency,
                        ),
                        applied_discounts=list(a.applied_discounts),
                    )
                    for a in result.actions
                ],
            ),
            trace_id=ctx.trace_id,
        )


@router.get(
    "/users/{user_id}/balance-history",
    response_model=ApiResponse[BalanceHistoryData],
)
async def get_balance_history(
    user_id: str,
    container: ContainerDep,
    _caller_service: CallerServiceDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
    x_trace_id: TraceIdHeader = None,
    x_turn_id: TurnIdHeader = None,
) -> ApiResponse[BalanceHistoryData]:
    with _traced_request(
        endpoint="/v1/users/{user_id}/balance-history",
        x_trace_id=x_trace_id,
        x_turn_id=x_turn_id,
        user_id=user_id,
    ) as ctx:
        result = await container.get_balance_history.execute(
            user_id=user_id,
            limit=limit,
            cursor=cursor,
        )
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=BalanceHistoryData(
                wallet=WalletSummarySchema(
                    user_id=result.wallet.user_id,
                    available_credits=result.wallet.available_credits,
                    held_credits=result.wallet.held_credits,
                    welcome_granted=result.wallet.welcome_granted,
                ),
                items=[
                    LedgerEntrySchema(
                        id=item.id,
                        entry_type=item.entry_type,
                        credits_delta=item.credits_delta,
                        held_delta=item.held_delta,
                        balance_available_after=item.balance_available_after,
                        balance_held_after=item.balance_held_after,
                        hold_id=item.hold_id,
                        payment_order_id=item.payment_order_id,
                        service_order_id=item.service_order_id,
                        actor=item.actor,
                        reason=item.reason,
                        created_at=item.created_at,
                    )
                    for item in result.items
                ],
                next_cursor=result.next_cursor,
                has_more=result.has_more,
            ),
            trace_id=ctx.trace_id,
        )


@router.post(
    "/payments/start",
    response_model=ApiResponse[StartPaymentData],
)
async def start_payment(
    body: StartPaymentRequest,
    container: ContainerDep,
    caller_service: CallerServiceDep,
    x_trace_id: TraceIdHeader = None,
    x_turn_id: TurnIdHeader = None,
) -> ApiResponse[StartPaymentData]:
    with _traced_request(
        endpoint="/v1/payments/start",
        x_trace_id=x_trace_id,
        x_turn_id=x_turn_id,
        user_id=body.user_id,
    ) as ctx:
        result = await container.start_payment.execute(
            StartPaymentCommand(
                user_id=body.user_id,
                pack_id=body.pack_id,
                channel=body.channel,
                promo_code=body.promo_code,
                caller_service=caller_service,
                trace_id=ctx.trace_id,
                turn_id=x_turn_id,
            )
        )
        ctx.order_id = result.order_id
        return ApiResponse(
            status=OrdersStatus.SUCCESS.value,
            data=StartPaymentData(
                order_id=result.order_id,
                reference_code=result.reference_code,
                payment_mode=result.payment_mode,
                payment_url=result.payment_url,
                amount=Money(
                    amount_minor=result.amount.amount_minor,
                    currency=result.amount.currency,
                ),
                original_amount=Money(
                    amount_minor=result.original_amount.amount_minor,
                    currency=result.original_amount.currency,
                ),
                discount_amount=Money(
                    amount_minor=result.discount_amount.amount_minor,
                    currency=result.discount_amount.currency,
                ),
                credits_to_grant=result.credits_to_grant,
                reused_existing_link=result.reused_existing_link,
                link_expires_at=result.link_expires_at,
            ),
            trace_id=ctx.trace_id,
        )
