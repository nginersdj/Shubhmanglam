"""Notification and alert helpers for FlushBurstUseCase."""

from __future__ import annotations

from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.logging import get_logger

from messaging_gateway.application._helpers import send_notice_best_effort
from messaging_gateway.domain.entities import BurstBuffer
from messaging_gateway.domain.errors import UnknownChannelError
from messaging_gateway.domain.rules import mask_channel_user_id
from messaging_gateway.ports.providers import ChannelAdapterRegistry

logger = get_logger("messaging_gateway.flush_burst")


async def send_burst_notice_if_registered(
    adapter_registry: ChannelAdapterRegistry,
    *,
    buf: BurstBuffer,
    masked_uid: str,
    notice_category: str,
    text: str,
) -> None:
    """Send a burst notice via the channel adapter when one is registered."""
    try:
        adapter = adapter_registry.get(buf.channel)
    except UnknownChannelError:
        logger.warning(
            "burst_notice_unknown_channel",
            trace_id=buf.trace_id,
            turn_id=buf.turn_id,
            channel=buf.channel,
            notice_category=notice_category,
        )
        return
    await send_notice_best_effort(
        adapter,
        channel=buf.channel,
        user_id=buf.channel_user_id,
        masked_user_id=masked_uid,
        notice_category=notice_category,
        text=text,
        trace_id=buf.trace_id,
        turn_id=buf.turn_id,
    )


async def emit_burst_alert(
    alert_sink: AlertSink | None,
    *,
    severity: str,
    category: str,
    message: str,
    context: dict[str, Any],
) -> None:
    """Emit an operational alert for a burst event when an alert sink is configured."""
    if alert_sink is None:
        return
    await alert_sink.emit(
        AlertPayload(
            service="messaging-gateway",
            severity=severity,
            category=category,
            message=message,
            context=context,
        )
    )


async def notify_stuck_burst(
    *,
    buf: BurstBuffer,
    notice: str | None,
    adapter_registry: ChannelAdapterRegistry,
    alert_sink: AlertSink | None,
) -> None:
    """Emit alert, optional notice, and warning log for a stuck voice burst."""
    masked_uid = mask_channel_user_id(buf.channel_user_id)
    await emit_burst_alert(
        alert_sink,
        severity="warning",
        category="stuck_voice_timeout",
        message="Voice burst exceeded stuck_voice_timeout_sec",
        context={
            "trace_id": buf.trace_id,
            "turn_id": buf.turn_id,
            "channel_user_id": masked_uid,
        },
    )
    if notice is not None:
        await send_burst_notice_if_registered(
            adapter_registry,
            buf=buf,
            masked_uid=masked_uid,
            notice_category="voice_stt_error",
            text=notice,
        )
    logger.warning(
        "burst_stuck_voice_timeout",
        trace_id=buf.trace_id,
        turn_id=buf.turn_id,
        channel=buf.channel,
        channel_user_id=masked_uid,
        status="failed",
    )
