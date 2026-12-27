"""Webhook and internal outbound/activity/reachability routers."""

from __future__ import annotations

import hmac
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from shared.auth import verify_internal_api_key
from shared.envelope import ApiResponse

from messaging_gateway.api.dependencies import (
    require_idempotency_key,
    resolve_trace_id,
)
from messaging_gateway.api.schemas import SendMessageRequest, TypingRequest
from messaging_gateway.application.send_message_use_case import SendMessageCommand
from messaging_gateway.domain.errors import (
    InvalidGatewayInputError,
    WebhookSignatureError,
)

router = APIRouter(prefix="/v1", tags=["gateway"])


@router.get("/webhooks/whatsapp")
async def verify_whatsapp_webhook(
    request: Request,
    hub_mode: str = Query(alias="hub.mode"),
    hub_verify_token: str = Query(alias="hub.verify_token"),
    hub_challenge: str = Query(alias="hub.challenge"),
) -> Any:
    """Verify Meta WhatsApp webhook subscription challenge."""
    expected_token = request.app.state.container.settings.whatsapp_verify_token
    if (
        hub_mode == "subscribe"
        and expected_token
        and hmac.compare_digest(
            hub_verify_token.encode("utf-8"),
            expected_token.encode("utf-8"),
        )
    ):
        return PlainTextResponse(content=hub_challenge, status_code=200)
    return JSONResponse(status_code=403, content={"detail": "Forbidden"})


@router.post("/webhooks/whatsapp")
async def receive_whatsapp_webhook(request: Request) -> dict[str, str]:
    """Verify HMAC signature and ingest WhatsApp webhook payload."""
    container = request.app.state.container
    raw_body = await request.body()
    signature = request.headers.get("X-Hub-Signature-256", "")

    if not container.channel_adapter.verify_webhook_signature(raw_body, signature):
        raise WebhookSignatureError()

    try:
        payload = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise InvalidGatewayInputError("Malformed JSON webhook payload") from exc

    if not isinstance(payload, dict):
        raise InvalidGatewayInputError("Webhook payload must be a JSON object")

    trace_id = resolve_trace_id(request)
    await container.ingest_webhook.execute(payload, trace_id=trace_id)
    return {"status": "Success"}


@router.post("/messages")
async def send_message(
    request: Request,
    payload: SendMessageRequest,
    caller_service: str = Depends(verify_internal_api_key),
    idempotency_key: str = Depends(require_idempotency_key),
    x_turn_id: str | None = Header(default=None, alias="X-Turn-Id"),
) -> JSONResponse:
    """Deliver outbound text, voice, image, or interactive message."""
    _ = caller_service
    trace_id = resolve_trace_id(request)
    envelope = await request.app.state.container.send_message.execute(
        SendMessageCommand(
            channel=payload.channel,
            channel_user_id=payload.channel_user_id,
            message_type=payload.message_type,
            idempotency_key=idempotency_key,
            trace_id=trace_id,
            turn_id=payload.turn_id or x_turn_id,
            text=payload.text,
            media_id=payload.media_id,
            caption=payload.caption,
            fallback_text=payload.fallback_text,
            interactive=payload.interactive,
        )
    )
    return JSONResponse(status_code=200, content=envelope)


@router.post("/activity/typing", response_model=ApiResponse[dict[str, bool]])
async def show_typing(
    request: Request,
    payload: TypingRequest,
    caller_service: str = Depends(verify_internal_api_key),
) -> ApiResponse[dict[str, bool]]:
    """Best-effort read receipt and typing indicator."""
    _ = caller_service
    data = await request.app.state.container.show_activity.execute(
        channel=payload.channel,
        channel_user_id=payload.channel_user_id,
    )
    return ApiResponse(
        status="Success",
        data=data,
        trace_id=resolve_trace_id(request),
    )


@router.get(
    "/users/{channel}/{channel_user_id}/reachability",
    response_model=ApiResponse[dict[str, Any]],
)
async def check_reachability(
    request: Request,
    channel: str,
    channel_user_id: str,
    caller_service: str = Depends(verify_internal_api_key),
) -> ApiResponse[dict[str, Any]]:
    """Check whether a user is reachable in strict D-024 priority order."""
    _ = caller_service
    data = await request.app.state.container.check_reachability.execute(
        channel=channel,
        channel_user_id=channel_user_id,
    )
    return ApiResponse(
        status="Success",
        data=data,
        trace_id=resolve_trace_id(request),
    )
