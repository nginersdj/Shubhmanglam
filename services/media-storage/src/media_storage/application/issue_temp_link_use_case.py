"""IssueTempLinkUseCase: single active sliding internal temporary link."""

from __future__ import annotations

import secrets
from collections.abc import Callable
from datetime import datetime

from shared.config_store import RuntimeConfigStore
from shared.logging import get_logger

from media_storage.application.config_helper import load_runtime_config
from media_storage.application.dto import TempLinkResult
from media_storage.domain.entities import TempAccessLink
from media_storage.domain.errors import (
    MediaExpiredOrDeletedError,
    MediaNotFoundError,
    ServiceDisabledError,
)
from media_storage.domain.rules import compute_temp_link_decision
from media_storage.domain.state_machine import is_effectively_expired
from media_storage.ports.repositories import MediaUnitOfWork


class IssueTempLinkUseCase:
    """Orchestrates POST /v1/media/{media_id}/temp-link."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], MediaUnitOfWork],
        config_store: RuntimeConfigStore,
        clock: Callable[[], datetime],
        internal_base_url: str,
    ) -> None:
        self._uow_factory = uow_factory
        self._config_store = config_store
        self._clock = clock
        self._internal_base_url = internal_base_url.rstrip("/")
        self._logger = get_logger("media_storage.temp_link")

    async def execute(self, media_id: str) -> TempLinkResult:
        cfg = await load_runtime_config(self._config_store)
        if cfg.maintenance_mode:
            raise ServiceDisabledError("Media storage service is in maintenance mode")

        now_utc = self._clock()
        async with self._uow_factory() as uow:
            record = await uow.media.get_for_update(media_id)
            if record is None:
                raise MediaNotFoundError(f"Media {media_id} not found")

            if is_effectively_expired(record.status, record.expires_at, now_utc):
                raise MediaExpiredOrDeletedError(
                    f"Media {media_id} has expired or been deleted"
                )

            existing = await uow.temp_links.get_by_media_id(media_id)
            decision = compute_temp_link_decision(
                existing,
                now_utc=now_utc,
                base_sec=cfg.temp_link_base_sec,
                extend_sec=cfg.temp_link_extend_sec,
                token_factory=lambda: secrets.token_urlsafe(32),
            )
            link = TempAccessLink(
                media_id=media_id,
                token=decision.token,
                issued_at=decision.issued_at,
                expires_at=decision.expires_at,
                last_extended_at=decision.last_extended_at,
                access_count=(
                    existing.access_count
                    if decision.reused and existing is not None
                    else 0
                ),
            )
            await uow.temp_links.upsert(link)
            await uow.commit()

        self._logger.info(
            "temp_link_issued",
            media_id=media_id,
            reused=decision.reused,
            expires_at=decision.expires_at.isoformat(),
            status="Success",
        )
        return TempLinkResult(
            media_id=record.media_id,
            download_url=(
                f"{self._internal_base_url}/v1/internal/download/{decision.token}"
            ),
            expires_at=decision.expires_at,
            file_type=record.file_type,
            size_bytes=record.size_bytes,
        )
