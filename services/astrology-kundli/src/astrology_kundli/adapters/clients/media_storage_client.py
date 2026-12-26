"""Async httpx client for media-storage POST /v1/media."""

from __future__ import annotations

import httpx

from astrology_kundli.domain.errors import ImageStorageFailedError


class HttpMediaStorageClient:
    """Uploads rendered chart PNGs to media-storage (10s timeout, 0 retries)."""

    def __init__(
        self,
        *,
        base_url: str,
        internal_api_key: str,
        timeout_seconds: float = 10.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._internal_api_key = internal_api_key
        self._client = httpx.AsyncClient(timeout=timeout_seconds)

    async def upload_chart_image(
        self,
        image_bytes: bytes,
        filename: str,
        idempotency_key: str,
        trace_id: str,
    ) -> str:
        url = f"{self._base_url}/v1/media"
        headers = {
            "X-Internal-Api-Key": self._internal_api_key,
            "X-Caller-Service": "astrology-kundli",
            "X-Idempotency-Key": idempotency_key,
            "X-Trace-Id": trace_id,
        }
        data = {
            "category": "chart_images",
            "file_type": "image/png",
        }
        files = {"file": (filename, image_bytes, "image/png")}
        try:
            response = await self._client.post(
                url, headers=headers, data=data, files=files
            )
        except httpx.HTTPError as exc:
            raise ImageStorageFailedError(
                f"media-storage request failed: {type(exc).__name__}"
            ) from exc

        if response.status_code != 200:
            raise ImageStorageFailedError(
                f"media-storage returned HTTP {response.status_code}"
            )

        try:
            payload = response.json()
            media_id = payload["data"]["media_id"]
        except (ValueError, KeyError, TypeError) as exc:
            raise ImageStorageFailedError(
                "media-storage returned malformed response"
            ) from exc

        if not isinstance(media_id, str) or not media_id:
            raise ImageStorageFailedError("media-storage returned empty media_id")
        return media_id

    async def aclose(self) -> None:
        await self._client.aclose()
