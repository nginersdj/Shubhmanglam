"""Real WhatsApp Business Cloud API adapter (v1)."""

from __future__ import annotations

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
        raise NotImplementedError("resolve_media_download is implemented in task 4.1b")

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
