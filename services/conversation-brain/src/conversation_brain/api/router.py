"""HTTP controller routes for conversation-brain (/v1/turns)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from shared.auth import verify_internal_api_key
from shared.envelope import ApiResponse
from shared.logging import bind_log_context

from conversation_brain.api.schemas import ReceiveTurnData, TurnReceivedSignal
from conversation_brain.application.dto import ReceiveTurnCommand, TurnItemDTO
from conversation_brain.application.receive_turn_use_case import ReceiveTurnUseCase

router = APIRouter(tags=["turns"])


def _get_receive_turn_use_case(request: Request) -> ReceiveTurnUseCase:
    uc: ReceiveTurnUseCase = request.app.state.container.receive_turn_use_case
    return uc


@router.post("/v1/turns", response_model=ApiResponse[ReceiveTurnData])
async def receive_turn(
    signal: TurnReceivedSignal,
    _caller_service: Annotated[str, Depends(verify_internal_api_key)],
    use_case: Annotated[ReceiveTurnUseCase, Depends(_get_receive_turn_use_case)],
    x_trace_id: Annotated[str | None, Header(alias="X-Trace-Id")] = None,
) -> ApiResponse[ReceiveTurnData]:
    trace_id = x_trace_id or signal.trace_id
    payload = signal.payload
    command = ReceiveTurnCommand(
        event_id=signal.event_id,
        turn_id=payload.turn_id,
        channel=payload.channel,
        channel_user_id=payload.channel_user_id,
        trace_id=trace_id,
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
