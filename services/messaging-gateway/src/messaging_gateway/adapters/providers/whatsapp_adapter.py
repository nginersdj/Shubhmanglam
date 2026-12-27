"""Real WhatsApp Business Cloud API adapter (v1)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
from shared.auth import verify_whatsapp_signature
from shared.logging import get_logger

from messaging_gateway.domain.entities import (
    MediaSourceInfo,
    NormalizedDeliveryEvent,
    NormalizedInboundEvent,
    ProviderSendResult,
)

logger = get_logger("messaging_gateway.whatsapp_adapter")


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
        return title, {"type": "button_reply", "id": reply_id, "title": title}

    if subtype == "list_reply":
        reply = interactive.get("list_reply")
        if not isinstance(reply, dict):
            return None
        reply_id = str(reply.get("id", ""))
        title = str(reply.get("title", ""))
        description = reply.get("description")
        desc_str = str(description) if description is not None else None
        stored: dict[str, Any] = {
            "type": "list_reply",
            "id": reply_id,
            "title": title,
            "description": desc_str,
        }
        return title, stored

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
            else json.dumps(parsed_json, sort_keys=True, separators=(",", ":"))
        )
        return text, {
            "type": "flow_reply",
            "name": name,
            "body": body,
            "response_json": parsed_json,
        }
    return None


def _parse_inbound_message(
    msg: dict[str, Any], *, channel_name: str
) -> NormalizedInboundEvent | None:
    sender = msg.get("from")
    msg_id = msg.get("id")
    if not sender or not msg_id:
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
            channel_user_id=str(sender),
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
            channel_user_id=str(sender),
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
            channel_user_id=str(sender),
            provider_message_id=str(msg_id),
            modality="interactive",
            text=text,
            interactive_reply=reply_json,
            arrived_at=arrived_at,
        )
    if msg_type in {"image", "document", "video", "location", "sticker", "reaction"}:
        return NormalizedInboundEvent(
            channel=channel_name,
            channel_user_id=str(sender),
            provider_message_id=str(msg_id),
            modality=msg_type,
            arrived_at=arrived_at,
        )
    return None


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
    return events


class WhatsAppAdapter:
    """Meta WhatsApp Cloud API adapter implementing ChannelAdapter."""

    channel_name = "whatsapp"

    def __init__(
        self,
        *,
        app_secret: str,
        access_token: str,
        phone_number_id: str,
        api_base_url: str = "https://graph.facebook.com",
        api_version: str = "v21.0",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._app_secret = app_secret
        self._access_token = access_token
        self._phone_number_id = phone_number_id
        self._api_base_url = api_base_url.rstrip("/")
        self._api_version = api_version.strip("/")
        self._http_client = http_client

    def verify_webhook_signature(self, raw_body: bytes, signature_header: str) -> bool:
        return verify_whatsapp_signature(raw_body, signature_header, self._app_secret)

    def parse_webhook(
        self, payload: dict[str, Any]
    ) -> list[NormalizedInboundEvent | NormalizedDeliveryEvent]:
        return parse_whatsapp_webhook(payload, channel_name=self.channel_name)

    async def resolve_media_download(self, provider_media_id: str) -> MediaSourceInfo:
        """Resolve a WhatsApp media ID to its temporary Graph API download URL."""
        url = f"{self._api_base_url}/{self._api_version}/{provider_media_id}"
        auth_header = f"Bearer {self._access_token}"
        headers = {"Authorization": auth_header}
        owns_client = self._http_client is None
        client = self._http_client or httpx.AsyncClient(timeout=9.0)
        try:
            resp = await client.get(url, headers=headers)
        finally:
            if owns_client:
                await client.aclose()

        resp.raise_for_status()
        data = resp.json()
        source_url = str(data["url"])
        mime_type = str(data.get("mime_type") or "audio/ogg")
        return MediaSourceInfo(
            source_url=source_url,
            auth_header=auth_header,
            mime_type=mime_type,
        )

    async def send_text(self, channel_user_id: str, text: str) -> ProviderSendResult:
        """Send a plain text message via WhatsApp Graph API (no blind retry)."""
        url = (
            f"{self._api_base_url}/{self._api_version}/{self._phone_number_id}/messages"
        )
        body: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "to": channel_user_id,
            "type": "text",
            "text": {"body": text},
        }
        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
        }
        owns_client = self._http_client is None
        client = self._http_client or httpx.AsyncClient(timeout=9.0)
        try:
            resp = await client.post(url, json=body, headers=headers)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            logger.warning(
                "whatsapp_send_text_uncertain",
                channel="whatsapp",
                error_type=type(exc).__name__,
            )
            return ProviderSendResult(
                status="Uncertain",
                failure_reason=f"transport_error:{type(exc).__name__}",
            )
        finally:
            if owns_client:
                await client.aclose()

        if 200 <= resp.status_code < 300:
            try:
                data = resp.json() if resp.content else {}
            except ValueError:
                logger.warning(
                    "whatsapp_send_text_malformed_2xx_body",
                    channel="whatsapp",
                    status_code=resp.status_code,
                )
                return ProviderSendResult(
                    status="Accepted",
                    provider_message_id=None,
                )
            messages = data.get("messages") if isinstance(data, dict) else None
            provider_msg_id = None
            if (
                isinstance(messages, list)
                and messages
                and isinstance(messages[0], dict)
            ):
                raw_id = messages[0].get("id")
                if raw_id is not None:
                    provider_msg_id = str(raw_id)
            return ProviderSendResult(
                status="Accepted",
                provider_message_id=provider_msg_id,
            )

        return ProviderSendResult(
            status="Failed",
            failure_reason=f"http_{resp.status_code}",
        )

    async def send_voice(
        self, channel_user_id: str, audio_bytes: bytes, mime_type: str
    ) -> ProviderSendResult:
        _ = (channel_user_id, audio_bytes, mime_type)
        raise NotImplementedError("send_voice is implemented in task 4.2")

    async def send_image(
        self,
        channel_user_id: str,
        image_bytes: bytes,
        mime_type: str,
        caption: str | None,
    ) -> ProviderSendResult:
        _ = (channel_user_id, image_bytes, mime_type, caption)
        raise NotImplementedError("send_image is implemented in task 4.2")

    async def send_interactive(
        self, channel_user_id: str, interactive: dict[str, Any]
    ) -> ProviderSendResult:
        _ = (channel_user_id, interactive)
        raise NotImplementedError("send_interactive is implemented in task 4.2")

    async def mark_read_and_typing(
        self, channel_user_id: str, provider_message_id: str
    ) -> None:
        _ = (channel_user_id, provider_message_id)
        raise NotImplementedError("mark_read_and_typing is implemented in task 4.2")
