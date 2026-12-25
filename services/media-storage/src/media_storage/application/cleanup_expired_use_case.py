"""Daily TTL expiry cleanup & expired-link/idempotency hygiene use case."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id
from shared.logging import get_logger

from media_storage.application.config_helper import load_runtime_config
from media_storage.domain.entities import CleanupRun
from media_storage.domain.errors import StorageUnavailableError
from media_storage.domain.rules import (
    CLEANUP_BATCH_SIZE,
    CLEANUP_LEASE_MINUTES,
    CLEANUP_MAX_ATTEMPTS,
    IDEMPOTENCY_RETENTION_DAYS,
    STALE_TEMP_LINK_RETENTION_HOURS,
    RollingErrorCounter,
    compute_cleanup_schedule_slot,
)
from media_storage.domain.state_machine import MediaLifecycleStatus
from media_storage.ports.providers import StorageAdapter
from media_storage.ports.repositories import MediaUnitOfWork


@dataclass
class _CleanupCounters:
    files_deleted: int = 0
    bytes_reclaimed: int = 0
    error_count: int = 0


class CleanupExpiredUseCase:
    """Orchestrates daily TTL cleanup and periodic expired-link hygiene."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], MediaUnitOfWork],
        storage: StorageAdapter,
        config_store: RuntimeConfigStore,
        alert_sink: AlertSink,
        clock: Callable[[], datetime],
        error_counter: RollingErrorCounter | None = None,
        batch_size: int = CLEANUP_BATCH_SIZE,
        lease_minutes: int = CLEANUP_LEASE_MINUTES,
        max_attempts: int = CLEANUP_MAX_ATTEMPTS,
    ) -> None:
        self._uow_factory = uow_factory
        self._storage = storage
        self._config_store = config_store
        self._alert_sink = alert_sink
        self._clock = clock
        self._error_counter = error_counter
        self._batch_size = batch_size
        self._lease_minutes = lease_minutes
        self._max_attempts = max_attempts
        self._logger = get_logger("media_storage.cleanup")

    def _resolve_now(self, now_utc: datetime | None) -> datetime:
        return now_utc if now_utc is not None else self._clock()

    async def run_daily_cleanup(
        self,
        now_utc: datetime | None = None,
    ) -> CleanupRun | None:
        """Ensure today's slot, claim due/expired-lease run, and delete expired."""
        now = self._resolve_now(now_utc)
        claimed = await self._ensure_and_claim_run(now)
        if claimed is None:
            return None

        counters = _CleanupCounters(
            files_deleted=claimed.files_deleted,
            bytes_reclaimed=claimed.bytes_reclaimed,
            error_count=claimed.error_count,
        )

        try:
            await self._expire_due_records(
                run_id=claimed.run_id,
                now=now,
                now_utc=now_utc,
                counters=counters,
            )
            await self._prune_stale_rows(now)
            return await self._complete_run(
                claimed.run_id,
                counters=counters,
                now_utc=now_utc,
            )
        except Exception as exc:
            return await self._record_run_failure(
                claimed,
                exc=exc,
                counters=counters,
                now_utc=now_utc,
            )

    async def prune_stale_temp_links(
        self,
        now_utc: datetime | None = None,
    ) -> int:
        """Prune temp_access_links expired more than 24 hours ago."""
        now = self._resolve_now(now_utc)
        cutoff = now - timedelta(hours=STALE_TEMP_LINK_RETENTION_HOURS)
        async with self._uow_factory() as uow:
            pruned = await uow.temp_links.delete_expired_before(cutoff)
            await uow.commit()
        return pruned

    async def _ensure_and_claim_run(self, now: datetime) -> CleanupRun | None:
        cfg = await load_runtime_config(self._config_store)
        slot = compute_cleanup_schedule_slot(now, cfg.cleanup_schedule_ist)

        if slot.is_due:
            run_id = f"cln_{generate_id('med_').removeprefix('med_')}"
            async with self._uow_factory() as uow:
                await uow.cleanup_runs.ensure_scheduled_run(
                    run_id=run_id,
                    scheduled_for=slot.scheduled_for_utc,
                )
                await uow.commit()

        lease_until = now + timedelta(minutes=self._lease_minutes)
        async with self._uow_factory() as uow:
            claimed = await uow.cleanup_runs.claim_due_run(
                now_utc=now,
                lease_until=lease_until,
                max_attempts=self._max_attempts,
            )
            await uow.commit()
        return claimed

    async def _expire_due_records(
        self,
        *,
        run_id: str,
        now: datetime,
        now_utc: datetime | None,
        counters: _CleanupCounters,
    ) -> None:
        failed_media_ids: set[str] = set()

        while True:
            async with self._uow_factory() as uow:
                batch = await uow.media.list_expired_active(
                    now,
                    limit=self._batch_size,
                    exclude_ids=frozenset(failed_media_ids),
                )
            if not batch:
                break

            for record in batch:
                await self._expire_single_record(
                    record.media_id,
                    now=now,
                    counters=counters,
                    failed_media_ids=failed_media_ids,
                )

            batch_now = self._resolve_now(now_utc)
            next_lease = batch_now + timedelta(minutes=self._lease_minutes)
            async with self._uow_factory() as uow:
                await uow.cleanup_runs.extend_lease(run_id, locked_until=next_lease)
                await uow.commit()

            if len(batch) < self._batch_size:
                break

    async def _expire_single_record(
        self,
        media_id: str,
        *,
        now: datetime,
        counters: _CleanupCounters,
        failed_media_ids: set[str],
    ) -> None:
        async with self._uow_factory() as uow:
            current = await uow.media.get_for_update(media_id)
            if (
                current is None
                or current.status != MediaLifecycleStatus.ACTIVE
                or current.expires_at is None
                or current.expires_at > now
            ):
                return

            await uow.temp_links.delete_by_media_id(current.media_id)
            try:
                await self._storage.delete(current.storage_key)
            except StorageUnavailableError as exc:
                await uow.rollback()
                counters.error_count += 1
                failed_media_ids.add(current.media_id)
                if self._error_counter is not None:
                    self._error_counter.record(self._clock())
                self._logger.warning(
                    "media_cleanup_item_delete_failed",
                    media_id=current.media_id,
                    storage_key=current.storage_key,
                    error_type=type(exc).__name__,
                )
                return

            await uow.media.update_status(
                current.media_id,
                status=MediaLifecycleStatus.EXPIRED,
                deleted_at=now,
                updated_at=now,
            )
            await uow.commit()
            counters.files_deleted += 1
            counters.bytes_reclaimed += current.size_bytes

    async def _prune_stale_rows(self, now: datetime) -> None:
        async with self._uow_factory() as uow:
            await uow.temp_links.delete_expired_before(
                now - timedelta(hours=STALE_TEMP_LINK_RETENTION_HOURS)
            )
            await uow.idempotency.delete_created_before(
                now - timedelta(days=IDEMPOTENCY_RETENTION_DAYS)
            )
            await uow.commit()

    async def _complete_run(
        self,
        run_id: str,
        *,
        counters: _CleanupCounters,
        now_utc: datetime | None,
    ) -> CleanupRun | None:
        finished_at = self._resolve_now(now_utc)
        async with self._uow_factory() as uow:
            await uow.cleanup_runs.mark_completed(
                run_id,
                files_deleted=counters.files_deleted,
                bytes_reclaimed=counters.bytes_reclaimed,
                error_count=counters.error_count,
                finished_at=finished_at,
            )
            await uow.commit()
            completed = await uow.cleanup_runs.get_by_id(run_id)

        if counters.error_count > 0:
            await self._emit_cleanup_alert(
                message=(
                    f"Daily media cleanup run {run_id} completed with "
                    f"{counters.error_count} storage deletion error(s)"
                ),
                context={
                    "run_id": run_id,
                    "files_deleted": counters.files_deleted,
                    "bytes_reclaimed": counters.bytes_reclaimed,
                    "error_count": counters.error_count,
                },
            )

        self._logger.info(
            "media_cleanup_completed",
            run_id=run_id,
            files_deleted=counters.files_deleted,
            bytes_reclaimed=counters.bytes_reclaimed,
            error_count=counters.error_count,
        )
        return completed

    async def _record_run_failure(
        self,
        claimed: CleanupRun,
        *,
        exc: Exception,
        counters: _CleanupCounters,
        now_utc: datetime | None,
    ) -> CleanupRun | None:
        next_status = "pending" if claimed.attempts < self._max_attempts else "failed"
        failure_time = self._resolve_now(now_utc)
        failed_finished_at: datetime | None = (
            failure_time if next_status == "failed" else None
        )
        error_type = type(exc).__name__

        async with self._uow_factory() as uow:
            await uow.cleanup_runs.mark_failed_attempt(
                claimed.run_id,
                status=next_status,
                last_error=error_type,
                finished_at=failed_finished_at,
                files_deleted=counters.files_deleted,
                bytes_reclaimed=counters.bytes_reclaimed,
                error_count=counters.error_count,
            )
            await uow.commit()
            updated = await uow.cleanup_runs.get_by_id(claimed.run_id)

        if self._error_counter is not None:
            self._error_counter.record(self._clock())

        await self._emit_cleanup_alert(
            message=(
                f"Daily media cleanup run {claimed.run_id} failed on attempt "
                f"{claimed.attempts} ({error_type})"
            ),
            context={
                "run_id": claimed.run_id,
                "attempts": claimed.attempts,
                "next_status": next_status,
                "error_type": error_type,
            },
        )
        self._logger.error(
            "media_cleanup_failed",
            run_id=claimed.run_id,
            attempts=claimed.attempts,
            next_status=next_status,
            error_type=error_type,
        )
        return updated

    async def _emit_cleanup_alert(
        self,
        *,
        message: str,
        context: dict[str, Any],
    ) -> None:
        await self._alert_sink.emit(
            AlertPayload(
                service="media-storage",
                severity="error",
                category="media_cleanup_error",
                message=message,
                context=context,
            )
        )
