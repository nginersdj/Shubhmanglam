"""CheckReachabilityUseCase — strict D-024 reachability precedence check."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from messaging_gateway.application._helpers import load_merged_config
from messaging_gateway.domain.rules import (
    evaluate_reachability,
    format_utc_iso,
)
from messaging_gateway.ports.providers import ChannelAdapterRegistry
from messaging_gateway.ports.repositories import GatewayUnitOfWork


class CheckReachabilityUseCase:
    """Evaluates Blocked -> Disallowed -> Window Closed -> Window Open."""

    def __init__(
        self,
        uow_factory: Callable[[], GatewayUnitOfWork],
        adapter_registry: ChannelAdapterRegistry,
        *,
        clock: Callable[[], datetime] | None = None,
        config_provider: Callable[[], Awaitable[dict[str, Any]]] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._adapter_registry = adapter_registry
        self._clock = clock or (lambda: datetime.now(UTC))
        self._config_provider = config_provider

    async def execute(self, *, channel: str, channel_user_id: str) -> dict[str, Any]:
        adapter = self._adapter_registry.get(channel)
        canonical_channel = adapter.channel_name
        normalized_user_id = adapter.normalize_user_id(channel_user_id)
        now = self._clock()
        async with self._uow_factory() as uow:
            config = await load_merged_config(uow, self._config_provider)
            is_blocked = await uow.blocklist.exists(normalized_user_id)
            allowlist_entry = await uow.allowlist.get(normalized_user_id)
            session = await uow.sessions.get(canonical_channel, normalized_user_id)
            await uow.commit()

        reachable, reason, window_expires_at = evaluate_reachability(
            is_blocked=is_blocked,
            access_mode=str(config.get("access_mode", "everyone")),
            is_allowlisted=allowlist_entry is not None,
            last_inbound_at=(session.last_inbound_at if session is not None else None),
            now=now,
            session_window_hours=adapter.session_window_hours,
        )
        return {
            "reachable": reachable,
            "reason": reason,
            "window_expires_at": (
                format_utc_iso(window_expires_at)
                if window_expires_at is not None
                else None
            ),
        }
