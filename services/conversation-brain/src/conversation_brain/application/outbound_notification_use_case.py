"""Background drain worker use case for atomic outbound_notifications."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.logging import get_logger

from conversation_brain.domain.copy import MessageKey, render_reply
from conversation_brain.domain.entities import OutboundNotification
from conversation_brain.domain.state_machine import (
    OutboundNotificationStatus,
    compute_backoff_seconds,
)
from conversation_brain.ports.clients import MessagingGatewayClient
from conversation_brain.ports.repositories import BrainUnitOfWork

logger = get_logger("conversation_brain.application.outbound_notification")

_DEFAULT_LEASE_SECONDS = 60
_DEFAULT_MAX_ATTEMPTS = 10
_BASE_BACKOFF_SECONDS = 5
_MAX_BACKOFF_SECONDS = 300
_DIGIT_RUN_RE = re.compile(r"\b\d{8,15}\b")
_TERMINAL_UNREACHABLE_STATUSES = frozenset({"Window Closed", "Blocked", "Disallowed"})
_TERMINAL_UNREACHABLE_ERROR_CODES = frozenset({"Blocked", "Disallowed"})


def _sanitize_error(raw: str, *, channel_user_id: str) -> str:
    sanitized = raw
    if channel_user_id:
        sanitized = sanitized.replace(channel_user_id, "[redacted]")
    sanitized = _DIGIT_RUN_RE.sub("[redacted]", sanitized)
    return sanitized[:500]


def _backoff_seconds(attempts: int) -> int:
    return compute_backoff_seconds(
        attempts,
        base_seconds=_BASE_BACKOFF_SECONDS,
        max_seconds=_MAX_BACKOFF_SECONDS,
    )


def _render_notification_text(
    notification: OutboundNotification,
    *,
    language: str = "hinglish",
) -> str:
    payload: dict[str, Any] = notification.payload_json or {}
    if notification.notification_type == "payment_confirmed":
        return render_reply(
            MessageKey.PAYMENTS_CONFIRMED,
            lang=language,
            credits_granted=int(payload.get("credits_granted", 0)),
            new_available_balance=int(payload.get("new_available_balance", 0)),
        ).text
    if notification.notification_type == "credits_released":
        reason = str(payload.get("release_reason") or "")
        key = (
            MessageKey.PAYMENTS_CREDITS_RELEASED_REFUND
            if reason == "admin_refund"
            else MessageKey.PAYMENTS_CREDITS_RELEASED_AUTO
        )
        return render_reply(
            key,
            lang=language,
            credits_released=int(payload.get("credits_released", 0)),
            new_available_balance=int(payload.get("new_available_balance", 0)),
        ).text
    return str(payload.get("text") or "")


class OutboundNotificationUseCase:
    """Drains pending outbound_notifications rows with SKIP LOCKED leases."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], BrainUnitOfWork],
        gateway_client: MessagingGatewayClient,
        alert_sink: AlertSink,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        lease_seconds: int = _DEFAULT_LEASE_SECONDS,
        max_attempts: int = _DEFAULT_MAX_ATTEMPTS,
    ) -> None:
        self._uow_factory = uow_factory
        self._gateway_client = gateway_client
        self._alert_sink = alert_sink
        self._clock = clock
        self._lease_seconds = lease_seconds
        self._max_attempts = max_attempts

    async def run_due(self, *, limit: int = 20) -> int:
        now = self._clock()
        async with self._uow_factory() as uow:
            claimed = await uow.outbound_notifications.claim_due(
                now=now,
                lease_seconds=self._lease_seconds,
                limit=limit,
            )
            await uow.commit()

        for row in claimed:
            await self._process_one(row)
        return len(claimed)

    async def _process_one(self, row: OutboundNotification) -> None:
        now = self._clock()
        async with self._uow_factory() as uow:
            user = await uow.users.get_by_id(row.user_id)
            is_opted_out = user.is_opted_out if user is not None else True
            user_language = (
                user.language if user is not None and user.language else "hinglish"
            )

        if is_opted_out:
            await self._mark_skipped(row, now, reason="opted_out")
            return

        try:
            reach = await self._gateway_client.check_reachability(
                channel=row.channel,
                channel_user_id=row.channel_user_id,
            )
        except Exception as exc:
            await self._handle_failure(
                row,
                now=now,
                error_detail=f"{type(exc).__name__}: {exc}",
            )
            return

        if not reach.reachable:
            await self._mark_skipped(row, now, reason=reach.reason or "unreachable")
            return

        text = _render_notification_text(row, language=user_language)
        try:
            result = await self._gateway_client.send_message(
                channel=row.channel,
                channel_user_id=row.channel_user_id,
                message_type="text",
                idempotency_key=row.idempotency_key,
                text=text,
            )
        except Exception as exc:
            await self._handle_failure(
                row,
                now=now,
                error_detail=f"{type(exc).__name__}: {exc}",
            )
            return

        if result.status == "Accepted":
            await self._mark_delivered(row, now)
            return

        if (
            result.status in _TERMINAL_UNREACHABLE_STATUSES
            or result.error_code in _TERMINAL_UNREACHABLE_ERROR_CODES
        ):
            row.attempts += 1
            skip_reason = (
                result.error_code
                if result.error_code in _TERMINAL_UNREACHABLE_ERROR_CODES
                else result.status
            )
            await self._mark_skipped(row, now, reason=skip_reason)
            return

        if result.status == "Uncertain":
            # D-014 / REQ-MSG-025: Never retry Uncertain sends.
            await self._mark_delivered(row, now)
            await self._alert_sink.emit(
                AlertPayload(
                    service="conversation-brain",
                    severity="warning",
                    category="outbound_notification_uncertain",
                    message=(
                        f"Outbound notification {row.id} returned Uncertain; "
                        "no retry performed"
                    ),
                    context={
                        "notification_id": row.id,
                        "user_id": row.user_id,
                        "notification_type": row.notification_type,
                        "idempotency_key": row.idempotency_key,
                    },
                )
            )
            logger.warning(
                "outbound_notification_uncertain",
                notification_id=row.id,
                user_id=row.user_id,
                idempotency_key=row.idempotency_key,
                status="delivered",
            )
            return

        await self._handle_failure(
            row,
            now=now,
            error_detail=result.failure_reason or f"send_status={result.status}",
        )

    async def _mark_skipped(
        self,
        row: OutboundNotification,
        now: datetime,
        *,
        reason: str | None = None,
    ) -> None:
        row.status = OutboundNotificationStatus.SKIPPED_UNREACHABLE
        row.locked_until = None
        row.completed_at = now
        async with self._uow_factory() as uow:
            await uow.outbound_notifications.save(row)
            await uow.commit()
        logger.info(
            "outbound_notification_skipped_unreachable",
            notification_id=row.id,
            user_id=row.user_id,
            idempotency_key=row.idempotency_key,
            reason=reason,
            status=OutboundNotificationStatus.SKIPPED_UNREACHABLE.value,
        )

    async def _mark_delivered(self, row: OutboundNotification, now: datetime) -> None:
        row.status = OutboundNotificationStatus.DELIVERED
        row.locked_until = None
        row.completed_at = now
        async with self._uow_factory() as uow:
            await uow.outbound_notifications.save(row)
            await uow.commit()
        logger.info(
            "outbound_notification_delivered",
            notification_id=row.id,
            user_id=row.user_id,
            idempotency_key=row.idempotency_key,
            status=OutboundNotificationStatus.DELIVERED.value,
        )

    async def _handle_failure(
        self,
        row: OutboundNotification,
        *,
        now: datetime,
        error_detail: str,
    ) -> None:
        row.attempts += 1
        row.locked_until = None
        row.last_error = _sanitize_error(
            error_detail,
            channel_user_id=row.channel_user_id,
        )
        if row.attempts >= self._max_attempts:
            row.status = OutboundNotificationStatus.DEAD_LETTER
            row.completed_at = now
            async with self._uow_factory() as uow:
                await uow.outbound_notifications.save(row)
                await uow.commit()
            await self._alert_sink.emit(
                AlertPayload(
                    service="conversation-brain",
                    severity="error",
                    category="outbound_notification_dead_letter",
                    message=(
                        f"Outbound notification {row.id} moved to dead_letter "
                        f"after {row.attempts} attempts"
                    ),
                    context={
                        "notification_id": row.id,
                        "user_id": row.user_id,
                        "notification_type": row.notification_type,
                        "idempotency_key": row.idempotency_key,
                        "attempts": row.attempts,
                    },
                )
            )
            logger.error(
                "outbound_notification_dead_letter",
                notification_id=row.id,
                user_id=row.user_id,
                idempotency_key=row.idempotency_key,
                attempts=row.attempts,
                error=row.last_error,
                status="dead_letter",
            )
            return

        delay_sec = _backoff_seconds(row.attempts)
        row.status = OutboundNotificationStatus.PENDING
        row.run_at = now + timedelta(seconds=delay_sec)
        async with self._uow_factory() as uow:
            await uow.outbound_notifications.save(row)
            await uow.commit()
        logger.warning(
            "outbound_notification_retry_scheduled",
            notification_id=row.id,
            user_id=row.user_id,
            idempotency_key=row.idempotency_key,
            attempts=row.attempts,
            retry_delay_sec=delay_sec,
            error=row.last_error,
            status="pending",
        )
