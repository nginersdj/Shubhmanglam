"""Webhook router for messaging-gateway."""

from __future__ import annotations

import hmac
import json
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from messaging_gateway.api.dependencies import resolve_trace_id
from messaging_gateway.domain.errors import (
    InvalidGatewayInputError,
    WebhookSignatureError,
)

router = APIRouter(prefix="/v1", tags=["webhooks"])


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
