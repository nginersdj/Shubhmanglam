"""SendMessageUseCase — outbound delivery with idempotency, window, media relay."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.errors import DomainError
from shared.ids import generate_id
from shared.logging import get_logger

from messaging_gateway.application.metrics import GatewayMetrics
from messaging_gateway.domain.entities import (
    ChannelSessionState,
    OutboundMessage,
    ProviderSendResult,
)
from messaging_gateway.domain.rules import (
    WHATSAPP_WINDOW_HOURS,
    mask_channel_user_id,
    normalize_channel_user_id,
    validate_outbound_message_limits,
)
from messaging_gateway.ports.clients import MediaStorageClient
from messaging_gateway.ports.providers import ChannelAdapter
from messaging_gateway.ports.repositories import GatewayUnitOfWork

logger = get_logger("messaging_gateway.outbound")

_ALERTING_MEDIA_STATUSES = frozenset({"Service Disabled", "Storage Unavailable"})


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
    interactive: dict[str, Any] | None = None


def _build_envelope(
    *,
    status: str,
    trace_id: str,
    message_id: str,
    used_text_fallback: bool,
    provider_message_id: str | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] | None = None
    if error_code is not None:
        error = {"code": error_code, "message": error_message or error_code}
    return {
        "schema_version": "1.0",
        "status": status,
        "data": {
            "message_id": message_id,
            "provider_message_id": provider_message_id,
            "used_text_fallback": used_text_fallback,
        },
        "error": error,
        "trace_id": trace_id,
    }


def _metric_key_for_status(status: str) -> str:
    if status == "Accepted":
        return "outbound_accepted"
    if status == "Window Closed":
        return "outbound_window_closed"
    if status == "Uncertain":
        return "outbound_uncertain"
    return "outbound_failed"


class SendMessageUseCase:
    """Delivers outbound messages enforcing D-024/D-025 & 24h window."""

    def __init__(
        self,
        uow_factory: Callable[[], GatewayUnitOfWork],
        channel_adapter: ChannelAdapter,
        media_storage_client: MediaStorageClient,
        alert_sink: AlertSink,
        metrics: GatewayMetrics,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._channel_adapter = channel_adapter
        self._media_storage_client = media_storage_client
        self._alert_sink = alert_sink
        self._metrics = metrics
        self._clock = clock or (lambda: datetime.now(UTC))

    async def execute(self, cmd: SendMessageCommand) -> dict[str, Any]:
        started = time.monotonic()
        normalized_user_id = normalize_channel_user_id(cmd.channel, cmd.channel_user_id)
        masked_user_id = mask_channel_user_id(normalized_user_id)
        validate_outbound_message_limits(
            message_type=cmd.message_type,
            text=cmd.text,
            media_id=cmd.media_id,
            caption=cmd.caption,
            fallback_text=cmd.fallback_text,
            interactive=cmd.interactive,
        )

        now = self._clock()
        message_id = generate_id("msg_")
        is_blocked = False
        window_open = False

        # Short transaction 1: reserve-first idempotency + blocklist + 24h window check.
        async with self._uow_factory() as uow:
            reserved = await uow.outbound.try_reserve_pending(
                OutboundMessage(
                    message_id=message_id,
                    idempotency_key=cmd.idempotency_key,
                    turn_id=cmd.turn_id,
                    channel=cmd.channel,
                    channel_user_id=normalized_user_id,
                    message_type=cmd.message_type,
                    media_id=cmd.media_id,
                    status="Pending",
                    trace_id=cmd.trace_id,
                    created_at=now,
                    updated_at=now,
                )
            )
            if not reserved:
                existing = await uow.outbound.get_by_idempotency_key(
                    cmd.idempotency_key
                )
                await uow.commit()
                if existing is None or existing.status == "Pending":
                    raise DomainError(
                        http_status=409,
                        domain_status="Conflict",
                        message=(
                            "A request with this idempotency key is already in flight"
                        ),
                        code="IDEMPOTENCY_CONFLICT",
                    )
                if existing.response_json is not None:
                    return existing.response_json
                return _build_envelope(
                    status=existing.status,
                    trace_id=existing.trace_id,
                    message_id=existing.message_id,
                    used_text_fallback=existing.used_text_fallback,
                    provider_message_id=existing.provider_message_id,
                    error_code=existing.failure_reason,
                    error_message=existing.failure_reason,
                )

            is_blocked = await uow.blocklist.exists(normalized_user_id)
            if not is_blocked:
                session = await uow.sessions.get(cmd.channel, normalized_user_id)
                if session is not None and session.last_inbound_at is not None:
                    window_expires_at = session.last_inbound_at + timedelta(
                        hours=WHATSAPP_WINDOW_HOURS
                    )
                    window_open = now < window_expires_at
            await uow.commit()

        if is_blocked:
            return await self._finish(
                cmd=cmd,
                message_id=message_id,
                normalized_user_id=normalized_user_id,
                masked_user_id=masked_user_id,
                status="Failed",
                provider_message_id=None,
                used_text_fallback=False,
                failure_reason="Blocked",
                error_code="Blocked",
                error_message="Recipient is blocked",
                started=started,
            )

        if not window_open:
            return await self._finish(
                cmd=cmd,
                message_id=message_id,
                normalized_user_id=normalized_user_id,
                masked_user_id=masked_user_id,
                status="Window Closed",
                provider_message_id=None,
                used_text_fallback=False,
                failure_reason="Window Closed",
                error_code="Window Closed",
                error_message="24-hour customer service window is closed",
                started=started,
            )

        # External media relay & provider send happen outside any DB transaction.
        send_result, used_fallback = await self._dispatch_to_provider(
            cmd=cmd,
            normalized_user_id=normalized_user_id,
        )

        final_status = send_result.status
        error_code: str | None = None
        error_message: str | None = None
        if final_status == "Failed":
            error_code = send_result.failure_reason or "Send Failed"
            error_message = send_result.failure_reason or "Provider rejected message"
        elif final_status == "Uncertain":
            error_code = "Uncertain"
            error_message = send_result.failure_reason or "Send outcome unknown"

        envelope = await self._finish(
            cmd=cmd,
            message_id=message_id,
            normalized_user_id=normalized_user_id,
            masked_user_id=masked_user_id,
            status=final_status,
            provider_message_id=send_result.provider_message_id,
            used_text_fallback=used_fallback,
            failure_reason=send_result.failure_reason,
            error_code=error_code,
            error_message=error_message,
            started=started,
        )

        if final_status == "Uncertain":
            await self._safe_emit_alert(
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
                        "channel": cmd.channel,
                        "channel_user_id": masked_user_id,
                        "failure_reason": send_result.failure_reason,
                    },
                )
            )
        return envelope

    async def _finish(
        self,
        *,
        cmd: SendMessageCommand,
        message_id: str,
        normalized_user_id: str,
        masked_user_id: str,
        status: str,
        provider_message_id: str | None,
        used_text_fallback: bool,
        failure_reason: str | None,
        error_code: str | None,
        error_message: str | None,
        started: float,
    ) -> dict[str, Any]:
        envelope = _build_envelope(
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
            channel=cmd.channel,
            channel_user_id=normalized_user_id,
            status=status,
            provider_message_id=provider_message_id,
            used_text_fallback=used_text_fallback,
            failure_reason=failure_reason,
            response_json=envelope,
        )
        self._metrics.inc(_metric_key_for_status(status))
        self._log_outcome(
            cmd=cmd,
            message_id=message_id,
            masked_user_id=masked_user_id,
            status=status,
            started=started,
        )
        return envelope

    async def _safe_emit_alert(self, payload: AlertPayload) -> None:
        try:
            await self._alert_sink.emit(payload)
        except Exception as exc:
            logger.warning(
                "alert_emit_failed",
                category=payload.category,
                error_type=type(exc).__name__,
            )

    async def _dispatch_to_provider(
        self,
        *,
        cmd: SendMessageCommand,
        normalized_user_id: str,
    ) -> tuple[ProviderSendResult, bool]:
        msg_type = cmd.message_type.strip().lower()
        if msg_type == "text":
            res = await self._safe_send_text(normalized_user_id, cmd.text or "")
            return res, False

        if msg_type == "interactive":
            res = await self._safe_send_interactive(
                normalized_user_id, cmd.interactive or {}
            )
            return res, False

        if msg_type == "voice":
            return await self._fetch_and_send_media(
                cmd=cmd,
                normalized_user_id=normalized_user_id,
                default_mime_type="audio/ogg",
                fallback_text=cmd.fallback_text,
                sender=lambda data, mime: self._channel_adapter.send_voice(
                    normalized_user_id, data, mime
                ),
            )

        return await self._fetch_and_send_media(
            cmd=cmd,
            normalized_user_id=normalized_user_id,
            default_mime_type="image/png",
            fallback_text=None,
            sender=lambda data, mime: self._channel_adapter.send_image(
                normalized_user_id, data, mime, cmd.caption
            ),
        )

    async def _fetch_and_send_media(
        self,
        *,
        cmd: SendMessageCommand,
        normalized_user_id: str,
        default_mime_type: str,
        fallback_text: str | None,
        sender: Callable[[bytes, str], Awaitable[ProviderSendResult]],
    ) -> tuple[ProviderSendResult, bool]:
        assert cmd.media_id is not None
        temp = await self._media_storage_client.get_temp_link(
            media_id=cmd.media_id, trace_id=cmd.trace_id
        )
        if temp.status != "Success" or not temp.download_url:
            if temp.status in _ALERTING_MEDIA_STATUSES:
                await self._safe_emit_alert(
                    AlertPayload(
                        service="messaging-gateway",
                        severity="error",
                        category="media_storage_outbound_error",
                        message=f"media-storage temp-link failed: {temp.status}",
                        context={
                            "trace_id": cmd.trace_id,
                            "media_id": cmd.media_id,
                            "status": temp.status,
                        },
                    )
                )
            if fallback_text:
                res = await self._safe_send_text(normalized_user_id, fallback_text)
                return res, res.status == "Accepted"
            return (
                ProviderSendResult(
                    status="Failed",
                    failure_reason=temp.error_code or temp.status,
                ),
                False,
            )

        dl = await self._media_storage_client.download_temp_bytes(
            download_url=temp.download_url, trace_id=cmd.trace_id
        )
        if not dl.ok or dl.data is None:
            await self._safe_emit_alert(
                AlertPayload(
                    service="messaging-gateway",
                    severity="error",
                    category="media_storage_outbound_error",
                    message="media-storage outbound download failed",
                    context={
                        "trace_id": cmd.trace_id,
                        "media_id": cmd.media_id,
                        "error": dl.error_message,
                    },
                )
            )
            if fallback_text:
                res = await self._safe_send_text(normalized_user_id, fallback_text)
                return res, res.status == "Accepted"
            return (
                ProviderSendResult(
                    status="Failed",
                    failure_reason=dl.error_code or "Storage Unavailable",
                ),
                False,
            )

        media_bytes = dl.data
        mime_type = dl.content_type or default_mime_type
        dl.data = None
        try:
            res = await sender(media_bytes, mime_type)
        except Exception as exc:
            res = ProviderSendResult(
                status="Uncertain",
                failure_reason=f"transport_error:{type(exc).__name__}",
            )
        finally:
            del media_bytes

        if res.status == "Failed" and fallback_text:
            fb_res = await self._safe_send_text(normalized_user_id, fallback_text)
            return fb_res, fb_res.status == "Accepted"
        return res, False

    async def _safe_send_text(
        self, channel_user_id: str, text: str
    ) -> ProviderSendResult:
        try:
            return await self._channel_adapter.send_text(channel_user_id, text)
        except Exception as exc:
            return ProviderSendResult(
                status="Uncertain",
                failure_reason=f"transport_error:{type(exc).__name__}",
            )

    async def _safe_send_interactive(
        self, channel_user_id: str, interactive: dict[str, Any]
    ) -> ProviderSendResult:
        try:
            return await self._channel_adapter.send_interactive(
                channel_user_id, interactive
            )
        except Exception as exc:
            return ProviderSendResult(
                status="Uncertain",
                failure_reason=f"transport_error:{type(exc).__name__}",
            )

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
        *,
        cmd: SendMessageCommand,
        message_id: str,
        masked_user_id: str,
        status: str,
        started: float,
    ) -> None:
        latency_ms = int((time.monotonic() - started) * 1000)
        logger.info(
            "outbound_message_processed",
            trace_id=cmd.trace_id,
            turn_id=cmd.turn_id,
            message_id=message_id,
            channel=cmd.channel,
            channel_user_id=masked_user_id,
            message_type=cmd.message_type,
            status=status,
            latency_ms=latency_ms,
        )
