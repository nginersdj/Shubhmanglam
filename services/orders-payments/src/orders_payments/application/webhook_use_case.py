"""Razorpay webhook ingestion & durable retry worker use cases."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.ids import generate_id

from orders_payments.application._helpers import lock_or_create_wallet, utc_now
from orders_payments.application.dto import (
    IngestRazorpayWebhookCommand,
    IngestRazorpayWebhookResult,
    ProcessWebhookJobResult,
)
from orders_payments.domain.entities import (
    CallbackOutboxEntry,
    CreditLedgerEntry,
    CreditLot,
    GrantSourceType,
    LedgerEntryType,
    OutboxStatus,
    PaymentOrder,
    PaymentOrderStatus,
    WebhookJob,
    WebhookJobStatus,
)
from orders_payments.domain.errors import (
    InvalidInputError,
    InvalidWebhookSignatureError,
)
from orders_payments.domain.ledger_rules import compute_outbox_backoff_seconds
from orders_payments.domain.state_machine import assert_payment_order_transition
from orders_payments.ports.providers import PaymentGatewayAdapter
from orders_payments.ports.repositories import OrdersUnitOfWork

_SUBSCRIBED_EVENTS: frozenset[str] = frozenset(
    {
        "payment_link.paid",
        "payment.captured",
    }
)
_CLAIM_LOCK_TTL = timedelta(seconds=60)
_RETRY_ALERT_THRESHOLD = 3
_MAX_LAST_ERROR_LEN = 300


@dataclass(frozen=True, slots=True)
class _WebhookFields:
    provider_link_id: str | None
    reference_id: str | None
    notes_order_id: str | None
    provider_payment_id: str | None
    amount_minor: int | None
    currency: str | None


def _non_empty_str(value: Any) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned:
            return cleaned
    return None


def _extract_notes_order_id(entity: dict[str, Any]) -> str | None:
    notes = entity.get("notes")
    if isinstance(notes, dict):
        return _non_empty_str(notes.get("order_id"))
    return None


def _extract_amount_minor(
    payment_entity: dict[str, Any],
    payment_link_entity: dict[str, Any],
) -> int | None:
    for candidate in (
        payment_entity.get("amount"),
        payment_link_entity.get("amount_paid"),
        payment_link_entity.get("amount"),
    ):
        if isinstance(candidate, int) and not isinstance(candidate, bool):
            return candidate
    return None


def _extract_webhook_fields(payload_json: dict[str, Any]) -> _WebhookFields:
    payload_obj = payload_json.get("payload")
    if not isinstance(payload_obj, dict):
        return _WebhookFields(None, None, None, None, None, None)

    pl_wrapper = payload_obj.get("payment_link")
    pl_entity = pl_wrapper.get("entity") if isinstance(pl_wrapper, dict) else None
    pl_dict: dict[str, Any] = pl_entity if isinstance(pl_entity, dict) else {}

    pay_wrapper = payload_obj.get("payment")
    pay_entity = pay_wrapper.get("entity") if isinstance(pay_wrapper, dict) else None
    pay_dict: dict[str, Any] = pay_entity if isinstance(pay_entity, dict) else {}

    provider_link_id = _non_empty_str(pl_dict.get("id"))
    reference_id = _non_empty_str(pl_dict.get("reference_id")) or _non_empty_str(
        pay_dict.get("reference_id")
    )
    notes_order_id = _extract_notes_order_id(pl_dict) or _extract_notes_order_id(
        pay_dict
    )
    provider_payment_id = _non_empty_str(pay_dict.get("id"))
    amount_minor = _extract_amount_minor(pay_dict, pl_dict)
    currency = _non_empty_str(pay_dict.get("currency")) or _non_empty_str(
        pl_dict.get("currency")
    )
    return _WebhookFields(
        provider_link_id=provider_link_id,
        reference_id=reference_id,
        notes_order_id=notes_order_id,
        provider_payment_id=provider_payment_id,
        amount_minor=amount_minor,
        currency=currency,
    )


def _format_safe_error(exc: Exception) -> str:
    summary = str(exc).replace("\n", " ").strip()
    if len(summary) > _MAX_LAST_ERROR_LEN:
        summary = summary[:_MAX_LAST_ERROR_LEN] + "..."
    return f"{type(exc).__name__}: {summary}" if summary else type(exc).__name__


class ProcessWebhookJobUseCase:
    """Claim and process due Razorpay webhook_jobs with exponential backoff."""

    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        alert_sink: AlertSink | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._alert_sink = alert_sink
        self._clock = clock or utc_now

    async def execute(self, *, limit: int = 50) -> ProcessWebhookJobResult:
        now = self._clock()
        async with self._uow_factory() as uow:
            claimed = await uow.webhook_jobs.claim_due_batch(
                now=now,
                lock_until=now + _CLAIM_LOCK_TTL,
                limit=limit,
            )
            await uow.commit()

        completed_count = 0
        retried_count = 0
        needs_review_count = 0

        for job in claimed:
            outcome = await self.process_single_job(job)
            if outcome == WebhookJobStatus.COMPLETED:
                completed_count += 1
            elif outcome == WebhookJobStatus.FAILED_RETRY:
                retried_count += 1
            elif outcome == WebhookJobStatus.NEEDS_REVIEW:
                needs_review_count += 1

        return ProcessWebhookJobResult(
            claimed_count=len(claimed),
            completed_count=completed_count,
            retried_count=retried_count,
            needs_review_count=needs_review_count,
        )

    async def process_single_job(
        self,
        job: WebhookJob,
        *,
        trace_id: str = "",
    ) -> WebhookJobStatus:
        now = self._clock()
        resolved_trace_id = trace_id or generate_id("trc_")
        fields = _extract_webhook_fields(job.payload_json)

        alert_to_emit: AlertPayload | None = None
        outcome: WebhookJobStatus

        try:
            async with self._uow_factory() as uow:
                order = await self._resolve_order_for_update(uow, fields)

                review_reason = self._check_manual_review_reason(
                    order=order,
                    fields=fields,
                )
                if review_reason is not None:
                    job.status = WebhookJobStatus.NEEDS_REVIEW
                    job.locked_until = None
                    job.last_error = review_reason
                    job.updated_at = now
                    await uow.webhook_jobs.save(job)
                    await uow.commit()
                    alert_to_emit = AlertPayload(
                        service="orders-payments",
                        severity="critical",
                        category="webhook_needs_manual_review",
                        message=(
                            f"Razorpay webhook {job.provider_event_id} flagged for "
                            f"manual review: {review_reason}"
                        ),
                        context={
                            "webhook_job_id": job.id,
                            "provider_event_id": job.provider_event_id,
                            "event_type": job.event_type,
                            "reason": review_reason,
                            "order_id": order.id if order is not None else None,
                            "provider_link_id": fields.provider_link_id,
                            "provider_payment_id": fields.provider_payment_id,
                            "webhook_amount": fields.amount_minor,
                        },
                    )
                    outcome = WebhookJobStatus.NEEDS_REVIEW
                elif order is not None and order.status == PaymentOrderStatus.PAID:
                    job.status = WebhookJobStatus.COMPLETED
                    job.locked_until = None
                    job.last_error = None
                    job.updated_at = now
                    await uow.webhook_jobs.save(job)
                    await uow.commit()
                    outcome = WebhookJobStatus.COMPLETED
                else:
                    assert order is not None
                    await self._grant_credits_for_order(
                        uow=uow,
                        order=order,
                        job=job,
                        provider_payment_id=fields.provider_payment_id,
                        trace_id=resolved_trace_id,
                        now=now,
                    )
                    await uow.commit()
                    outcome = WebhookJobStatus.COMPLETED
        except Exception as exc:
            job.attempts += 1
            backoff_sec = compute_outbox_backoff_seconds(job.attempts)
            job.status = WebhookJobStatus.FAILED_RETRY
            job.run_at = now + timedelta(seconds=backoff_sec)
            job.locked_until = None
            job.last_error = _format_safe_error(exc)
            job.updated_at = now
            async with self._uow_factory() as uow:
                await uow.webhook_jobs.save(job)
                await uow.commit()
            if job.attempts >= _RETRY_ALERT_THRESHOLD:
                alert_to_emit = AlertPayload(
                    service="orders-payments",
                    severity="warning",
                    category="webhook_credit_retry_failed",
                    message=(
                        f"Webhook job {job.id} ({job.provider_event_id}) failed "
                        f"on attempt {job.attempts}"
                    ),
                    context={
                        "webhook_job_id": job.id,
                        "provider_event_id": job.provider_event_id,
                        "attempts": job.attempts,
                        "error_type": type(exc).__name__,
                    },
                )
            outcome = WebhookJobStatus.FAILED_RETRY

        if alert_to_emit is not None and self._alert_sink is not None:
            await self._alert_sink.emit(alert_to_emit)

        return outcome

    async def _grant_credits_for_order(
        self,
        *,
        uow: OrdersUnitOfWork,
        order: PaymentOrder,
        job: WebhookJob,
        provider_payment_id: str | None,
        trace_id: str,
        now: datetime,
    ) -> None:
        wallet = await lock_or_create_wallet(uow, order.user_id, now)
        lot = CreditLot(
            id=generate_id("grt_"),
            user_id=order.user_id,
            source_type=GrantSourceType.PURCHASE,
            source_ref_id=order.id,
            initial_credits=order.credits_to_grant,
            remaining_credits=order.credits_to_grant,
            expires_at=None,
            created_at=now,
        )
        await uow.wallets.add_lot(lot)

        wallet.available_credits += order.credits_to_grant
        wallet.paid_orders_count += 1
        wallet.updated_at = now
        await uow.wallets.save(wallet)

        await uow.wallets.append_ledger(
            CreditLedgerEntry(
                id=generate_id("ldg_"),
                user_id=order.user_id,
                entry_type=LedgerEntryType.PURCHASE_GRANT,
                credits_delta=order.credits_to_grant,
                held_delta=0,
                balance_available_after=wallet.available_credits,
                balance_held_after=wallet.held_credits,
                payment_order_id=order.id,
                actor="razorpay_webhook",
                reason=f"Razorpay payment confirmed for {order.pack_id}",
                metadata_json={
                    "provider_event_id": job.provider_event_id,
                    "provider_payment_id": provider_payment_id,
                },
                created_at=now,
            )
        )

        assert_payment_order_transition(order.status, PaymentOrderStatus.PAID)
        order.status = PaymentOrderStatus.PAID
        order.paid_at = now
        order.provider_payment_id = provider_payment_id
        order.verification_source = "automatic_gateway"
        order.verified_by = "razorpay_webhook"
        order.updated_at = now
        await uow.payment_orders.save(order)

        await uow.outbox.add(
            CallbackOutboxEntry(
                id=generate_id("obx_"),
                event_id=generate_id("evt_"),
                event_type="payment.confirmed",
                target_endpoint="/v1/callbacks/payment-confirmed",
                trace_id=trace_id,
                turn_id=None,
                payload_json={
                    "order_id": order.id,
                    "user_id": order.user_id,
                    "pack_id": order.pack_id,
                    "credits_granted": order.credits_to_grant,
                    "new_available_balance": wallet.available_credits,
                    "verification_source": "automatic_gateway",
                    "amount": {
                        "amount_minor": order.final_amount_minor,
                        "currency": order.currency,
                    },
                },
                status=OutboxStatus.PENDING,
                attempts=0,
                run_at=now,
                created_at=now,
                updated_at=now,
            )
        )

        job.status = WebhookJobStatus.COMPLETED
        job.locked_until = None
        job.last_error = None
        job.updated_at = now
        await uow.webhook_jobs.save(job)

    async def _resolve_order_for_update(
        self,
        uow: OrdersUnitOfWork,
        fields: _WebhookFields,
    ) -> PaymentOrder | None:
        if fields.provider_link_id is not None:
            order = await uow.payment_orders.find_by_provider_link_id_for_update(
                fields.provider_link_id
            )
            if order is not None:
                return order
        if fields.reference_id is not None:
            order = await uow.payment_orders.find_by_reference_code_for_update(
                fields.reference_id
            )
            if order is not None:
                return order
        if fields.notes_order_id is not None:
            return await uow.payment_orders.get_for_update(fields.notes_order_id)
        return None

    @staticmethod
    def _check_manual_review_reason(
        *,
        order: PaymentOrder | None,
        fields: _WebhookFields,
    ) -> str | None:
        if order is None:
            return "order_not_found"
        if order.status == PaymentOrderStatus.PAID:
            if (
                order.provider_payment_id is not None
                and fields.provider_payment_id is not None
                and order.provider_payment_id != fields.provider_payment_id
            ):
                return (
                    f"duplicate_distinct_payment_on_paid_order:"
                    f"existing={order.provider_payment_id},"
                    f"got={fields.provider_payment_id}"
                )
            return None
        if order.status == PaymentOrderStatus.EXPIRED:
            return "order_expired"
        if order.status != PaymentOrderStatus.AWAITING_PAYMENT:
            return f"unexpected_order_status:{order.status.value}"
        if (
            fields.amount_minor is None
            or fields.amount_minor != order.final_amount_minor
        ):
            return (
                f"amount_mismatch:expected={order.final_amount_minor},"
                f"got={fields.amount_minor}"
            )
        if (
            fields.currency is not None
            and fields.currency.upper() != order.currency.upper()
        ):
            return f"currency_mismatch:expected={order.currency},got={fields.currency}"
        return None


class IngestRazorpayWebhookUseCase:
    """Verify HMAC signature, persist webhook_jobs idempotently, and process."""

    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        payment_gateway: PaymentGatewayAdapter,
        *,
        process_webhook_job: ProcessWebhookJobUseCase | None = None,
        alert_sink: AlertSink | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._payment_gateway = payment_gateway
        self._alert_sink = alert_sink
        self._clock = clock or utc_now
        self._process_webhook_job = process_webhook_job or ProcessWebhookJobUseCase(
            uow_factory,
            alert_sink=alert_sink,
            clock=self._clock,
        )

    async def execute(
        self,
        cmd: IngestRazorpayWebhookCommand,
    ) -> IngestRazorpayWebhookResult:
        if not cmd.signature or not self._payment_gateway.verify_webhook_signature(
            raw_body=cmd.raw_body,
            signature=cmd.signature,
        ):
            raise InvalidWebhookSignatureError()

        try:
            parsed = json.loads(cmd.raw_body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise InvalidInputError("Invalid JSON webhook payload") from exc

        if not isinstance(parsed, dict):
            raise InvalidInputError("Webhook payload must be a JSON object")

        event_type = parsed.get("event")
        if not isinstance(event_type, str) or event_type not in _SUBSCRIBED_EVENTS:
            return IngestRazorpayWebhookResult(
                accepted=True,
                job_id=None,
                ignored=True,
            )

        provider_event_id = (
            cmd.provider_event_id.strip()
            if cmd.provider_event_id and cmd.provider_event_id.strip()
            else f"rzp_{hashlib.sha256(cmd.raw_body).hexdigest()[:32]}"
        )
        now = self._clock()
        # Claim inline execution lease upfront so 5s retry worker cannot race.
        job = WebhookJob(
            id=generate_id("whj_"),
            provider="razorpay",
            provider_event_id=provider_event_id,
            event_type=event_type,
            payload_json=parsed,
            status=WebhookJobStatus.PROCESSING,
            attempts=0,
            run_at=now,
            locked_until=now + _CLAIM_LOCK_TTL,
            created_at=now,
            updated_at=now,
        )

        async with self._uow_factory() as uow:
            inserted = await uow.webhook_jobs.insert_if_absent(job)
            await uow.commit()

        if not inserted:
            return IngestRazorpayWebhookResult(
                accepted=True,
                job_id=None,
                ignored=False,
            )

        await self._process_webhook_job.process_single_job(
            job,
            trace_id=cmd.trace_id,
        )
        return IngestRazorpayWebhookResult(
            accepted=True,
            job_id=job.id,
            ignored=False,
        )
