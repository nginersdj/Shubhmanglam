"""Real WhatsApp Business Cloud API adapter (v1)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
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
from messaging_gateway.domain.errors import InvalidGatewayInputError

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


_WHATSAPP_STATUS_MAP: dict[str, str] = {
    "sent": "Accepted",
    "accepted": "Accepted",
    "delivered": "Delivered",
    "read": "Read",
    "failed": "Failed",
}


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

    @asynccontextmanager
    async def _acquire_client(
        self, timeout_sec: float = 9.0
    ) -> AsyncIterator[httpx.AsyncClient]:
        owns_client = self._http_client is None
        client = self._http_client or httpx.AsyncClient(timeout=timeout_sec)
        try:
            yield client
        finally:
            if owns_client:
                await client.aclose()

    async def resolve_media_download(self, provider_media_id: str) -> MediaSourceInfo:
        """Resolve a WhatsApp media ID to its temporary Graph API download URL."""
        url = f"{self._api_base_url}/{self._api_version}/{provider_media_id}"
        auth_header = f"Bearer {self._access_token}"
        headers = {"Authorization": auth_header}
        async with self._acquire_client(9.0) as client:
            resp = await client.get(url, headers=headers)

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
        body: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "to": channel_user_id,
            "type": "text",
            "text": {"body": text},
        }
        return await self._post_message_payload(body, action_name="send_text")

    async def _post_message_payload(
        self, body: dict[str, Any], *, action_name: str
    ) -> ProviderSendResult:
        url = (
            f"{self._api_base_url}/{self._api_version}/{self._phone_number_id}/messages"
        )
        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
        }
        try:
            async with self._acquire_client(9.0) as client:
                resp = await client.post(url, json=body, headers=headers)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            logger.warning(
                f"whatsapp_{action_name}_uncertain",
                channel="whatsapp",
                error_type=type(exc).__name__,
            )
            return ProviderSendResult(
                status="Uncertain",
                failure_reason=f"transport_error:{type(exc).__name__}",
            )

        if 200 <= resp.status_code < 300:
            try:
                data = resp.json() if resp.content else {}
            except ValueError:
                logger.warning(
                    f"whatsapp_{action_name}_malformed_2xx_body",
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

    @staticmethod
    def _filename_for_mime(prefix: str, mime_type: str, default_ext: str) -> str:
        ext_map = {
            "audio/ogg": "ogg",
            "audio/mpeg": "mp3",
            "audio/mp4": "m4a",
            "audio/wav": "wav",
            "audio/aac": "aac",
            "image/png": "png",
            "image/jpeg": "jpg",
            "image/webp": "webp",
        }
        normalized = mime_type.split(";", 1)[0].strip().lower()
        ext = ext_map.get(normalized, default_ext)
        return f"{prefix}.{ext}"

    async def _upload_media_bytes(
        self, data: bytes, mime_type: str, *, filename: str
    ) -> str | None:
        url = f"{self._api_base_url}/{self._api_version}/{self._phone_number_id}/media"
        headers = {"Authorization": f"Bearer {self._access_token}"}
        files = {"file": (filename, data, mime_type)}
        form_data = {"messaging_product": "whatsapp", "type": mime_type}
        try:
            async with self._acquire_client(9.0) as client:
                resp = await client.post(
                    url, headers=headers, data=form_data, files=files
                )
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            logger.warning(
                "whatsapp_media_upload_failed",
                channel="whatsapp",
                error_type=type(exc).__name__,
            )
            return None
        if not (200 <= resp.status_code < 300):
            logger.warning(
                "whatsapp_media_upload_failed",
                channel="whatsapp",
                status_code=resp.status_code,
            )
            return None
        try:
            payload = resp.json()
        except ValueError:
            logger.warning(
                "whatsapp_media_upload_invalid_json",
                channel="whatsapp",
                status_code=resp.status_code,
            )
            return None
        media_id = payload.get("id") if isinstance(payload, dict) else None
        return str(media_id) if media_id is not None else None

    async def send_voice(
        self, channel_user_id: str, audio_bytes: bytes, mime_type: str
    ) -> ProviderSendResult:
        filename = self._filename_for_mime("voice", mime_type, "ogg")
        media_id = await self._upload_media_bytes(
            audio_bytes, mime_type, filename=filename
        )
        if media_id is None:
            return ProviderSendResult(
                status="Failed", failure_reason="media_upload_failed"
            )
        body: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "to": channel_user_id,
            "type": "audio",
            "audio": {"id": media_id},
        }
        return await self._post_message_payload(body, action_name="send_voice")

    async def send_image(
        self,
        channel_user_id: str,
        image_bytes: bytes,
        mime_type: str,
        caption: str | None,
    ) -> ProviderSendResult:
        filename = self._filename_for_mime("image", mime_type, "png")
        media_id = await self._upload_media_bytes(
            image_bytes, mime_type, filename=filename
        )
        if media_id is None:
            return ProviderSendResult(
                status="Failed", failure_reason="media_upload_failed"
            )
        image_obj: dict[str, Any] = {"id": media_id}
        if caption:
            image_obj["caption"] = caption
        body: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "to": channel_user_id,
            "type": "image",
            "image": image_obj,
        }
        return await self._post_message_payload(body, action_name="send_image")

    async def send_interactive(
        self, channel_user_id: str, interactive: dict[str, Any]
    ) -> ProviderSendResult:
        subtype = str(interactive.get("subtype") or "").strip().lower()
        body_text = str(interactive.get("body_text") or "")
        wa_interactive: dict[str, Any]
        if subtype == "buttons":
            wa_interactive = {
                "type": "button",
                "body": {"text": body_text},
                "action": {
                    "buttons": [
                        {
                            "type": "reply",
                            "reply": {
                                "id": str(b["id"]),
                                "title": str(b["title"]),
                            },
                        }
                        for b in interactive.get("buttons", [])
                    ]
                },
            }
        elif subtype == "list":
            wa_interactive = {
                "type": "list",
                "body": {"text": body_text},
                "action": {
                    "button": str(interactive.get("list_button_text") or "Options"),
                    "sections": [
                        {
                            "rows": [
                                {
                                    "id": str(item["id"]),
                                    "title": str(item["title"]),
                                    **(
                                        {"description": str(item["description"])}
                                        if item.get("description")
                                        else {}
                                    ),
                                }
                                for item in interactive.get("list_items", [])
                            ]
                        }
                    ],
                },
            }
        elif subtype == "cta_url":
            wa_interactive = {
                "type": "cta_url",
                "body": {"text": body_text},
                "action": {
                    "name": "cta_url",
                    "parameters": {
                        "display_text": str(
                            interactive.get("cta_display_text") or "Open"
                        ),
                        "url": str(interactive.get("cta_url") or ""),
                    },
                },
            }
        elif subtype == "flow_form":
            flow_params: dict[str, Any] = {
                "flow_message_version": "3",
                "flow_id": str(interactive.get("flow_id") or ""),
                "flow_cta": str(interactive.get("flow_cta") or "Open"),
            }
            flow_token = interactive.get("flow_token")
            if flow_token is not None:
                flow_params["flow_token"] = str(flow_token)
            flow_screen = interactive.get("flow_screen")
            flow_data = interactive.get("flow_data")
            if flow_screen is not None or flow_data is not None:
                flow_action_payload: dict[str, Any] = {}
                if flow_screen is not None:
                    flow_action_payload["screen"] = str(flow_screen)
                if flow_data is not None:
                    flow_action_payload["data"] = flow_data
                flow_params["flow_action_payload"] = flow_action_payload
            wa_interactive = {
                "type": "flow",
                "body": {"text": body_text},
                "action": {
                    "name": "flow",
                    "parameters": flow_params,
                },
            }
        else:
            raise InvalidGatewayInputError(
                f"Unsupported interactive subtype: {subtype!r}"
            )

        header_text = interactive.get("header_text")
        if header_text:
            wa_interactive["header"] = {"type": "text", "text": str(header_text)}
        footer_text = interactive.get("footer_text")
        if footer_text:
            wa_interactive["footer"] = {"text": str(footer_text)}

        body: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "to": channel_user_id,
            "type": "interactive",
            "interactive": wa_interactive,
        }
        return await self._post_message_payload(body, action_name="send_interactive")

    async def mark_read_and_typing(
        self, channel_user_id: str, provider_message_id: str
    ) -> None:
        _ = channel_user_id
        url = (
            f"{self._api_base_url}/{self._api_version}/{self._phone_number_id}/messages"
        )
        body: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": provider_message_id,
            "typing_indicator": {"type": "text"},
        }
        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
        }
        try:
            async with self._acquire_client(3.0) as client:
                resp = await client.post(url, json=body, headers=headers)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            logger.warning(
                "whatsapp_typing_failed",
                channel="whatsapp",
                error_type=type(exc).__name__,
            )
            return
        if not (200 <= resp.status_code < 300):
            logger.warning(
                "whatsapp_typing_non_2xx",
                channel="whatsapp",
                status_code=resp.status_code,
            )
