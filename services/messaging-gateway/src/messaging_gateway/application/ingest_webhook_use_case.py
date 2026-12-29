"""IngestWebhookUseCase — webhook parsing, gating, cooldown notices, burst enqueue."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from shared.ids import generate_id
from shared.logging import bind_log_context, get_logger

from messaging_gateway.application._helpers import (
    load_merged_config,
    prepare_cooldown_notice,
    send_notice_best_effort,
)
from messaging_gateway.application.metrics import GatewayMetrics
from messaging_gateway.domain.entities import (
    BurstBuffer,
    BurstItem,
    ChannelSessionState,
    NormalizedDeliveryEvent,
    NormalizedInboundEvent,
    OutboxEvent,
)
from messaging_gateway.domain.rules import (
    build_delivery_updated_envelope,
    classify_inbound_modality,
    compute_burst_run_at,
    evaluate_inbound_gate,
    mask_channel_user_id,
)
from messaging_gateway.domain.state_machine import (
    BurstStatus,
    DeliveryStatus,
    OutboxStatus,
    should_advance_delivery_status,
)
from messaging_gateway.ports.providers import ChannelAdapter, ChannelAdapterRegistry
from messaging_gateway.ports.repositories import GatewayUnitOfWork

logger = get_logger("messaging_gateway.ingest")


class IngestWebhookUseCase:
    """Ingests verified webhooks into db_gateway with gating and burst enqueue."""

    def __init__(
        self,
        uow_factory: Callable[[], GatewayUnitOfWork],
        adapter_registry: ChannelAdapterRegistry,
        *,
        clock: Callable[[], datetime] | None = None,
        config_provider: Callable[[], Awaitable[dict[str, Any]]] | None = None,
        metrics: GatewayMetrics | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._adapter_registry = adapter_registry
        self._clock = clock or (lambda: datetime.now(UTC))
        self._config_provider = config_provider
        self._metrics = metrics

    async def execute(
        self,
        channel: str,
        payload: dict[str, Any],
        *,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        """Process all events in a verified webhook payload."""
        resolved_trace_id = trace_id or generate_id("trc_")
        bind_log_context(trace_id=resolved_trace_id)
        adapter = self._adapter_registry.get(channel)
        events = adapter.parse_webhook(payload)
        processed = 0

        for event in events:
            if isinstance(event, NormalizedInboundEvent):
                await self._handle_inbound(adapter, event, trace_id=resolved_trace_id)
                processed += 1
            elif isinstance(event, NormalizedDeliveryEvent):
                await self._handle_delivery_status(event, trace_id=resolved_trace_id)
                processed += 1

        return {"status": "Success", "processed": processed}

    async def _handle_delivery_status(
        self,
        event: NormalizedDeliveryEvent,
        *,
        trace_id: str,
    ) -> None:
        now = self._clock()
        async with self._uow_factory() as uow:
            record = await uow.outbound.get_by_provider_message_id(
                event.channel, event.provider_message_id
            )
            if record is None:
                await uow.commit()
                return
            try:
                current_status = DeliveryStatus(record.status)
                incoming_status = DeliveryStatus(event.status)
            except ValueError:
                await uow.commit()
                return
            if not should_advance_delivery_status(current_status, incoming_status):
                await uow.commit()
                return

            updated_at = event.occurred_at or now
            await uow.outbound.update_delivery_status(
                record.message_id,
                status=event.status,
                failure_reason=event.failure_reason,
                updated_at=updated_at,
            )
            event_id = generate_id("evt_")
            envelope = build_delivery_updated_envelope(
                event_id=event_id,
                message_id=record.message_id,
                turn_id=record.turn_id,
                trace_id=record.trace_id or trace_id,
                channel=record.channel,
                channel_user_id=record.channel_user_id,
                status=event.status,
                failure_reason=event.failure_reason,
                updated_at=updated_at,
            )
            await uow.outbox.enqueue(
                OutboxEvent(
                    event_id=event_id,
                    event_type="message.delivery.updated",
                    target_path="/v1/callbacks/delivery-status",
                    payload_json=envelope,
                    trace_id=record.trace_id or trace_id,
                    turn_id=record.turn_id,
                    status=OutboxStatus.PENDING,
                    run_at=now,
                    created_at=now,
                )
            )
            await uow.commit()

    async def _enqueue_burst_item(
        self,
        uow: GatewayUnitOfWork,
        *,
        event: NormalizedInboundEvent,
        normalized_user_id: str,
        trace_id: str,
        now: datetime,
        config: dict[str, Any],
    ) -> str:
        buf = await uow.bursts.get_collecting_for_user(
            event.channel, normalized_user_id
        )
        is_voice = event.modality == "voice"
        if buf is None:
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
            item_index = 0
            is_new = True
        else:
            item_index = buf.item_count
            buf.item_count += 1
            if is_voice:
                buf.voice_count += 1
            buf.last_item_at = now
            buf.updated_at = now
            is_new = False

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

    async def _handle_inbound(
        self,
        adapter: ChannelAdapter,
        event: NormalizedInboundEvent,
        *,
        trace_id: str,
    ) -> None:
        now = self._clock()
        normalized_user_id = adapter.normalize_user_id(event.channel_user_id)
        masked_user_id = mask_channel_user_id(normalized_user_id)
        notice_to_send: str | None = None
        log_turn_id: str | None = None
        log_status = "accepted"

        async with self._uow_factory() as uow:
            config = await load_merged_config(uow, self._config_provider)
            await uow.bursts.acquire_user_lock(event.channel, normalized_user_id)
            is_new = await uow.dedup.insert_if_new(
                event.channel, event.provider_message_id, now
            )
            if not is_new:
                await uow.commit()
                if self._metrics is not None:
                    self._metrics.inc("inbound_deduped")
                logger.info(
                    "inbound_deduped",
                    trace_id=trace_id,
                    turn_id=None,
                    channel=event.channel,
                    channel_user_id=masked_user_id,
                    modality=event.modality,
                    status="deduped",
                )
                return

            is_blocked = await uow.blocklist.exists(normalized_user_id)
            allowlist_entry = await uow.allowlist.get(normalized_user_id)
            session = await uow.sessions.get(event.channel, normalized_user_id)

            decision = evaluate_inbound_gate(
                is_blocked=is_blocked,
                access_mode=str(config.get("access_mode", "everyone")),
                allowlist_entry=allowlist_entry,
                global_pause_enabled=bool(config.get("global_pause_enabled", False)),
                active_session_window_minutes=int(
                    config.get("active_session_window_minutes", 15)
                ),
                session_state=session,
                now=now,
            )

            if decision in {"drop_blocked", "drop_disallowed"}:
                log_status = (
                    "dropped_blocked"
                    if decision == "drop_blocked"
                    else "dropped_disallowed"
                )
                await uow.commit()
                if self._metrics is not None and decision == "drop_blocked":
                    self._metrics.inc("inbound_blocked")
                logger.info(
                    "inbound_dropped",
                    trace_id=trace_id,
                    turn_id=None,
                    channel=event.channel,
                    channel_user_id=masked_user_id,
                    modality=event.modality,
                    status=log_status,
                )
                return

            # Non-blocked, allowed user reopens the session window even if paused.
            updated_session = ChannelSessionState(
                channel=event.channel,
                channel_user_id=normalized_user_id,
                last_inbound_at=now,
                last_activity_at=(
                    session.last_activity_at if session is not None else None
                ),
                last_inbound_provider_msg_id=event.provider_message_id,
                updated_at=now,
            )

            if decision == "pause_notice":
                await uow.sessions.upsert(updated_session)
                if self._metrics is not None:
                    self._metrics.inc("inbound_paused")
                notice_to_send, log_status = await prepare_cooldown_notice(
                    uow,
                    channel=event.channel,
                    user_id=normalized_user_id,
                    notice_category="global_pause",
                    config_key="notice_global_pause",
                    now=now,
                    config=config,
                )
                await uow.commit()
            else:
                updated_session.last_activity_at = now
                await uow.sessions.upsert(updated_session)
                modality_class = classify_inbound_modality(event.modality)
                max_text_chars = int(config.get("max_inbound_text_chars", 3000))
                if modality_class == "silent_ignore":
                    log_status = "ignored_silent"
                    await uow.commit()
                elif modality_class == "unsupported_media":
                    notice_to_send, log_status = await prepare_cooldown_notice(
                        uow,
                        channel=event.channel,
                        user_id=normalized_user_id,
                        notice_category="unsupported_media",
                        config_key="notice_unsupported_media",
                        now=now,
                        config=config,
                    )
                    await uow.commit()
                elif (
                    event.modality == "text"
                    and event.text is not None
                    and len(event.text) > max_text_chars
                ):
                    notice_to_send, log_status = await prepare_cooldown_notice(
                        uow,
                        channel=event.channel,
                        user_id=normalized_user_id,
                        notice_category="text_too_long",
                        config_key="notice_text_too_long",
                        now=now,
                        config=config,
                    )
                    await uow.commit()
                else:
                    log_turn_id = await self._enqueue_burst_item(
                        uow,
                        event=event,
                        normalized_user_id=normalized_user_id,
                        trace_id=trace_id,
                        now=now,
                        config=config,
                    )
                    await uow.commit()

        if log_turn_id is not None:
            bind_log_context(turn_id=log_turn_id)

        # External provider call happens strictly outside the DB transaction.
        if notice_to_send is not None:
            await send_notice_best_effort(
                adapter,
                channel=event.channel,
                user_id=normalized_user_id,
                masked_user_id=masked_user_id,
                notice_category=log_status,
                text=notice_to_send,
                trace_id=trace_id,
                turn_id=log_turn_id,
            )

        if self._metrics is not None:
            self._metrics.inc("inbound_received")

        logger.info(
            "inbound_received",
            trace_id=trace_id,
            turn_id=log_turn_id,
            channel=event.channel,
            channel_user_id=masked_user_id,
            modality=event.modality,
            status=log_status,
        )
