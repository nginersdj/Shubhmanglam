"""DeleteMediaUseCase: single and batch media deletion with link invalidation."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.config_store import RuntimeConfigStore
from shared.envelope import ApiResponse
from shared.logging import get_logger

from media_storage.application.config_helper import load_runtime_config
from media_storage.application.dto import BatchDeleteItemResult, UseCaseResponse
from media_storage.application.idempotency import check_idempotency_replay
from media_storage.domain.entities import IdempotencyRecord
from media_storage.domain.errors import (
    MediaNotFoundError,
    ServiceDisabledError,
    StorageUnavailableError,
)
from media_storage.domain.rules import RollingErrorCounter, compute_request_hash
from media_storage.domain.state_machine import MediaLifecycleStatus, is_terminal
from media_storage.ports.providers import StorageAdapter
from media_storage.ports.repositories import (
    DuplicateIdempotencyKeyError,
    MediaUnitOfWork,
)


class DeleteMediaUseCase:
    """Orchestrates DELETE /v1/media/{id} and POST /v1/media/batch-delete."""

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
        self._logger = get_logger("media_storage.delete")

    async def delete_single(
        self,
        *,
        media_id: str,
        idempotency_key: str,
        trace_id: str,
    ) -> UseCaseResponse:
        cfg = await load_runtime_config(self._config_store)
        if cfg.maintenance_mode:
            raise ServiceDisabledError("Media storage service is in maintenance mode")

        request_hash = compute_request_hash("delete_media", {"media_id": media_id})
        replay = await check_idempotency_replay(
            self._uow_factory, idempotency_key, request_hash
        )
        if replay is not None:
            return replay

        now_utc = self._clock()
        async with self._uow_factory() as uow:
            record = await uow.media.get_for_update(media_id)
            if record is None:
                raise MediaNotFoundError(f"Media {media_id} not found")

            link_invalidated = await uow.temp_links.delete_by_media_id(media_id)
            if not is_terminal(record.status):
                try:
                    await self._storage.delete(record.storage_key)
                except StorageUnavailableError:
                    await uow.rollback()
                    await self._emit_delete_alert(media_id, record.storage_key)
                    raise
                await uow.media.update_status(
                    media_id,
                    status=MediaLifecycleStatus.DELETED,
                    deleted_at=now_utc,
                    updated_at=now_utc,
                )

            envelope_dict: dict[str, Any] = ApiResponse[dict[str, Any]](
                status="Success",
                data={
                    "media_id": media_id,
                    "deleted": True,
                    "link_invalidated": link_invalidated,
                },
                error=None,
                trace_id=trace_id,
            ).model_dump(mode="json")

            try:
                await uow.idempotency.add(
                    IdempotencyRecord(
                        idempotency_key=idempotency_key,
                        operation="delete_media",
                        request_hash=request_hash,
                        http_status=200,
                        response_json=envelope_dict,
                        created_at=now_utc,
                    )
                )
            except DuplicateIdempotencyKeyError:
                await uow.rollback()
                resolved = await check_idempotency_replay(
                    self._uow_factory,
                    idempotency_key,
                    request_hash,
                    require_existing=True,
                )
                assert resolved is not None
                return resolved

            await uow.commit()

        self._logger.info(
            "media_deleted",
            media_id=media_id,
            link_invalidated=link_invalidated,
            status="Success",
        )
        return UseCaseResponse(http_status=200, envelope_json=envelope_dict)

    async def delete_batch(
        self,
        *,
        media_ids: Sequence[str],
        idempotency_key: str,
        trace_id: str,
    ) -> UseCaseResponse:
        cfg = await load_runtime_config(self._config_store)
        if cfg.maintenance_mode:
            raise ServiceDisabledError("Media storage service is in maintenance mode")

        deduped_ids = list(dict.fromkeys(media_ids))
        request_hash = compute_request_hash(
            "batch_delete",
            {"media_ids": deduped_ids},
        )

        replay = await check_idempotency_replay(
            self._uow_factory, idempotency_key, request_hash
        )
        if replay is not None:
            return replay

        results: list[BatchDeleteItemResult] = []
        had_storage_error = False

        for mid in deduped_ids:
            now_utc = self._clock()
            async with self._uow_factory() as uow:
                record = await uow.media.get_for_update(mid)
                if record is None:
                    results.append(
                        BatchDeleteItemResult(media_id=mid, status="Not Found")
                    )
                    continue

                if is_terminal(record.status):
                    results.append(
                        BatchDeleteItemResult(media_id=mid, status="Success")
                    )
                    continue

                await uow.temp_links.delete_by_media_id(mid)
                try:
                    await self._storage.delete(record.storage_key)
                except StorageUnavailableError:
                    await uow.rollback()
                    had_storage_error = True
                    await self._emit_delete_alert(mid, record.storage_key)
                    results.append(
                        BatchDeleteItemResult(
                            media_id=mid,
                            status="Storage Unavailable",
                        )
                    )
                    continue

                await uow.media.update_status(
                    mid,
                    status=MediaLifecycleStatus.DELETED,
                    deleted_at=now_utc,
                    updated_at=now_utc,
                )
                await uow.commit()
                results.append(BatchDeleteItemResult(media_id=mid, status="Success"))

        envelope_dict: dict[str, Any] = ApiResponse[dict[str, Any]](
            status="Success",
            data={
                "results": [
                    {"media_id": item.media_id, "status": item.status}
                    for item in results
                ]
            },
            error=None,
            trace_id=trace_id,
        ).model_dump(mode="json")

        if not had_storage_error:
            async with self._uow_factory() as uow:
                try:
                    await uow.idempotency.add(
                        IdempotencyRecord(
                            idempotency_key=idempotency_key,
                            operation="batch_delete",
                            request_hash=request_hash,
                            http_status=200,
                            response_json=envelope_dict,
                            created_at=self._clock(),
                        )
                    )
                    await uow.commit()
                except DuplicateIdempotencyKeyError:
                    await uow.rollback()
                    resolved = await check_idempotency_replay(
                        self._uow_factory,
                        idempotency_key,
                        request_hash,
                        require_existing=True,
                    )
                    assert resolved is not None
                    return resolved

        return UseCaseResponse(http_status=200, envelope_json=envelope_dict)

    async def _emit_delete_alert(self, media_id: str, storage_key: str) -> None:
        self._error_counter.record(self._clock())
        await self._alert_sink.emit(
            AlertPayload(
                service="media-storage",
                severity="error",
                category="storage_delete_failed",
                message=f"Storage delete failed for {media_id}",
                context={"media_id": media_id, "storage_key": storage_key},
            )
        )
