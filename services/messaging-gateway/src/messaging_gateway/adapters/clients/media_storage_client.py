"""HTTP client for media-storage (:8007)."""

from __future__ import annotations

import httpx

from messaging_gateway.adapters.clients._http import (
    build_internal_headers,
    post_api_envelope,
)
from messaging_gateway.ports.clients import (
    MediaDownloadResult,
    MediaStoreResult,
    MediaTempLinkResult,
)


async def _download_attempt(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
) -> tuple[MediaDownloadResult, bool]:
    """Execute one ephemeral media GET attempt, returning (result, retryable)."""
    try:
        resp = await client.get(url, headers=headers)
    except (httpx.TimeoutException, httpx.NetworkError) as exc:
        return (
            MediaDownloadResult(
                ok=False,
                error_code="Storage Unavailable",
                error_message=f"transport_error:{type(exc).__name__}",
            ),
            True,
        )
    if 200 <= resp.status_code < 300:
        content_type = resp.headers.get("Content-Type")
        return (
            MediaDownloadResult(
                ok=True,
                data=resp.content,
                content_type=(
                    content_type.split(";")[0].strip() if content_type else None
                ),
            ),
            False,
        )
    retryable = resp.status_code >= 500
    return (
        MediaDownloadResult(
            ok=False,
            error_code=("Storage Unavailable" if retryable else "Download Failed"),
            error_message=f"http_{resp.status_code}",
        ),
        retryable,
    )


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
        headers = build_internal_headers(
            internal_api_key=self._internal_api_key,
            caller_service=self._caller_service,
            trace_id=trace_id,
            idempotency_key=idempotency_key,
        )
        payload: dict[str, str | None] = {
            "category": category,
            "source_url": source_url,
            "source_auth_header": source_auth_header,
            "file_type": file_type,
        }
        status, data, error_code, error_message = await post_api_envelope(
            http_client=self._http_client,
            url=url,
            json_body=payload,
            headers=headers,
            timeout_sec=self._timeout_sec,
            fallback_status="Storage Unavailable",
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

    async def get_temp_link(
        self,
        *,
        media_id: str,
        trace_id: str,
    ) -> MediaTempLinkResult:
        url = f"{self._base_url}/v1/media/{media_id}/temp-link"
        headers = build_internal_headers(
            internal_api_key=self._internal_api_key,
            caller_service=self._caller_service,
            trace_id=trace_id,
        )
        status, data, error_code, error_message = await post_api_envelope(
            http_client=self._http_client,
            url=url,
            json_body={},
            headers=headers,
            timeout_sec=3.0,
            fallback_status="Storage Unavailable",
        )
        if status == "Success":
            download_url = data.get("download_url")
            file_type = data.get("file_type")
            return MediaTempLinkResult(
                status="Success",
                download_url=str(download_url) if download_url is not None else None,
                file_type=str(file_type) if file_type is not None else None,
            )
        return MediaTempLinkResult(
            status=status,
            error_code=error_code,
            error_message=error_message,
        )

    async def download_temp_bytes(
        self,
        *,
        download_url: str,
        trace_id: str,
    ) -> MediaDownloadResult:
        headers = build_internal_headers(
            internal_api_key=self._internal_api_key,
            caller_service=self._caller_service,
            trace_id=trace_id,
            json_content=False,
        )
        owns_client = self._http_client is None
        client = self._http_client or httpx.AsyncClient(timeout=3.0)
        try:
            for attempt in range(2):
                result, retryable = await _download_attempt(
                    client, download_url, headers
                )
                if not retryable or attempt == 1:
                    return result
            raise RuntimeError("download retry loop exited unexpectedly")
        finally:
            if owns_client:
                await client.aclose()
