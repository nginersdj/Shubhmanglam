"""Postgres 18 integration tests for Task 1.6b manual claims, admin & expiry."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from orders_payments.adapters.db.fake_uow import FakeAlertSink
from orders_payments.adapters.db.seed import seed_defaults
from orders_payments.adapters.db.uow import SqlAlchemyOrdersUnitOfWork
from orders_payments.application.anonymize_use_case import (
    AnonymizeUserFinancialsUseCase,
)
from orders_payments.application.dto import AnonymizeUserCommand
from orders_payments.application.expiry_use_case import ExpireCreditLotsUseCase
from orders_payments.application.manual_claim_use_case import (
    ExpireStaleClaimsAndOrdersUseCase,
)
from orders_payments.bootstrap import OrdersContainer, build_container
from orders_payments.domain.approval_token import sign_approval_token
from orders_payments.domain.entities import OrdersStatus
from orders_payments.main import create_app
from orders_payments.settings import OrdersSettings
from shared.errors import DomainError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    async_sessionmaker,
    create_async_engine,
)

SERVICE_ROOT = Path(__file__).resolve().parents[2]
APPROVAL_SECRET = "test-approval-secret-int-16b"
ANON_SALT = "test-anon-salt-int-16b"
PUBLIC_ADMIN_BASE = "https://admin.shubhmanglam.test"


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(SERVICE_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVICE_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _internal_headers(
    *,
    idempotency_key: str | None = None,
    trace_id: str = "trc_int_16b",
    turn_id: str | None = "trn_int_16b",
) -> dict[str, str]:
    hdrs: dict[str, str] = {
        "X-Internal-Api-Key": "test-internal-key",
        "X-Caller-Service": "conversation-brain",
        "X-Trace-Id": trace_id,
    }
    if turn_id is not None:
        hdrs["X-Turn-Id"] = turn_id
    if idempotency_key is not None:
        hdrs["X-Idempotency-Key"] = idempotency_key
    return hdrs


def _admin_headers(
    *,
    operator_id: str = "ops_dev",
    idempotency_key: str | None = None,
    trace_id: str = "trc_admin_16b",
) -> dict[str, str]:
    hdrs: dict[str, str] = {
        "X-Admin-Api-Key": "test-admin-key",
        "X-Operator-Id": operator_id,
        "X-Trace-Id": trace_id,
    }
    if idempotency_key is not None:
        hdrs["X-Idempotency-Key"] = idempotency_key
    return hdrs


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
    monkeypatch.setenv("APPROVAL_TOKEN_SECRET", APPROVAL_SECRET)
    monkeypatch.setenv("ANONYMIZATION_SALT", ANON_SALT)
    settings = OrdersSettings(
        database_url=isolated_orders_test_database,
        internal_api_key="test-internal-key",
        admin_api_key="test-admin-key",
        approval_token_secret=APPROVAL_SECRET,
        anonymization_salt=ANON_SALT,
        public_admin_base_url=PUBLIC_ADMIN_BASE,
        razorpay_mode="fake",
        razorpay_webhook_secret="test-rzp-whsec-16b",
    )
    container = build_container(settings)
    alerts = FakeAlertSink()
    container.alert_sink = alerts
    for attr in (
        "start_payment",
        "ingest_razorpay_webhook",
        "process_webhook_jobs",
        "submit_manual_claim",
        "approve_manual_claim",
    ):
        uc = getattr(container, attr, None)
        if uc is not None and hasattr(uc, "_alert_sink"):
            uc._alert_sink = alerts

    app = create_app(container)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as http_client:
        yield http_client, container, alerts
    if container.engine is not None:
        await container.engine.dispose()


async def test_1_6b_01_manual_claims_submit_replay_duplicate_and_validation(
    db_engine: AsyncEngine,
    app_context: tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink],
) -> None:
    """1.6b#01 (AT-PAY-012): Manual UPI claim submission, replay, cross-user 409."""
    client, _container, alerts = app_context

    # Enable manual_upi mode
    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)
    async with session_maker() as session:
        await session.execute(
            text(
                "UPDATE service_config SET value_json = :val "
                "WHERE key = 'active_payment_mode'"
            ),
            {"val": json.dumps("manual_upi")},
        )
        await session.commit()

    user_a = "usr_01960000-0000-7000-8000-0000000016b1"
    user_b = "usr_01960000-0000-7000-8000-0000000016b2"
    user_c = "usr_01960000-0000-7000-8000-0000000016b3"

    # Create two AWAITING_PAYMENT manual_upi orders for User A and one for User B
    r_a1 = await client.post(
        "/v1/payments/start",
        headers=_internal_headers(trace_id="trc_16b_01_a1"),
        json={"user_id": user_a, "pack_id": "pack_1_question", "channel": "whatsapp"},
    )
    assert r_a1.status_code == 200
    ord_a1 = r_a1.json()["data"]["order_id"]

    await asyncio.sleep(0.01)
    r_a2 = await client.post(
        "/v1/payments/start",
        headers=_internal_headers(trace_id="trc_16b_01_a2"),
        json={"user_id": user_a, "pack_id": "pack_3_questions", "channel": "whatsapp"},
    )
    assert r_a2.status_code == 200
    ord_a2 = r_a2.json()["data"]["order_id"]
    assert ord_a2 != ord_a1

    r_b1 = await client.post(
        "/v1/payments/start",
        headers=_internal_headers(trace_id="trc_16b_01_b1"),
        json={"user_id": user_b, "pack_id": "pack_1_question", "channel": "whatsapp"},
    )
    assert r_b1.status_code == 200
    ord_b1 = r_b1.json()["data"]["order_id"]

    # (a) User A submits UTR with order_id=null -> resolves latest manual_upi order
    res_a = await client.post(
        "/v1/manual-claims",
        headers=_internal_headers(trace_id="trc_16b_01a"),
        json={"user_id": user_a, "utr": "utr 1234-56789", "order_id": None},
    )
    assert res_a.status_code == 200
    body_a = res_a.json()
    assert body_a["status"] == OrdersStatus.SUCCESS
    data_a = body_a["data"]
    assert data_a["claim_id"].startswith("clm_")
    assert data_a["order_id"] == ord_a2
    assert data_a["status"] == "PENDING_VERIFICATION"
    assert data_a["utr_normalized"] == "UTR123456789"
    assert data_a["idempotent_replay"] is False
    expires_at = datetime.fromisoformat(data_a["expires_at"])
    assert timedelta(hours=71) < (expires_at - datetime.now(UTC)) < timedelta(hours=73)

    async with session_maker() as session:
        order_status = (
            await session.execute(
                text("SELECT status FROM payment_orders WHERE id = :oid"),
                {"oid": ord_a2},
            )
        ).scalar_one()
        assert order_status == "PENDING_VERIFICATION"

    pending_alerts = [a for a in alerts.alerts if a.category == "manual_claim_pending"]
    assert len(pending_alerts) == 1
    alert_text = json.dumps(pending_alerts[0].context) + " " + pending_alerts[0].message
    assert PUBLIC_ADMIN_BASE in alert_text
    assert APPROVAL_SECRET not in alert_text

    # (b) User A resubmits normalized UTR while pending -> idempotent replay
    res_replay = await client.post(
        "/v1/manual-claims",
        headers=_internal_headers(trace_id="trc_16b_01b"),
        json={"user_id": user_a, "utr": "UTR123456789"},
    )
    assert res_replay.status_code == 200
    data_replay = res_replay.json()["data"]
    assert data_replay["claim_id"] == data_a["claim_id"]
    assert data_replay["order_id"] == ord_a2
    assert data_replay["idempotent_replay"] is True

    async with session_maker() as session:
        claim_count = (
            await session.execute(text("SELECT COUNT(*) FROM manual_payment_claims"))
        ).scalar_one()
        assert claim_count == 1

    # (c) User B submits same UTR -> 409 Duplicate Claim / UTR + alert
    res_dup = await client.post(
        "/v1/manual-claims",
        headers=_internal_headers(trace_id="trc_16b_01c"),
        json={"user_id": user_b, "utr": "UTR123456789", "order_id": ord_b1},
    )
    assert res_dup.status_code == 409
    assert res_dup.json()["status"] == OrdersStatus.DUPLICATE_CLAIM_OR_UTR
    assert any(a.category == "duplicate_utr_cross_user" for a in alerts.alerts)

    # (d) User A submits distinct UTR for same order already in PENDING_VERIFICATION
    res_second = await client.post(
        "/v1/manual-claims",
        headers=_internal_headers(trace_id="trc_16b_01d"),
        json={"user_id": user_a, "utr": "UTR999888777666", "order_id": ord_a2},
    )
    assert res_second.status_code in (400, 409)
    async with session_maker() as session:
        active_for_a2 = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM manual_payment_claims "
                    "WHERE order_id = :oid "
                    "AND status IN ('PENDING_VERIFICATION', 'APPROVED')"
                ),
                {"oid": ord_a2},
            )
        ).scalar_one()
        assert active_for_a2 == 1

    # (e) User C with no AWAITING_PAYMENT manual_upi order -> 400 Invalid Input
    res_c = await client.post(
        "/v1/manual-claims",
        headers=_internal_headers(trace_id="trc_16b_01e"),
        json={"user_id": user_c, "utr": "UTR555666777888", "order_id": None},
    )
    assert res_c.status_code == 400
    assert res_c.json()["status"] == OrdersStatus.INVALID_INPUT


async def test_1_6b_03_manual_claim_signed_token_approve_and_admin_reject(
    db_engine: AsyncEngine,
    app_context: tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink],
) -> None:
    """1.6b#03 (AT-PAY-018): Action-bound HMAC tokens, approve, admin reject."""
    client, _container, _alerts = app_context
    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)

    async with session_maker() as session:
        await session.execute(
            text(
                "UPDATE service_config SET value_json = :val "
                "WHERE key = 'active_payment_mode'"
            ),
            {"val": json.dumps("manual_upi")},
        )
        await session.commit()

    user_a = "usr_01960000-0000-7000-8000-000000001631"
    user_b = "usr_01960000-0000-7000-8000-000000001632"

    r_oa = await client.post(
        "/v1/payments/start",
        headers=_internal_headers(),
        json={"user_id": user_a, "pack_id": "pack_3_questions", "channel": "whatsapp"},
    )
    r_ob = await client.post(
        "/v1/payments/start",
        headers=_internal_headers(),
        json={"user_id": user_b, "pack_id": "pack_1_question", "channel": "whatsapp"},
    )
    ord_a = r_oa.json()["data"]["order_id"]
    ord_b = r_ob.json()["data"]["order_id"]

    c_a = await client.post(
        "/v1/manual-claims",
        headers=_internal_headers(),
        json={"user_id": user_a, "utr": "UTRAA1122334455", "order_id": ord_a},
    )
    assert c_a.status_code == 200
    c_b = await client.post(
        "/v1/manual-claims",
        headers=_internal_headers(),
        json={"user_id": user_b, "utr": "UTRBB1122334455", "order_id": ord_b},
    )
    assert c_b.status_code == 200
    clm_1 = c_a.json()["data"]["claim_id"]
    clm_2 = c_b.json()["data"]["claim_id"]
    exp_1 = datetime.fromisoformat(c_a.json()["data"]["expires_at"])

    approve_tok_1 = sign_approval_token(
        claim_id=clm_1,
        action="approve",
        expires_at=exp_1,
        secret=APPROVAL_SECRET,
    )

    # (a) Approve token sent to /reject -> 401; clm_1 unchanged, 0 credits granted
    r_wrong = await client.post(
        f"/v1/admin/manual-claims/{clm_1}/reject",
        params={"token": approve_tok_1},
    )
    assert r_wrong.status_code == 401

    # (b) Approve token sent to /approve -> 200 APPROVED, 3 credits, outbox enqueued
    r_appr = await client.post(
        f"/v1/admin/manual-claims/{clm_1}/approve",
        params={"token": approve_tok_1},
    )
    assert r_appr.status_code == 200
    d_appr = r_appr.json()["data"]
    assert d_appr["claim_id"] == clm_1
    assert d_appr["status"] == "APPROVED"
    assert d_appr["credits_granted"] == 3
    assert d_appr["new_available_balance"] >= 3

    async with session_maker() as session:
        claim_row = (
            (
                await session.execute(
                    text(
                        "SELECT status, operator_id "
                        "FROM manual_payment_claims WHERE id = :cid"
                    ),
                    {"cid": clm_1},
                )
            )
            .mappings()
            .one()
        )
        assert claim_row["status"] == "APPROVED"
        assert claim_row["operator_id"] == "signed_link_operator"

        order_row = (
            (
                await session.execute(
                    text(
                        "SELECT status, verified_by, verification_source, paid_at "
                        "FROM payment_orders WHERE id = :oid"
                    ),
                    {"oid": ord_a},
                )
            )
            .mappings()
            .one()
        )
        assert order_row["status"] == "PAID"
        assert order_row["verified_by"] == "signed_link_operator"
        assert order_row["verification_source"] == "manual_admin"
        assert order_row["paid_at"] is not None

        grant_count = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM credit_grants "
                    "WHERE user_id = :uid AND source_type = 'purchase' "
                    "AND source_ref_id = :oid"
                ),
                {"uid": user_a, "oid": ord_a},
            )
        ).scalar_one()
        assert grant_count == 1

        ledger_count = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM credit_ledger_entries "
                    "WHERE user_id = :uid AND entry_type = 'PURCHASE_GRANT' "
                    "AND payment_order_id = :oid"
                ),
                {"uid": user_a, "oid": ord_a},
            )
        ).scalar_one()
        assert ledger_count == 1

        outbox_rows = (
            (
                await session.execute(
                    text(
                        "SELECT event_type, payload_json FROM callback_outbox "
                        "WHERE event_type = 'payment.confirmed'"
                    )
                )
            )
            .mappings()
            .all()
        )
        assert len(outbox_rows) == 1
        assert outbox_rows[0]["payload_json"]["verification_source"] == "manual_admin"
        assert outbox_rows[0]["payload_json"]["order_id"] == ord_a

    # (c) Single-use guard rejects second approve with 400 Invalid Input
    r_appr2 = await client.post(
        f"/v1/admin/manual-claims/{clm_1}/approve",
        params={"token": approve_tok_1},
    )
    assert r_appr2.status_code == 400
    assert r_appr2.json()["status"] == OrdersStatus.INVALID_INPUT

    # (d) Reject clm_2 via X-Admin-Api-Key + X-Operator-Id
    r_rej = await client.post(
        f"/v1/admin/manual-claims/{clm_2}/reject",
        headers=_admin_headers(operator_id="ops_riya"),
        json={"note": "UTR not in bank statement"},
    )
    assert r_rej.status_code == 200
    assert r_rej.json()["data"]["status"] == "REJECTED"

    async with session_maker() as session:
        rej_claim = (
            (
                await session.execute(
                    text(
                        "SELECT status, operator_id, operator_note "
                        "FROM manual_payment_claims WHERE id = :cid"
                    ),
                    {"cid": clm_2},
                )
            )
            .mappings()
            .one()
        )
        assert rej_claim["status"] == "REJECTED"
        assert rej_claim["operator_id"] == "ops_riya"
        assert rej_claim["operator_note"] == "UTR not in bank statement"

        rej_order_status = (
            await session.execute(
                text("SELECT status FROM payment_orders WHERE id = :oid"),
                {"oid": ord_b},
            )
        ).scalar_one()
        assert rej_order_status == "REJECTED"

        outbox_count = (
            await session.execute(text("SELECT COUNT(*) FROM callback_outbox"))
        ).scalar_one()
        assert outbox_count == 1  # still only clm_1's outbox row

    # (e) User B reuses rejected UTR on a fresh manual_upi order -> succeeds (200)
    r_ob2 = await client.post(
        "/v1/payments/start",
        headers=_internal_headers(),
        json={"user_id": user_b, "pack_id": "pack_1_question", "channel": "whatsapp"},
    )
    ord_b2 = r_ob2.json()["data"]["order_id"]
    r_reuse = await client.post(
        "/v1/manual-claims",
        headers=_internal_headers(),
        json={"user_id": user_b, "utr": "UTRBB1122334455", "order_id": ord_b2},
    )
    assert r_reuse.status_code == 200
    assert r_reuse.json()["data"]["status"] == "PENDING_VERIFICATION"


async def test_1_6b_04_expire_stale_claims_orders_and_credit_lots(
    db_engine: AsyncEngine,
    app_context: tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink],
) -> None:
    """1.6b#04 (AT-PAY-013): Expire stale claims/orders and expired credit lots."""
    client, _container, _alerts = app_context
    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)
    now = datetime.now(UTC)

    user_id = "usr_01960000-0000-7000-8000-000000001641"
    past_exp = now - timedelta(minutes=10)

    async with session_maker() as session:
        await session.execute(
            text(
                "INSERT INTO user_wallets "
                "(user_id, available_credits, held_credits, welcome_granted, "
                "free_edits_used, paid_orders_count, is_anonymized, "
                "created_at, updated_at) "
                "VALUES (:uid, 4, 0, true, 0, 1, false, :ts, :ts)"
            ),
            {"uid": user_id, "ts": now - timedelta(days=5)},
        )
        # Lot A (expired, 2 credits) and Lot B (non-expiring, 2 credits)
        await session.execute(
            text(
                "INSERT INTO credit_grants "
                "(id, user_id, source_type, source_ref_id, initial_credits, "
                "remaining_credits, expires_at, created_at) "
                "VALUES "
                "('grt_exp_a', :uid, 'admin_bonus', NULL, 2, 2, :past_exp, :old_ts), "
                "('grt_keep_b', :uid, 'purchase', NULL, 2, 2, NULL, :old_ts)"
            ),
            {"uid": user_id, "past_exp": past_exp, "old_ts": now - timedelta(days=5)},
        )
        # (a) Pending claim + order past 72h
        await session.execute(
            text(
                "INSERT INTO payment_orders "
                "(id, reference_code, user_id, channel, pack_id, credits_to_grant, "
                "original_amount_minor, discount_amount_minor, "
                "final_amount_minor, currency, "
                "applied_discounts_json, payment_mode, status, "
                "created_at, updated_at) "
                "VALUES "
                "('ord_clm_stale', 'SM-CLMSTALE', :uid, 'whatsapp', "
                "'pack_1_question', 1, 4900, 0, 4900, 'INR', '[]'::jsonb, "
                "'manual_upi', 'PENDING_VERIFICATION', :old73, :old73), "
                "('ord_rzp_stale', 'SM-RZPSTALE', :uid, 'whatsapp', "
                "'pack_1_question', 1, 4900, 0, 4900, 'INR', '[]'::jsonb, "
                "'razorpay', 'AWAITING_PAYMENT', :old2h, :old2h), "
                "('ord_upi_stale', 'SM-UPISTALE', :uid, 'whatsapp', "
                "'pack_1_question', 1, 4900, 0, 4900, 'INR', '[]'::jsonb, "
                "'manual_upi', 'AWAITING_PAYMENT', :old73, :old73), "
                "('ord_fresh', 'SM-FRESH1', :uid, 'whatsapp', "
                "'pack_1_question', 1, 4900, 0, 4900, 'INR', '[]'::jsonb, "
                "'razorpay', 'AWAITING_PAYMENT', :now_ts, :now_ts)"
            ),
            {
                "uid": user_id,
                "old73": now - timedelta(hours=73),
                "old2h": now - timedelta(hours=2),
                "now_ts": now,
            },
        )
        await session.execute(
            text(
                "UPDATE payment_orders SET link_expires_at = :past_exp "
                "WHERE id = 'ord_rzp_stale'"
            ),
            {"past_exp": past_exp},
        )
        await session.execute(
            text(
                "UPDATE payment_orders SET link_expires_at = :future_exp "
                "WHERE id = 'ord_fresh'"
            ),
            {"future_exp": now + timedelta(minutes=25)},
        )
        await session.execute(
            text(
                "INSERT INTO manual_payment_claims "
                "(id, order_id, user_id, utr_normalized, status, "
                "expires_at, created_at, updated_at) "
                "VALUES ('clm_stale_1', 'ord_clm_stale', :uid, 'UTRSTALE123456', "
                "'PENDING_VERIFICATION', :past_exp, :old73, :old73)"
            ),
            {"uid": user_id, "past_exp": past_exp, "old73": now - timedelta(hours=73)},
        )
        await session.commit()

    def uow_factory() -> SqlAlchemyOrdersUnitOfWork:
        return SqlAlchemyOrdersUnitOfWork(session_maker)

    # (1) Run ExpireStaleClaimsAndOrdersUseCase
    exp_claims_res = await ExpireStaleClaimsAndOrdersUseCase(uow_factory).execute()
    assert exp_claims_res.expired_claims_count == 1
    assert exp_claims_res.expired_orders_count >= 2

    async with session_maker() as session:
        claim_st = (
            await session.execute(
                text(
                    "SELECT status FROM manual_payment_claims WHERE id = 'clm_stale_1'"
                )
            )
        ).scalar_one()
        assert claim_st == "EXPIRED"

        order_statuses: dict[str, str] = {
            str(row[0]): str(row[1])
            for row in (
                await session.execute(text("SELECT id, status FROM payment_orders"))
            ).all()
        }
        assert order_statuses["ord_clm_stale"] == "EXPIRED"
        assert order_statuses["ord_rzp_stale"] == "EXPIRED"
        assert order_statuses["ord_upi_stale"] == "EXPIRED"
        assert order_statuses["ord_fresh"] == "AWAITING_PAYMENT"

    # (2) Expired token -> 401; admin-key approve of expired claim -> 400
    expired_tok = sign_approval_token(
        claim_id="clm_stale_1",
        action="approve",
        expires_at=past_exp,
        secret=APPROVAL_SECRET,
    )
    r_exp_tok = await client.post(
        "/v1/admin/manual-claims/clm_stale_1/approve",
        params={"token": expired_tok},
    )
    assert r_exp_tok.status_code == 401

    r_exp_admin = await client.post(
        "/v1/admin/manual-claims/clm_stale_1/approve",
        headers=_admin_headers(operator_id="ops_dev"),
    )
    assert r_exp_admin.status_code == 400
    assert r_exp_admin.json()["status"] == OrdersStatus.INVALID_INPUT

    # (3) Run ExpireCreditLotsUseCase
    exp_lots_res = await ExpireCreditLotsUseCase(uow_factory).execute()
    assert exp_lots_res.expired_lots_count == 1
    assert exp_lots_res.expired_credits_total == 2

    async with session_maker() as session:
        lots: dict[str, int] = {
            str(row[0]): int(row[1])
            for row in (
                await session.execute(
                    text(
                        "SELECT id, remaining_credits FROM credit_grants "
                        "WHERE user_id = :uid"
                    ),
                    {"uid": user_id},
                )
            ).all()
        }
        assert lots["grt_exp_a"] == 0
        assert lots["grt_keep_b"] == 2

        avail = (
            await session.execute(
                text("SELECT available_credits FROM user_wallets WHERE user_id = :uid"),
                {"uid": user_id},
            )
        ).scalar_one()
        assert avail == 2

        exp_ledger = (
            (
                await session.execute(
                    text(
                        "SELECT credits_delta, balance_available_after "
                        "FROM credit_ledger_entries "
                        "WHERE user_id = :uid AND entry_type = 'EXPIRY'"
                    ),
                    {"uid": user_id},
                )
            )
            .mappings()
            .one()
        )
        assert exp_ledger["credits_delta"] == -2
        assert exp_ledger["balance_available_after"] == 2


async def test_1_6b_05_admin_refund_payment_order_strict_policy_and_idempotency(
    db_engine: AsyncEngine,
    app_context: tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink],
) -> None:
    """1.6b#05 (AT-PAY-019): Strict 1h / 0-spend refund policy & idempotency."""
    client, _container, _alerts = app_context
    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)
    now = datetime.now(UTC)

    user_id = "usr_01960000-0000-7000-8000-000000001651"
    async with session_maker() as session:
        await session.execute(
            text(
                "INSERT INTO user_wallets "
                "(user_id, available_credits, held_credits, welcome_granted, "
                "free_edits_used, paid_orders_count, is_anonymized, "
                "created_at, updated_at) "
                "VALUES (:uid, 8, 0, true, 0, 3, false, :ts, :ts)"
            ),
            {"uid": user_id, "ts": now - timedelta(hours=2)},
        )
        # ord_ok (paid 10m ago, rem=3), ord_old (paid 61m ago, rem=3),
        # ord_used (paid 10m ago, rem=2), ord_unpaid (AWAITING_PAYMENT)
        await session.execute(
            text(
                "INSERT INTO payment_orders "
                "(id, reference_code, user_id, channel, pack_id, credits_to_grant, "
                "original_amount_minor, discount_amount_minor, "
                "final_amount_minor, currency, applied_discounts_json, "
                "payment_mode, status, paid_at, created_at, updated_at) "
                "VALUES "
                "('ord_ok', 'SM-REFOK', :uid, 'whatsapp', 'pack_3_questions', "
                "3, 9900, 0, 9900, 'INR', '[]'::jsonb, 'razorpay', 'PAID', "
                ":t10m, :t10m, :t10m), "
                "('ord_old', 'SM-REFOLD', :uid, 'whatsapp', 'pack_3_questions', "
                "3, 9900, 0, 9900, 'INR', '[]'::jsonb, 'razorpay', 'PAID', "
                ":t61m, :t61m, :t61m), "
                "('ord_used', 'SM-REFUSED', :uid, 'whatsapp', 'pack_3_questions', "
                "3, 9900, 0, 9900, 'INR', '[]'::jsonb, 'razorpay', 'PAID', "
                ":t10m, :t10m, :t10m), "
                "('ord_unpaid', 'SM-REFUNP', :uid, 'whatsapp', 'pack_3_questions', "
                "3, 9900, 0, 9900, 'INR', '[]'::jsonb, 'razorpay', "
                "'AWAITING_PAYMENT', NULL, :t10m, :t10m)"
            ),
            {
                "uid": user_id,
                "t10m": now - timedelta(minutes=10),
                "t61m": now - timedelta(minutes=61),
            },
        )
        await session.execute(
            text(
                "INSERT INTO credit_grants "
                "(id, user_id, source_type, source_ref_id, initial_credits, "
                "remaining_credits, expires_at, created_at) "
                "VALUES "
                "('grt_ok', :uid, 'purchase', 'ord_ok', 3, 3, NULL, :t10m), "
                "('grt_old', :uid, 'purchase', 'ord_old', 3, 3, NULL, :t61m), "
                "('grt_used', :uid, 'purchase', 'ord_used', 3, 2, NULL, :t10m)"
            ),
            {
                "uid": user_id,
                "t10m": now - timedelta(minutes=10),
                "t61m": now - timedelta(minutes=61),
            },
        )
        await session.commit()

    # (a) ord_ok -> 200 REFUNDED + idempotent replay + hash mismatch 400
    r_ok = await client.post(
        "/v1/admin/orders/ord_ok/refund",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-ref-ok"),
        json={"reason": "Customer requested refund"},
    )
    assert r_ok.status_code == 200
    d_ok = r_ok.json()["data"]
    assert d_ok["order_id"] == "ord_ok"
    assert d_ok["status"] == "REFUNDED"
    assert d_ok["credits_revoked"] == 3
    assert d_ok["available_credits"] == 5
    assert d_ok["ledger_entry_id"].startswith("ldg_")

    r_replay = await client.post(
        "/v1/admin/orders/ord_ok/refund",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-ref-ok"),
        json={"reason": "Customer requested refund"},
    )
    assert r_replay.status_code == 200
    assert r_replay.json()["data"] == d_ok

    r_mismatch = await client.post(
        "/v1/admin/orders/ord_ok/refund",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-ref-ok"),
        json={"reason": "Different reason"},
    )
    assert r_mismatch.status_code == 400
    assert r_mismatch.json()["status"] == OrdersStatus.INVALID_INPUT

    # (b) ord_old (> 3600s) -> 409, not cached
    r_old = await client.post(
        "/v1/admin/orders/ord_old/refund",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-ref-old"),
        json={"reason": "Too old"},
    )
    assert r_old.status_code == 409

    # (c) ord_used (1 credit spent) -> 409, not cached
    r_used = await client.post(
        "/v1/admin/orders/ord_used/refund",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-ref-used"),
        json={"reason": "Used"},
    )
    assert r_used.status_code == 409

    # (d) ord_unpaid -> 409, not cached
    r_unpaid = await client.post(
        "/v1/admin/orders/ord_unpaid/refund",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-ref-unp"),
        json={"reason": "Unpaid"},
    )
    assert r_unpaid.status_code == 409

    # (e) unknown ord_missing -> 404
    r_missing = await client.post(
        "/v1/admin/orders/ord_missing/refund",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-ref-miss"),
        json={"reason": "Missing"},
    )
    assert r_missing.status_code == 404

    async with session_maker() as session:
        avail = (
            await session.execute(
                text("SELECT available_credits FROM user_wallets WHERE user_id = :uid"),
                {"uid": user_id},
            )
        ).scalar_one()
        assert avail == 5
        rem_ok = (
            await session.execute(
                text("SELECT remaining_credits FROM credit_grants WHERE id = 'grt_ok'")
            )
        ).scalar_one()
        assert rem_ok == 0
        cached_keys = {
            row[0]
            for row in (
                await session.execute(
                    text("SELECT idempotency_key FROM idempotency_records")
                )
            ).all()
        }
        assert "idem-ref-ok" in cached_keys
        assert "idem-ref-old" not in cached_keys
        assert "idem-ref-used" not in cached_keys
        assert "idem-ref-unp" not in cached_keys


async def test_1_6b_06_admin_reverse_service_order_hold_direct_and_silent(
    db_engine: AsyncEngine,
    app_context: tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink],
) -> None:
    """1.6b#06: Reverse DELIVERED hold/direct service orders & emit credits.released."""
    client, _container, _alerts = app_context
    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)
    now = datetime.now(UTC)

    user_id = "usr_01960000-0000-7000-8000-000000001661"
    async with session_maker() as session:
        await session.execute(
            text(
                "INSERT INTO user_wallets "
                "(user_id, available_credits, held_credits, welcome_granted, "
                "free_edits_used, paid_orders_count, is_anonymized, "
                "created_at, updated_at) "
                "VALUES (:uid, 0, 1, true, 0, 0, false, :ts, :ts)"
            ),
            {"uid": user_id, "ts": now},
        )
        await session.execute(
            text(
                "INSERT INTO service_orders "
                "(id, user_id, hold_id, action_type, status, original_credits, "
                "discount_credits, final_credits, applied_discounts_json, "
                "created_at, updated_at) "
                "VALUES "
                "('srv_hold', :uid, NULL, 'deep_question', 'DELIVERED', "
                "1, 0, 1, '[]'::jsonb, :ts, :ts), "
                "('srv_direct', :uid, NULL, 'post_confirm_edit', 'DELIVERED', "
                "1, 0, 1, '[]'::jsonb, :ts, :ts), "
                "('srv_silent', :uid, NULL, 'post_confirm_edit', 'DELIVERED', "
                "1, 0, 1, '[]'::jsonb, :ts, :ts), "
                "('srv_held', :uid, NULL, 'deep_question', 'HELD', "
                "1, 0, 1, '[]'::jsonb, :ts, :ts)"
            ),
            {"uid": user_id, "ts": now},
        )
        await session.execute(
            text(
                "INSERT INTO credit_holds "
                "(id, user_id, service_order_id, action_type, credits_held, "
                "lot_allocations_json, status, last_heartbeat_at, expires_at, "
                "created_at, updated_at, closed_at) "
                "VALUES "
                "('hld_1', :uid, 'srv_hold', 'deep_question', 1, '[]'::jsonb, "
                "'COMMITTED', :ts, :exp, :ts, :ts, :ts), "
                "('hld_2', :uid, 'srv_held', 'deep_question', 1, '[]'::jsonb, "
                "'ACTIVE', :ts, :exp, :ts, :ts, NULL)"
            ),
            {"uid": user_id, "ts": now, "exp": now + timedelta(minutes=15)},
        )
        await session.execute(
            text("UPDATE service_orders SET hold_id = 'hld_1' WHERE id = 'srv_hold'")
        )
        await session.execute(
            text("UPDATE service_orders SET hold_id = 'hld_2' WHERE id = 'srv_held'")
        )
        await session.commit()

    # (a) srv_hold (emit_released_signal=true default) + replay + hash mismatch
    r_a = await client.post(
        "/v1/admin/service-orders/srv_hold/reverse",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-rev-a"),
        json={"reason": "Bad reading"},
    )
    assert r_a.status_code == 200
    d_a = r_a.json()["data"]
    assert d_a["status"] == "REVERSED"
    assert d_a["credits_restored"] == 1
    assert d_a["available_credits"] == 1

    r_a_replay = await client.post(
        "/v1/admin/service-orders/srv_hold/reverse",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-rev-a"),
        json={"reason": "Bad reading"},
    )
    assert r_a_replay.status_code == 200
    assert r_a_replay.json()["data"] == d_a

    r_a_mismatch = await client.post(
        "/v1/admin/service-orders/srv_hold/reverse",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-rev-a"),
        json={"reason": "Changed reason"},
    )
    assert r_a_mismatch.status_code == 400

    # (b) srv_direct (hold_id=None, emit_released_signal=true)
    r_b = await client.post(
        "/v1/admin/service-orders/srv_direct/reverse",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-rev-b"),
        json={"reason": "Direct spend reversal", "emit_released_signal": True},
    )
    assert r_b.status_code == 200
    assert r_b.json()["data"]["available_credits"] == 2

    # (c) srv_silent (emit_released_signal=false -> 0 additional outbox rows)
    r_c = await client.post(
        "/v1/admin/service-orders/srv_silent/reverse",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-rev-c"),
        json={"reason": "Silent reversal", "emit_released_signal": False},
    )
    assert r_c.status_code == 200
    assert r_c.json()["data"]["available_credits"] == 3

    # (d) srv_held -> 409; (e) srv_missing -> 404
    r_d = await client.post(
        "/v1/admin/service-orders/srv_held/reverse",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-rev-d"),
        json={"reason": "Not delivered"},
    )
    assert r_d.status_code == 409

    r_e = await client.post(
        "/v1/admin/service-orders/srv_missing/reverse",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-rev-e"),
        json={"reason": "Missing"},
    )
    assert r_e.status_code == 404

    async with session_maker() as session:
        outbox = (
            (
                await session.execute(
                    text(
                        "SELECT event_type, payload_json FROM callback_outbox "
                        "ORDER BY created_at ASC"
                    )
                )
            )
            .mappings()
            .all()
        )
        assert len(outbox) == 2
        assert outbox[0]["event_type"] == "credits.released"
        assert outbox[0]["payload_json"]["hold_id"] == "hld_1"
        assert outbox[0]["payload_json"]["release_reason"] == "admin_refund"
        assert outbox[1]["event_type"] == "credits.released"
        assert outbox[1]["payload_json"]["hold_id"] is None
        assert outbox[1]["payload_json"]["release_reason"] == "admin_refund"


async def test_1_6b_07_admin_adjust_credits_positive_negative_fifo_and_guards(
    db_engine: AsyncEngine,
    app_context: tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink],
) -> None:
    """1.6b#07 (AT-PAY-014): Admin credit adjust (+/-, FIFO, outbox, 409, 422)."""
    client, _container, _alerts = app_context
    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)
    now = datetime.now(UTC)

    user_id = "usr_01960000-0000-7000-8000-000000001671"
    async with session_maker() as session:
        await session.execute(
            text(
                "INSERT INTO user_wallets "
                "(user_id, available_credits, held_credits, welcome_granted, "
                "free_edits_used, paid_orders_count, is_anonymized, "
                "created_at, updated_at) "
                "VALUES (:uid, 3, 0, true, 0, 0, false, :ts, :ts)"
            ),
            {"uid": user_id, "ts": now},
        )
        await session.execute(
            text(
                "INSERT INTO credit_grants "
                "(id, user_id, source_type, initial_credits, "
                "remaining_credits, expires_at, created_at) "
                "VALUES "
                "('grt_adj_a', :uid, 'purchase', 1, 1, :tomorrow, :ts), "
                "('grt_adj_b', :uid, 'purchase', 2, 2, NULL, :ts)"
            ),
            {"uid": user_id, "tomorrow": now + timedelta(days=1), "ts": now},
        )
        await session.commit()

    # (a) +2 with emit_released_signal=false + replay + hash mismatch
    r_a = await client.post(
        "/v1/admin/credits/adjust",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-adj-a"),
        json={
            "user_id": user_id,
            "credits_delta": 2,
            "reason": "Goodwill bonus",
            "emit_released_signal": False,
        },
    )
    assert r_a.status_code == 200
    d_a = r_a.json()["data"]
    assert d_a["available_credits"] == 5

    r_a_replay = await client.post(
        "/v1/admin/credits/adjust",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-adj-a"),
        json={
            "user_id": user_id,
            "credits_delta": 2,
            "reason": "Goodwill bonus",
            "emit_released_signal": False,
        },
    )
    assert r_a_replay.status_code == 200
    assert r_a_replay.json()["data"] == d_a

    r_a_mismatch = await client.post(
        "/v1/admin/credits/adjust",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-adj-a"),
        json={
            "user_id": user_id,
            "credits_delta": 3,
            "reason": "Goodwill bonus",
            "emit_released_signal": False,
        },
    )
    assert r_a_mismatch.status_code == 400

    # (b) +1 with emit_released_signal=true -> credits.released (hold_id=None)
    r_b = await client.post(
        "/v1/admin/credits/adjust",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-adj-b"),
        json={
            "user_id": user_id,
            "credits_delta": 1,
            "reason": "Support credit",
            "emit_released_signal": True,
        },
    )
    assert r_b.status_code == 200
    assert r_b.json()["data"]["available_credits"] == 6

    # (c) -2 FIFO: Lot A (1->0), Lot B (2->1)
    r_c = await client.post(
        "/v1/admin/credits/adjust",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-adj-c"),
        json={
            "user_id": user_id,
            "credits_delta": -2,
            "reason": "Chargeback clawback",
        },
    )
    assert r_c.status_code == 200
    assert r_c.json()["data"]["available_credits"] == 4

    # (d) -99 -> 409 Insufficient Credits, not cached
    r_d = await client.post(
        "/v1/admin/credits/adjust",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-adj-d"),
        json={
            "user_id": user_id,
            "credits_delta": -99,
            "reason": "Over-deduct",
        },
    )
    assert r_d.status_code == 409
    assert r_d.json()["status"] == OrdersStatus.INSUFFICIENT_CREDITS

    # (e) credits_delta=0 or empty reason -> 400/422
    for bad_body in (
        {"user_id": user_id, "credits_delta": 0, "reason": "Zero"},
        {"user_id": user_id, "credits_delta": 1, "reason": ""},
    ):
        r_e = await client.post(
            "/v1/admin/credits/adjust",
            headers=_admin_headers(operator_id="ops_dev", idempotency_key="idem-adj-e"),
            json=bad_body,
        )
        assert r_e.status_code in (400, 422)

    async with session_maker() as session:
        lots: dict[str, int] = {
            str(row[0]): int(row[1])
            for row in (
                await session.execute(
                    text(
                        "SELECT id, remaining_credits FROM credit_grants "
                        "WHERE id IN ('grt_adj_a', 'grt_adj_b')"
                    )
                )
            ).all()
        }
        assert lots["grt_adj_a"] == 0
        assert lots["grt_adj_b"] == 1

        outbox = (
            (
                await session.execute(
                    text("SELECT event_type, payload_json FROM callback_outbox")
                )
            )
            .mappings()
            .all()
        )
        assert len(outbox) == 1
        assert outbox[0]["payload_json"]["hold_id"] is None
        assert outbox[0]["payload_json"]["release_reason"] == "admin_refund"


async def test_1_6b_08_admin_config_kill_switch_release_override_and_metrics(
    db_engine: AsyncEngine,
    app_context: tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink],
) -> None:
    """1.6b#08 (AT-PAY-015): Admin config, kill switch, release override, metrics."""
    client, _container, _alerts = app_context
    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)
    now = datetime.now(UTC)

    user_id = "usr_01960000-0000-7000-8000-000000001681"
    # Seed wallet + active hold + PAID (9900) + REFUNDED (4900) + PENDING claim
    r_ent = await client.post(
        "/v1/entitlements/check",
        headers=_internal_headers(),
        json={"user_id": user_id, "action_type": "initial_overview"},
    )
    assert r_ent.status_code == 200

    r_hold = await client.post(
        "/v1/holds",
        headers=_internal_headers(idempotency_key="idem-hld-08"),
        json={"user_id": user_id, "action_type": "initial_overview"},
    )
    assert r_hold.status_code == 200
    hold_id = r_hold.json()["data"]["hold_id"]

    async with session_maker() as session:
        await session.execute(
            text(
                "INSERT INTO payment_orders "
                "(id, reference_code, user_id, channel, pack_id, credits_to_grant, "
                "original_amount_minor, discount_amount_minor, "
                "final_amount_minor, currency, applied_discounts_json, "
                "payment_mode, status, paid_at, created_at, updated_at) "
                "VALUES "
                "('ord_m_paid', 'SM-MPAID', :uid, 'whatsapp', 'pack_3_questions', "
                "3, 9900, 0, 9900, 'INR', '[]'::jsonb, 'razorpay', 'PAID', "
                ":ts, :ts, :ts), "
                "('ord_m_ref', 'SM-MREF', :uid, 'whatsapp', 'pack_1_question', "
                "1, 4900, 0, 4900, 'INR', '[]'::jsonb, 'razorpay', 'REFUNDED', "
                ":ts, :ts, :ts), "
                "('ord_m_pend', 'SM-MPEND', :uid, 'whatsapp', 'pack_1_question', "
                "1, 4900, 0, 4900, 'INR', '[]'::jsonb, 'manual_upi', "
                "'PENDING_VERIFICATION', NULL, :ts, :ts)"
            ),
            {"uid": user_id, "ts": now},
        )
        await session.execute(
            text(
                "INSERT INTO manual_payment_claims "
                "(id, order_id, user_id, utr_normalized, status, "
                "expires_at, created_at, updated_at) "
                "VALUES ('clm_m_1', 'ord_m_pend', :uid, 'UTRMETRICS12345', "
                "'PENDING_VERIFICATION', :exp, :ts, :ts)"
            ),
            {"uid": user_id, "exp": now + timedelta(hours=72), "ts": now},
        )
        await session.commit()

    # (a) GET /v1/admin/config returns standalone defaults
    r_cfg = await client.get(
        "/v1/admin/config",
        headers=_admin_headers(operator_id="ops_cfg"),
    )
    assert r_cfg.status_code == 200
    cfg_data = r_cfg.json()["data"]
    assert cfg_data["service_enabled"] is True
    assert cfg_data["active_payment_mode"] == "razorpay"
    assert cfg_data["razorpay_to_manual_fallback"] is False
    assert cfg_data["payment_link_reuse_minutes"] == 30
    assert cfg_data["manual_claim_expiry_hours"] == 72

    # (b) PATCH /v1/admin/config disables service & updates upi_vpa
    r_patch = await client.patch(
        "/v1/admin/config",
        headers=_admin_headers(operator_id="ops_cfg"),
        json={"service_enabled": False, "upi_vpa": "new@upi"},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["data"]["service_enabled"] is False
    assert r_patch.json()["data"]["upi_vpa"] == "new@upi"

    async with session_maker() as session:
        updated_by = (
            await session.execute(
                text(
                    "SELECT updated_by FROM service_config "
                    "WHERE key = 'service_enabled'"
                )
            )
        ).scalar_one()
        assert updated_by == "ops_cfg"

    # (c) service_enabled=false: entitlements/manual-claims -> 503; release -> 200
    r_ent_off = await client.post(
        "/v1/entitlements/check",
        headers=_internal_headers(),
        json={"user_id": user_id, "action_type": "deep_question"},
    )
    assert r_ent_off.status_code == 503
    assert r_ent_off.json()["status"] == OrdersStatus.SERVICE_DISABLED

    r_clm_off = await client.post(
        "/v1/manual-claims",
        headers=_internal_headers(),
        json={"user_id": user_id, "utr": "UTRDISABLED12345"},
    )
    assert r_clm_off.status_code == 503
    assert r_clm_off.json()["status"] == OrdersStatus.SERVICE_DISABLED

    r_rel = await client.post(
        f"/v1/holds/{hold_id}/release",
        headers=_internal_headers(idempotency_key="idem-rel-08"),
        json={"reason": "safety_turn"},
    )
    assert r_rel.status_code == 200
    assert r_rel.json()["data"]["status"] == "RELEASED"

    async with session_maker() as session:
        rel_ev = (
            await session.execute(
                text(
                    "SELECT payload_json FROM callback_outbox "
                    "WHERE event_type = 'credits.released'"
                )
            )
        ).scalar_one()
        assert rel_ev["release_reason"] == "caller_release"
        assert rel_ev["note"] == "safety_turn"

    # (d) Re-enable & check GET /v1/admin/metrics
    r_on = await client.patch(
        "/v1/admin/config",
        headers=_admin_headers(operator_id="ops_cfg"),
        json={"service_enabled": True},
    )
    assert r_on.status_code == 200

    r_metrics = await client.get(
        "/v1/admin/metrics",
        headers=_admin_headers(operator_id="ops_cfg"),
    )
    assert r_metrics.status_code == 200
    m = r_metrics.json()["data"]
    assert m["total_revenue"] == {"amount_minor": 9900, "currency": "INR"}
    assert m["pending_claims_count"] == 1
    assert m["active_holds_count"] == 0
    assert isinstance(m["credits_granted"], int) and m["credits_granted"] >= 1
    assert isinstance(m["credits_spent"], int)
    assert isinstance(m["credits_released"], int) and m["credits_released"] >= 1
    assert isinstance(m["credits_refunded"], int)


async def test_1_6b_09_anonymize_user_financials_all_8_tables_and_guards(
    db_engine: AsyncEngine,
) -> None:
    """1.6b#09 (AT-PAY-014): Shadow-row anonymization across 8 tables & guards."""
    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)
    now = datetime.now(UTC)

    usr_del = "usr_del_1"
    usr_hold = "usr_active_hold"
    usr_claim = "usr_pending_claim"

    async with session_maker() as session:
        # (a) usr_del_1 across all 8 tables
        await session.execute(
            text(
                "INSERT INTO user_wallets "
                "(user_id, available_credits, held_credits, welcome_granted, "
                "free_edits_used, paid_orders_count, is_anonymized, "
                "created_at, updated_at) "
                "VALUES "
                "(:u1, 3, 0, true, 1, 1, false, :ts, :ts), "
                "(:u2, 0, 1, true, 0, 0, false, :ts, :ts), "
                "(:u3, 1, 0, true, 0, 0, false, :ts, :ts)"
            ),
            {"u1": usr_del, "u2": usr_hold, "u3": usr_claim, "ts": now},
        )
        await session.execute(
            text(
                "INSERT INTO credit_grants "
                "(id, user_id, source_type, initial_credits, "
                "remaining_credits, created_at) "
                "VALUES ('grt_anon_1', :u1, 'purchase', 3, 3, :ts)"
            ),
            {"u1": usr_del, "ts": now},
        )
        await session.execute(
            text(
                "INSERT INTO service_orders "
                "(id, user_id, hold_id, action_type, status, original_credits, "
                "discount_credits, final_credits, applied_discounts_json, "
                "created_at, updated_at) "
                "VALUES "
                "('srv_anon_1', :u1, NULL, 'profile_unlock_and_reading', "
                "'DELIVERED', 2, 0, 2, '[]'::jsonb, :ts, :ts), "
                "('srv_anon_2', :u2, NULL, 'deep_question', 'HELD', "
                "1, 0, 1, '[]'::jsonb, :ts, :ts)"
            ),
            {"u1": usr_del, "u2": usr_hold, "ts": now},
        )
        await session.execute(
            text(
                "INSERT INTO credit_holds "
                "(id, user_id, service_order_id, action_type, credits_held, "
                "lot_allocations_json, status, last_heartbeat_at, expires_at, "
                "created_at, updated_at) "
                "VALUES "
                "('hld_anon_done', :u1, 'srv_anon_1', 'deep_question', 1, "
                "'[]'::jsonb, 'COMMITTED', :ts, :exp, :ts, :ts), "
                "('hld_anon_act', :u2, 'srv_anon_2', 'deep_question', 1, "
                "'[]'::jsonb, 'ACTIVE', :ts, :exp, :ts, :ts)"
            ),
            {
                "u1": usr_del,
                "u2": usr_hold,
                "ts": now,
                "exp": now + timedelta(minutes=15),
            },
        )
        await session.execute(
            text(
                "UPDATE service_orders SET hold_id = 'hld_anon_done' "
                "WHERE id = 'srv_anon_1'"
            )
        )
        await session.execute(
            text(
                "UPDATE service_orders SET hold_id = 'hld_anon_act' "
                "WHERE id = 'srv_anon_2'"
            )
        )
        await session.execute(
            text(
                "INSERT INTO unlocked_profiles "
                "(user_id, profile_id, service_order_id, unlocked_at) "
                "VALUES (:u1, 'prof_mom', 'srv_anon_1', :ts)"
            ),
            {"u1": usr_del, "ts": now},
        )
        await session.execute(
            text(
                "INSERT INTO payment_orders "
                "(id, reference_code, user_id, channel, pack_id, credits_to_grant, "
                "original_amount_minor, discount_amount_minor, "
                "final_amount_minor, currency, "
                "applied_discounts_json, payment_mode, status, "
                "created_at, updated_at) "
                "VALUES "
                "('ord_anon_1', 'SM-ANON1', :u1, 'whatsapp', 'pack_3_questions', "
                "3, 9900, 0, 9900, 'INR', '[]'::jsonb, 'manual_upi', 'PAID', "
                ":ts, :ts), "
                "('ord_anon_3', 'SM-ANON3', :u3, 'whatsapp', 'pack_1_question', "
                "1, 4900, 0, 4900, 'INR', '[]'::jsonb, 'manual_upi', "
                "'PENDING_VERIFICATION', :ts, :ts)"
            ),
            {"u1": usr_del, "u3": usr_claim, "ts": now},
        )
        await session.execute(
            text(
                "INSERT INTO manual_payment_claims "
                "(id, order_id, user_id, utr_normalized, status, "
                "expires_at, created_at, updated_at) "
                "VALUES "
                "('clm_anon_1', 'ord_anon_1', :u1, 'UTRANON1234567', "
                "'APPROVED', :exp, :ts, :ts), "
                "('clm_anon_3', 'ord_anon_3', :u3, 'UTRANON3456789', "
                "'PENDING_VERIFICATION', :exp, :ts, :ts)"
            ),
            {
                "u1": usr_del,
                "u3": usr_claim,
                "exp": now + timedelta(hours=72),
                "ts": now,
            },
        )
        await session.execute(
            text(
                "INSERT INTO credit_ledger_entries "
                "(id, user_id, entry_type, credits_delta, held_delta, "
                "balance_available_after, balance_held_after, actor, reason, "
                "metadata_json, created_at) "
                "VALUES ('ldg_anon_1', :u1, 'PURCHASE_GRANT', 3, 0, 3, 0, "
                "'system', 'grant', '{}'::jsonb, :ts)"
            ),
            {"u1": usr_del, "ts": now},
        )
        await session.commit()

    def uow_factory() -> SqlAlchemyOrdersUnitOfWork:
        return SqlAlchemyOrdersUnitOfWork(session_maker)

    uc = AnonymizeUserFinancialsUseCase(uow_factory, anonymization_salt=ANON_SALT)

    # (1) Anonymize usr_del_1
    expected_anon_id = (
        "anon_" + hashlib.sha256(f"{ANON_SALT}:{usr_del}".encode()).hexdigest()[:16]
    )
    res = await uc.execute(AnonymizeUserCommand(user_id=usr_del, force=False))
    assert res.anonymized_user_id == expected_anon_id

    tables = (
        "user_wallets",
        "unlocked_profiles",
        "credit_grants",
        "credit_holds",
        "service_orders",
        "payment_orders",
        "manual_payment_claims",
        "credit_ledger_entries",
    )
    async with session_maker() as session:
        for tbl in tables:
            old_cnt = (
                await session.execute(
                    text(f"SELECT COUNT(*) FROM {tbl} WHERE user_id = :u"),
                    {"u": usr_del},
                )
            ).scalar_one()
            new_cnt = (
                await session.execute(
                    text(f"SELECT COUNT(*) FROM {tbl} WHERE user_id = :u"),
                    {"u": expected_anon_id},
                )
            ).scalar_one()
            assert old_cnt == 0, f"{tbl} still references {usr_del}"
            assert new_cnt == 1, f"{tbl} missing anonymized row for {expected_anon_id}"

        shadow = (
            (
                await session.execute(
                    text(
                        "SELECT available_credits, free_edits_used, "
                        "paid_orders_count, is_anonymized "
                        "FROM user_wallets WHERE user_id = :u"
                    ),
                    {"u": expected_anon_id},
                )
            )
            .mappings()
            .one()
        )
        assert shadow["available_credits"] == 3
        assert shadow["free_edits_used"] == 1
        assert shadow["paid_orders_count"] == 1
        assert shadow["is_anonymized"] is True

        ledger_sum = (
            await session.execute(
                text(
                    "SELECT COALESCE(SUM(credits_delta), 0) "
                    "FROM credit_ledger_entries WHERE user_id = :u"
                ),
                {"u": expected_anon_id},
            )
        ).scalar_one()
        assert ledger_sum == 3

    # (2) usr_active_hold: force=False rejects, force=True succeeds
    with pytest.raises(DomainError):
        await uc.execute(AnonymizeUserCommand(user_id=usr_hold, force=False))
    res_force = await uc.execute(AnonymizeUserCommand(user_id=usr_hold, force=True))
    assert res_force.anonymized_user_id.startswith("anon_")

    # (3) usr_pending_claim: force=False rejects and leaves untouched
    with pytest.raises(DomainError):
        await uc.execute(AnonymizeUserCommand(user_id=usr_claim, force=False))
    async with session_maker() as session:
        still_there = (
            await session.execute(
                text("SELECT COUNT(*) FROM user_wallets WHERE user_id = :u"),
                {"u": usr_claim},
            )
        ).scalar_one()
        assert still_there == 1
