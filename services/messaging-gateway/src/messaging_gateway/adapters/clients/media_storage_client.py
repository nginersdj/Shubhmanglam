"""HTTP client for media-storage (:8007)."""

from __future__ import annotations

import httpx

from messaging_gateway.adapters.clients._http import (
    post_json,
    unpack_api_envelope,
)
from messaging_gateway.ports.clients import (
    MediaDownloadResult,
    MediaStoreResult,
    MediaTempLinkResult,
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

    async def get_temp_link(
        self,
        *,
        media_id: str,
        trace_id: str,
    ) -> MediaTempLinkResult:
        url = f"{self._base_url}/v1/media/{media_id}/temp-link"
        headers = {
            "X-Internal-Api-Key": self._internal_api_key,
            "X-Caller-Service": self._caller_service,
            "X-Trace-Id": trace_id,
            "Content-Type": "application/json",
        }
        try:
            resp = await post_json(
                http_client=self._http_client,
                url=url,
                json_body={},
                headers=headers,
                timeout_sec=3.0,
            )
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            return MediaTempLinkResult(
                status="Storage Unavailable",
                error_code="Storage Unavailable",
                error_message=f"transport_error:{type(exc).__name__}",
            )

        status, data, error_code, error_message = unpack_api_envelope(
            resp, fallback_status="Storage Unavailable"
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
        headers = {
            "X-Internal-Api-Key": self._internal_api_key,
            "X-Caller-Service": self._caller_service,
            "X-Trace-Id": trace_id,
        }
        owns_client = self._http_client is None
        client = self._http_client or httpx.AsyncClient(timeout=3.0)
        last_error = "download_failed"
        try:
            for attempt in range(2):
                try:
                    resp = await client.get(download_url, headers=headers)
                except (httpx.TimeoutException, httpx.NetworkError) as exc:
                    last_error = f"transport_error:{type(exc).__name__}"
                    if attempt == 0:
                        continue
                    return MediaDownloadResult(
                        ok=False,
                        error_code="Storage Unavailable",
                        error_message=last_error,
                    )
                if 200 <= resp.status_code < 300:
                    content_type = resp.headers.get("Content-Type")
                    return MediaDownloadResult(
                        ok=True,
                        data=resp.content,
                        content_type=(
                            content_type.split(";")[0].strip() if content_type else None
                        ),
                    )
                last_error = f"http_{resp.status_code}"
                if resp.status_code >= 500 and attempt == 0:
                    continue
                return MediaDownloadResult(
                    ok=False,
                    error_code=(
                        "Storage Unavailable"
                        if resp.status_code >= 500
                        else "Download Failed"
                    ),
                    error_message=last_error,
                )
        finally:
            if owns_client:
                await client.aclose()

        return MediaDownloadResult(
            ok=False,
            error_code="Storage Unavailable",
            error_message=last_error,
        )
