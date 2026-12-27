"""Shared internal helpers for messaging-gateway application use cases."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from shared.logging import get_logger

from messaging_gateway.domain.rules import DEFAULT_SERVICE_CONFIG, should_send_notice
from messaging_gateway.ports.providers import ChannelAdapter
from messaging_gateway.ports.repositories import GatewayUnitOfWork

logger = get_logger("messaging_gateway.notices")


async def load_merged_config(
    uow: GatewayUnitOfWork,
    config_provider: Callable[[], Awaitable[dict[str, Any]]] | None,
) -> dict[str, Any]:
    """Load runtime config merged over DEFAULT_SERVICE_CONFIG."""
    raw = (
        await config_provider()
        if config_provider is not None
        else await uow.config.get_all()
    )
    merged = dict(DEFAULT_SERVICE_CONFIG)
    merged.update(raw)
    return merged


async def prepare_cooldown_notice(
    uow: GatewayUnitOfWork,
    *,
    channel: str,
    user_id: str,
    notice_category: str,
    config_key: str,
    now: datetime,
    config: dict[str, Any],
) -> tuple[str | None, str]:
    """Check and upsert notice cooldown; return (notice_text | None, log_status)."""
    last_sent = await uow.cooldowns.get_last_sent_at(channel, user_id, notice_category)
    cooldown_sec = int(config.get("notice_cooldown_sec", 300))
    if should_send_notice(
        last_sent_at=last_sent,
        now=now,
        cooldown_sec=cooldown_sec,
    ):
        await uow.cooldowns.upsert_last_sent_at(channel, user_id, notice_category, now)
        notice = str(config.get(config_key, DEFAULT_SERVICE_CONFIG[config_key]))
        return notice, f"{notice_category}_notice_sent"
    return None, f"{notice_category}_notice_suppressed"


async def send_notice_best_effort(
    channel_adapter: ChannelAdapter,
    *,
    channel: str,
    user_id: str,
    masked_user_id: str,
    notice_category: str,
    text: str,
    trace_id: str,
    turn_id: str | None = None,
) -> None:
    """Send a gateway notice without raising into caller or alert paths."""
    try:
        result = await channel_adapter.send_text(user_id, text)
    except Exception as exc:
        logger.warning(
            "gateway_notice_send_error",
            trace_id=trace_id,
            turn_id=turn_id,
            channel=channel,
            channel_user_id=masked_user_id,
            notice_category=notice_category,
            error_type=type(exc).__name__,
        )
        return
    if result.status != "Accepted":
        logger.warning(
            "gateway_notice_send_failed",
            trace_id=trace_id,
            turn_id=turn_id,
            channel=channel,
            channel_user_id=masked_user_id,
            notice_category=notice_category,
            status=result.status,
            failure_reason=result.failure_reason,
        )
