"""AdminUseCase: runtime config management and storage usage metrics."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

from shared.config_store import RuntimeConfigStore
from shared.logging import get_logger

from media_storage.domain.entities import StorageMetrics
from media_storage.domain.rules import RollingErrorCounter, validate_admin_config_patch
from media_storage.ports.providers import StorageAdapter
from media_storage.ports.repositories import MediaUnitOfWork


class AdminUseCase:
    """Orchestrates GET/PATCH /v1/admin/config and GET /v1/admin/metrics."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], MediaUnitOfWork],
        storage: StorageAdapter,
        config_store: RuntimeConfigStore,
        clock: Callable[[], datetime],
        error_counter: RollingErrorCounter | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._storage = storage
        self._config_store = config_store
        self._clock = clock
        self._error_counter = (
            error_counter if error_counter is not None else RollingErrorCounter()
        )
        self._logger = get_logger("media_storage.admin")

    async def get_config(self) -> dict[str, Any]:
        """Return full current runtime config dictionary."""
        return await self._config_store.get_all()

    async def patch_config(
        self,
        patch: Mapping[str, Any],
        *,
        operator_id: str,
    ) -> dict[str, Any]:
        """Validate and persist partial runtime config updates."""
        current = await self._config_store.get_all()
        validated = validate_admin_config_patch(patch, current)
        if validated:
            await self._config_store.patch(validated, updated_by=operator_id)
            self._logger.info(
                "admin_config_updated",
                operator_id=operator_id,
                updated_keys=sorted(validated.keys()),
                status="Success",
            )
        return await self._config_store.get_all()

    async def get_metrics(self) -> StorageMetrics:
        """Aggregate active file counts/bytes, temp links, disk usage, and errors."""
        now_utc = self._clock()
        async with self._uow_factory() as uow:
            by_category = await uow.media.get_active_usage_by_category(now_utc)
            active_temp_links = await uow.temp_links.count_active(now_utc)
            last_cleanup_run = await uow.cleanup_runs.get_latest()

        disk_usage = await self._storage.check_health()
        total_active_files = sum(usage.count for usage in by_category.values())
        total_bytes = sum(usage.bytes for usage in by_category.values())
        error_count_24h = self._error_counter.count_24h(now_utc)

        return StorageMetrics(
            total_bytes=total_bytes,
            total_active_files=total_active_files,
            by_category=by_category,
            active_temp_links=active_temp_links,
            disk_usage=disk_usage,
            last_cleanup_run=last_cleanup_run,
            storage_error_count_24h=error_count_24h,
        )
