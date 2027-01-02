"""IngestWebhookUseCase — webhook parsing, gating, cooldown notices, burst enqueue."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from shared.ids import generate_id
from shared.logging import bind_log_context, get_logger

from messaging_gateway.application._helpers import (
    load_merged_config,
    prepare_cooldown_notice,
    send_notice_best_effort,
)
from messaging_gateway.application.burst_enqueue import enqueue_burst_item
from messaging_gateway.application.metrics import GatewayMetrics
from messaging_gateway.domain.entities import (
    ChannelSessionState,
    NormalizedDeliveryEvent,
    NormalizedInboundEvent,
    OutboundMessage,
    OutboxEvent,
)
from messaging_gateway.domain.rules import (
    build_delivery_updated_envelope,
    classify_inbound_modality,
    evaluate_inbound_gate,
    mask_channel_user_id,
)
from messaging_gateway.domain.state_machine import (
    DeliveryStatus,
    OutboxStatus,
    should_advance_delivery_status,
)
from messaging_gateway.ports.providers import ChannelAdapter, ChannelAdapterRegistry
from messaging_gateway.ports.repositories import GatewayUnitOfWork

logger = get_logger("messaging_gateway.ingest")


@dataclass(slots=True)
class _InboundOutcome:
    """Result returned from the inbound DB transaction."""

    log_status: str = "accepted"
    turn_id: str | None = None
    notice_text: str | None = None
    early_log_event: str | None = None
    early_metric: str | None = None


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

            await self._enqueue_delivery_status_update(
                uow, record, event, trace_id=trace_id, now=now
            )
            await uow.commit()

    @staticmethod
    async def _enqueue_delivery_status_update(
        uow: GatewayUnitOfWork,
        record: OutboundMessage,
        event: NormalizedDeliveryEvent,
        *,
        trace_id: str,
        now: datetime,
    ) -> None:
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

    @staticmethod
    def _log_inbound(
        log_event: str,
        event: NormalizedInboundEvent,
        masked_user_id: str,
        trace_id: str,
        outcome: _InboundOutcome,
    ) -> None:
        logger.info(
            log_event,
            trace_id=trace_id,
            turn_id=outcome.turn_id,
            channel=event.channel,
            channel_user_id=masked_user_id,
            modality=event.modality,
            status=outcome.log_status,
        )

    @staticmethod
    async def _evaluate_gate(
        uow: GatewayUnitOfWork,
        event: NormalizedInboundEvent,
        user_id: str,
        now: datetime,
        config: dict[str, Any],
    ) -> tuple[str, ChannelSessionState | None]:
        is_blocked = await uow.blocklist.exists(user_id)
        allowlist_entry = await uow.allowlist.get(user_id)
        session = await uow.sessions.get(event.channel, user_id)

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
            return decision, None

        # Non-blocked, allowed user reopens the session window even if paused.
        updated_session = ChannelSessionState(
            channel=event.channel,
            channel_user_id=user_id,
            last_inbound_at=now,
            last_activity_at=session.last_activity_at if session is not None else None,
            last_inbound_provider_msg_id=event.provider_message_id,
            updated_at=now,
        )
        return decision, updated_session

    @staticmethod
    async def _commit_notice(
        uow: GatewayUnitOfWork,
        event: NormalizedInboundEvent,
        user_id: str,
        notice_category: str,
        config_key: str,
        now: datetime,
        config: dict[str, Any],
    ) -> _InboundOutcome:
        notice, status = await prepare_cooldown_notice(
            uow,
            channel=event.channel,
            user_id=user_id,
            notice_category=notice_category,
            config_key=config_key,
            now=now,
            config=config,
        )
        await uow.commit()
        return _InboundOutcome(log_status=status, notice_text=notice)

    async def _handle_allowed_inbound(
        self,
        uow: GatewayUnitOfWork,
        event: NormalizedInboundEvent,
        session: ChannelSessionState,
        user_id: str,
        trace_id: str,
        now: datetime,
        config: dict[str, Any],
    ) -> _InboundOutcome:
        session.last_activity_at = now
        await uow.sessions.upsert(session)
        modality_class = classify_inbound_modality(event.modality)
        max_text_chars = int(config.get("max_inbound_text_chars", 3000))
        if modality_class == "silent_ignore":
            await uow.commit()
            return _InboundOutcome(log_status="ignored_silent")

        notice_spec: tuple[str, str] | None = None
        if modality_class == "unsupported_media":
            notice_spec = ("unsupported_media", "notice_unsupported_media")
        elif (
            event.modality == "text"
            and event.text is not None
            and len(event.text) > max_text_chars
        ):
            notice_spec = ("text_too_long", "notice_text_too_long")

        if notice_spec is not None:
            return await self._commit_notice(
                uow, event, user_id, notice_spec[0], notice_spec[1], now, config
            )

        turn_id = await enqueue_burst_item(
            uow,
            event=event,
            normalized_user_id=user_id,
            trace_id=trace_id,
            now=now,
            config=config,
        )
        await uow.commit()
        return _InboundOutcome(turn_id=turn_id)

    async def _handle_inbound_tx(
        self,
        event: NormalizedInboundEvent,
        user_id: str,
        trace_id: str,
        now: datetime,
    ) -> _InboundOutcome:
        async with self._uow_factory() as uow:
            config = await load_merged_config(uow, self._config_provider)
            await uow.bursts.acquire_user_lock(event.channel, user_id)
            is_new = await uow.dedup.insert_if_new(
                event.channel, event.provider_message_id, now
            )
            if not is_new:
                await uow.commit()
                return _InboundOutcome(
                    log_status="deduped",
                    early_log_event="inbound_deduped",
                    early_metric="inbound_deduped",
                )

            decision, session = await self._evaluate_gate(
                uow, event, user_id, now, config
            )
            if session is None:
                blocked = decision == "drop_blocked"
                await uow.commit()
                return _InboundOutcome(
                    log_status="dropped_blocked" if blocked else "dropped_disallowed",
                    early_log_event="inbound_dropped",
                    early_metric="inbound_blocked" if blocked else None,
                )

            if decision == "pause_notice":
                await uow.sessions.upsert(session)
                if self._metrics is not None:
                    self._metrics.inc("inbound_paused")
                return await self._commit_notice(
                    uow,
                    event,
                    user_id,
                    "global_pause",
                    "notice_global_pause",
                    now,
                    config,
                )

            return await self._handle_allowed_inbound(
                uow, event, session, user_id, trace_id, now, config
            )

    async def _handle_inbound(
        self,
        adapter: ChannelAdapter,
        event: NormalizedInboundEvent,
        *,
        trace_id: str,
    ) -> None:
        now = self._clock()
        user_id = adapter.normalize_user_id(event.channel_user_id)
        masked_uid = mask_channel_user_id(user_id)
        outcome = await self._handle_inbound_tx(event, user_id, trace_id, now)
        if outcome.early_log_event is not None:
            if self._metrics is not None and outcome.early_metric is not None:
                self._metrics.inc(outcome.early_metric)
            self._log_inbound(
                outcome.early_log_event, event, masked_uid, trace_id, outcome
            )
            return

        if outcome.turn_id is not None:
            bind_log_context(turn_id=outcome.turn_id)

        # External provider call happens strictly outside the DB transaction.
        if outcome.notice_text is not None:
            await send_notice_best_effort(
                adapter,
                channel=event.channel,
                user_id=user_id,
                masked_user_id=masked_uid,
                notice_category=outcome.log_status,
                text=outcome.notice_text,
                trace_id=trace_id,
                turn_id=outcome.turn_id,
            )

        if self._metrics is not None:
            self._metrics.inc("inbound_received")

        self._log_inbound("inbound_received", event, masked_uid, trace_id, outcome)
