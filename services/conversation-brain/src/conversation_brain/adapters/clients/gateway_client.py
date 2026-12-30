"""HTTP client adapter for messaging-gateway outbound & reachability APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx
from shared.http_client import SharedHttpClient

from conversation_brain.adapters.clients._json import safe_json
from conversation_brain.ports.clients import ReachabilityResult, SendMessageResult


class HttpMessagingGatewayClient:
    """Async httpx client calling messaging-gateway."""

    def __init__(self, http_client: SharedHttpClient) -> None:
        self._http_client = http_client

    async def send_message(
        self,
        *,
        channel: str,
        channel_user_id: str,
        message_type: str,
        idempotency_key: str,
        text: str | None = None,
        media_id: str | None = None,
        fallback_text: str | None = None,
        caption: str | None = None,
        interactive: dict[str, Any] | None = None,
        turn_id: str | None = None,
    ) -> SendMessageResult:
        body: dict[str, Any] = {
            "channel": channel,
            "channel_user_id": channel_user_id,
            "message_type": message_type,
        }
        if turn_id is not None:
            body["turn_id"] = turn_id
        if text is not None:
            body["text"] = text
        if media_id is not None:
            body["media_id"] = media_id
        if fallback_text is not None:
            body["fallback_text"] = fallback_text
        if caption is not None:
            body["caption"] = caption
        if interactive is not None:
            body["interactive"] = interactive

        response = await self._http_client.post(
            "/v1/messages",
            idempotency_key=idempotency_key,
            json=body,
        )
        payload = safe_json(response)
        status = str(payload.get("status") or "Failed")
        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        error = payload.get("error")
        error_code = (
            str(error["code"])
            if isinstance(error, dict) and error.get("code") is not None
            else None
        )
        error_message = (
            str(error["message"])
            if isinstance(error, dict) and error.get("message") is not None
            else None
        )
        fallback_reason = (
            str(data_dict["failure_reason"])
            if data_dict.get("failure_reason") is not None
            else None
        )
        return SendMessageResult(
            status=status,
            message_id=(
                str(data_dict["message_id"])
                if data_dict.get("message_id") is not None
                else None
            ),
            failure_reason=error_message or fallback_reason,
            error_code=error_code,
        )

    async def show_typing(
        self,
        *,
        channel: str,
        channel_user_id: str,
    ) -> None:
        try:
            await self._http_client.post(
                "/v1/activity/typing",
                json={"channel": channel, "channel_user_id": channel_user_id},
            )
        except httpx.HTTPError:
            return None

    async def check_reachability(
        self,
        *,
        channel: str,
        channel_user_id: str,
    ) -> ReachabilityResult:
        response = await self._http_client.get(
            f"/v1/users/{channel}/{channel_user_id}/reachability"
        )
        response.raise_for_status()
        payload = safe_json(response)
        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        reason = str(data_dict.get("reason") or payload.get("status") or "Unknown")
        reachable = bool(data_dict.get("reachable", reason == "Window Open"))
        raw_expires = data_dict.get("window_expires_at")
        expires_at = (
            datetime.fromisoformat(raw_expires)
            if isinstance(raw_expires, str) and raw_expires
            else None
        )
        return ReachabilityResult(
            reachable=reachable,
            reason=reason,
            window_expires_at=expires_at,
        )
