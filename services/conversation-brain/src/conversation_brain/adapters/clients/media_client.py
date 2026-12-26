"""HTTP client adapter for media-storage internal batch-delete API."""

from __future__ import annotations

import httpx
from shared.http_client import SharedHttpClient

from conversation_brain.adapters.clients._json import (
    build_correlation_headers,
    parse_envelope_error,
)
from conversation_brain.domain.errors import BrainError
from conversation_brain.ports.clients import BatchDeleteResult, MediaInfoResult


class HttpMediaClient:
    """Async httpx client calling media-storage internal endpoints."""

    def __init__(self, http_client: SharedHttpClient) -> None:
        self._http = http_client

    async def check_media_info(
        self,
        media_id: str,
        *,
        trace_id: str | None = None,
    ) -> MediaInfoResult:
        try:
            response = await self._http.get(
                f"/v1/media/{media_id}",
                headers=build_correlation_headers(trace_id=trace_id),
            )
        except httpx.HTTPError as exc:
            raise BrainError(
                http_status=503,
                domain_status="Storage Unavailable",
                message=f"media-storage request failed: {type(exc).__name__}",
                code="MEDIA_STORAGE_ERROR",
            ) from exc

        if response.status_code == 404:
            return MediaInfoResult(media_id=media_id, status="not_found")
        if response.status_code == 410:
            return MediaInfoResult(media_id=media_id, status="expired")

        payload, domain_status, err_msg = parse_envelope_error(response)
        if response.status_code != 200:
            raise BrainError(
                http_status=response.status_code,
                domain_status=domain_status,
                message=err_msg,
                code="MEDIA_STORAGE_ERROR",
            )

        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        size_raw = data_dict.get("size_bytes")
        return MediaInfoResult(
            media_id=str(data_dict.get("media_id") or media_id),
            status="active",
            file_type=(
                str(data_dict["file_type"])
                if data_dict.get("file_type") is not None
                else None
            ),
            size_bytes=int(size_raw) if isinstance(size_raw, int) else None,
        )

    async def batch_delete(
        self,
        media_ids: list[str],
        *,
        idempotency_key: str,
        trace_id: str | None = None,
    ) -> BatchDeleteResult:
        try:
            response = await self._http.post(
                "/v1/media/batch-delete",
                idempotency_key=idempotency_key,
                headers=build_correlation_headers(trace_id=trace_id),
                json={"media_ids": list(media_ids)},
            )
        except httpx.HTTPError as exc:
            raise BrainError(
                http_status=503,
                domain_status="Storage Unavailable",
                message=f"media-storage request failed: {type(exc).__name__}",
                code="MEDIA_STORAGE_ERROR",
            ) from exc

        payload, domain_status, err_msg = parse_envelope_error(response)

        if response.status_code != 200:
            raise BrainError(
                http_status=response.status_code,
                domain_status=domain_status,
                message=err_msg,
                code="MEDIA_STORAGE_ERROR",
            )

        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        results_raw = data_dict.get("results")
        results = (
            {str(k): str(v) for k, v in results_raw.items()}
            if isinstance(results_raw, dict)
            else None
        )
        return BatchDeleteResult(
            deleted_count=int(data_dict.get("deleted_count") or 0),
            results=results,
        )
