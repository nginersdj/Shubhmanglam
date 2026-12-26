"""External service client Protocols for astrology-kundli."""

from __future__ import annotations

from typing import Protocol


class MediaStorageClient(Protocol):
    """Uploads rendered chart images to media-storage (POST /v1/media)."""

    async def upload_chart_image(
        self,
        image_bytes: bytes,
        filename: str,
        idempotency_key: str,
        trace_id: str,
    ) -> str: ...
