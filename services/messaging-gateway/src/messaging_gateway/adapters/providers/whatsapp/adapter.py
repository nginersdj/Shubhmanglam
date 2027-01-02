"""Meta WhatsApp Cloud API adapter implementing the isolated ChannelAdapter contract."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

import httpx
from shared.logging import get_logger

from messaging_gateway.adapters.providers.whatsapp.media import (
    filename_for_mime,
    resolve_whatsapp_media_download,
    upload_whatsapp_media_bytes,
)
from messaging_gateway.adapters.providers.whatsapp.payloads import (
    WHATSAPP_WINDOW_HOURS,
    build_image_payload,
    build_interactive_payload,
    build_text_payload,
    build_voice_payload,
    validate_whatsapp_outbound,
)
from messaging_gateway.adapters.providers.whatsapp.webhook import (
    normalize_whatsapp_user_id,
    parse_whatsapp_webhook,
    verify_whatsapp_challenge,
    verify_whatsapp_signature_headers,
)
from messaging_gateway.domain.entities import (
    NormalizedDeliveryEvent,
    NormalizedInboundEvent,
    ProviderSendResult,
)
from messaging_gateway.domain.messages import (
    InteractivePayload,
    MediaResolveResult,
    SendMessageCommand,
)

logger = get_logger("messaging_gateway.adapters.providers.whatsapp.adapter")


class WhatsAppAdapter:
    """WhatsApp Cloud API ChannelAdapter implementation."""

    channel_name: str = "whatsapp"
    session_window_hours: int | None = WHATSAPP_WINDOW_HOURS

    def __init__(
        self,
        *,
        verify_token: str = "",
        app_secret: str = "",
        phone_number_id: str = "",
        access_token: str = "",
        api_base_url: str = "https://graph.facebook.com",
        api_version: str = "v21.0",
        timeout_sec: float = 9.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._verify_token = verify_token
        self._app_secret = app_secret
        self._phone_number_id = phone_number_id
        self._access_token = access_token
        self._api_base_url = api_base_url.rstrip("/")
        self._api_version = api_version.strip("/")
        self._timeout_sec = timeout_sec
        self._http_client = http_client

    def normalize_user_id(self, raw_id: str) -> str:
        return normalize_whatsapp_user_id(raw_id)

    def validate_outbound(self, command: SendMessageCommand) -> None:
        validate_whatsapp_outbound(command)

    def verify_challenge(self, query_params: Mapping[str, str]) -> str:
        return verify_whatsapp_challenge(query_params, self._verify_token)

    def verify_webhook_signature(
        self, headers: Mapping[str, str], raw_body: bytes
    ) -> bool:
        return verify_whatsapp_signature_headers(headers, raw_body, self._app_secret)

    def parse_webhook(
        self, payload: dict[str, Any]
    ) -> list[NormalizedInboundEvent | NormalizedDeliveryEvent]:
        return parse_whatsapp_webhook(payload, channel_name=self.channel_name)

    @asynccontextmanager
    async def _acquire_client(
        self, timeout_sec: float | None = None
    ) -> AsyncIterator[httpx.AsyncClient]:
        owns_client = self._http_client is None
        client = self._http_client or httpx.AsyncClient(
            timeout=timeout_sec if timeout_sec is not None else self._timeout_sec
        )
        try:
            yield client
        finally:
            if owns_client:
                await client.aclose()

    async def resolve_media_download(
        self, provider_media_id: str
    ) -> MediaResolveResult:
        async with self._acquire_client() as client:
            return await resolve_whatsapp_media_download(
                client,
                api_base_url=self._api_base_url,
                api_version=self._api_version,
                access_token=self._access_token,
                provider_media_id=provider_media_id,
            )

    def _messages_request_target(self) -> tuple[str, dict[str, str]]:
        """Build Graph API messages endpoint URL and auth/JSON headers."""
        url = (
            f"{self._api_base_url}/{self._api_version}/{self._phone_number_id}/messages"
        )
        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
        }
        return url, headers

    def _parse_send_success_response(
        self, resp: httpx.Response, *, action_name: str
    ) -> ProviderSendResult:
        """Parse a 2xx Graph API messages response without raising."""
        try:
            data = resp.json() if resp.content else {}
        except ValueError:
            logger.warning(
                f"whatsapp_{action_name}_malformed_2xx_body",
                channel=self.channel_name,
                status_code=resp.status_code,
            )
            return ProviderSendResult(status="Accepted", provider_message_id=None)
        messages = data.get("messages") if isinstance(data, dict) else None
        provider_msg_id = None
        if isinstance(messages, list) and messages and isinstance(messages[0], dict):
            raw_id = messages[0].get("id")
            if raw_id is not None:
                provider_msg_id = str(raw_id)
        return ProviderSendResult(
            status="Accepted",
            provider_message_id=provider_msg_id,
        )

    async def _post_message_payload(
        self, body: dict[str, Any], *, action_name: str
    ) -> ProviderSendResult:
        url, headers = self._messages_request_target()
        try:
            async with self._acquire_client() as client:
                resp = await client.post(url, json=body, headers=headers)
        except httpx.TransportError as exc:
            logger.warning(
                f"whatsapp_{action_name}_uncertain",
                channel=self.channel_name,
                error_type=type(exc).__name__,
            )
            return ProviderSendResult(
                status="Uncertain",
                failure_reason=f"transport_error:{type(exc).__name__}",
            )

        if 200 <= resp.status_code < 300:
            return self._parse_send_success_response(resp, action_name=action_name)

        return ProviderSendResult(
            status="Failed",
            failure_reason=f"http_{resp.status_code}",
        )

    async def send_text(self, channel_user_id: str, text: str) -> ProviderSendResult:
        body = build_text_payload(channel_user_id, text)
        return await self._post_message_payload(body, action_name="send_text")

    async def _upload_and_send_media(
        self,
        *,
        data: bytes,
        mime_type: str,
        filename_prefix: str,
        default_ext: str,
        build_payload: Any,
        action_name: str,
    ) -> ProviderSendResult:
        filename = filename_for_mime(filename_prefix, mime_type, default_ext)
        async with self._acquire_client() as client:
            media_id = await upload_whatsapp_media_bytes(
                client,
                api_base_url=self._api_base_url,
                api_version=self._api_version,
                phone_number_id=self._phone_number_id,
                access_token=self._access_token,
                data=data,
                mime_type=mime_type,
                filename=filename,
            )
        if media_id is None:
            return ProviderSendResult(
                status="Failed", failure_reason="media_upload_failed"
            )
        return await self._post_message_payload(
            build_payload(media_id), action_name=action_name
        )

    async def send_voice(
        self, channel_user_id: str, audio_bytes: bytes, mime_type: str
    ) -> ProviderSendResult:
        return await self._upload_and_send_media(
            data=audio_bytes,
            mime_type=mime_type,
            filename_prefix="voice",
            default_ext="ogg",
            build_payload=lambda media_id: build_voice_payload(
                channel_user_id, media_id
            ),
            action_name="send_voice",
        )

    async def send_image(
        self,
        channel_user_id: str,
        image_bytes: bytes,
        mime_type: str,
        caption: str | None,
    ) -> ProviderSendResult:
        return await self._upload_and_send_media(
            data=image_bytes,
            mime_type=mime_type,
            filename_prefix="image",
            default_ext="png",
            build_payload=lambda media_id: build_image_payload(
                channel_user_id, media_id, caption
            ),
            action_name="send_image",
        )

    async def send_interactive(
        self, channel_user_id: str, interactive: InteractivePayload
    ) -> ProviderSendResult:
        body = build_interactive_payload(channel_user_id, interactive)
        return await self._post_message_payload(body, action_name="send_interactive")

    async def mark_read_and_typing(
        self, channel_user_id: str, provider_message_id: str
    ) -> None:
        _ = channel_user_id
        url, headers = self._messages_request_target()
        body: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": provider_message_id,
            "typing_indicator": {"type": "text"},
        }
        try:
            async with self._acquire_client(3.0) as client:
                resp = await client.post(url, json=body, headers=headers)
        # httpx.InvalidURL inherits from Exception, not httpx.HTTPError.
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            logger.warning(
                "whatsapp_typing_failed",
                channel=self.channel_name,
                error_type=type(exc).__name__,
            )
            return
        if not (200 <= resp.status_code < 300):
            logger.warning(
                "whatsapp_typing_non_2xx",
                channel=self.channel_name,
                status_code=resp.status_code,
            )
