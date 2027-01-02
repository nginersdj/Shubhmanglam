"""FetchVoiceMediaUseCase — async pending-voice relay to media-storage."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.logging import bind_log_context, get_logger

from messaging_gateway.application._helpers import (
    load_merged_config,
    prepare_cooldown_notice,
    send_notice_best_effort,
)
from messaging_gateway.domain.entities import BurstBuffer, BurstItem
from messaging_gateway.domain.errors import UnknownChannelError
from messaging_gateway.domain.rules import mask_channel_user_id
from messaging_gateway.domain.state_machine import BurstStatus
from messaging_gateway.ports.clients import MediaStorageClient
from messaging_gateway.ports.providers import ChannelAdapter, ChannelAdapterRegistry
from messaging_gateway.ports.repositories import WorkerGatewayUnitOfWork

logger = get_logger("messaging_gateway.fetch_voice")

_FETCH_LEASE_SEC = 45


def _resolve_adapter_or_none(
    registry: ChannelAdapterRegistry, channel: str
) -> ChannelAdapter | None:
    try:
        return registry.get(channel)
    except UnknownChannelError:
        logger.warning(
            "voice_media_unknown_channel",
            channel=channel,
            status="skipped_notice",
        )
        return None


@dataclass(slots=True)
class _VoiceFetchOutcome:
    """Outcome of resolving and relaying a claimed voice item to media-storage."""

    error_code: str | None = None
    error_message: str | None = None
    retryable: bool | None = None
    media_id: str | None = None
    adapter: ChannelAdapter | None = None


class FetchVoiceMediaUseCase:
    """Claims pending voice burst items and relays them to media-storage."""

    def __init__(
        self,
        uow_factory: Callable[[], WorkerGatewayUnitOfWork],
        adapter_registry: ChannelAdapterRegistry,
        media_storage_client: MediaStorageClient,
        alert_sink: AlertSink | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
        config_provider: Callable[[], Awaitable[dict[str, Any]]] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._adapter_registry = adapter_registry
        self._media_storage_client = media_storage_client
        self._alert_sink = alert_sink
        self._clock = clock or (lambda: datetime.now(UTC))
        self._config_provider = config_provider

    async def execute_once(self, *, batch_size: int = 5) -> int:
        """Claim up to batch_size pending voice items and persist to media-storage."""
        config, item_contexts = await self._claim_item_contexts(batch_size=batch_size)
        for item, buf in item_contexts:
            await self._process_claimed_item(item, buf, config)
        return len(item_contexts)

    async def _claim_item_contexts(
        self, *, batch_size: int
    ) -> tuple[dict[str, Any], list[tuple[BurstItem, BurstBuffer | None]]]:
        now = self._clock()
        lease_until = now + timedelta(seconds=_FETCH_LEASE_SEC)
        async with self._uow_factory() as uow:
            config = await load_merged_config(uow, self._config_provider)
            claimed = await uow.bursts.claim_pending_voice_items(
                now=now, lease_until=lease_until, limit=batch_size
            )
            item_contexts: list[tuple[BurstItem, BurstBuffer | None]] = []
            for item in claimed:
                buf, _ = await uow.bursts.get_buffer_with_items(item.burst_id)
                item_contexts.append((item, buf))
            await uow.commit()
        return config, item_contexts

    async def _process_claimed_item(
        self,
        item: BurstItem,
        buf: BurstBuffer | None,
        config: dict[str, Any],
    ) -> None:
        trace_id = buf.trace_id if buf is not None else "trc_unknown"
        turn_id = buf.turn_id if buf is not None else None
        channel: str | None = buf.channel if buf is not None else None
        user_id = buf.channel_user_id if buf is not None else ""
        masked_uid = mask_channel_user_id(user_id) if user_id else "****"
        bind_log_context(trace_id=trace_id, turn_id=turn_id)

        log_fields: dict[str, Any] = {
            "trace_id": trace_id,
            "turn_id": turn_id,
            "channel": channel,
            "channel_user_id": masked_uid,
        }
        outcome = await self._fetch_item_media(item, channel=channel, trace_id=trace_id)
        notice_to_send = await self._persist_fetch_outcome(item, outcome, config)
        if outcome.media_id is not None:
            logger.info(
                "voice_media_stored",
                **log_fields,
                media_id=outcome.media_id,
                status="stored",
            )
            return

        logger.warning(
            "voice_media_store_failed",
            **log_fields,
            error_code=outcome.error_code,
            retryable=outcome.retryable,
            status="failed",
        )
        await self._notify_fetch_failure(
            outcome,
            notice_to_send=notice_to_send,
            channel=channel,
            user_id=user_id,
            masked_uid=masked_uid,
            trace_id=trace_id,
            turn_id=turn_id,
        )

    async def _fetch_item_media(
        self, item: BurstItem, *, channel: str | None, trace_id: str
    ) -> _VoiceFetchOutcome:
        if channel is None:
            return _VoiceFetchOutcome("Storage Unavailable", "missing_burst_buffer")
        adapter = _resolve_adapter_or_none(self._adapter_registry, channel)
        if not item.provider_media_id:
            return _VoiceFetchOutcome(
                "Storage Unavailable", "missing_provider_media_id", adapter=adapter
            )
        if adapter is None:
            return _VoiceFetchOutcome(
                "UNKNOWN_CHANNEL", f"unregistered_channel:{channel}", retryable=False
            )
        try:
            resolved = await adapter.resolve_media_download(item.provider_media_id)
            if not resolved.ok or resolved.source is None:
                err = resolved.error_code
                return _VoiceFetchOutcome(
                    err or "Storage Unavailable",
                    f"resolve_failed:{err or 'unknown'}",
                    retryable=resolved.retryable,
                    adapter=adapter,
                )
            src = resolved.source
            res = await self._media_storage_client.store_media_from_url(
                category="user_voice_notes",
                source_url=src.source_url,
                source_auth_header=src.auth_header,
                file_type=src.mime_type,
                idempotency_key=f"{channel}-voice:{item.provider_message_id}",
                trace_id=trace_id,
            )
            if res.status == "Success" and res.media_id:
                return _VoiceFetchOutcome(media_id=res.media_id, adapter=adapter)
            return _VoiceFetchOutcome(
                res.error_code or res.status, res.error_message, adapter=adapter
            )
        except Exception as exc:
            return _VoiceFetchOutcome(
                "Storage Unavailable",
                f"fetch_error:{type(exc).__name__}",
                adapter=adapter,
            )

    async def _persist_fetch_outcome(
        self,
        item: BurstItem,
        outcome: _VoiceFetchOutcome,
        config: dict[str, Any],
    ) -> str | None:
        notice_to_send: str | None = None
        tx_now = self._clock()
        stored = outcome.media_id is not None
        async with self._uow_factory() as uow:
            await uow.bursts.update_item_media_fetch(
                item.id,
                status="stored" if stored else "failed",
                audio_media_id=outcome.media_id,
                fetch_locked_until=None,
            )
            if not stored:
                # Re-read the buffer in Tx 2 to avoid overwriting concurrent items.
                fresh_buf, _ = await uow.bursts.get_buffer_with_items(item.burst_id)
                if fresh_buf is not None:
                    fresh_buf.status = BurstStatus.FAILED
                    fresh_buf.failure_reason = "voice_store_error"
                    fresh_buf.locked_until = None
                    fresh_buf.updated_at = tx_now
                    await uow.bursts.update_buffer(fresh_buf)
                    notice_to_send, _ = await prepare_cooldown_notice(
                        uow,
                        channel=fresh_buf.channel,
                        user_id=fresh_buf.channel_user_id,
                        notice_category="voice_store_error",
                        config_key="notice_voice_store_error",
                        now=tx_now,
                        config=config,
                    )
            await uow.commit()
        return notice_to_send

    async def _notify_fetch_failure(
        self,
        outcome: _VoiceFetchOutcome,
        *,
        notice_to_send: str | None,
        channel: str | None,
        user_id: str,
        masked_uid: str,
        trace_id: str,
        turn_id: str | None,
    ) -> None:
        if self._alert_sink is not None:
            await self._alert_sink.emit(
                AlertPayload(
                    service="messaging-gateway",
                    severity="error",
                    category="media_storage_inbound_error",
                    message=(
                        outcome.error_message
                        or f"Inbound voice store failed: {outcome.error_code}"
                    ),
                    context={
                        "trace_id": trace_id,
                        "turn_id": turn_id,
                        "error_code": outcome.error_code,
                        "retryable": outcome.retryable,
                        "channel_user_id": masked_uid,
                    },
                )
            )
        if (
            notice_to_send is not None
            and user_id
            and channel is not None
            and outcome.adapter is not None
        ):
            await send_notice_best_effort(
                outcome.adapter,
                channel=channel,
                user_id=user_id,
                masked_user_id=masked_uid,
                notice_category="voice_store_error",
                text=notice_to_send,
                trace_id=trace_id,
                turn_id=turn_id,
            )
