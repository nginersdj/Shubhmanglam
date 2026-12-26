"""Postgres 18 integration tests for Task 1.6-fix1: contract, concurrency & cutoff."""

from __future__ import annotations

import asyncio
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
from orders_payments.bootstrap import OrdersContainer, build_container
from orders_payments.domain.approval_token import sign_approval_token
from orders_payments.domain.entities import OrdersStatus
from orders_payments.main import create_app
from orders_payments.settings import OrdersSettings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    async_sessionmaker,
    create_async_engine,
)

SERVICE_ROOT = Path(__file__).resolve().parents[2]
APPROVAL_SECRET = "test-approval-secret-fix1"
ANON_SALT = "test-anon-salt-fix1"
PUBLIC_ADMIN_BASE = "https://admin.shubhmanglam.test"


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(SERVICE_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVICE_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _internal_headers(
    *,
    idempotency_key: str | None = None,
    trace_id: str = "trc_fix1_int",
    turn_id: str | None = "trn_fix1_int",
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
    trace_id: str = "trc_fix1_admin",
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
        razorpay_webhook_secret="test-rzp-whsec-fix1",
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
        transport=transport,
        base_url="http://orders-payments.test",
    ) as client:
        try:
            yield client, container, alerts
        finally:
            await container.close()


async def test_1_6_fix1_01_manual_claim_approve_emits_manual_admin_verification_source(
    db_engine: AsyncEngine,
    app_context: tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink],
) -> None:
    """1.6-fix1#1: Manual UPI approval emits verification_source='manual_admin'."""
    client, _container, _alerts = app_context
    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)
    now = datetime.now(UTC)

    user_id = "usr_01960000-0000-7000-8000-00000000f101"
    order_id = "ord_fix1_manual_01"
    claim_id = "clm_fix1_manual_01"

    async with session_maker() as session:
        await session.execute(
            text(
                "INSERT INTO user_wallets "
                "(user_id, available_credits, held_credits, welcome_granted, "
                "free_edits_used, paid_orders_count, is_anonymized, "
                "created_at, updated_at) "
                "VALUES (:uid, 0, 0, true, 0, 0, false, :ts, :ts)"
            ),
            {"uid": user_id, "ts": now},
        )
        await session.execute(
            text(
                "INSERT INTO payment_orders "
                "(id, reference_code, user_id, channel, pack_id, credits_to_grant, "
                "original_amount_minor, discount_amount_minor, final_amount_minor, "
                "currency, applied_discounts_json, payment_mode, status, "
                "created_at, updated_at) "
                "VALUES (:oid, 'SM-FIX101', :uid, 'whatsapp', 'pack_3_questions', 3, "
                "9900, 0, 9900, 'INR', '[]'::jsonb, 'manual_upi', "
                "'PENDING_VERIFICATION', :ts, :ts)"
            ),
            {"oid": order_id, "uid": user_id, "ts": now},
        )
        await session.execute(
            text(
                "INSERT INTO manual_payment_claims "
                "(id, order_id, user_id, utr_normalized, status, "
                "expires_at, created_at, updated_at) "
                "VALUES (:cid, :oid, :uid, 'UTRFIX1000000001', "
                "'PENDING_VERIFICATION', :exp, :ts, :ts)"
            ),
            {
                "cid": claim_id,
                "oid": order_id,
                "uid": user_id,
                "exp": now + timedelta(hours=72),
                "ts": now,
            },
        )
        await session.commit()

    approve_token = sign_approval_token(
        claim_id=claim_id,
        action="approve",
        expires_at=now + timedelta(hours=72),
        secret=APPROVAL_SECRET,
    )

    resp = await client.post(
        f"/v1/admin/manual-claims/{claim_id}/approve",
        params={"token": approve_token},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == OrdersStatus.SUCCESS

    async with session_maker() as session:
        order_row = (
            (
                await session.execute(
                    text(
                        "SELECT status, verification_source "
                        "FROM payment_orders WHERE id = :oid"
                    ),
                    {"oid": order_id},
                )
            )
            .mappings()
            .one()
        )
        assert order_row["status"] == "PAID"
        assert order_row["verification_source"] == "manual_admin"

        outbox_row = (
            (
                await session.execute(
                    text(
                        "SELECT event_type, payload_json FROM callback_outbox "
                        "WHERE event_type = 'payment.confirmed'"
                    )
                )
            )
            .mappings()
            .one()
        )
        assert outbox_row["payload_json"]["verification_source"] == "manual_admin"
        assert outbox_row["payload_json"]["order_id"] == order_id


async def test_1_6_fix1_02_concurrent_admin_adjust_credits_idempotency_and_mismatch(
    db_engine: AsyncEngine,
    app_context: tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink],
) -> None:
    """1.6-fix1#2: Concurrent adjust_credits replays once; mismatch returns 400."""
    client, _container, _alerts = app_context
    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)
    now = datetime.now(UTC)

    user_a = "usr_01960000-0000-7000-8000-00000000f102"
    user_b = "usr_01960000-0000-7000-8000-00000000f103"

    async with session_maker() as session:
        for uid in (user_a, user_b):
            await session.execute(
                text(
                    "INSERT INTO user_wallets "
                    "(user_id, available_credits, held_credits, welcome_granted, "
                    "free_edits_used, paid_orders_count, is_anonymized, "
                    "created_at, updated_at) "
                    "VALUES (:uid, 2, 0, true, 0, 0, false, :ts, :ts)"
                ),
                {"uid": uid, "ts": now},
            )
        await session.commit()

    # (a) Identical concurrent payloads (+3) with same X-Idempotency-Key
    same_payload = {
        "user_id": user_a,
        "credits_delta": 3,
        "reason": "Concurrent goodwill bonus",
        "emit_released_signal": False,
    }
    r1, r2 = await asyncio.gather(
        client.post(
            "/v1/admin/credits/adjust",
            headers=_admin_headers(
                operator_id="ops_a",
                idempotency_key="idem-fix1-adj-same",
            ),
            json=same_payload,
        ),
        client.post(
            "/v1/admin/credits/adjust",
            headers=_admin_headers(
                operator_id="ops_a",
                idempotency_key="idem-fix1-adj-same",
            ),
            json=same_payload,
        ),
    )

    assert r1.status_code == 200
    assert r2.status_code == 200
    d1 = r1.json()["data"]
    d2 = r2.json()["data"]
    assert d1["ledger_entry_id"] == d2["ledger_entry_id"]
    assert d1["available_credits"] == 5
    assert d2["available_credits"] == 5

    async with session_maker() as session:
        avail_a = (
            await session.execute(
                text("SELECT available_credits FROM user_wallets WHERE user_id = :uid"),
                {"uid": user_a},
            )
        ).scalar_one()
        assert avail_a == 5

        adj_count_a = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM credit_ledger_entries "
                    "WHERE user_id = :uid AND entry_type = 'ADMIN_ADJUSTMENT'"
                ),
                {"uid": user_a},
            )
        ).scalar_one()
        assert adj_count_a == 1

    # (b) Differing concurrent payloads (+3 vs +5) with same X-Idempotency-Key
    m1, m2 = await asyncio.gather(
        client.post(
            "/v1/admin/credits/adjust",
            headers=_admin_headers(
                operator_id="ops_b",
                idempotency_key="idem-fix1-adj-diff",
            ),
            json={
                "user_id": user_b,
                "credits_delta": 3,
                "reason": "Payload A",
                "emit_released_signal": False,
            },
        ),
        client.post(
            "/v1/admin/credits/adjust",
            headers=_admin_headers(
                operator_id="ops_b",
                idempotency_key="idem-fix1-adj-diff",
            ),
            json={
                "user_id": user_b,
                "credits_delta": 5,
                "reason": "Payload B",
                "emit_released_signal": False,
            },
        ),
    )

    codes = sorted([m1.status_code, m2.status_code])
    assert codes == [200, 400]
    err_resp = m1 if m1.status_code == 400 else m2
    ok_resp = m1 if m1.status_code == 200 else m2
    assert err_resp.json()["status"] == OrdersStatus.INVALID_INPUT
    expected_avail_b = ok_resp.json()["data"]["available_credits"]
    assert expected_avail_b in (5, 7)

    async with session_maker() as session:
        avail_b = (
            await session.execute(
                text("SELECT available_credits FROM user_wallets WHERE user_id = :uid"),
                {"uid": user_b},
            )
        ).scalar_one()
        assert avail_b == expected_avail_b

        adj_count_b = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM credit_ledger_entries "
                    "WHERE user_id = :uid AND entry_type = 'ADMIN_ADJUSTMENT'"
                ),
                {"uid": user_b},
            )
        ).scalar_one()
        assert adj_count_b == 1


async def test_1_6_fix1_03_concurrent_admin_refund_and_reverse_idempotency(
    db_engine: AsyncEngine,
    app_context: tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink],
) -> None:
    """1.6-fix1#3: Concurrent refund and reverse replay 200 without 409."""
    client, _container, _alerts = app_context
    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)
    now = datetime.now(UTC)

    user_ref = "usr_01960000-0000-7000-8000-00000000f104"
    user_rev = "usr_01960000-0000-7000-8000-00000000f105"

    async with session_maker() as session:
        # (a) Seed PAID PaymentOrder within 1h with 0 spent
        await session.execute(
            text(
                "INSERT INTO user_wallets "
                "(user_id, available_credits, held_credits, welcome_granted, "
                "free_edits_used, paid_orders_count, is_anonymized, "
                "created_at, updated_at) "
                "VALUES (:uid, 5, 0, true, 0, 1, false, :ts, :ts)"
            ),
            {"uid": user_ref, "ts": now - timedelta(minutes=20)},
        )
        await session.execute(
            text(
                "INSERT INTO payment_orders "
                "(id, reference_code, user_id, channel, pack_id, credits_to_grant, "
                "original_amount_minor, discount_amount_minor, final_amount_minor, "
                "currency, applied_discounts_json, payment_mode, status, paid_at, "
                "created_at, updated_at) "
                "VALUES ('ord_fix1_ref', 'SM-FIX1REF', :uid, 'whatsapp', "
                "'pack_3_questions', 3, 9900, 0, 9900, 'INR', '[]'::jsonb, "
                "'razorpay', 'PAID', :t10m, :t10m, :t10m)"
            ),
            {"uid": user_ref, "t10m": now - timedelta(minutes=10)},
        )
        await session.execute(
            text(
                "INSERT INTO credit_grants "
                "(id, user_id, source_type, source_ref_id, initial_credits, "
                "remaining_credits, expires_at, created_at) "
                "VALUES ('grt_fix1_ref', :uid, 'purchase', 'ord_fix1_ref', 3, 3, "
                "NULL, :t10m)"
            ),
            {"uid": user_ref, "t10m": now - timedelta(minutes=10)},
        )

        # (b) Seed DELIVERED ServiceOrder
        await session.execute(
            text(
                "INSERT INTO user_wallets "
                "(user_id, available_credits, held_credits, welcome_granted, "
                "free_edits_used, paid_orders_count, is_anonymized, "
                "created_at, updated_at) "
                "VALUES (:uid, 1, 0, true, 0, 0, false, :ts, :ts)"
            ),
            {"uid": user_rev, "ts": now - timedelta(minutes=20)},
        )
        await session.execute(
            text(
                "INSERT INTO service_orders "
                "(id, user_id, hold_id, action_type, status, original_credits, "
                "discount_credits, final_credits, applied_discounts_json, "
                "created_at, updated_at) "
                "VALUES ('srv_fix1_rev', :uid, NULL, 'post_confirm_edit', "
                "'DELIVERED', 1, 0, 1, '[]'::jsonb, :ts, :ts)"
            ),
            {"uid": user_rev, "ts": now - timedelta(minutes=10)},
        )
        await session.commit()

    # (a) Concurrent refund with identical X-Idempotency-Key
    rf1, rf2 = await asyncio.gather(
        client.post(
            "/v1/admin/orders/ord_fix1_ref/refund",
            headers=_admin_headers(
                operator_id="ops_ref",
                idempotency_key="idem-fix1-refund-conc",
            ),
            json={"reason": "Customer requested refund"},
        ),
        client.post(
            "/v1/admin/orders/ord_fix1_ref/refund",
            headers=_admin_headers(
                operator_id="ops_ref",
                idempotency_key="idem-fix1-refund-conc",
            ),
            json={"reason": "Customer requested refund"},
        ),
    )
    assert rf1.status_code == 200
    assert rf2.status_code == 200
    rf1_data = rf1.json()["data"]
    rf2_data = rf2.json()["data"]
    assert rf1_data["ledger_entry_id"] == rf2_data["ledger_entry_id"]
    assert rf1_data["available_credits"] == 2
    assert rf2_data["available_credits"] == 2

    # (b) Concurrent service-order reverse with identical X-Idempotency-Key
    rv1, rv2 = await asyncio.gather(
        client.post(
            "/v1/admin/service-orders/srv_fix1_rev/reverse",
            headers=_admin_headers(
                operator_id="ops_rev",
                idempotency_key="idem-fix1-reverse-conc",
            ),
            json={"reason": "Defective delivery", "emit_released_signal": False},
        ),
        client.post(
            "/v1/admin/service-orders/srv_fix1_rev/reverse",
            headers=_admin_headers(
                operator_id="ops_rev",
                idempotency_key="idem-fix1-reverse-conc",
            ),
            json={"reason": "Defective delivery", "emit_released_signal": False},
        ),
    )
    assert rv1.status_code == 200
    assert rv2.status_code == 200
    rv1_data = rv1.json()["data"]
    rv2_data = rv2.json()["data"]
    assert rv1_data["ledger_entry_id"] == rv2_data["ledger_entry_id"]
    assert rv1_data["available_credits"] == 2
    assert rv2_data["available_credits"] == 2

    async with session_maker() as session:
        ref_ledger_cnt = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM credit_ledger_entries "
                    "WHERE user_id = :uid AND entry_type = 'REFUND_REVERSAL'"
                ),
                {"uid": user_ref},
            )
        ).scalar_one()
        assert ref_ledger_cnt == 1

        rev_ledger_cnt = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM credit_ledger_entries "
                    "WHERE user_id = :uid AND entry_type = 'REFUND_REVERSAL'"
                ),
                {"uid": user_rev},
            )
        ).scalar_one()
        assert rev_ledger_cnt == 1


async def test_1_6_fix1_04_expired_idempotency_record_is_ignored_and_replaced(
    db_engine: AsyncEngine,
    app_context: tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink],
) -> None:
    """1.6-fix1#4: Expired idempotency_records row (expires_at <= now) is ignored."""
    client, _container, _alerts = app_context
    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)
    now = datetime.now(UTC)

    user_id = "usr_01960000-0000-7000-8000-00000000f106"
    idem_key = "idem-fix1-expired-key"

    async with session_maker() as session:
        await session.execute(
            text(
                "INSERT INTO user_wallets "
                "(user_id, available_credits, held_credits, welcome_granted, "
                "free_edits_used, paid_orders_count, is_anonymized, "
                "created_at, updated_at) "
                "VALUES (:uid, 2, 0, true, 0, 0, false, :ts, :ts)"
            ),
            {"uid": user_id, "ts": now - timedelta(days=8)},
        )
        # Seed an expired idempotency record with a DIFFERENT 64-char request_hash
        stale_hash = "0" * 64
        stale_resp = json.dumps(
            {"ledger_entry_id": "ldg_stale", "available_credits": 99}
        )
        await session.execute(
            text(
                "INSERT INTO idempotency_records "
                "(operation, idempotency_key, request_hash, http_status, "
                "response_json, created_at, expires_at) "
                "VALUES ('adjust_credits', :key, :hash, 200, "
                "CAST(:resp AS jsonb), :created, :expired)"
            ),
            {
                "key": idem_key,
                "hash": stale_hash,
                "resp": stale_resp,
                "created": now - timedelta(days=8),
                "expired": now - timedelta(hours=1),
            },
        )
        await session.commit()

    resp = await client.post(
        "/v1/admin/credits/adjust",
        headers=_admin_headers(operator_id="ops_dev", idempotency_key=idem_key),
        json={
            "user_id": user_id,
            "credits_delta": 2,
            "reason": "Fresh adjustment after TTL expiry",
            "emit_released_signal": False,
        },
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["available_credits"] == 4
    assert data["ledger_entry_id"] != "ldg_stale"

    async with session_maker() as session:
        avail = (
            await session.execute(
                text("SELECT available_credits FROM user_wallets WHERE user_id = :uid"),
                {"uid": user_id},
            )
        ).scalar_one()
        assert avail == 4

        rec = (
            (
                await session.execute(
                    text(
                        "SELECT request_hash, expires_at FROM idempotency_records "
                        "WHERE operation = 'adjust_credits' AND idempotency_key = :key"
                    ),
                    {"key": idem_key},
                )
            )
            .mappings()
            .one()
        )
        assert rec["request_hash"].strip() != "0" * 64
        assert rec["expires_at"] > now


async def test_1_6_fix1_05_manual_claim_null_order_id_enforces_72h_cutoff(
    db_engine: AsyncEngine,
    app_context: tuple[httpx.AsyncClient, OrdersContainer, FakeAlertSink],
) -> None:
    """1.6-fix1#5: order_id=null claim ignores >72h order and picks 1h-old order."""
    client, _container, _alerts = app_context
    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)
    now = datetime.now(UTC)

    user_id = "usr_01960000-0000-7000-8000-00000000f107"
    old_order_id = "ord_fix1_old_73h"
    fresh_order_id = "ord_fix1_fresh_1h"

    async with session_maker() as session:
        await session.execute(
            text(
                "INSERT INTO user_wallets "
                "(user_id, available_credits, held_credits, welcome_granted, "
                "free_edits_used, paid_orders_count, is_anonymized, "
                "created_at, updated_at) "
                "VALUES (:uid, 0, 0, true, 0, 0, false, :ts_old, :ts_old)"
            ),
            {"uid": user_id, "ts_old": now - timedelta(hours=73)},
        )
        await session.execute(
            text(
                "INSERT INTO payment_orders "
                "(id, reference_code, user_id, channel, pack_id, credits_to_grant, "
                "original_amount_minor, discount_amount_minor, final_amount_minor, "
                "currency, applied_discounts_json, payment_mode, status, "
                "created_at, updated_at) "
                "VALUES (:oid, 'SM-OLD73H', :uid, 'whatsapp', 'pack_1_question', 1, "
                "4900, 0, 4900, 'INR', '[]'::jsonb, 'manual_upi', "
                "'AWAITING_PAYMENT', :ts_old, :ts_old)"
            ),
            {"oid": old_order_id, "uid": user_id, "ts_old": now - timedelta(hours=73)},
        )
        await session.commit()

    # (a) Only a 73h-old AWAITING_PAYMENT manual_upi order exists -> 400 Invalid Input
    r_old = await client.post(
        "/v1/manual-claims",
        headers=_internal_headers(),
        json={"user_id": user_id, "utr": "UTRFIX173H000001", "order_id": None},
    )
    assert r_old.status_code == 400
    assert r_old.json()["status"] == OrdersStatus.INVALID_INPUT

    # (b) Add a 1h-old AWAITING_PAYMENT manual_upi order -> attaches to fresh order
    async with session_maker() as session:
        await session.execute(
            text(
                "INSERT INTO payment_orders "
                "(id, reference_code, user_id, channel, pack_id, credits_to_grant, "
                "original_amount_minor, discount_amount_minor, final_amount_minor, "
                "currency, applied_discounts_json, payment_mode, status, "
                "created_at, updated_at) "
                "VALUES (:oid, 'SM-NEW1H', :uid, 'whatsapp', 'pack_1_question', 1, "
                "4900, 0, 4900, 'INR', '[]'::jsonb, 'manual_upi', "
                "'AWAITING_PAYMENT', :ts_new, :ts_new)"
            ),
            {"oid": fresh_order_id, "uid": user_id, "ts_new": now - timedelta(hours=1)},
        )
        await session.commit()

    r_fresh = await client.post(
        "/v1/manual-claims",
        headers=_internal_headers(),
        json={"user_id": user_id, "utr": "UTRFIX173H000002", "order_id": None},
    )
    assert r_fresh.status_code == 200
    data = r_fresh.json()["data"]
    assert data["status"] == "PENDING_VERIFICATION"
    assert data["order_id"] == fresh_order_id
