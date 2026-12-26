"""Postgres 18 integration tests for Task 1.6a Razorpay payments & webhooks."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from alembic import command
from alembic.config import Config
from orders_payments.adapters.db.fake_uow import FakeAlertSink, FakeBrainCallbackClient
from orders_payments.adapters.db.seed import seed_defaults
from orders_payments.adapters.db.uow import SqlAlchemyOrdersUnitOfWork
from orders_payments.adapters.providers.fake_razorpay_adapter import (
    FakeRazorpayAdapter,
)
from orders_payments.application.outbox_use_case import DispatchOutboxBatchUseCase
from orders_payments.application.webhook_use_case import ProcessWebhookJobUseCase
from orders_payments.bootstrap import OrdersContainer, build_container
from orders_payments.main import create_app
from orders_payments.settings import OrdersSettings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

SERVICE_ROOT = Path(__file__).resolve().parents[2]
WEBHOOK_SECRET = "test-razorpay-webhook-secret-int"


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(SERVICE_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVICE_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _headers(
    *,
    trace_id: str = "trc_int_16a",
    turn_id: str | None = "trn_int_16a",
) -> dict[str, str]:
    hdrs: dict[str, str] = {
        "X-Internal-Api-Key": "test-internal-key",
        "X-Caller-Service": "conversation-brain",
        "X-Trace-Id": trace_id,
    }
    if turn_id is not None:
        hdrs["X-Turn-Id"] = turn_id
    return hdrs


def _sign(raw_body: bytes, secret: str = WEBHOOK_SECRET) -> str:
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


@pytest.fixture
async def db_engine(
    isolated_orders_test_database: str,
) -> AsyncIterator[AsyncEngine]:
    """Run Alembic upgrade head, seed defaults, and clean tables per test."""
    db_url = isolated_orders_test_database
    prev_db_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = db_url
    try:
        await asyncio.to_thread(command.upgrade, _alembic_config(db_url), "head")
        engine = create_async_engine(db_url, pool_pre_ping=True)
        session_maker = async_sessionmaker(engine, expire_on_commit=False)
        async with session_maker() as session:
            await session.execute(
                text(
                    "TRUNCATE TABLE "
                    "credit_ledger_entries, unlocked_profiles, credit_holds, "
                    "manual_payment_claims, payment_orders, service_orders, "
                    "credit_grants, idempotency_records, webhook_jobs, "
                    "callback_outbox, discount_rules, user_wallets, "
                    "catalog_items, service_config RESTART IDENTITY CASCADE"
                )
            )
            await seed_defaults(session)
            await session.commit()
        try:
            yield engine
        finally:
            await engine.dispose()
    finally:
        if prev_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev_db_url


@pytest.fixture
async def app_context(
    db_engine: AsyncEngine,
    isolated_orders_test_database: str,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink]]:
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    settings = OrdersSettings(
        database_url=isolated_orders_test_database,
        internal_api_key="test-internal-key",
        admin_api_key="test-admin-key",
        approval_token_secret="test-approval-secret",
        anonymization_salt="test-anon-salt",
        razorpay_mode="fake",
        razorpay_webhook_secret=WEBHOOK_SECRET,
    )
    container = build_container(settings)
    alerts = FakeAlertSink()
    container.alert_sink = alerts
    if container.start_payment is not None:
        container.start_payment._alert_sink = alerts
    if container.ingest_razorpay_webhook is not None:
        container.ingest_razorpay_webhook._alert_sink = alerts
    if container.process_webhook_jobs is not None:
        container.process_webhook_jobs._alert_sink = alerts

    app = create_app(container)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as http_client:
        yield http_client, container, alerts
    if container.engine is not None:
        await container.engine.dispose()


async def test_1_6a_01_razorpay_payment_start_30m_reuse_price_snapshot_and_expiry(
    db_engine: AsyncEngine,
    app_context: tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink],
) -> None:
    """1.6a#01 (AT-PAY-09): Razorpay link create, 30m reuse, price edit, expiry."""
    client, container, _alerts = app_context
    gateway = container.payment_gateway
    assert isinstance(gateway, FakeRazorpayAdapter)

    user_id = "usr_01960000-0000-7000-8000-000000001601"

    # (a) First POST /v1/payments/start for pack_3_questions at 9900 paise
    r1 = await client.post(
        "/v1/payments/start",
        headers=_headers(trace_id="trc_16a_01a"),
        json={
            "user_id": user_id,
            "pack_id": "pack_3_questions",
            "channel": "whatsapp",
        },
    )
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["status"] == "Success"
    d1 = b1["data"]
    assert d1["order_id"].startswith("ord_")
    assert d1["reference_code"]
    assert d1["payment_mode"] == "razorpay"
    assert d1["payment_url"].startswith("https://rzp.io/")
    assert d1["amount"] == {"amount_minor": 9900, "currency": "INR"}
    assert d1["original_amount"] == {"amount_minor": 9900, "currency": "INR"}
    assert d1["discount_amount"] == {"amount_minor": 0, "currency": "INR"}
    assert d1["credits_to_grant"] == 3
    assert d1["reused_existing_link"] is False
    assert d1["link_expires_at"]

    assert len(gateway.calls) == 1
    assert gateway.calls[0]["notes"] == {
        "order_id": d1["order_id"],
        "reference_code": d1["reference_code"],
    }

    async with AsyncSession(db_engine) as session:
        row = (
            await session.execute(
                text(
                    "SELECT status, applied_discounts_json "
                    "FROM payment_orders WHERE id = :oid"
                ),
                {"oid": d1["order_id"]},
            )
        ).one()
        assert row[0] == "AWAITING_PAYMENT"
        assert row[1] == []

    # (b) Update pack_3_questions price_minor to 14900 and reuse within 30m
    async with AsyncSession(db_engine) as session:
        await session.execute(
            text(
                "UPDATE catalog_items SET price_minor = 14900 "
                "WHERE id = 'pack_3_questions'"
            )
        )
        await session.commit()

    r2 = await client.post(
        "/v1/payments/start",
        headers=_headers(trace_id="trc_16a_01b"),
        json={
            "user_id": user_id,
            "pack_id": "pack_3_questions",
            "channel": "whatsapp",
        },
    )
    assert r2.status_code == 200
    d2 = r2.json()["data"]
    assert d2["order_id"] == d1["order_id"]
    assert d2["payment_url"] == d1["payment_url"]
    assert d2["amount"] == {"amount_minor": 9900, "currency": "INR"}
    assert d2["reused_existing_link"] is True
    assert len(gateway.calls) == 1  # Adapter NOT called again

    # (c) Call for pack_1_question -> distinct order/link
    r3 = await client.post(
        "/v1/payments/start",
        headers=_headers(trace_id="trc_16a_01c"),
        json={
            "user_id": user_id,
            "pack_id": "pack_1_question",
            "channel": "whatsapp",
        },
    )
    assert r3.status_code == 200
    d3 = r3.json()["data"]
    assert d3["order_id"] != d1["order_id"]
    assert d3["reused_existing_link"] is False
    assert d3["amount"] == {"amount_minor": 4900, "currency": "INR"}

    # (d) Expire first order's link_expires_at (<= now) -> creates new order at 14900
    async with AsyncSession(db_engine) as session:
        await session.execute(
            text("UPDATE payment_orders SET link_expires_at = :past WHERE id = :oid"),
            {"past": datetime.now(UTC) - timedelta(minutes=1), "oid": d1["order_id"]},
        )
        await session.commit()

    r4 = await client.post(
        "/v1/payments/start",
        headers=_headers(trace_id="trc_16a_01d"),
        json={
            "user_id": user_id,
            "pack_id": "pack_3_questions",
            "channel": "whatsapp",
        },
    )
    assert r4.status_code == 200
    d4 = r4.json()["data"]
    assert d4["order_id"] != d1["order_id"]
    assert d4["reused_existing_link"] is False
    assert d4["amount"] == {"amount_minor": 14900, "currency": "INR"}


async def test_1_6a_04_concurrent_duplicate_webhooks_and_second_event_idempotent_grant(
    db_engine: AsyncEngine,
    app_context: tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink],
) -> None:
    """1.6a#04 (AT-PAY-011): Concurrent same event & 2nd event grant credits once."""
    client, _container, _alerts = app_context
    user_id = "usr_01960000-0000-7000-8000-000000001604"

    r_start = await client.post(
        "/v1/payments/start",
        headers=_headers(trace_id="trc_16a_04_start"),
        json={
            "user_id": user_id,
            "pack_id": "pack_3_questions",
            "channel": "whatsapp",
        },
    )
    assert r_start.status_code == 200
    order_data = r_start.json()["data"]
    order_id = order_data["order_id"]
    ref_code = order_data["reference_code"]

    async with AsyncSession(db_engine) as session:
        plink_id = (
            await session.execute(
                text("SELECT provider_link_id FROM payment_orders WHERE id = :oid"),
                {"oid": order_id},
            )
        ).scalar_one()

    # (a) Two concurrent HMAC-signed payment_link.paid webhooks (same event ID)
    body_paid = json.dumps(
        {
            "event": "payment_link.paid",
            "payload": {
                "payment_link": {
                    "entity": {
                        "id": plink_id,
                        "reference_id": ref_code,
                        "amount": 9900,
                        "amount_paid": 9900,
                        "currency": "INR",
                        "notes": {"order_id": order_id, "reference_code": ref_code},
                    }
                },
                "payment": {
                    "entity": {
                        "id": "pay_conc_04",
                        "amount": 9900,
                        "currency": "INR",
                        "status": "captured",
                        "notes": {"order_id": order_id, "reference_code": ref_code},
                    }
                },
            },
        }
    ).encode("utf-8")
    sig_paid = _sign(body_paid)

    res_1, res_2 = await asyncio.gather(
        client.post(
            "/v1/webhooks/razorpay",
            content=body_paid,
            headers={
                "Content-Type": "application/json",
                "X-Razorpay-Signature": sig_paid,
                "X-Razorpay-Event-Id": "evt_conc_same_04",
            },
        ),
        client.post(
            "/v1/webhooks/razorpay",
            content=body_paid,
            headers={
                "Content-Type": "application/json",
                "X-Razorpay-Signature": sig_paid,
                "X-Razorpay-Event-Id": "evt_conc_same_04",
            },
        ),
    )
    assert res_1.status_code == 200
    assert res_2.status_code == 200
    assert res_1.json() == {"accepted": True}
    assert res_2.json() == {"accepted": True}

    async with AsyncSession(db_engine) as session:
        wallet_row = (
            await session.execute(
                text(
                    "SELECT available_credits, paid_orders_count "
                    "FROM user_wallets WHERE user_id = :uid"
                ),
                {"uid": user_id},
            )
        ).one()
        assert wallet_row == (3, 1)

        grants_cnt = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM credit_grants "
                    "WHERE user_id = :uid AND source_type = 'purchase'"
                ),
                {"uid": user_id},
            )
        ).scalar_one()
        assert grants_cnt == 1

        ledger_cnt = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM credit_ledger_entries "
                    "WHERE user_id = :uid AND entry_type = 'PURCHASE_GRANT'"
                ),
                {"uid": user_id},
            )
        ).scalar_one()
        assert ledger_cnt == 1

        ord_row = (
            await session.execute(
                text(
                    "SELECT status, paid_at, provider_payment_id, verification_source "
                    "FROM payment_orders WHERE id = :oid"
                ),
                {"oid": order_id},
            )
        ).one()
        assert ord_row[0] == "PAID"
        assert ord_row[1] is not None
        assert ord_row[2] == "pay_conc_04"
        assert ord_row[3] == "automatic_gateway"

        obx_rows = (
            await session.execute(
                text(
                    "SELECT payload_json FROM callback_outbox "
                    "WHERE event_type = 'payment.confirmed'"
                )
            )
        ).fetchall()
        assert len(obx_rows) == 1
        assert obx_rows[0][0] == {
            "order_id": order_id,
            "user_id": user_id,
            "pack_id": "pack_3_questions",
            "credits_granted": 3,
            "new_available_balance": 3,
            "verification_source": "automatic_gateway",
            "amount": {"amount_minor": 9900, "currency": "INR"},
        }

    # (b) Subsequent payment.captured with new event ID -> 200, 0 extra grants
    body_cap = json.dumps(
        {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_conc_04",
                        "amount": 9900,
                        "currency": "INR",
                        "status": "captured",
                        "reference_id": ref_code,
                        "notes": {"order_id": order_id, "reference_code": ref_code},
                    }
                }
            },
        }
    ).encode("utf-8")
    res_cap = await client.post(
        "/v1/webhooks/razorpay",
        content=body_cap,
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": _sign(body_cap),
            "X-Razorpay-Event-Id": "evt_conc_captured_04",
        },
    )
    assert res_cap.status_code == 200
    assert res_cap.json() == {"accepted": True}

    async with AsyncSession(db_engine) as session:
        avail = (
            await session.execute(
                text("SELECT available_credits FROM user_wallets WHERE user_id = :uid"),
                {"uid": user_id},
            )
        ).scalar_one()
        assert avail == 3
        obx_cnt = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM callback_outbox "
                    "WHERE event_type = 'payment.confirmed'"
                )
            )
        ).scalar_one()
        assert obx_cnt == 1


async def test_1_6a_06_expired_order_amount_mismatch_and_unknown_order_needs_review(
    db_engine: AsyncEngine,
    app_context: tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink],
) -> None:
    """1.6a#06 (AT-PAY-16, D-021): Expired/mismatch/unknown -> NEEDS_REVIEW + alert."""
    client, _container, alerts = app_context
    user_exp = "usr_01960000-0000-7000-8000-000000001606"
    user_mis = "usr_01960000-0000-7000-8000-000000002606"

    r_exp = await client.post(
        "/v1/payments/start",
        headers=_headers(trace_id="trc_16a_06_exp"),
        json={"user_id": user_exp, "pack_id": "pack_3_questions"},
    )
    assert r_exp.status_code == 200
    exp_order_id = r_exp.json()["data"]["order_id"]

    r_mis = await client.post(
        "/v1/payments/start",
        headers=_headers(trace_id="trc_16a_06_mis"),
        json={"user_id": user_mis, "pack_id": "pack_3_questions"},
    )
    assert r_mis.status_code == 200
    mis_order_id = r_mis.json()["data"]["order_id"]

    # Mark first order EXPIRED in DB
    async with AsyncSession(db_engine) as session:
        await session.execute(
            text("UPDATE payment_orders SET status = 'EXPIRED' WHERE id = :oid"),
            {"oid": exp_order_id},
        )
        await session.commit()

        exp_plink = (
            await session.execute(
                text("SELECT provider_link_id FROM payment_orders WHERE id = :oid"),
                {"oid": exp_order_id},
            )
        ).scalar_one()
        mis_plink = (
            await session.execute(
                text("SELECT provider_link_id FROM payment_orders WHERE id = :oid"),
                {"oid": mis_order_id},
            )
        ).scalar_one()

    cases: list[tuple[str, dict[str, Any]]] = [
        (
            "evt_rev_expired",
            {
                "event": "payment_link.paid",
                "payload": {
                    "payment_link": {"entity": {"id": exp_plink, "amount": 9900}},
                    "payment": {
                        "entity": {
                            "id": "pay_rev_exp",
                            "amount": 9900,
                            "currency": "INR",
                            "notes": {"order_id": exp_order_id},
                        }
                    },
                },
            },
        ),
        (
            "evt_rev_mismatch",
            {
                "event": "payment_link.paid",
                "payload": {
                    "payment_link": {"entity": {"id": mis_plink, "amount": 4900}},
                    "payment": {
                        "entity": {
                            "id": "pay_rev_mis",
                            "amount": 4900,
                            "currency": "INR",
                            "notes": {"order_id": mis_order_id},
                        }
                    },
                },
            },
        ),
        (
            "evt_rev_unknown",
            {
                "event": "payment_link.paid",
                "payload": {
                    "payment_link": {
                        "entity": {"id": "plink_unknown_999", "amount": 9900}
                    },
                    "payment": {
                        "entity": {
                            "id": "pay_rev_unk",
                            "amount": 9900,
                            "currency": "INR",
                            "notes": {"order_id": "ord_unknown_999"},
                        }
                    },
                },
            },
        ),
    ]

    for evt_id, payload in cases:
        raw = json.dumps(payload).encode("utf-8")
        resp = await client.post(
            "/v1/webhooks/razorpay",
            content=raw,
            headers={
                "Content-Type": "application/json",
                "X-Razorpay-Signature": _sign(raw),
                "X-Razorpay-Event-Id": evt_id,
            },
        )
        assert resp.status_code == 200
        assert resp.json() == {"accepted": True}

    async with AsyncSession(db_engine) as session:
        for uid in (user_exp, user_mis):
            avail = (
                await session.execute(
                    text(
                        "SELECT available_credits FROM user_wallets "
                        "WHERE user_id = :uid"
                    ),
                    {"uid": uid},
                )
            ).scalar_one()
            assert avail == 0

        grants_cnt = (
            await session.execute(text("SELECT COUNT(*) FROM credit_grants"))
        ).scalar_one()
        assert grants_cnt == 0

        ledger_cnt = (
            await session.execute(text("SELECT COUNT(*) FROM credit_ledger_entries"))
        ).scalar_one()
        assert ledger_cnt == 0

        obx_cnt = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM callback_outbox "
                    "WHERE event_type = 'payment.confirmed'"
                )
            )
        ).scalar_one()
        assert obx_cnt == 0

        statuses: dict[str, str] = {
            str(r[0]): str(r[1])
            for r in (
                await session.execute(text("SELECT id, status FROM payment_orders"))
            ).fetchall()
        }
        assert statuses[exp_order_id] == "EXPIRED"
        assert statuses[mis_order_id] == "AWAITING_PAYMENT"

        job_statuses: dict[str, str] = {
            str(r[0]): str(r[1])
            for r in (
                await session.execute(
                    text("SELECT provider_event_id, status FROM webhook_jobs")
                )
            ).fetchall()
        }
        assert job_statuses == {
            "evt_rev_expired": "NEEDS_REVIEW",
            "evt_rev_mismatch": "NEEDS_REVIEW",
            "evt_rev_unknown": "NEEDS_REVIEW",
        }

    review_alerts = [
        a
        for a in alerts.alerts
        if a.category == "webhook_needs_manual_review" and a.severity == "critical"
    ]
    assert len(review_alerts) == 3


async def test_1_6a_09_e2e_payment_retry_recovery_outbox_dispatch_and_balance_history(
    db_engine: AsyncEngine,
    app_context: tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink],
) -> None:
    """1.6a#09: Payment start -> FAILED_RETRY -> outbox dispatch -> 1.5a APIs."""
    client, _container, _alerts = app_context
    user_id = "usr_01960000-0000-7000-8000-000000001609"

    # (1) POST /v1/payments/start creates Razorpay order for pack_3_questions
    r_start = await client.post(
        "/v1/payments/start",
        headers=_headers(trace_id="trc_16a_09"),
        json={"user_id": user_id, "pack_id": "pack_3_questions"},
    )
    assert r_start.status_code == 200
    d_start = r_start.json()["data"]
    order_id = d_start["order_id"]
    ref_code = d_start["reference_code"]

    now = datetime.now(UTC)
    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)

    # (2) Insert due FAILED_RETRY webhook_jobs row and process in fresh UoW
    async with session_maker() as session:
        plink_id = (
            await session.execute(
                text("SELECT provider_link_id FROM payment_orders WHERE id = :oid"),
                {"oid": order_id},
            )
        ).scalar_one()
        payload = {
            "event": "payment_link.paid",
            "payload": {
                "payment_link": {
                    "entity": {
                        "id": plink_id,
                        "reference_id": ref_code,
                        "amount": 9900,
                        "amount_paid": 9900,
                        "currency": "INR",
                        "notes": {"order_id": order_id, "reference_code": ref_code},
                    }
                },
                "payment": {
                    "entity": {
                        "id": "pay_rec_09",
                        "amount": 9900,
                        "currency": "INR",
                        "status": "captured",
                        "notes": {"order_id": order_id, "reference_code": ref_code},
                    }
                },
            },
        }
        await session.execute(
            text(
                "INSERT INTO webhook_jobs "
                "(id, provider, provider_event_id, event_type, payload_json, status, "
                "attempts, run_at, locked_until, last_error, created_at, updated_at) "
                "VALUES (:id, 'razorpay', 'evt_rec_09', 'payment_link.paid', "
                "CAST(:payload AS jsonb), 'FAILED_RETRY', 1, :run_at, NULL, "
                "'transient error', :created_at, :created_at)"
            ),
            {
                "id": "whj_01960000-0000-7000-8000-000000001609",
                "payload": json.dumps(payload),
                "run_at": now - timedelta(seconds=10),
                "created_at": now - timedelta(minutes=1),
            },
        )
        await session.commit()

    processor = ProcessWebhookJobUseCase(
        lambda: SqlAlchemyOrdersUnitOfWork(session_maker),
        clock=lambda: now,
    )
    proc_res = await processor.execute()
    assert proc_res.claimed_count == 1
    assert proc_res.completed_count == 1

    async with AsyncSession(db_engine) as session:
        wh_status = (
            await session.execute(
                text(
                    "SELECT status FROM webhook_jobs "
                    "WHERE provider_event_id = 'evt_rec_09'"
                )
            )
        ).scalar_one()
        assert wh_status == "COMPLETED"

    # (3) DispatchOutboxBatchUseCase (1.5b) delivers payment.confirmed to Brain
    fake_brain = FakeBrainCallbackClient()
    dispatcher = DispatchOutboxBatchUseCase(
        lambda: SqlAlchemyOrdersUnitOfWork(session_maker),
        fake_brain,
        clock=lambda: now,
    )
    disp_res = await dispatcher.execute()
    assert disp_res.delivered_count == 1
    assert len(fake_brain.sent_payment_confirmed) == 1
    sent_env = fake_brain.sent_payment_confirmed[0]
    assert sent_env.event_type == "payment.confirmed"
    assert sent_env.payload["order_id"] == order_id
    assert sent_env.payload["user_id"] == user_id
    assert sent_env.payload["credits_granted"] == 3
    assert sent_env.payload["verification_source"] == "automatic_gateway"
    assert sent_env.payload["amount"] == {"amount_minor": 9900, "currency": "INR"}

    async with AsyncSession(db_engine) as session:
        obx_status = (
            await session.execute(
                text(
                    "SELECT status FROM callback_outbox "
                    "WHERE event_type = 'payment.confirmed'"
                )
            )
        ).scalar_one()
        assert obx_status == "DELIVERED"

    # (4) GET /v1/users/{user_id}/balance-history & POST /v1/entitlements/check (1.5a)
    r_hist = await client.get(
        f"/v1/users/{user_id}/balance-history",
        headers=_headers(trace_id="trc_16a_09_hist"),
    )
    assert r_hist.status_code == 200
    d_hist = r_hist.json()["data"]
    assert d_hist["wallet"]["available_credits"] == 3
    assert any(
        item["entry_type"] == "PURCHASE_GRANT"
        and item["payment_order_id"] == order_id
        and item["credits_delta"] == 3
        for item in d_hist["items"]
    )

    r_ent = await client.post(
        "/v1/entitlements/check",
        headers=_headers(trace_id="trc_16a_09_ent"),
        json={"user_id": user_id, "action_type": "deep_question"},
    )
    assert r_ent.status_code == 200
    d_ent = r_ent.json()["data"]
    assert d_ent["eligible"] is True
    assert d_ent["available_credits"] >= 3
