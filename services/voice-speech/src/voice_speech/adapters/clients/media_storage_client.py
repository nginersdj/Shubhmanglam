"""HTTP adapter for media-storage temp-link, streaming download & upload."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx
from shared.logging import get_turn_id

from voice_speech.ports.clients import (
    MediaStorageError,
    MediaUploadResult,
    TempLinkInfo,
)


def _extract_media_error(response: httpx.Response) -> MediaStorageError:
    """Parse media-storage JSON error envelope into MediaStorageError."""
    status_label = "Storage Unavailable"
    message = f"media-storage returned HTTP {response.status_code}"
    try:
        payload = response.json()
        if isinstance(payload, dict):
            raw_status = payload.get("status")
            if isinstance(raw_status, str) and raw_status:
                status_label = raw_status
            err = payload.get("error")
            if isinstance(err, dict) and isinstance(err.get("message"), str):
                message = err["message"]
    except ValueError:
        pass

    if status_label == "Storage Unavailable":
        if response.status_code == 404:
            status_label = "Not Found"
        elif response.status_code == 410:
            status_label = "Expired / Deleted"
        elif response.status_code in (400, 422):
            status_label = "Invalid File / Limit Exceeded"
    return MediaStorageError(status_label, message)


def _is_retryable_response(response: httpx.Response) -> bool:
    if response.status_code < 500:
        return False
    try:
        payload = response.json()
        if isinstance(payload, dict) and payload.get("status") == "Service Disabled":
            return False
    except ValueError:
        pass
    return True


class HttpMediaStorageClient:
    """Async httpx client for media-storage temp-link, download & upload."""

    def __init__(
        self,
        *,
        base_url: str,
        internal_api_key: str,
        caller_service: str = "voice-speech",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._internal_api_key = internal_api_key
        self._caller_service = caller_service
        self._client = client

    def _headers(self, trace_id: str) -> dict[str, str]:
        headers = {
            "X-Internal-Api-Key": self._internal_api_key,
            "X-Caller-Service": self._caller_service,
            "X-Trace-Id": trace_id,
        }
        turn_id = get_turn_id()
        if turn_id:
            headers["X-Turn-Id"] = turn_id
        return headers

    async def _post_envelope(
        self,
        url: str,
        *,
        headers: dict[str, str],
        timeout: float,
        max_attempts: int,
        error_context: str,
        data: dict[str, str] | None = None,
        files: dict[str, tuple[str, bytes, str]] | None = None,
    ) -> dict[str, Any]:
        """POST to media-storage, handle retries, and return validated data object."""
        response: httpx.Response | None = None
        last_exc: httpx.HTTPError | None = None

        for attempt in range(max_attempts):
            try:
                if self._client is not None:
                    response = await self._client.post(
                        url,
                        headers=headers,
                        data=data,
                        files=files,
                        timeout=timeout,
                    )
                else:
                    async with httpx.AsyncClient(timeout=timeout) as client:
                        response = await client.post(
                            url,
                            headers=headers,
                            data=data,
                            files=files,
                        )
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt + 1 < max_attempts:
                    continue
                raise MediaStorageError(
                    "Storage Unavailable",
                    f"media-storage {error_context} network error: "
                    f"{type(exc).__name__}",
                ) from exc

            if response.status_code == 200:
                break
            if attempt + 1 < max_attempts and _is_retryable_response(response):
                continue
            raise _extract_media_error(response)

        if response is None:
            raise MediaStorageError(
                "Storage Unavailable",
                f"media-storage {error_context} failed: {last_exc}",
            )

        try:
            payload: dict[str, Any] = response.json()
        except ValueError as exc:
            raise MediaStorageError(
                "Storage Unavailable",
                f"Invalid JSON response from media-storage {error_context}",
            ) from exc

        if payload.get("status") != "Success":
            raise _extract_media_error(response)

        resp_data = payload.get("data")
        if not isinstance(resp_data, dict):
            raise MediaStorageError(
                "Storage Unavailable",
                f"Missing data object in media-storage {error_context} response",
            )
        return resp_data

    async def get_temp_link(
        self,
        media_id: str,
        *,
        trace_id: str,
    ) -> TempLinkInfo:
        encoded_id = quote(media_id, safe="")
        url = f"{self._base_url}/v1/media/{encoded_id}/temp-link"
        data = await self._post_envelope(
            url,
            headers=self._headers(trace_id),
            timeout=10.0,
            max_attempts=2,
            error_context="temp-link",
        )

        temp_url = data.get("download_url") or data.get("temp_url")
        if not isinstance(temp_url, str) or not temp_url:
            raise MediaStorageError(
                "Storage Unavailable",
                "Missing download_url/temp_url in media-storage response",
            )

        raw_file_type = data.get("file_type")
        file_type = (
            raw_file_type
            if isinstance(raw_file_type, str) and raw_file_type.strip()
            else "application/octet-stream"
        )
        return TempLinkInfo(temp_url=temp_url, file_type=file_type)

    async def download_bytes(
        self,
        temp_url: str,
        *,
        max_bytes: int,
        trace_id: str,
    ) -> bytes:
        headers = self._headers(trace_id)
        cap = max_bytes + 1

        for attempt in range(2):
            try:
                if self._client is not None:
                    return await self._stream_download(
                        self._client,
                        temp_url,
                        headers=headers,
                        cap=cap,
                        can_retry=(attempt == 0),
                    )
                async with httpx.AsyncClient(timeout=30.0) as client:
                    return await self._stream_download(
                        client,
                        temp_url,
                        headers=headers,
                        cap=cap,
                        can_retry=(attempt == 0),
                    )
            except _RetryableDownloadError:
                continue
            except httpx.HTTPError as exc:
                if attempt == 0:
                    continue
                raise MediaStorageError(
                    "Storage Unavailable",
                    f"media-storage download failed: {type(exc).__name__}",
                ) from exc

        raise MediaStorageError(
            "Storage Unavailable", "media-storage download retry exhausted"
        )

    async def _stream_download(
        self,
        client: httpx.AsyncClient,
        temp_url: str,
        *,
        headers: dict[str, str],
        cap: int,
        can_retry: bool,
    ) -> bytes:
        async with client.stream(
            "GET", temp_url, headers=headers, timeout=30.0
        ) as response:
            if response.status_code != 200:
                await response.aread()
                if can_retry and _is_retryable_response(response):
                    raise _RetryableDownloadError()
                raise _extract_media_error(response)

            buffer = bytearray()
            async for chunk in response.aiter_bytes():
                if not chunk:
                    continue
                buffer.extend(chunk)
                if len(buffer) >= cap:
                    break
            return bytes(buffer)

    async def store_media(
        self,
        data: bytes,
        *,
        category: str,
        file_type: str,
        filename: str,
        idempotency_key: str,
        trace_id: str,
    ) -> MediaUploadResult:
        """Upload generated media bytes via POST /v1/media (caller owns retry)."""
        url = f"{self._base_url}/v1/media"
        headers = self._headers(trace_id)
        headers["X-Idempotency-Key"] = idempotency_key
        resp_data = await self._post_envelope(
            url,
            headers=headers,
            timeout=30.0,
            max_attempts=1,
            error_context="upload",
            data={"category": category, "file_type": file_type},
            files={"file": (filename, data, file_type)},
        )

        media_id = resp_data.get("media_id")
        if not isinstance(media_id, str) or not media_id:
            raise MediaStorageError(
                "Storage Unavailable",
                "Missing media_id in media-storage upload response",
            )

        raw_type = resp_data.get("file_type")
        stored_type = (
            raw_type if isinstance(raw_type, str) and raw_type.strip() else file_type
        )
        raw_size = resp_data.get("size_bytes")
        size_bytes = int(raw_size) if isinstance(raw_size, int) else len(data)
        return MediaUploadResult(
            media_id=media_id,
            file_type=stored_type,
            size_bytes=size_bytes,
        )


class _RetryableDownloadError(Exception):
    """Internal marker for transient 5xx retry on streaming download."""
