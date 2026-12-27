"""HTTP client for media-storage (:8007)."""

from __future__ import annotations

import httpx

from messaging_gateway.adapters.clients._http import (
    post_json,
    unpack_api_envelope,
)
from messaging_gateway.ports.clients import MediaStoreResult


class HttpMediaStorageClient:
    """Async httpx client implementing MediaStorageClient."""

    def __init__(
        self,
        *,
        base_url: str,
        internal_api_key: str,
        caller_service: str = "messaging-gateway",
        timeout_sec: float = 35.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._internal_api_key = internal_api_key
        self._caller_service = caller_service
        self._timeout_sec = timeout_sec
        self._http_client = http_client

    async def store_media_from_url(
        self,
        *,
        category: str,
        source_url: str,
        source_auth_header: str | None,
        file_type: str | None,
        idempotency_key: str,
        trace_id: str,
    ) -> MediaStoreResult:
        url = f"{self._base_url}/v1/media"
        headers = {
            "X-Internal-Api-Key": self._internal_api_key,
            "X-Caller-Service": self._caller_service,
            "X-Idempotency-Key": idempotency_key,
            "X-Trace-Id": trace_id,
            "Content-Type": "application/json",
        }
        payload: dict[str, str | None] = {
            "category": category,
            "source_url": source_url,
            "source_auth_header": source_auth_header,
            "file_type": file_type,
        }
        try:
            resp = await post_json(
                http_client=self._http_client,
                url=url,
                json_body=payload,
                headers=headers,
                timeout_sec=self._timeout_sec,
            )
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            return MediaStoreResult(
                status="Storage Unavailable",
                error_code="Storage Unavailable",
                error_message=f"transport_error:{type(exc).__name__}",
            )

        status, data, error_code, error_message = unpack_api_envelope(
            resp, fallback_status="Storage Unavailable"
        )
        if status == "Success":
            media_id = data.get("media_id")
            return MediaStoreResult(
                status="Success",
                media_id=str(media_id) if media_id is not None else None,
            )
        return MediaStoreResult(
            status=status,
            error_code=error_code,
            error_message=error_message,
        )
