"""In-memory fake MediaStorageClient for unit, contract, and integration tests."""

from __future__ import annotations

from dataclasses import dataclass

from shared.ids import generate_id


@dataclass(frozen=True)
class RecordedUpload:
    media_id: str
    image_bytes: bytes
    filename: str
    idempotency_key: str
    trace_id: str
    category: str = "chart_images"


class FakeMediaStorageClient:
    """Test double for MediaStorageClient with call recording and failure injection."""

    def __init__(self, *, fail_with: Exception | None = None) -> None:
        self._fail_with = fail_with
        self.uploads: list[RecordedUpload] = []
        self._by_key: dict[str, str] = {}

    @property
    def call_count(self) -> int:
        return len(self.uploads)

    def set_failure(self, exc: Exception | None) -> None:
        self._fail_with = exc

    def reset(self) -> None:
        self.uploads.clear()
        self._by_key.clear()

    async def upload_chart_image(
        self,
        image_bytes: bytes,
        filename: str,
        idempotency_key: str,
        trace_id: str,
    ) -> str:
        if self._fail_with is not None:
            raise self._fail_with
        if idempotency_key in self._by_key:
            return self._by_key[idempotency_key]
        media_id = generate_id("med_")
        self._by_key[idempotency_key] = media_id
        self.uploads.append(
            RecordedUpload(
                media_id=media_id,
                image_bytes=image_bytes,
                filename=filename,
                idempotency_key=idempotency_key,
                trace_id=trace_id,
            )
        )
        return media_id
