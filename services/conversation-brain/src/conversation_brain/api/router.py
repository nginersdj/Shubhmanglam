"""HTTP controller routes for conversation-brain (/v1/turns)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from shared.auth import verify_internal_api_key
from shared.envelope import ApiResponse
from shared.errors import DomainError
from shared.logging import bind_log_context

from conversation_brain.api.schemas import (
    CallbackAckData,
    CreditsReleasedSignal,
    DeliveryUpdatedSignal,
    PaymentConfirmedSignal,
    ReceiveTurnData,
    TurnReceivedSignal,
)
from conversation_brain.application.credits_released_use_case import (
    CreditsReleasedCommand,
    CreditsReleasedUseCase,
)
from conversation_brain.application.delivery_status_use_case import (
    DeliveryStatusCommand,
    DeliveryStatusUseCase,
)
from conversation_brain.application.dto import (
    InboundEvent,
    ReceiveTurnCommand,
    TurnItemDTO,
)
from conversation_brain.application.payment_confirmed_use_case import (
    PaymentConfirmedCommand,
    PaymentConfirmedUseCase,
)
from conversation_brain.application.receive_turn_use_case import ReceiveTurnUseCase

router = APIRouter(tags=["turns"])


def _get_receive_turn_use_case(request: Request) -> ReceiveTurnUseCase:
    uc: ReceiveTurnUseCase = request.app.state.container.receive_turn_use_case
    return uc


def _get_delivery_status_use_case(request: Request) -> DeliveryStatusUseCase:
    uc: DeliveryStatusUseCase = request.app.state.container.delivery_status_use_case
    return uc


def _get_payment_confirmed_use_case(request: Request) -> PaymentConfirmedUseCase:
    uc: PaymentConfirmedUseCase = request.app.state.container.payment_confirmed_use_case
    return uc


def _get_credits_released_use_case(request: Request) -> CreditsReleasedUseCase:
    uc: CreditsReleasedUseCase = request.app.state.container.credits_released_use_case
    return uc


def _require_caller(caller_service: str, expected: str) -> None:
    if caller_service != expected:
        raise DomainError(
            http_status=403,
            domain_status="Forbidden",
            message=f"Only {expected} may call this endpoint",
            code="FORBIDDEN_CALLER",
        )


@router.post("/v1/turns", response_model=ApiResponse[ReceiveTurnData])
async def receive_turn(
    signal: TurnReceivedSignal,
    _caller_service: Annotated[str, Depends(verify_internal_api_key)],
    use_case: Annotated[ReceiveTurnUseCase, Depends(_get_receive_turn_use_case)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> ApiResponse[ReceiveTurnData]:
    trace_id = x_trace_id or signal.trace_id
    payload = signal.payload
    event = InboundEvent(
        event_id=signal.event_id,
        event_type=signal.event_type,
        trace_id=trace_id,
        occurred_at=signal.occurred_at,
        turn_id=payload.turn_id,
        payload=payload.model_dump(mode="python"),
    )
    command = ReceiveTurnCommand(
        event_id=event.event_id,
        turn_id=payload.turn_id,
        channel=payload.channel,
        channel_user_id=payload.channel_user_id,
        trace_id=event.trace_id,
        received_at=payload.received_at,
        items=[
            TurnItemDTO(
                item_index=item.item_index,
                original_modality=item.original_modality,
                text=item.text,
                arrived_at=item.arrived_at,
                detected_language=item.detected_language,
                audio_media_id=item.audio_media_id,
                audio_duration_sec=item.audio_duration_sec,
                interactive_reply=(
                    item.interactive_reply.model_dump(mode="json")
                    if item.interactive_reply is not None
                    else None
                ),
            )
            for item in payload.items
        ],
        is_burst_combined=payload.is_burst_combined,
    )

    with bind_log_context(trace_id=trace_id, turn_id=payload.turn_id):
        result = await use_case.execute(command)

    return ApiResponse[ReceiveTurnData](
        schema_version="1.0",
        status=result.status,
        data=ReceiveTurnData(
            turn_id=result.turn_id,
            disposition=result.disposition.value,
        ),
        error=None,
        trace_id=trace_id,
    )


@router.post(
    "/v1/callbacks/delivery-status",
    response_model=ApiResponse[CallbackAckData],
)
async def callback_delivery_status(
    signal: DeliveryUpdatedSignal,
    caller_service: Annotated[str, Depends(verify_internal_api_key)],
    use_case: Annotated[DeliveryStatusUseCase, Depends(_get_delivery_status_use_case)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> ApiResponse[CallbackAckData]:
    _require_caller(caller_service, "messaging-gateway")
    trace_id = x_trace_id or signal.trace_id
    payload = signal.payload
    event = InboundEvent(
        event_id=signal.event_id,
        event_type=signal.event_type,
        trace_id=trace_id,
        occurred_at=signal.occurred_at,
        turn_id=payload.turn_id,
        payload=payload.model_dump(mode="python"),
    )
    command = DeliveryStatusCommand(
        event_id=event.event_id,
        message_id=payload.message_id,
        status=payload.status,
        trace_id=event.trace_id,
        turn_id=payload.turn_id,
        channel=payload.channel,
        channel_user_id=payload.channel_user_id,
        failure_reason=payload.failure_reason,
        updated_at=payload.updated_at,
    )
    with bind_log_context(trace_id=trace_id, turn_id=payload.turn_id):
        outcome = await use_case.execute(command)
    return ApiResponse[CallbackAckData](
        schema_version="1.0",
        status="Success",
        data=CallbackAckData(event_id=signal.event_id, outcome=outcome),
        error=None,
        trace_id=trace_id,
    )


@router.post(
    "/v1/callbacks/payment-confirmed",
    response_model=ApiResponse[CallbackAckData],
)
async def callback_payment_confirmed(
    signal: PaymentConfirmedSignal,
    caller_service: Annotated[str, Depends(verify_internal_api_key)],
    use_case: Annotated[
        PaymentConfirmedUseCase, Depends(_get_payment_confirmed_use_case)
    ],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> ApiResponse[CallbackAckData]:
    _require_caller(caller_service, "orders-payments")
    trace_id = x_trace_id or signal.trace_id
    payload = signal.payload
    event = InboundEvent(
        event_id=signal.event_id,
        event_type=signal.event_type,
        trace_id=trace_id,
        occurred_at=signal.occurred_at,
        payload=payload.model_dump(mode="python"),
    )
    command = PaymentConfirmedCommand(
        event_id=event.event_id,
        order_id=payload.order_id,
        user_id=payload.user_id,
        pack_id=payload.pack_id,
        credits_granted=payload.credits_granted,
        new_available_balance=payload.new_available_balance,
        verification_source=payload.verification_source,
        amount_minor=payload.amount.amount_minor,
        currency=payload.amount.currency,
        trace_id=event.trace_id,
    )
    with bind_log_context(trace_id=trace_id):
        outcome = await use_case.execute(command)
    return ApiResponse[CallbackAckData](
        schema_version="1.0",
        status="Success",
        data=CallbackAckData(event_id=signal.event_id, outcome=outcome),
        error=None,
        trace_id=trace_id,
    )


@router.post(
    "/v1/callbacks/credits-released",
    response_model=ApiResponse[CallbackAckData],
)
async def callback_credits_released(
    signal: CreditsReleasedSignal,
    caller_service: Annotated[str, Depends(verify_internal_api_key)],
    use_case: Annotated[
        CreditsReleasedUseCase, Depends(_get_credits_released_use_case)
    ],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> ApiResponse[CallbackAckData]:
    _require_caller(caller_service, "orders-payments")
    trace_id = x_trace_id or signal.trace_id
    payload = signal.payload
    event = InboundEvent(
        event_id=signal.event_id,
        event_type=signal.event_type,
        trace_id=trace_id,
        occurred_at=signal.occurred_at,
        payload=payload.model_dump(mode="python"),
    )
    command = CreditsReleasedCommand(
        event_id=event.event_id,
        user_id=payload.user_id,
        hold_id=payload.hold_id,
        credits_released=payload.credits_released,
        new_available_balance=payload.new_available_balance,
        release_reason=payload.release_reason,
        note=payload.note,
        trace_id=event.trace_id,
    )
    with bind_log_context(trace_id=trace_id):
        outcome = await use_case.execute(command)
    return ApiResponse[CallbackAckData](
        schema_version="1.0",
        status="Success",
        data=CallbackAckData(event_id=signal.event_id, outcome=outcome),
        error=None,
        trace_id=trace_id,
    )
