"""HTTP client for conversation-brain (:8004)."""

from __future__ import annotations

from typing import Any

import httpx

from messaging_gateway.adapters.clients._http import post_json
from messaging_gateway.ports.clients import BrainDeliveryResult


class HttpConversationBrainClient:
    """Async httpx client implementing ConversationBrainClient."""

    def __init__(
        self,
        *,
        base_url: str,
        internal_api_key: str,
        caller_service: str = "messaging-gateway",
        timeout_sec: float = 10.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._internal_api_key = internal_api_key
        self._caller_service = caller_service
        self._timeout_sec = timeout_sec
        self._http_client = http_client

    async def deliver_signal(
        self,
        *,
        target_path: str,
        payload_json: dict[str, Any],
        event_id: str,
        trace_id: str,
        turn_id: str | None = None,
    ) -> BrainDeliveryResult:
        path = target_path if target_path.startswith("/") else f"/{target_path}"
        url = f"{self._base_url}{path}"
        headers = {
            "X-Internal-Api-Key": self._internal_api_key,
            "X-Caller-Service": self._caller_service,
            "X-Trace-Id": trace_id,
            "X-Idempotency-Key": event_id,
            "Content-Type": "application/json",
        }
        if turn_id is not None:
            headers["X-Turn-Id"] = turn_id

        try:
            resp = await post_json(
                http_client=self._http_client,
                url=url,
                json_body=payload_json,
                headers=headers,
                timeout_sec=self._timeout_sec,
            )
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            return BrainDeliveryResult(
                status_code=0,
                ok=False,
                permanent_error=False,
                error_message=f"transport_error:{type(exc).__name__}",
            )

        if 200 <= resp.status_code < 300:
            return BrainDeliveryResult(status_code=resp.status_code, ok=True)
        permanent = 400 <= resp.status_code < 500 and resp.status_code != 429
        return BrainDeliveryResult(
            status_code=resp.status_code,
            ok=False,
            permanent_error=permanent,
            error_message=f"http_{resp.status_code}",
        )
