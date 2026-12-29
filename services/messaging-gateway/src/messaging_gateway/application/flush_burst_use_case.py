"""FlushBurstUseCase — burst settling, parallel STT, stuck-voice sweep."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.ids import generate_id
from shared.logging import bind_log_context, get_logger

from messaging_gateway.application._helpers import (
    load_merged_config,
    prepare_cooldown_notice,
    send_notice_best_effort,
)
from messaging_gateway.application.metrics import GatewayMetrics
from messaging_gateway.domain.entities import BurstBuffer, BurstItem, OutboxEvent
from messaging_gateway.domain.errors import UnknownChannelError
from messaging_gateway.domain.rules import (
    build_user_turn_received_envelope,
    mask_channel_user_id,
)
from messaging_gateway.domain.state_machine import BurstStatus, OutboxStatus
from messaging_gateway.ports.clients import SttResult, VoiceSpeechClient
from messaging_gateway.ports.providers import ChannelAdapterRegistry
from messaging_gateway.ports.repositories import WorkerGatewayUnitOfWork

logger = get_logger("messaging_gateway.flush_burst")

_STT_LEASE_SEC = 210


class FlushBurstUseCase:
    """Settles due bursts, runs parallel STT, and enqueues user.turn.received."""

    def __init__(
        self,
        uow_factory: Callable[[], WorkerGatewayUnitOfWork],
        adapter_registry: ChannelAdapterRegistry,
        voice_speech_client: VoiceSpeechClient,
        alert_sink: AlertSink | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
        config_provider: Callable[[], Awaitable[dict[str, Any]]] | None = None,
        metrics: GatewayMetrics | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._adapter_registry = adapter_registry
        self._voice_speech_client = voice_speech_client
        self._alert_sink = alert_sink
        self._clock = clock or (lambda: datetime.now(UTC))
        self._config_provider = config_provider
        self._metrics = metrics

    async def _send_notice_if_registered(
        self,
        *,
        buf: BurstBuffer,
        masked_uid: str,
        notice_category: str,
        text: str,
    ) -> None:
        try:
            adapter = self._adapter_registry.get(buf.channel)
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

    async def _fail_burst(
        self,
        buf: BurstBuffer,
        *,
        reason: str,
        notice_category: str,
        notice_config_key: str,
        config: dict[str, Any],
    ) -> str | None:
        tx_now = self._clock()
        async with self._uow_factory() as uow:
            buf.status = BurstStatus.FAILED
            buf.failure_reason = reason
            buf.locked_until = None
            buf.updated_at = tx_now
            await uow.bursts.update_buffer(buf)
            notice, _ = await prepare_cooldown_notice(
                uow,
                channel=buf.channel,
                user_id=buf.channel_user_id,
                notice_category=notice_category,
                config_key=notice_config_key,
                now=tx_now,
                config=config,
            )
            await uow.commit()
        return notice

    async def _transcribe_item(
        self, item: BurstItem, buf: BurstBuffer
    ) -> tuple[BurstItem, SttResult]:
        if not item.audio_media_id:
            return item, SttResult(
                status="Provider Failed / Retry Exhausted",
                error_code="Provider Failed / Retry Exhausted",
                error_message="missing_audio_media_id",
            )
        try:
            res = await self._voice_speech_client.transcribe(
                audio_media_id=item.audio_media_id,
                turn_id=buf.turn_id,
                part_index=item.item_index,
                trace_id=buf.trace_id,
            )
            return item, res
        except Exception as exc:
            return item, SttResult(
                status="Provider Failed / Retry Exhausted",
                error_code="Provider Failed / Retry Exhausted",
                error_message=f"stt_exception:{type(exc).__name__}",
            )

    async def _process_burst(
        self,
        buf: BurstBuffer,
        items: list[BurstItem],
        *,
        now: datetime,
        config: dict[str, Any],
    ) -> None:
        masked_uid = mask_channel_user_id(buf.channel_user_id)
        bind_log_context(trace_id=buf.trace_id, turn_id=buf.turn_id)

        if any(it.media_fetch_status == "failed" for it in items):
            notice = await self._fail_burst(
                buf,
                reason="voice_store_error",
                notice_category="voice_store_error",
                notice_config_key="notice_voice_store_error",
                config=config,
            )
            if notice is not None:
                await self._send_notice_if_registered(
                    buf=buf,
                    masked_uid=masked_uid,
                    notice_category="voice_store_error",
                    text=notice,
                )
            logger.warning(
                "burst_failed_voice_store",
                trace_id=buf.trace_id,
                turn_id=buf.turn_id,
                channel=buf.channel,
                channel_user_id=masked_uid,
                status="failed",
            )
            return

        pending_stt_items = [
            it for it in items if it.original_modality == "voice" and it.text is None
        ]
        stt_updates: list[tuple[BurstItem, SttResult]] = []
        if pending_stt_items:
            stt_updates = list(
                await asyncio.gather(
                    *(self._transcribe_item(it, buf) for it in pending_stt_items)
                )
            )
            if self._metrics is not None:
                for _, res in stt_updates:
                    if res.status == "Success":
                        self._metrics.inc("stt_succeeded")
                    else:
                        self._metrics.inc("stt_failed")
            failed_results = [res for _, res in stt_updates if res.status != "Success"]
            if failed_results:
                first_err = failed_results[0]
                reason = first_err.error_code or first_err.status
                notice = await self._fail_burst(
                    buf,
                    reason=reason,
                    notice_category="voice_stt_error",
                    notice_config_key="notice_voice_stt_error",
                    config=config,
                )
                if (
                    self._alert_sink is not None
                    and first_err.status != "Needs Clarification"
                ):
                    await self._alert_sink.emit(
                        AlertPayload(
                            service="messaging-gateway",
                            severity="error",
                            category="stt_failed",
                            message=(
                                first_err.error_message
                                or f"STT failed: {first_err.status}"
                            ),
                            context={
                                "trace_id": buf.trace_id,
                                "turn_id": buf.turn_id,
                                "stt_status": first_err.status,
                                "channel_user_id": masked_uid,
                            },
                        )
                    )
                if notice is not None:
                    await self._send_notice_if_registered(
                        buf=buf,
                        masked_uid=masked_uid,
                        notice_category="voice_stt_error",
                        text=notice,
                    )
                logger.warning(
                    "burst_failed_stt",
                    trace_id=buf.trace_id,
                    turn_id=buf.turn_id,
                    channel=buf.channel,
                    channel_user_id=masked_uid,
                    stt_status=first_err.status,
                    status="failed",
                )
                return

        tx_now = self._clock()
        async with self._uow_factory() as uow:
            for item, res in stt_updates:
                transcript = res.transcript or ""
                item.text = transcript
                item.detected_language = res.detected_language
                item.audio_duration_sec = res.audio_duration_sec
                await uow.bursts.update_item_transcript(
                    item.id,
                    text=transcript,
                    detected_language=res.detected_language,
                    audio_duration_sec=res.audio_duration_sec,
                )

            event_id = generate_id("evt_")
            envelope = build_user_turn_received_envelope(
                event_id=event_id,
                burst=buf,
                items=items,
                occurred_at=tx_now,
            )
            await uow.outbox.enqueue(
                OutboxEvent(
                    event_id=event_id,
                    event_type="user.turn.received",
                    target_path="/v1/turns",
                    payload_json=envelope,
                    trace_id=buf.trace_id,
                    turn_id=buf.turn_id,
                    status=OutboxStatus.PENDING,
                    attempts=0,
                    run_at=tx_now,
                    created_at=tx_now,
                )
            )
            buf.status = BurstStatus.COMPLETED
            buf.locked_until = None
            buf.updated_at = tx_now
            await uow.bursts.update_buffer(buf)
            await uow.commit()

        if self._metrics is not None:
            self._metrics.inc("bursts_flushed")

        logger.info(
            "burst_flushed",
            trace_id=buf.trace_id,
            turn_id=buf.turn_id,
            channel=buf.channel,
            channel_user_id=masked_uid,
            item_count=len(items),
            voice_count=buf.voice_count,
            status="completed",
        )

    async def execute_once(self, *, batch_size: int = 5) -> int:
        """Claim due bursts and settle them (parallel STT + outbox enqueue)."""
        now = self._clock()
        lease_until = now + timedelta(seconds=_STT_LEASE_SEC)

        async with self._uow_factory() as uow:
            config = await load_merged_config(uow, self._config_provider)
            stuck_timeout_sec = int(config.get("stuck_voice_timeout_sec", 360))
            claimed = await uow.bursts.claim_due_bursts(
                now=now,
                stt_lease_until=lease_until,
                stuck_timeout_sec=stuck_timeout_sec,
                limit=batch_size,
            )
            await uow.commit()

        for buf, items in claimed:
            await self._process_burst(buf, items, now=now, config=config)

        return len(claimed)

    async def sweep_stuck_voice(self, *, batch_size: int = 10) -> int:
        """Fail transcribing bursts that exceeded stuck_voice_timeout_sec."""
        now = self._clock()
        notifications: list[tuple[BurstBuffer, str | None]] = []

        async with self._uow_factory() as uow:
            config = await load_merged_config(uow, self._config_provider)
            stuck_timeout_sec = int(config.get("stuck_voice_timeout_sec", 360))
            stuck = await uow.bursts.claim_stuck_transcribing_bursts(
                now=now,
                stuck_timeout_sec=stuck_timeout_sec,
                limit=batch_size,
            )
            for buf in stuck:
                notice, _ = await prepare_cooldown_notice(
                    uow,
                    channel=buf.channel,
                    user_id=buf.channel_user_id,
                    notice_category="voice_stt_error",
                    config_key="notice_voice_stt_error",
                    now=now,
                    config=config,
                )
                notifications.append((buf, notice))
            await uow.commit()

        for buf, notice in notifications:
            masked_uid = mask_channel_user_id(buf.channel_user_id)
            if self._alert_sink is not None:
                await self._alert_sink.emit(
                    AlertPayload(
                        service="messaging-gateway",
                        severity="warning",
                        category="stuck_voice_timeout",
                        message="Voice burst exceeded stuck_voice_timeout_sec",
                        context={
                            "trace_id": buf.trace_id,
                            "turn_id": buf.turn_id,
                            "channel_user_id": masked_uid,
                        },
                    )
                )
            if notice is not None:
                await self._send_notice_if_registered(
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

        return len(notifications)
