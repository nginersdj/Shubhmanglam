"""DownloadMediaUseCase: validate internal temp link token and stream bytes."""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator, Callable
from datetime import datetime

from shared.alerts import AlertPayload, AlertSink
from shared.config_store import RuntimeConfigStore
from shared.logging import get_logger

from media_storage.application.config_helper import load_runtime_config
from media_storage.application.dto import DownloadMediaResult
from media_storage.domain.errors import (
    MediaExpiredOrDeletedError,
    MediaNotFoundError,
    ServiceDisabledError,
    StorageUnavailableError,
)
from media_storage.domain.rules import RollingErrorCounter
from media_storage.domain.state_machine import is_effectively_expired
from media_storage.ports.providers import StorageAdapter
from media_storage.ports.repositories import MediaUnitOfWork


class DownloadMediaUseCase:
    """Orchestrates GET /v1/internal/download/{token}."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], MediaUnitOfWork],
        storage: StorageAdapter,
        config_store: RuntimeConfigStore,
        alert_sink: AlertSink,
        clock: Callable[[], datetime],
        error_counter: RollingErrorCounter | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._storage = storage
        self._config_store = config_store
        self._alert_sink = alert_sink
        self._clock = clock
        self._error_counter = (
            error_counter if error_counter is not None else RollingErrorCounter()
        )
        self._logger = get_logger("media_storage.download")

    async def execute(self, token: str) -> DownloadMediaResult:
        cfg = await load_runtime_config(self._config_store)
        if cfg.maintenance_mode:
            raise ServiceDisabledError("Media storage service is in maintenance mode")

        now_utc = self._clock()
        async with self._uow_factory() as uow:
            pair = await uow.temp_links.get_with_media_by_token(token)
            if pair is None:
                raise MediaNotFoundError("Temporary download link not found")
            link, media = pair

            if link.expires_at <= now_utc or is_effectively_expired(
                media.status, media.expires_at, now_utc
            ):
                raise MediaExpiredOrDeletedError(
                    "Temporary download link or media has expired or been deleted",
                    http_status=404,
                )

        raw_stream = self._storage.open_stream(media.storage_key)
        try:
            first_chunk = await anext(raw_stream, None)
            async with self._uow_factory() as uow:
                await uow.temp_links.increment_access_count(media.media_id)
                await uow.commit()
        except StorageUnavailableError:
            await self._close_stream(raw_stream)
            await self._record_read_failure(media.media_id, media.storage_key, now_utc)
            raise
        except BaseException:
            await self._close_stream(raw_stream)
            raise

        async def _chunks() -> AsyncIterator[bytes]:
            try:
                if first_chunk is not None:
                    yield first_chunk
                async for chunk in raw_stream:
                    yield chunk
            except StorageUnavailableError:
                await self._record_read_failure(
                    media.media_id, media.storage_key, self._clock()
                )
                raise
            finally:
                await self._close_stream(raw_stream)

        self._logger.info(
            "media_download_started",
            media_id=media.media_id,
            category=media.category,
            size_bytes=media.size_bytes,
            status="Success",
        )
        return DownloadMediaResult(
            file_type=media.file_type,
            size_bytes=media.size_bytes,
            chunks=_chunks(),
        )

    async def _close_stream(self, stream: AsyncIterator[bytes]) -> None:
        if isinstance(stream, AsyncGenerator):
            await stream.aclose()

    async def _record_read_failure(
        self,
        media_id: str,
        storage_key: str,
        now_utc: datetime,
    ) -> None:
        self._error_counter.record(now_utc)
        await self._alert_sink.emit(
            AlertPayload(
                service="media-storage",
                severity="error",
                category="storage_read_failed",
                message=f"Storage read failed for {media_id}",
                context={
                    "media_id": media_id,
                    "storage_key": storage_key,
                },
            )
        )
