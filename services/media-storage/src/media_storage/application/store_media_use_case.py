"""StoreMediaUseCase: direct upload and external source_url persistence."""

from __future__ import annotations

import hashlib
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from datetime import datetime, timedelta
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.config_store import RuntimeConfigStore
from shared.envelope import ApiResponse
from shared.errors import DomainError
from shared.ids import generate_id
from shared.logging import get_logger

from media_storage.application.config_helper import (
    MediaRuntimeConfig,
    load_runtime_config,
)
from media_storage.application.dto import StoreMediaCommand, UseCaseResponse
from media_storage.application.idempotency import check_idempotency_replay
from media_storage.domain.entities import CategoryRule, IdempotencyRecord, MediaRecord
from media_storage.domain.errors import (
    InvalidFileError,
    ServiceDisabledError,
    StorageUnavailableError,
)
from media_storage.domain.rules import (
    CapacityAlertEvaluator,
    RollingErrorCounter,
    build_storage_key,
    compute_request_hash,
    resolve_file_type,
    resolve_ttl_seconds,
    validate_magic_bytes,
    validate_mime_type,
    validate_size_limit,
    validate_source_url,
)
from media_storage.domain.state_machine import MediaLifecycleStatus
from media_storage.ports.providers import SourceFetcher, StorageAdapter
from media_storage.ports.repositories import (
    DuplicateIdempotencyKeyError,
    MediaUnitOfWork,
)

_MAGIC_PROBE_BYTES = 16


class StoreMediaUseCase:
    """Orchestrates POST /v1/media (multipart direct upload or JSON source_url)."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], MediaUnitOfWork],
        storage: StorageAdapter,
        source_fetcher: SourceFetcher,
        config_store: RuntimeConfigStore,
        alert_sink: AlertSink,
        clock: Callable[[], datetime],
        allow_private_source_urls: bool = False,
        error_counter: RollingErrorCounter | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._storage = storage
        self._source_fetcher = source_fetcher
        self._config_store = config_store
        self._alert_sink = alert_sink
        self._clock = clock
        self._allow_private_source_urls = allow_private_source_urls
        self._error_counter = (
            error_counter if error_counter is not None else RollingErrorCounter()
        )
        self._capacity_evaluator = CapacityAlertEvaluator(cooldown_seconds=3600)
        self._logger = get_logger("media_storage.store")

    async def execute(
        self,
        cmd: StoreMediaCommand,
        *,
        trace_id: str,
    ) -> UseCaseResponse:
        cfg = await load_runtime_config(self._config_store)
        if cfg.maintenance_mode or cfg.writes_paused:
            raise ServiceDisabledError(
                "Media writes are currently disabled"
                if cfg.writes_paused and not cfg.maintenance_mode
                else "Media storage service is in maintenance mode"
            )

        request_hash = compute_request_hash(
            "store_media",
            {
                "category": cmd.category,
                "source_mode": cmd.source_mode,
                "source_url": cmd.source_url,
                "explicit_file_type": cmd.explicit_file_type,
                "ttl_seconds": cmd.ttl_seconds,
            },
        )

        replay = await check_idempotency_replay(
            self._uow_factory, cmd.idempotency_key, request_hash
        )
        if replay is not None:
            return replay

        ttl_seconds = resolve_ttl_seconds(
            cmd.category,
            cfg.categories,
            ttl_override=cmd.ttl_seconds,
        )
        category_rule = cfg.categories[cmd.category]
        file_type, raw_chunks = await self._acquire_stream(cmd, cfg)
        validate_mime_type(file_type, category_rule)

        now_utc = self._clock()
        media_id = generate_id("med_")
        storage_key = build_storage_key(cmd.category, now_utc, media_id)
        hasher = hashlib.sha256()

        written_bytes = await self._write_validated_stream(
            storage_key=storage_key,
            media_id=media_id,
            category=cmd.category,
            file_type=file_type,
            category_rule=category_rule,
            raw_chunks=raw_chunks,
            hasher=hasher,
        )

        expires_at = (
            now_utc + timedelta(seconds=ttl_seconds)
            if ttl_seconds is not None
            else None
        )
        record = MediaRecord(
            media_id=media_id,
            category=cmd.category,
            status=MediaLifecycleStatus.ACTIVE,
            file_type=file_type,
            size_bytes=written_bytes,
            sha256=hasher.hexdigest(),
            storage_backend=self._storage.backend_name,
            storage_key=storage_key,
            source_mode=cmd.source_mode,
            ttl_seconds=ttl_seconds,
            expires_at=expires_at,
            created_at=now_utc,
            deleted_at=None,
            updated_at=now_utc,
        )

        envelope_dict: dict[str, Any] = ApiResponse[dict[str, Any]](
            status="Success",
            data={
                "media_id": record.media_id,
                "category": record.category,
                "file_type": record.file_type,
                "size_bytes": record.size_bytes,
                "created_at": record.created_at.isoformat(),
                "expires_at": (
                    record.expires_at.isoformat()
                    if record.expires_at is not None
                    else None
                ),
            },
            error=None,
            trace_id=trace_id,
        ).model_dump(mode="json")

        response = await self._persist_record_with_idempotency(
            record=record,
            idempotency_key=cmd.idempotency_key,
            request_hash=request_hash,
            envelope_dict=envelope_dict,
            now_utc=now_utc,
        )
        if response is not None:
            return response

        self._logger.info(
            "media_stored",
            media_id=record.media_id,
            category=record.category,
            file_type=record.file_type,
            size_bytes=record.size_bytes,
            source_mode=record.source_mode,
            caller_service=cmd.caller_service,
            status="Success",
        )
        await self._check_capacity_alert(cfg, now_utc)
        return UseCaseResponse(http_status=200, envelope_json=envelope_dict)

    async def _acquire_stream(
        self,
        cmd: StoreMediaCommand,
        cfg: MediaRuntimeConfig,
    ) -> tuple[str, AsyncIterator[bytes]]:
        if cmd.source_mode == "source_url":
            if not cmd.source_url:
                raise InvalidFileError("source_url is required")
            validate_source_url(
                cmd.source_url,
                allow_private_urls=self._allow_private_source_urls,
            )
            fetched = await self._source_fetcher.fetch(
                cmd.source_url,
                cmd.source_auth_header,
                cfg.source_fetch_timeout_sec,
                cfg.source_fetch_max_retries,
            )
            return (
                resolve_file_type(cmd.explicit_file_type, fetched.content_type),
                fetched.chunks,
            )

        if cmd.chunks is None:
            raise InvalidFileError("file stream is required for direct upload")
        return (
            resolve_file_type(cmd.explicit_file_type, cmd.content_type),
            cmd.chunks,
        )

    async def _write_validated_stream(
        self,
        *,
        storage_key: str,
        media_id: str,
        category: str,
        file_type: str,
        category_rule: CategoryRule,
        raw_chunks: AsyncIterator[bytes],
        hasher: hashlib._Hash,
    ) -> int:
        async def _validated_chunks() -> AsyncIterator[bytes]:
            total_size = 0
            header_buf = bytearray()
            header_checked = False
            try:
                async for chunk in raw_chunks:
                    if not chunk:
                        continue
                    total_size += len(chunk)
                    validate_size_limit(total_size, category_rule)
                    hasher.update(chunk)

                    if not header_checked:
                        header_buf.extend(chunk)
                        if len(header_buf) >= _MAGIC_PROBE_BYTES:
                            validate_magic_bytes(file_type, bytes(header_buf))
                            header_checked = True
                            yield bytes(header_buf)
                            header_buf.clear()
                    else:
                        yield chunk

                if total_size == 0:
                    raise InvalidFileError("Empty media file is not permitted")

                if not header_checked:
                    validate_magic_bytes(file_type, bytes(header_buf))
                    yield bytes(header_buf)
                    header_buf.clear()
            finally:
                if isinstance(raw_chunks, AsyncGenerator):
                    await raw_chunks.aclose()

        try:
            written_bytes = await self._storage.put_stream(
                storage_key,
                _validated_chunks(),
            )
        except StorageUnavailableError:
            self._error_counter.record(self._clock())
            await self._alert_sink.emit(
                AlertPayload(
                    service="media-storage",
                    severity="error",
                    category="storage_write_failed",
                    message=f"Storage write failed for {media_id}",
                    context={"media_id": media_id, "category": category},
                )
            )
            raise

        if written_bytes <= 0:
            await self._safe_compensate_delete(storage_key)
            raise InvalidFileError("Empty media file is not permitted")
        return written_bytes

    async def _persist_record_with_idempotency(
        self,
        *,
        record: MediaRecord,
        idempotency_key: str,
        request_hash: str,
        envelope_dict: dict[str, Any],
        now_utc: datetime,
    ) -> UseCaseResponse | None:
        try:
            async with self._uow_factory() as uow:
                await uow.media.add(record)
                await uow.idempotency.add(
                    IdempotencyRecord(
                        idempotency_key=idempotency_key,
                        operation="store_media",
                        request_hash=request_hash,
                        http_status=200,
                        response_json=envelope_dict,
                        created_at=now_utc,
                    )
                )
                await uow.commit()
            return None
        except DuplicateIdempotencyKeyError:
            await self._safe_compensate_delete(record.storage_key)
            return await check_idempotency_replay(
                self._uow_factory,
                idempotency_key,
                request_hash,
                require_existing=True,
            )
        except DomainError:
            await self._safe_compensate_delete(record.storage_key)
            raise
        except Exception as exc:
            await self._safe_compensate_delete(record.storage_key)
            self._logger.exception(
                "media_db_commit_failed",
                media_id=record.media_id,
                category=record.category,
                exc_info=exc,
            )
            raise StorageUnavailableError("Failed to persist media metadata") from exc
        except BaseException:
            await self._safe_compensate_delete(record.storage_key)
            raise

    async def _safe_compensate_delete(self, storage_key: str) -> None:
        try:
            await self._storage.delete(storage_key)
        except Exception as exc:
            self._logger.warning(
                "orphan_storage_cleanup_failed",
                storage_key=storage_key,
                error_type=type(exc).__name__,
            )

    async def _check_capacity_alert(
        self,
        cfg: MediaRuntimeConfig,
        now_utc: datetime,
    ) -> None:
        try:
            health = await self._storage.check_health()
        except Exception as exc:
            self._logger.warning(
                "storage_capacity_check_failed",
                error_type=type(exc).__name__,
            )
            return

        alert_category = self._capacity_evaluator.evaluate(
            used_pct=health.used_pct,
            warn_threshold_pct=cfg.capacity_warn_threshold_pct,
            critical_threshold_pct=cfg.capacity_critical_threshold_pct,
            now_utc=now_utc,
        )
        if alert_category is None:
            return

        severity = (
            "critical" if alert_category == "storage_capacity_critical" else "warning"
        )
        await self._alert_sink.emit(
            AlertPayload(
                service="media-storage",
                severity=severity,
                category=alert_category,
                message=f"Storage disk usage at {health.used_pct:.1f}%",
                context={
                    "used_pct": health.used_pct,
                    "free_bytes": health.free_bytes,
                    "total_bytes": health.total_bytes,
                },
            )
        )
