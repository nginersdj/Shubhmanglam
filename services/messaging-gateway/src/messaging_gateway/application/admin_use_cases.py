"""Admin use cases for service_config, blocklist, and allowlist."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from shared.config_store import RuntimeConfigStore

from messaging_gateway.application.dto import AllowlistCommand, BlocklistCommand
from messaging_gateway.application.metrics import GatewayMetrics
from messaging_gateway.domain.rules import validate_config_patch
from messaging_gateway.domain.state_machine import OutboxStatus
from messaging_gateway.ports.providers import ChannelAdapterRegistry
from messaging_gateway.ports.repositories import GatewayUnitOfWork


class GetMetricsUseCase:
    """Combine process-local counters with live outbox status gauges."""

    def __init__(
        self,
        uow_factory: Callable[[], GatewayUnitOfWork],
        metrics: GatewayMetrics,
    ) -> None:
        self._uow_factory = uow_factory
        self._metrics = metrics

    async def execute(self) -> dict[str, int]:
        snapshot = self._metrics.snapshot()
        async with self._uow_factory() as uow:
            outbox_counts = await uow.outbox.count_by_status()
        return {
            **snapshot,
            "outbox_pending": outbox_counts.get(OutboxStatus.PENDING, 0),
            "outbox_dead_letter": outbox_counts.get(OutboxStatus.DEAD_LETTER, 0),
        }


class GetConfigUseCase:
    """Return effective merged runtime configuration."""

    def __init__(self, config_store: RuntimeConfigStore) -> None:
        self._config_store = config_store

    async def execute(self) -> dict[str, Any]:
        return await self._config_store.get_all()


class PatchConfigUseCase:
    """Validate, persist, and immediately invalidate cached runtime config."""

    def __init__(self, config_store: RuntimeConfigStore) -> None:
        self._config_store = config_store

    async def execute(
        self, updates: dict[str, Any], *, operator_id: str
    ) -> dict[str, Any]:
        validated = validate_config_patch(updates)
        await self._config_store.patch(validated, updated_by=operator_id)
        return await self._config_store.get_all()


class ManageBlocklistUseCase:
    """Add or remove a normalized user ID from blocklist_entries."""

    def __init__(
        self,
        uow_factory: Callable[[], GatewayUnitOfWork],
        adapter_registry: ChannelAdapterRegistry,
        *,
        default_channel: str,
    ) -> None:
        self._uow_factory = uow_factory
        self._adapter_registry = adapter_registry
        self._default_channel = default_channel

    async def execute(self, cmd: BlocklistCommand) -> dict[str, Any]:
        adapter = self._adapter_registry.get(cmd.channel or self._default_channel)
        normalized = adapter.normalize_user_id(cmd.channel_user_id)
        async with self._uow_factory() as uow:
            if cmd.action == "add":
                entry = await uow.blocklist.upsert(
                    normalized, cmd.reason, cmd.operator_id
                )
                await uow.commit()
                return {
                    "action": "add",
                    "id": entry.id,
                    "channel_user_id": entry.channel_user_id,
                    "reason": entry.reason,
                    "created_by": entry.created_by,
                }
            removed = await uow.blocklist.remove(normalized)
            await uow.commit()
            return {
                "action": "remove",
                "channel_user_id": normalized,
                "removed": removed,
            }


class ManageAllowlistUseCase:
    """Add or remove a normalized user ID from allowlist_entries."""

    def __init__(
        self,
        uow_factory: Callable[[], GatewayUnitOfWork],
        adapter_registry: ChannelAdapterRegistry,
        *,
        default_channel: str,
    ) -> None:
        self._uow_factory = uow_factory
        self._adapter_registry = adapter_registry
        self._default_channel = default_channel

    async def execute(self, cmd: AllowlistCommand) -> dict[str, Any]:
        adapter = self._adapter_registry.get(cmd.channel or self._default_channel)
        normalized = adapter.normalize_user_id(cmd.channel_user_id)
        async with self._uow_factory() as uow:
            if cmd.action == "add":
                entry = await uow.allowlist.upsert(
                    normalized,
                    cmd.is_tester,
                    cmd.note,
                    cmd.operator_id,
                )
                await uow.commit()
                return {
                    "action": "add",
                    "id": entry.id,
                    "channel_user_id": entry.channel_user_id,
                    "is_tester": entry.is_tester,
                    "note": entry.note,
                    "updated_by": entry.updated_by,
                }
            removed = await uow.allowlist.remove(normalized)
            await uow.commit()
            return {
                "action": "remove",
                "channel_user_id": normalized,
                "removed": removed,
            }
