"""GetMediaInfoUseCase: lightweight read-only metadata lookup."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from shared.config_store import RuntimeConfigStore

from media_storage.application.config_helper import load_runtime_config
from media_storage.application.dto import MediaInfoResult
from media_storage.domain.errors import (
    MediaExpiredOrDeletedError,
    MediaNotFoundError,
    ServiceDisabledError,
)
from media_storage.domain.state_machine import is_effectively_expired
from media_storage.ports.repositories import MediaUnitOfWork


class GetMediaInfoUseCase:
    """Read-only metadata lookup for GET /v1/media/{media_id}."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], MediaUnitOfWork],
        config_store: RuntimeConfigStore,
        clock: Callable[[], datetime],
    ) -> None:
        self._uow_factory = uow_factory
        self._config_store = config_store
        self._clock = clock

    async def execute(self, media_id: str) -> MediaInfoResult:
        cfg = await load_runtime_config(self._config_store)
        if cfg.maintenance_mode:
            raise ServiceDisabledError("Media storage service is in maintenance mode")

        async with self._uow_factory() as uow:
            record = await uow.media.get(media_id)

        if record is None:
            raise MediaNotFoundError(f"Media {media_id} not found")

        if is_effectively_expired(record.status, record.expires_at, self._clock()):
            raise MediaExpiredOrDeletedError(f"Media {media_id} is expired or deleted")

        return MediaInfoResult(
            media_id=record.media_id,
            availability="Active",
            category=record.category,
            file_type=record.file_type,
            size_bytes=record.size_bytes,
            created_at=record.created_at,
            expires_at=record.expires_at,
        )
