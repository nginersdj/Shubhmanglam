"""Unit tests for Task 1.6a Razorpay payments, fallback, UPI link & webhooks."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from orders_payments.adapters.db.fake_uow import (
    FakeAlertSink,
    FakeOrdersDatabase,
    FakeOrdersUnitOfWork,
)
from orders_payments.adapters.providers.fake_razorpay_adapter import (
    FakeRazorpayAdapter,
)
from orders_payments.adapters.providers.razorpay_adapter import RazorpayAdapter
from orders_payments.application.dto import (
    IngestRazorpayWebhookCommand,
    StartPaymentCommand,
)
from orders_payments.application.payment_use_case import StartPaymentFlowUseCase
from orders_payments.application.webhook_use_case import (
    IngestRazorpayWebhookUseCase,
    ProcessWebhookJobUseCase,
)
from orders_payments.domain.entities import (
    GrantSourceType,
    LedgerEntryType,
    OrdersStatus,
    PaymentMode,
    PaymentOrder,
    PaymentOrderStatus,
    UserWallet,
    WebhookJobStatus,
)
from orders_payments.domain.errors import PaymentProviderUnavailableError
from orders_payments.domain.upi_link import build_upi_deep_link


def _sign_body(secret: str, raw_body: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def _make_webhook_payload(
    *,
    event: str,
    payment_id: str = "pay_unit_001",
    amount_minor: int = 9900,
    provider_link_id: str | None = None,
    reference_id: str | None = None,
    notes: dict[str, str] | None = None,
) -> bytes:
    payment_entity: dict[str, Any] = {
        "id": payment_id,
        "amount": amount_minor,
        "currency": "INR",
        "status": "captured",
    }
    if reference_id is not None:
        payment_entity["reference_id"] = reference_id
    if notes is not None:
        payment_entity["notes"] = notes

    payload: dict[str, Any] = {"payment": {"entity": payment_entity}}
    if provider_link_id is not None:
        link_entity: dict[str, Any] = {
            "id": provider_link_id,
            "amount": amount_minor,
            "amount_paid": amount_minor,
            "currency": "INR",
            "status": "paid",
        }
        if reference_id is not None:
            link_entity["reference_id"] = reference_id
        if notes is not None:
            link_entity["notes"] = notes
        payload["payment_link"] = {"entity": link_entity}

    body = {
        "event": event,
        "account_id": "acc_unit_test",
        "created_at": 1735200000,
        "payload": payload,
    }
    return json.dumps(body).encode("utf-8")


async def test_1_6a_02_razorpay_unavailable_no_fallback_and_adapter_retry() -> None:
    """1.6a#02 (AT-PAY-010): 503 + EXPIRED + alert; retry once on 5xx, none on 4xx."""
    now = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    db = FakeOrdersDatabase()
    db.config["active_payment_mode"] = PaymentMode.RAZORPAY.value
    db.config["razorpay_to_manual_fallback"] = False

    alerts = FakeAlertSink()
    failing_gateway = FakeRazorpayAdapter(
        fail_with=PaymentProviderUnavailableError("Razorpay timeout")
    )
    uc = StartPaymentFlowUseCase(
        lambda: FakeOrdersUnitOfWork(db),
        failing_gateway,
        alert_sink=alerts,
        clock=lambda: now,
    )

    # (a) StartPaymentFlowUseCase raises 503, marks order EXPIRED, emits alert
    with pytest.raises(PaymentProviderUnavailableError) as exc_info:
        await uc.execute(
            StartPaymentCommand(
                user_id="usr_01960000-0000-7000-8000-000000001602",
                pack_id="pack_3_questions",
                channel="whatsapp",
                trace_id="trc_16a_02",
            )
        )
    assert exc_info.value.http_status == 503
    assert exc_info.value.domain_status == OrdersStatus.PAYMENT_PROVIDER_UNAVAILABLE

    assert len(db.payment_orders) == 1
    persisted_order = next(iter(db.payment_orders.values()))
    assert persisted_order.status == PaymentOrderStatus.EXPIRED
    assert persisted_order.payment_mode == PaymentMode.RAZORPAY.value
    assert any(a.category == "razorpay_unavailable" for a in alerts.alerts)
    assert not any(a.category == "razorpay_fallback_triggered" for a in alerts.alerts)

    # (b) RazorpayAdapter retries once on transient 5xx/connect -> 2 HTTP calls
    transient_attempts = 0
    expire_at = now + timedelta(minutes=30)

    def _transient_handler(request: httpx.Request) -> httpx.Response:
        nonlocal transient_attempts
        transient_attempts += 1
        if transient_attempts == 1:
            return httpx.Response(503, json={"error": {"description": "unavailable"}})
        return httpx.Response(
            200,
            json={
                "id": "plink_retry_ok",
                "short_url": "https://rzp.io/i/plink_retry_ok",
                "expire_by": int(expire_at.timestamp()),
            },
        )

    adapter_retry = RazorpayAdapter(
        key_id="rzp_test_key",
        key_secret="rzp_test_secret",
        webhook_secret="whsec_test",
        transport=httpx.MockTransport(_transient_handler),
    )
    try:
        link = await adapter_retry.create_payment_link(
            order_id="ord_retry_1",
            reference_code="SM-RETRY1",
            amount_minor=9900,
            currency="INR",
            description="3 Questions Pack",
            expire_at=expire_at,
            user_id="usr_1",
            notes={"order_id": "ord_retry_1", "reference_code": "SM-RETRY1"},
        )
    finally:
        await adapter_retry.aclose()

    assert transient_attempts == 2
    assert link.provider_link_id == "plink_retry_ok"
    assert link.payment_url == "https://rzp.io/i/plink_retry_ok"

    # (c) RazorpayAdapter does NOT retry on 400 or 401 -> 1 total HTTP call each
    for status_code in (400, 401):
        client_err_attempts = 0

        def _client_error_handler(
            request: httpx.Request,
            *,
            code: int = status_code,
        ) -> httpx.Response:
            nonlocal client_err_attempts
            client_err_attempts += 1
            return httpx.Response(code, json={"error": {"description": "bad req"}})

        adapter_4xx = RazorpayAdapter(
            key_id="rzp_test_key",
            key_secret="rzp_test_secret",
            webhook_secret="whsec_test",
            transport=httpx.MockTransport(_client_error_handler),
        )
        try:
            with pytest.raises(PaymentProviderUnavailableError):
                await adapter_4xx.create_payment_link(
                    order_id=f"ord_err_{status_code}",
                    reference_code=f"SM-ERR{status_code}",
                    amount_minor=9900,
                    currency="INR",
                    description="3 Questions Pack",
                    expire_at=expire_at,
                    user_id="usr_1",
                    notes={
                        "order_id": f"ord_err_{status_code}",
                        "reference_code": f"SM-ERR{status_code}",
                    },
                )
        finally:
            await adapter_4xx.aclose()

        assert client_err_attempts == 1


async def test_1_6a_03_razorpay_fallback_to_manual_upi_and_upi_deep_link() -> None:
    """1.6a#03 (AT-PAY-17): Fallback to manual_upi + reuse + integer paise format."""
    now = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    db = FakeOrdersDatabase()
    db.config["active_payment_mode"] = PaymentMode.RAZORPAY.value
    db.config["razorpay_to_manual_fallback"] = True
    db.config["upi_vpa"] = "shubhmanglam@upi"
    db.config["upi_payee_name"] = "Shubhmanglam"

    alerts = FakeAlertSink()
    failing_gateway = FakeRazorpayAdapter(
        fail_with=PaymentProviderUnavailableError("Razorpay down")
    )
    uc = StartPaymentFlowUseCase(
        lambda: FakeOrdersUnitOfWork(db),
        failing_gateway,
        alert_sink=alerts,
        clock=lambda: now,
    )

    # (a) Razorpay fails with fallback=True -> returns manual_upi deep link + alert
    res_fb = await uc.execute(
        StartPaymentCommand(
            user_id="usr_01960000-0000-7000-8000-000000001603",
            pack_id="pack_3_questions",
            channel="whatsapp",
            trace_id="trc_16a_03a",
        )
    )
    assert res_fb.payment_mode == PaymentMode.MANUAL_UPI.value
    assert res_fb.payment_url.startswith("upi://pay?")
    parsed = urlparse(res_fb.payment_url)
    qs = parse_qs(parsed.query)
    assert qs["pa"] == ["shubhmanglam@upi"]
    assert qs["pn"] == ["Shubhmanglam"]
    assert qs["am"] == ["99.00"]
    assert qs["cu"] == ["INR"]
    assert res_fb.reference_code in res_fb.payment_url
    assert res_fb.reused_existing_link is False

    stored_fb = db.payment_orders[res_fb.order_id]
    assert stored_fb.status == PaymentOrderStatus.AWAITING_PAYMENT
    assert stored_fb.payment_mode == PaymentMode.MANUAL_UPI.value
    assert any(a.category == "razorpay_fallback_triggered" for a in alerts.alerts)

    # (b) active_payment_mode="manual_upi": 1st creates, 2nd within 30m reuses
    db_upi = FakeOrdersDatabase()
    db_upi.config["active_payment_mode"] = PaymentMode.MANUAL_UPI.value
    db_upi.config["upi_vpa"] = "shubhmanglam@upi"
    db_upi.config["upi_payee_name"] = "Shubhmanglam"
    gateway_unused = FakeRazorpayAdapter()
    current_time = now
    uc_upi = StartPaymentFlowUseCase(
        lambda: FakeOrdersUnitOfWork(db_upi),
        gateway_unused,
        clock=lambda: current_time,
    )

    first = await uc_upi.execute(
        StartPaymentCommand(
            user_id="usr_01960000-0000-7000-8000-000000002603",
            pack_id="pack_3_questions",
        )
    )
    assert first.payment_mode == PaymentMode.MANUAL_UPI.value
    assert first.reused_existing_link is False
    assert len(gateway_unused.calls) == 0

    current_time = now + timedelta(minutes=10)
    second = await uc_upi.execute(
        StartPaymentCommand(
            user_id="usr_01960000-0000-7000-8000-000000002603",
            pack_id="pack_3_questions",
        )
    )
    assert second.order_id == first.order_id
    assert second.payment_url == first.payment_url
    assert second.reused_existing_link is True

    # Fractional rupee amount 4905 paise formats strictly as am=49.05 (zero floats)
    frac_url = build_upi_deep_link(
        vpa="shubhmanglam@upi",
        payee_name="Shubhmanglam",
        amount_minor=4905,
        reference_code="SM-FRAC4905",
    )
    assert frac_url.startswith("upi://pay?")
    frac_qs = parse_qs(urlparse(frac_url).query)
    assert frac_qs["am"] == ["49.05"]
    assert frac_qs["cu"] == ["INR"]
    assert frac_qs["pa"] == ["shubhmanglam@upi"]


async def test_1_6a_05_webhook_transient_failure_retry_backoff_and_recovery() -> None:
    """1.6a#05 (AT-PAY-16): FAILED_RETRY backoff 5s..30m cap, alert @3, then grant."""
    t0 = datetime(2026, 12, 26, 11, 0, tzinfo=UTC)
    current_time = t0
    db = FakeOrdersDatabase()
    user_id = "usr_01960000-0000-7000-8000-000000001605"
    order_id = "ord_01960000-0000-7000-8000-000000001605"
    db.wallets[user_id] = UserWallet(
        user_id=user_id,
        available_credits=1,
        held_credits=0,
        welcome_granted=True,
    )
    db.payment_orders[order_id] = PaymentOrder(
        id=order_id,
        reference_code="SM-RETRY05",
        user_id=user_id,
        pack_id="pack_3_questions",
        credits_to_grant=3,
        original_amount_minor=9900,
        discount_amount_minor=0,
        final_amount_minor=9900,
        payment_mode=PaymentMode.RAZORPAY.value,
        status=PaymentOrderStatus.AWAITING_PAYMENT,
        provider_link_id="plink_retry_05",
        payment_url="https://rzp.io/i/plink_retry_05",
        link_expires_at=t0 + timedelta(minutes=30),
        created_at=t0 - timedelta(minutes=2),
        updated_at=t0 - timedelta(minutes=2),
    )

    fail_credit_grant = True

    class _FaultyOrdersUnitOfWork(FakeOrdersUnitOfWork):
        def __init__(self, backing: FakeOrdersDatabase) -> None:
            super().__init__(backing)
            orig_add_lot = self.wallets.add_lot

            async def _maybe_fail_add_lot(lot: Any) -> None:
                if fail_credit_grant:
                    raise RuntimeError("transient db blip during credit grant")
                await orig_add_lot(lot)

            self.wallets.add_lot = _maybe_fail_add_lot  # type: ignore[method-assign]

    alerts = FakeAlertSink()
    gateway = FakeRazorpayAdapter(webhook_secret="whsec_16a_05")
    uow_factory = lambda: _FaultyOrdersUnitOfWork(db)  # noqa: E731
    processor = ProcessWebhookJobUseCase(
        uow_factory,
        alert_sink=alerts,
        clock=lambda: current_time,
    )
    ingestor = IngestRazorpayWebhookUseCase(
        uow_factory,
        gateway,
        process_webhook_job=processor,
        alert_sink=alerts,
        clock=lambda: current_time,
    )

    raw_body = _make_webhook_payload(
        event="payment_link.paid",
        payment_id="pay_retry_05",
        amount_minor=9900,
        provider_link_id="plink_retry_05",
        reference_id="SM-RETRY05",
        notes={"order_id": order_id, "reference_code": "SM-RETRY05"},
    )
    sig = _sign_body("whsec_16a_05", raw_body)

    # (a) Ingestion persists job, inline grant fails -> FAILED_RETRY, attempts=1
    ingest_res = await ingestor.execute(
        IngestRazorpayWebhookCommand(
            raw_body=raw_body,
            signature=sig,
            provider_event_id="evt_rzp_retry_05",
            trace_id="trc_16a_05",
        )
    )
    assert ingest_res.accepted is True
    assert len(db.webhook_jobs) == 1
    job = next(iter(db.webhook_jobs.values()))
    assert job.status == WebhookJobStatus.FAILED_RETRY
    assert job.attempts == 1
    assert job.run_at == t0 + timedelta(seconds=5)
    assert db.wallets[user_id].available_credits == 1

    # (b) Attempts 2..8 verify backoff [15s, 45s, 120s, 300s, 900s, 1800s, 1800s]
    expected_delays_sec = [15, 45, 120, 300, 900, 1800, 1800]
    for attempt_num, expected_delay in enumerate(expected_delays_sec, start=2):
        job = next(iter(db.webhook_jobs.values()))
        current_time = job.run_at
        proc_res = await processor.execute()
        assert proc_res.retried_count == 1
        assert proc_res.completed_count == 0
        job = next(iter(db.webhook_jobs.values()))
        assert job.status == WebhookJobStatus.FAILED_RETRY
        assert job.attempts == attempt_num
        assert job.run_at == current_time + timedelta(seconds=expected_delay)
        if attempt_num == 3:
            assert any(
                a.category == "webhook_credit_retry_failed" for a in alerts.alerts
            )

    # (c) Fault clears -> next run grants once, marks PAID, enqueues outbox
    fail_credit_grant = False
    job = next(iter(db.webhook_jobs.values()))
    current_time = job.run_at
    recovery_res = await processor.execute()
    assert recovery_res.completed_count == 1
    assert recovery_res.retried_count == 0

    job = next(iter(db.webhook_jobs.values()))
    assert job.status == WebhookJobStatus.COMPLETED
    assert db.payment_orders[order_id].status == PaymentOrderStatus.PAID
    assert db.payment_orders[order_id].provider_payment_id == "pay_retry_05"
    assert db.payment_orders[order_id].verification_source == "automatic_gateway"
    assert db.wallets[user_id].available_credits == 4
    assert db.wallets[user_id].paid_orders_count == 1
    purchase_lots = [
        lot for lot in db.lots.values() if lot.source_type == GrantSourceType.PURCHASE
    ]
    assert len(purchase_lots) == 1
    assert purchase_lots[0].initial_credits == 3
    purchase_ledgers = [
        e for e in db.ledger if e.entry_type == LedgerEntryType.PURCHASE_GRANT
    ]
    assert len(purchase_ledgers) == 1
    confirmed_outbox = [
        o for o in db.outbox.values() if o.event_type == "payment.confirmed"
    ]
    assert len(confirmed_outbox) == 1
    assert confirmed_outbox[0].payload_json["order_id"] == order_id
    assert confirmed_outbox[0].payload_json["credits_granted"] == 3


async def test_1_6a_07_webhook_order_resolution_precedence_and_unsubscribed() -> None:
    """1.6a#07: Resolution provider_link_id -> reference_id -> notes.order_id."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    db = FakeOrdersDatabase()
    orders: list[PaymentOrder] = []
    for idx in range(1, 4):
        uid = f"usr_01960000-0000-7000-8000-00000000167{idx}"
        oid = f"ord_01960000-0000-7000-8000-00000000167{idx}"
        db.wallets[uid] = UserWallet(
            user_id=uid,
            available_credits=0,
            held_credits=0,
            welcome_granted=True,
        )
        order = PaymentOrder(
            id=oid,
            reference_code=f"SM-PREC0{idx}",
            user_id=uid,
            pack_id="pack_1_question",
            credits_to_grant=1,
            original_amount_minor=4900,
            discount_amount_minor=0,
            final_amount_minor=4900,
            payment_mode=PaymentMode.RAZORPAY.value,
            status=PaymentOrderStatus.AWAITING_PAYMENT,
            provider_link_id=f"plink_prec_{idx}",
            payment_url=f"https://rzp.io/i/plink_prec_{idx}",
            link_expires_at=now + timedelta(minutes=30),
            created_at=now - timedelta(minutes=2),
            updated_at=now - timedelta(minutes=2),
        )
        db.payment_orders[oid] = order
        orders.append(order)

    secret = "whsec_16a_07"
    gateway = FakeRazorpayAdapter(webhook_secret=secret)
    uow_factory = lambda: FakeOrdersUnitOfWork(db)  # noqa: E731
    processor = ProcessWebhookJobUseCase(uow_factory, clock=lambda: now)
    ingestor = IngestRazorpayWebhookUseCase(
        uow_factory,
        gateway,
        process_webhook_job=processor,
        clock=lambda: now,
    )

    # (a) payment_link.paid matched by provider_link_id (ignores other fields)
    body_a = _make_webhook_payload(
        event="payment_link.paid",
        payment_id="pay_prec_a",
        amount_minor=4900,
        provider_link_id="plink_prec_1",
        reference_id="SM-PREC02",
        notes={"order_id": orders[2].id},
    )
    res_a = await ingestor.execute(
        IngestRazorpayWebhookCommand(
            raw_body=body_a,
            signature=_sign_body(secret, body_a),
            provider_event_id="evt_prec_a",
        )
    )
    assert res_a.accepted is True
    assert db.payment_orders[orders[0].id].status == PaymentOrderStatus.PAID
    assert db.wallets[orders[0].user_id].available_credits == 1

    # (b) payment.captured without provider_link_id -> matched by reference_id
    body_b = _make_webhook_payload(
        event="payment.captured",
        payment_id="pay_prec_b",
        amount_minor=4900,
        provider_link_id=None,
        reference_id="SM-PREC02",
        notes={"order_id": orders[2].id},
    )
    res_b = await ingestor.execute(
        IngestRazorpayWebhookCommand(
            raw_body=body_b,
            signature=_sign_body(secret, body_b),
            provider_event_id="evt_prec_b",
        )
    )
    assert res_b.accepted is True
    assert db.payment_orders[orders[1].id].status == PaymentOrderStatus.PAID
    assert db.wallets[orders[1].user_id].available_credits == 1

    # (c) payment.captured with neither -> matched by notes.order_id
    body_c = _make_webhook_payload(
        event="payment.captured",
        payment_id="pay_prec_c",
        amount_minor=4900,
        provider_link_id=None,
        reference_id=None,
        notes={"order_id": orders[2].id},
    )
    res_c = await ingestor.execute(
        IngestRazorpayWebhookCommand(
            raw_body=body_c,
            signature=_sign_body(secret, body_c),
            provider_event_id="evt_prec_c",
        )
    )
    assert res_c.accepted is True
    assert db.payment_orders[orders[2].id].status == PaymentOrderStatus.PAID
    assert db.wallets[orders[2].user_id].available_credits == 1

    confirmed = [o for o in db.outbox.values() if o.event_type == "payment.confirmed"]
    assert len(confirmed) == 3

    # (d) Unsubscribed event (refund.created) -> accepted=True, no mutations/jobs
    body_d = json.dumps(
        {
            "event": "refund.created",
            "payload": {"refund": {"entity": {"id": "rfnd_1", "amount": 4900}}},
        }
    ).encode("utf-8")
    jobs_before = len(db.webhook_jobs)
    res_d = await ingestor.execute(
        IngestRazorpayWebhookCommand(
            raw_body=body_d,
            signature=_sign_body(secret, body_d),
            provider_event_id="evt_refund_ignored",
        )
    )
    assert res_d.accepted is True
    assert len(db.webhook_jobs) == jobs_before
    assert not any(
        j.status in (WebhookJobStatus.NEEDS_REVIEW, WebhookJobStatus.FAILED_RETRY)
        for j in db.webhook_jobs.values()
    )
    assert (
        len([o for o in db.outbox.values() if o.event_type == "payment.confirmed"]) == 3
    )
