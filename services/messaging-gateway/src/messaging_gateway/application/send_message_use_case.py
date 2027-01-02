"""SendMessageUseCase — outbound delivery with idempotency, window, media relay."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

from shared.alerts import AlertPayload, AlertSink
from shared.errors import DomainError
from shared.ids import generate_id
from shared.logging import get_logger

from messaging_gateway.application.metrics import GatewayMetrics
from messaging_gateway.application.outbound_delivery import (
    build_outbound_envelope,
    dispatch_to_provider,
    metric_key_for_outbound_status,
    safe_emit_alert,
)
from messaging_gateway.domain.entities import (
    ChannelSessionState,
    OutboundMessage,
    ProviderSendResult,
)
from messaging_gateway.domain.messages import InteractivePayload
from messaging_gateway.domain.messages import (
    SendMessageCommand as DomainSendMessageCommand,
)
from messaging_gateway.domain.rules import mask_channel_user_id
from messaging_gateway.ports.clients import MediaStorageClient
from messaging_gateway.ports.providers import ChannelAdapter, ChannelAdapterRegistry
from messaging_gateway.ports.repositories import GatewayUnitOfWork

logger = get_logger("messaging_gateway.outbound")


@dataclass(slots=True)
class SendMessageCommand:
    channel: str
    channel_user_id: str
    message_type: str
    idempotency_key: str
    trace_id: str
    turn_id: str | None = None
    text: str | None = None
    media_id: str | None = None
    caption: str | None = None
    fallback_text: str | None = None
    interactive: InteractivePayload | None = None


@dataclass(slots=True)
class _PreparedSend:
    adapter: ChannelAdapter
    channel: str
    normalized_user_id: str
    masked_user_id: str
    domain_cmd: DomainSendMessageCommand


class SendMessageUseCase:
    """Delivers outbound messages enforcing D-024/D-025 & 24h window."""

    def __init__(
        self,
        uow_factory: Callable[[], GatewayUnitOfWork],
        adapter_registry: ChannelAdapterRegistry,
        media_storage_client: MediaStorageClient,
        alert_sink: AlertSink,
        metrics: GatewayMetrics,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._adapter_registry = adapter_registry
        self._media_storage_client = media_storage_client
        self._alert_sink = alert_sink
        self._metrics = metrics
        self._clock = clock or (lambda: datetime.now(UTC))

    async def execute(self, cmd: SendMessageCommand) -> dict[str, Any]:
        started = time.monotonic()
        prep = self._prepare_command(cmd)
        now = self._clock()
        message_id = generate_id("msg_")
        window_hours = prep.adapter.session_window_hours

        replay, is_blocked, window_open = await self._reserve_and_check_window(
            cmd, prep, message_id, now, window_hours
        )
        if replay is not None:
            return replay
        if is_blocked or not window_open:
            return await self._finish_blocked_or_closed(
                cmd, prep, message_id, is_blocked, window_hours, started
            )

        # External media relay & provider send happen outside any DB transaction.
        send_result, used_fallback = await dispatch_to_provider(
            adapter=prep.adapter,
            media_storage_client=self._media_storage_client,
            alert_sink=self._alert_sink,
            domain_cmd=prep.domain_cmd,
            trace_id=cmd.trace_id,
            normalized_user_id=prep.normalized_user_id,
        )
        error_code, error_message = self._error_for_send_status(send_result)
        envelope = await self._finish(
            cmd=cmd,
            prep=prep,
            message_id=message_id,
            status=send_result.status,
            provider_message_id=send_result.provider_message_id,
            used_text_fallback=used_fallback,
            failure_reason=send_result.failure_reason,
            error_code=error_code,
            error_message=error_message,
            started=started,
        )
        if send_result.status == "Uncertain":
            await self._emit_uncertain_alert(cmd, prep, message_id, send_result)
        return envelope

    def _prepare_command(self, cmd: SendMessageCommand) -> _PreparedSend:
        adapter = self._adapter_registry.get(cmd.channel)
        channel = adapter.channel_name
        normalized_user_id = adapter.normalize_user_id(cmd.channel_user_id)
        masked_user_id = mask_channel_user_id(normalized_user_id)
        domain_cmd = DomainSendMessageCommand(
            channel=channel,
            channel_user_id=normalized_user_id,
            message_type=cast(
                Literal["text", "voice", "image", "interactive"],
                cmd.message_type,
            ),
            turn_id=cmd.turn_id,
            text=cmd.text,
            media_id=cmd.media_id,
            caption=cmd.caption,
            fallback_text=cmd.fallback_text,
            interactive=cmd.interactive,
        )
        adapter.validate_outbound(domain_cmd)
        return _PreparedSend(
            adapter, channel, normalized_user_id, masked_user_id, domain_cmd
        )

    async def _reserve_and_check_window(
        self,
        cmd: SendMessageCommand,
        prep: _PreparedSend,
        message_id: str,
        now: datetime,
        window_hours: int | None,
    ) -> tuple[dict[str, Any] | None, bool, bool]:
        is_blocked = False
        window_open = window_hours is None
        # Short transaction 1: reserve-first idempotency + blocklist + window check.
        async with self._uow_factory() as uow:
            reserved = await uow.outbound.try_reserve_pending(
                OutboundMessage(
                    message_id=message_id,
                    idempotency_key=cmd.idempotency_key,
                    turn_id=cmd.turn_id,
                    channel=prep.channel,
                    channel_user_id=prep.normalized_user_id,
                    message_type=cmd.message_type,
                    media_id=cmd.media_id,
                    status="Pending",
                    trace_id=cmd.trace_id,
                    created_at=now,
                    updated_at=now,
                )
            )
            if not reserved:
                return await self._replay_or_conflict(uow, cmd.idempotency_key)

            is_blocked = await uow.blocklist.exists(prep.normalized_user_id)
            if not is_blocked and window_hours is not None:
                session = await uow.sessions.get(prep.channel, prep.normalized_user_id)
                if session is not None and session.last_inbound_at is not None:
                    window_expires_at = session.last_inbound_at + timedelta(
                        hours=window_hours
                    )
                    window_open = now < window_expires_at
            await uow.commit()
        return None, is_blocked, window_open

    @staticmethod
    async def _replay_or_conflict(
        uow: GatewayUnitOfWork, idempotency_key: str
    ) -> tuple[dict[str, Any], bool, bool]:
        existing = await uow.outbound.get_by_idempotency_key(idempotency_key)
        await uow.commit()
        if existing is None or existing.status == "Pending":
            raise DomainError(
                http_status=409,
                domain_status="Conflict",
                message="A request with this idempotency key is already in flight",
                code="IDEMPOTENCY_CONFLICT",
            )
        if existing.response_json is not None:
            return existing.response_json, False, False
        envelope = build_outbound_envelope(
            status=existing.status,
            trace_id=existing.trace_id,
            message_id=existing.message_id,
            used_text_fallback=existing.used_text_fallback,
            provider_message_id=existing.provider_message_id,
            error_code=existing.failure_reason,
            error_message=existing.failure_reason,
        )
        return envelope, False, False

    async def _finish_blocked_or_closed(
        self,
        cmd: SendMessageCommand,
        prep: _PreparedSend,
        message_id: str,
        is_blocked: bool,
        window_hours: int | None,
        started: float,
    ) -> dict[str, Any]:
        if is_blocked:
            status, reason, message = "Failed", "Blocked", "Recipient is blocked"
        else:
            status = reason = "Window Closed"
            message = f"{window_hours}-hour customer service window is closed"
        return await self._finish(
            cmd=cmd,
            prep=prep,
            message_id=message_id,
            status=status,
            provider_message_id=None,
            used_text_fallback=False,
            failure_reason=reason,
            error_code=reason,
            error_message=message,
            started=started,
        )

    @staticmethod
    def _error_for_send_status(
        send_result: ProviderSendResult,
    ) -> tuple[str | None, str | None]:
        if send_result.status == "Failed":
            reason = send_result.failure_reason
            return reason or "Send Failed", reason or "Provider rejected message"
        if send_result.status == "Uncertain":
            return "Uncertain", send_result.failure_reason or "Send outcome unknown"
        return None, None

    async def _emit_uncertain_alert(
        self,
        cmd: SendMessageCommand,
        prep: _PreparedSend,
        message_id: str,
        send_result: ProviderSendResult,
    ) -> None:
        await safe_emit_alert(
            self._alert_sink,
            AlertPayload(
                service="messaging-gateway",
                severity="critical",
                category="outbound_send_uncertain",
                message=(
                    "Outbound message send outcome uncertain; "
                    "no automatic retry performed"
                ),
                context={
                    "trace_id": cmd.trace_id,
                    "turn_id": cmd.turn_id,
                    "message_id": message_id,
                    "channel": prep.channel,
                    "channel_user_id": prep.masked_user_id,
                    "failure_reason": send_result.failure_reason,
                },
            ),
        )

    async def _finish(
        self,
        *,
        cmd: SendMessageCommand,
        prep: _PreparedSend,
        message_id: str,
        status: str,
        provider_message_id: str | None,
        used_text_fallback: bool,
        failure_reason: str | None,
        error_code: str | None,
        error_message: str | None,
        started: float,
    ) -> dict[str, Any]:
        envelope = build_outbound_envelope(
            status=status,
            trace_id=cmd.trace_id,
            message_id=message_id,
            used_text_fallback=used_text_fallback,
            provider_message_id=provider_message_id,
            error_code=error_code,
            error_message=error_message,
        )
        await self._settle(
            message_id=message_id,
            channel=prep.channel,
            channel_user_id=prep.normalized_user_id,
            status=status,
            provider_message_id=provider_message_id,
            used_text_fallback=used_text_fallback,
            failure_reason=failure_reason,
            response_json=envelope,
        )
        self._metrics.inc(metric_key_for_outbound_status(status))
        self._log_outcome(cmd, prep, message_id, status, started)
        return envelope

    async def _settle(
        self,
        *,
        message_id: str,
        channel: str,
        channel_user_id: str,
        status: str,
        provider_message_id: str | None,
        used_text_fallback: bool,
        failure_reason: str | None,
        response_json: dict[str, Any],
    ) -> None:
        now = self._clock()
        async with self._uow_factory() as uow:
            await uow.outbound.update_outcome(
                message_id,
                status=status,
                provider_message_id=provider_message_id,
                used_text_fallback=used_text_fallback,
                failure_reason=failure_reason,
                response_json=response_json,
                updated_at=now,
            )
            if status == "Accepted":
                existing_session = await uow.sessions.get(channel, channel_user_id)
                if existing_session is not None:
                    await uow.sessions.upsert(
                        ChannelSessionState(
                            channel=channel,
                            channel_user_id=channel_user_id,
                            last_inbound_at=existing_session.last_inbound_at,
                            last_activity_at=now,
                            last_inbound_provider_msg_id=(
                                existing_session.last_inbound_provider_msg_id
                            ),
                            updated_at=now,
                        )
                    )
            await uow.commit()

    def _log_outcome(
        self,
        cmd: SendMessageCommand,
        prep: _PreparedSend,
        message_id: str,
        status: str,
        started: float,
    ) -> None:
        latency_ms = int((time.monotonic() - started) * 1000)
        logger.info(
            "outbound_message_processed",
            trace_id=cmd.trace_id,
            turn_id=cmd.turn_id,
            message_id=message_id,
            channel=prep.channel,
            channel_user_id=prep.masked_user_id,
            message_type=cmd.message_type,
            status=status,
            latency_ms=latency_ms,
        )
