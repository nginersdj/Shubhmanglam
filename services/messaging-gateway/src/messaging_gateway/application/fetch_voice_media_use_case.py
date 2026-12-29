"""FetchVoiceMediaUseCase — async pending-voice relay to media-storage."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.logging import bind_log_context, get_logger

from messaging_gateway.application._helpers import (
    load_merged_config,
    prepare_cooldown_notice,
    send_notice_best_effort,
)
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
        now = self._clock()
        lease_until = now + timedelta(seconds=_FETCH_LEASE_SEC)

        async with self._uow_factory() as uow:
            config = await load_merged_config(uow, self._config_provider)
            claimed = await uow.bursts.claim_pending_voice_items(
                now=now, lease_until=lease_until, limit=batch_size
            )
            item_contexts: list[tuple[Any, Any]] = []
            for item in claimed:
                buf, _ = await uow.bursts.get_buffer_with_items(item.burst_id)
                item_contexts.append((item, buf))
            await uow.commit()

        for item, buf in item_contexts:
            trace_id = buf.trace_id if buf is not None else "trc_unknown"
            turn_id = buf.turn_id if buf is not None else None
            channel: str | None = buf.channel if buf is not None else None
            user_id = buf.channel_user_id if buf is not None else ""
            masked_uid = mask_channel_user_id(user_id) if user_id else "****"
            bind_log_context(trace_id=trace_id, turn_id=turn_id)

            error_code: str | None = None
            error_message: str | None = None
            retryable: bool | None = None
            media_id: str | None = None
            adapter: ChannelAdapter | None = None
            if channel is None:
                error_code = "Storage Unavailable"
                error_message = "missing_burst_buffer"
            elif not item.provider_media_id:
                error_code = "Storage Unavailable"
                error_message = "missing_provider_media_id"
                adapter = _resolve_adapter_or_none(self._adapter_registry, channel)
            else:
                adapter = _resolve_adapter_or_none(self._adapter_registry, channel)
                if adapter is None:
                    error_code = "UNKNOWN_CHANNEL"
                    error_message = f"unregistered_channel:{channel}"
                    retryable = False
                else:
                    try:
                        resolved = await adapter.resolve_media_download(
                            item.provider_media_id
                        )
                        if not resolved.ok or resolved.source is None:
                            error_code = resolved.error_code or "Storage Unavailable"
                            error_message = (
                                f"resolve_failed:{resolved.error_code or 'unknown'}"
                            )
                            retryable = resolved.retryable
                        else:
                            source = resolved.source
                            res = await self._media_storage_client.store_media_from_url(
                                category="user_voice_notes",
                                source_url=source.source_url,
                                source_auth_header=source.auth_header,
                                file_type=source.mime_type,
                                idempotency_key=(
                                    f"{channel}-voice:{item.provider_message_id}"
                                ),
                                trace_id=trace_id,
                            )
                            if res.status == "Success" and res.media_id:
                                media_id = res.media_id
                            else:
                                error_code = res.error_code or res.status
                                error_message = res.error_message
                    except Exception as exc:
                        error_code = "Storage Unavailable"
                        error_message = f"fetch_error:{type(exc).__name__}"

            notice_to_send: str | None = None
            tx_now = self._clock()
            async with self._uow_factory() as uow:
                if media_id is not None:
                    await uow.bursts.update_item_media_fetch(
                        item.id,
                        status="stored",
                        audio_media_id=media_id,
                        fetch_locked_until=None,
                    )
                    await uow.commit()
                    logger.info(
                        "voice_media_stored",
                        trace_id=trace_id,
                        turn_id=turn_id,
                        channel=channel,
                        channel_user_id=masked_uid,
                        media_id=media_id,
                        status="stored",
                    )
                else:
                    await uow.bursts.update_item_media_fetch(
                        item.id,
                        status="failed",
                        audio_media_id=None,
                        fetch_locked_until=None,
                    )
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
                    logger.warning(
                        "voice_media_store_failed",
                        trace_id=trace_id,
                        turn_id=turn_id,
                        channel=channel,
                        channel_user_id=masked_uid,
                        error_code=error_code,
                        retryable=retryable,
                        status="failed",
                    )

            if media_id is None:
                if self._alert_sink is not None:
                    await self._alert_sink.emit(
                        AlertPayload(
                            service="messaging-gateway",
                            severity="error",
                            category="media_storage_inbound_error",
                            message=(
                                error_message
                                or f"Inbound voice store failed: {error_code}"
                            ),
                            context={
                                "trace_id": trace_id,
                                "turn_id": turn_id,
                                "error_code": error_code,
                                "retryable": retryable,
                                "channel_user_id": masked_uid,
                            },
                        )
                    )
                if (
                    notice_to_send is not None
                    and user_id
                    and channel is not None
                    and adapter is not None
                ):
                    await send_notice_best_effort(
                        adapter,
                        channel=channel,
                        user_id=user_id,
                        masked_user_id=masked_uid,
                        notice_category="voice_store_error",
                        text=notice_to_send,
                        trace_id=trace_id,
                        turn_id=turn_id,
                    )

        return len(claimed)
