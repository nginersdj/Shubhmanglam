"""WhatsApp webhook verification, user-ID normalization, and payload parsing."""

from __future__ import annotations

import hmac
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from shared.auth import verify_whatsapp_signature

from messaging_gateway.domain.entities import (
    NormalizedDeliveryEvent,
    NormalizedInboundEvent,
)
from messaging_gateway.domain.errors import (
    InvalidGatewayInputError,
    WebhookChallengeForbiddenError,
)

_WHATSAPP_STATUS_MAP: dict[str, str] = {
    "sent": "Accepted",
    "accepted": "Accepted",
    "delivered": "Delivered",
    "read": "Read",
    "failed": "Failed",
}


def normalize_whatsapp_user_id(raw_id: str) -> str:
    """Return digits-only E.164 phone number without '+'."""
    digits = "".join(ch for ch in raw_id if ch.isdigit())
    if not digits:
        raise InvalidGatewayInputError("WhatsApp channel_user_id must contain digits")
    return digits


def verify_whatsapp_challenge(
    query_params: Mapping[str, str], verify_token: str
) -> str:
    """Verify Meta GET webhook subscription challenge."""
    mode = query_params.get("hub.mode")
    token = query_params.get("hub.verify_token")
    challenge = query_params.get("hub.challenge")
    if (
        mode != "subscribe"
        or not verify_token
        or token is None
        or not hmac.compare_digest(token.encode("utf-8"), verify_token.encode("utf-8"))
    ):
        raise WebhookChallengeForbiddenError("Invalid webhook verify token")
    return "" if challenge is None else str(challenge)


def verify_whatsapp_signature_headers(
    headers: Mapping[str, str], raw_body: bytes, app_secret: str
) -> bool:
    """Verify X-Hub-Signature-256 header using constant-time HMAC-SHA256."""
    signature_header = ""
    for key, value in headers.items():
        if key.lower() == "x-hub-signature-256":
            signature_header = value
            break
    if not signature_header:
        return False
    return verify_whatsapp_signature(raw_body, signature_header, app_secret)


def _parse_interactive_payload(
    interactive: Any,
) -> tuple[str, dict[str, Any]] | None:
    if not isinstance(interactive, dict):
        return None
    subtype = str(interactive.get("type", "")).lower()
    if subtype == "button_reply":
        reply = interactive.get("button_reply")
        if not isinstance(reply, dict):
            return None
        reply_id = str(reply.get("id", ""))
        title = str(reply.get("title", ""))
        return title, {
            "reply_type": "button_reply",
            "id": reply_id,
            "title": title,
        }

    if subtype == "list_reply":
        reply = interactive.get("list_reply")
        if not isinstance(reply, dict):
            return None
        reply_id = str(reply.get("id", ""))
        title = str(reply.get("title", ""))
        description = reply.get("description")
        desc_str = str(description) if description is not None else None
        return title, {
            "reply_type": "list_reply",
            "id": reply_id,
            "title": title,
            "description": desc_str,
        }

    if subtype == "nfm_reply":
        reply = interactive.get("nfm_reply")
        if not isinstance(reply, dict):
            return None
        name = str(reply.get("name", ""))
        body = str(reply.get("body", "") or "")
        raw_resp = reply.get("response_json")
        parsed_json: dict[str, Any]
        if isinstance(raw_resp, dict):
            parsed_json = raw_resp
        elif isinstance(raw_resp, str) and raw_resp.strip():
            try:
                loaded = json.loads(raw_resp)
                parsed_json = loaded if isinstance(loaded, dict) else {"value": loaded}
            except ValueError:
                parsed_json = {"raw": raw_resp}
        else:
            parsed_json = {}
        text = (
            body
            if body.strip()
            else (
                name
                if name.strip()
                else json.dumps(parsed_json, sort_keys=True, separators=(",", ":"))
            )
        )
        result: dict[str, Any] = {
            "reply_type": "flow_response",
            "response_json": parsed_json,
        }
        flow_token = parsed_json.get("flow_token")
        if flow_token is not None:
            result["flow_token"] = str(flow_token)
        return text, result

    return None


def _parse_inbound_message(
    msg: dict[str, Any], *, channel_name: str
) -> NormalizedInboundEvent | None:
    sender = msg.get("from")
    msg_id = msg.get("id")
    if not sender or not msg_id:
        return None

    try:
        normalized_sender = normalize_whatsapp_user_id(str(sender))
    except InvalidGatewayInputError:
        return None
    ts_raw = msg.get("timestamp")
    try:
        arrived_at = (
            datetime.fromtimestamp(int(ts_raw), tz=UTC)
            if ts_raw is not None
            else datetime.now(UTC)
        )
    except (TypeError, ValueError):
        arrived_at = datetime.now(UTC)

    msg_type = str(msg.get("type", "")).lower()
    if msg_type == "text":
        text_obj = msg.get("text")
        body = text_obj.get("body", "") if isinstance(text_obj, dict) else ""
        return NormalizedInboundEvent(
            channel=channel_name,
            channel_user_id=normalized_sender,
            provider_message_id=str(msg_id),
            modality="text",
            text=str(body),
            arrived_at=arrived_at,
        )
    if msg_type in {"audio", "voice"}:
        media_obj = msg.get(msg_type)
        media_id = (
            str(media_obj["id"])
            if isinstance(media_obj, dict) and media_obj.get("id")
            else None
        )
        if media_id is None:
            return None
        return NormalizedInboundEvent(
            channel=channel_name,
            channel_user_id=normalized_sender,
            provider_message_id=str(msg_id),
            modality="voice",
            provider_media_id=media_id,
            arrived_at=arrived_at,
        )
    if msg_type == "interactive":
        parsed = _parse_interactive_payload(msg.get("interactive"))
        if parsed is None:
            return None
        text, reply_json = parsed
        return NormalizedInboundEvent(
            channel=channel_name,
            channel_user_id=normalized_sender,
            provider_message_id=str(msg_id),
            modality="interactive",
            text=text,
            interactive_reply=reply_json,
            arrived_at=arrived_at,
        )
    if msg_type in {"image", "document", "video", "location", "sticker", "reaction"}:
        return NormalizedInboundEvent(
            channel=channel_name,
            channel_user_id=normalized_sender,
            provider_message_id=str(msg_id),
            modality=msg_type,
            arrived_at=arrived_at,
        )
    return None


def _parse_delivery_status(
    status_obj: dict[str, Any], *, channel_name: str
) -> NormalizedDeliveryEvent | None:
    provider_msg_id = status_obj.get("id")
    raw_status = str(status_obj.get("status") or "").strip().lower()
    mapped_status = _WHATSAPP_STATUS_MAP.get(raw_status)
    if not provider_msg_id or mapped_status is None:
        return None
    ts_raw = status_obj.get("timestamp")
    try:
        occurred_at = (
            datetime.fromtimestamp(int(ts_raw), tz=UTC)
            if ts_raw is not None
            else datetime.now(UTC)
        )
    except (TypeError, ValueError):
        occurred_at = datetime.now(UTC)
    failure_reason: str | None = None
    if mapped_status == "Failed":
        errors = status_obj.get("errors")
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            code = errors[0].get("code")
            title = errors[0].get("title") or errors[0].get("message")
            failure_reason = (
                f"{code}:{title}" if code is not None else str(title or "failed")
            )
        else:
            failure_reason = "provider_failed"
    return NormalizedDeliveryEvent(
        channel=channel_name,
        provider_message_id=str(provider_msg_id),
        status=mapped_status,
        occurred_at=occurred_at,
        failure_reason=failure_reason,
    )


def parse_whatsapp_webhook(
    payload: dict[str, Any], *, channel_name: str = "whatsapp"
) -> list[NormalizedInboundEvent | NormalizedDeliveryEvent]:
    """Parse WhatsApp webhook payload into channel-neutral events."""
    events: list[NormalizedInboundEvent | NormalizedDeliveryEvent] = []
    entries = payload.get("entry")
    if not isinstance(entries, list):
        return events

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        changes = entry.get("changes")
        if not isinstance(changes, list):
            continue
        for change in changes:
            if not isinstance(change, dict):
                continue
            value = change.get("value")
            if not isinstance(value, dict):
                continue
            messages = value.get("messages")
            if isinstance(messages, list):
                for msg in messages:
                    if not isinstance(msg, dict):
                        continue
                    parsed = _parse_inbound_message(msg, channel_name=channel_name)
                    if parsed is not None:
                        events.append(parsed)
            statuses = value.get("statuses")
            if isinstance(statuses, list):
                for st in statuses:
                    if not isinstance(st, dict):
                        continue
                    parsed_status = _parse_delivery_status(
                        st, channel_name=channel_name
                    )
                    if parsed_status is not None:
                        events.append(parsed_status)
    return events
