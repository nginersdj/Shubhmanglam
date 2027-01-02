"""Burst buffer creation and item enqueue helpers for IngestWebhookUseCase."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from shared.ids import generate_id

from messaging_gateway.domain.entities import (
    BurstBuffer,
    BurstItem,
    NormalizedInboundEvent,
)
from messaging_gateway.domain.rules import compute_burst_run_at
from messaging_gateway.domain.state_machine import BurstStatus
from messaging_gateway.ports.repositories import GatewayUnitOfWork


def _prepare_burst_buffer(
    existing: BurstBuffer | None,
    event: NormalizedInboundEvent,
    normalized_user_id: str,
    trace_id: str,
    now: datetime,
    is_voice: bool,
) -> tuple[BurstBuffer, int, bool]:
    """Create a collecting burst buffer or advance an existing one."""
    if existing is None:
        buf = BurstBuffer(
            burst_id=generate_id("brs_"),
            turn_id=generate_id("trn_"),
            channel=event.channel,
            channel_user_id=normalized_user_id,
            status=BurstStatus.COLLECTING,
            item_count=1,
            voice_count=1 if is_voice else 0,
            first_item_at=now,
            last_item_at=now,
            run_at=now,
            trace_id=trace_id,
            created_at=now,
            updated_at=now,
        )
        return buf, 0, True

    item_index = existing.item_count
    existing.item_count += 1
    if is_voice:
        existing.voice_count += 1
    existing.last_item_at = now
    existing.updated_at = now
    return existing, item_index, False


async def enqueue_burst_item(
    uow: GatewayUnitOfWork,
    *,
    event: NormalizedInboundEvent,
    normalized_user_id: str,
    trace_id: str,
    now: datetime,
    config: dict[str, Any],
) -> str:
    """Append an inbound event to the user's collecting burst and return turn_id."""
    existing = await uow.bursts.get_collecting_for_user(
        event.channel, normalized_user_id
    )
    is_voice = event.modality == "voice"
    buf, item_index, is_new = _prepare_burst_buffer(
        existing, event, normalized_user_id, trace_id, now, is_voice
    )
    buf.run_at = compute_burst_run_at(
        burst_enabled=bool(config.get("burst_enabled", True)),
        item_count=buf.item_count,
        voice_count=buf.voice_count,
        latest_modality=event.modality,
        latest_text=event.text,
        first_item_at=buf.first_item_at,
        now=now,
        config=config,
    )
    if is_new:
        await uow.bursts.create_buffer(buf)
    else:
        await uow.bursts.update_buffer(buf)

    item = BurstItem(
        id=generate_id("bit_"),
        burst_id=buf.burst_id,
        item_index=item_index,
        provider_message_id=event.provider_message_id,
        original_modality=event.modality,
        arrived_at=event.arrived_at,
        text=event.text,
        provider_media_id=event.provider_media_id,
        media_fetch_status="pending" if is_voice else "stored",
        interactive_reply_json=event.interactive_reply,
    )
    await uow.bursts.add_item(item)
    return buf.turn_id
