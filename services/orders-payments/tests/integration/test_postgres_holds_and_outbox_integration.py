"""Postgres 18 integration tests for Task 1.5b holds, profile unlock & outbox."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from orders_payments.adapters.db.fake_uow import FakeAlertSink, FakeBrainCallbackClient
from orders_payments.adapters.db.seed import seed_defaults
from orders_payments.adapters.db.uow import SqlAlchemyOrdersUnitOfWork
from orders_payments.application.hold_use_case import ReleaseOrphanHoldsUseCase
from orders_payments.application.outbox_use_case import DispatchOutboxBatchUseCase
from orders_payments.bootstrap import build_container
from orders_payments.main import create_app
from orders_payments.ports.clients import CallbackDeliveryError
from orders_payments.settings import OrdersSettings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

SERVICE_ROOT = Path(__file__).resolve().parents[2]


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(SERVICE_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVICE_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _headers(
    *,
    idempotency_key: str | None = None,
    trace_id: str = "trc_int_15b",
    turn_id: str | None = "trn_int_15b",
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
async def client(
    db_engine: AsyncEngine,
    isolated_orders_test_database: str,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[httpx.AsyncClient]:
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    settings = OrdersSettings(
        database_url=isolated_orders_test_database,
        internal_api_key="test-internal-key",
        admin_api_key="test-admin-key",
        approval_token_secret="test-approval-secret",
        anonymization_salt="test-anon-salt",
        razorpay_mode="fake",
    )
    container = build_container(settings)
    app = create_app(container)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as http_client:
        yield http_client


async def _seed_user_wallet(
    engine: AsyncEngine,
    *,
    user_id: str,
    credits: int,
) -> str:
    now = datetime.now(UTC)
    lot_id = f"grt_seed_{user_id[-8:]}"
    session_maker = async_sessionmaker(engine, expire_on_commit=False)
    async with session_maker() as session:
        await session.execute(
            text(
                "INSERT INTO user_wallets "
                "(user_id, available_credits, held_credits, welcome_granted, "
                "free_edits_used, paid_orders_count, is_anonymized, "
                "created_at, updated_at) "
                "VALUES (:uid, :cr, 0, TRUE, 0, 0, FALSE, :now, :now)"
            ),
            {"uid": user_id, "cr": credits, "now": now},
        )
        if credits > 0:
            await session.execute(
                text(
                    "INSERT INTO credit_grants "
                    "(id, user_id, source_type, initial_credits, remaining_credits, "
                    "expires_at, created_at) "
                    "VALUES (:gid, :uid, 'purchase', :cr, :cr, NULL, :now)"
                ),
                {"gid": lot_id, "uid": user_id, "cr": credits, "now": now},
            )
        await session.commit()
    return lot_id


async def test_1_5b_01_reserve_hold_idempotency_hash_mismatch_and_single_active_hold(
    db_engine: AsyncEngine,
    client: httpx.AsyncClient,
) -> None:
    """1.5b#01 (AT-PAY-02): Same key replays 200; hash mismatch 400; 2nd key 409."""
    user_id = "usr_01960000-0000-7000-8000-000000001501"
    await _seed_user_wallet(db_engine, user_id=user_id, credits=3)

    # (a) Same key k1 twice -> identical 200 response and only 1 HOLD ledger entry
    r1 = await client.post(
        "/v1/holds",
        headers=_headers(idempotency_key="k1"),
        json={"user_id": user_id, "action_type": "deep_question"},
    )
    assert r1.status_code == 200
    d1 = r1.json()["data"]
    assert d1["hold_id"].startswith("hld_")
    assert d1["service_order_id"].startswith("srv_")
    assert d1["credits_held"] == 1
    assert d1["available_credits"] == 2
    assert d1["held_credits"] == 1
    assert d1["orphan_timeout_sec"] == 600

    r1_replay = await client.post(
        "/v1/holds",
        headers=_headers(idempotency_key="k1"),
        json={"user_id": user_id, "action_type": "deep_question"},
    )
    assert r1_replay.status_code == 200
    assert r1_replay.json()["data"] == d1

    async with AsyncSession(db_engine) as session:
        hold_ledger_cnt = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM credit_ledger_entries "
                    "WHERE user_id = :uid AND entry_type = 'HOLD'"
                ),
                {"uid": user_id},
            )
        ).scalar_one()
        assert hold_ledger_cnt == 1

    # (b) Same key k1 with different payload -> 400 Invalid Input
    r1_mismatch = await client.post(
        "/v1/holds",
        headers=_headers(idempotency_key="k1"),
        json={"user_id": user_id, "action_type": "initial_overview"},
    )
    assert r1_mismatch.status_code == 400
    assert r1_mismatch.json()["status"] == "Invalid Input"

    # (c) Different key k2 while hold 1 is ACTIVE -> 409 & k2 not cached
    r2_conflict = await client.post(
        "/v1/holds",
        headers=_headers(idempotency_key="k2"),
        json={"user_id": user_id, "action_type": "deep_question"},
    )
    assert r2_conflict.status_code == 409
    assert r2_conflict.json()["status"] == "Hold Already Active"

    async with AsyncSession(db_engine) as session:
        k2_cached = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM idempotency_records "
                    "WHERE operation = 'reserve_hold' AND idempotency_key = 'k2'"
                )
            )
        ).scalar_one()
        assert k2_cached == 0

    # (d) Release hold 1, then k2 succeeds (200) and creates a new ACTIVE hold
    r_rel = await client.post(
        f"/v1/holds/{d1['hold_id']}/release",
        headers=_headers(idempotency_key="rel-1"),
        json={"reason": "retry_test"},
    )
    assert r_rel.status_code == 200

    r2_ok = await client.post(
        "/v1/holds",
        headers=_headers(idempotency_key="k2"),
        json={"user_id": user_id, "action_type": "deep_question"},
    )
    assert r2_ok.status_code == 200
    assert r2_ok.json()["data"]["hold_id"] != d1["hold_id"]


async def test_1_5b_02_release_orphan_holds_worker_timeout_and_ceiling(
    db_engine: AsyncEngine,
    client: httpx.AsyncClient,
) -> None:
    """1.5b#02 (AT-PAY-03): Orphan (10m) & ceiling (15m) holds auto-release."""
    now = datetime.now(UTC)
    user_a = "usr_01960000-0000-7000-8000-000000001502"
    user_b = "usr_01960000-0000-7000-8000-000000002502"
    user_c = "usr_01960000-0000-7000-8000-000000003502"
    lot_a = await _seed_user_wallet(db_engine, user_id=user_a, credits=3)
    lot_b = await _seed_user_wallet(db_engine, user_id=user_b, credits=3)
    lot_c = await _seed_user_wallet(db_engine, user_id=user_c, credits=3)

    holds: dict[str, dict[str, str]] = {}
    for label, uid in (("a", user_a), ("b", user_b), ("c", user_c)):
        resp = await client.post(
            "/v1/holds",
            headers=_headers(idempotency_key=f"orphan-res-{label}"),
            json={"user_id": uid, "action_type": "deep_question"},
        )
        assert resp.status_code == 200
        holds[label] = resp.json()["data"]

    # Backdate Hold A (11m idle), Hold B (16m old, expires_at 1m ago, hb 30s ago),
    # and Hold C (3m old, hb 1m ago)
    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)
    async with session_maker() as session:
        await session.execute(
            text(
                "UPDATE credit_holds "
                "SET created_at = :c, last_heartbeat_at = :hb, expires_at = :exp "
                "WHERE id = :hid"
            ),
            {
                "hid": holds["a"]["hold_id"],
                "c": now - timedelta(minutes=12),
                "hb": now - timedelta(minutes=11),
                "exp": now + timedelta(minutes=3),
            },
        )
        await session.execute(
            text(
                "UPDATE credit_holds "
                "SET created_at = :c, last_heartbeat_at = :hb, expires_at = :exp "
                "WHERE id = :hid"
            ),
            {
                "hid": holds["b"]["hold_id"],
                "c": now - timedelta(minutes=16),
                "hb": now - timedelta(seconds=30),
                "exp": now - timedelta(minutes=1),
            },
        )
        await session.execute(
            text(
                "UPDATE credit_holds "
                "SET created_at = :c, last_heartbeat_at = :hb, expires_at = :exp "
                "WHERE id = :hid"
            ),
            {
                "hid": holds["c"]["hold_id"],
                "c": now - timedelta(minutes=3),
                "hb": now - timedelta(minutes=1),
                "exp": now + timedelta(minutes=12),
            },
        )
        await session.commit()

    alerts = FakeAlertSink()
    orphan_uc = ReleaseOrphanHoldsUseCase(
        lambda: SqlAlchemyOrdersUnitOfWork(session_maker),
        alert_sink=alerts,
        clock=lambda: now,
    )
    res = await orphan_uc.execute()
    assert res.released_count == 2
    assert set(res.released_hold_ids) == {
        holds["a"]["hold_id"],
        holds["b"]["hold_id"],
    }

    async with AsyncSession(db_engine) as session:
        for label, uid, lid in (("a", user_a, lot_a), ("b", user_b, lot_b)):
            hid = holds[label]["hold_id"]
            sid = holds[label]["service_order_id"]

            h_row = (
                await session.execute(
                    text(
                        "SELECT status, release_reason, closed_at "
                        "FROM credit_holds WHERE id = :hid"
                    ),
                    {"hid": hid},
                )
            ).one()
            assert h_row[0] == "EXPIRED_RELEASED"
            assert h_row[1] == "timeout_auto_release"
            assert h_row[2] is not None

            s_status = (
                await session.execute(
                    text("SELECT status FROM service_orders WHERE id = :sid"),
                    {"sid": sid},
                )
            ).scalar_one()
            assert s_status == "RELEASED"

            w_row = (
                await session.execute(
                    text(
                        "SELECT available_credits, held_credits "
                        "FROM user_wallets WHERE user_id = :uid"
                    ),
                    {"uid": uid},
                )
            ).one()
            assert w_row == (3, 0)

            lot_rem = (
                await session.execute(
                    text("SELECT remaining_credits FROM credit_grants WHERE id = :lid"),
                    {"lid": lid},
                )
            ).scalar_one()
            assert lot_rem == 3

            rel_ledger = (
                await session.execute(
                    text(
                        "SELECT credits_delta, held_delta FROM credit_ledger_entries "
                        "WHERE hold_id = :hid AND entry_type = 'RELEASE'"
                    ),
                    {"hid": hid},
                )
            ).one()
            assert rel_ledger == (1, -1)

            obx_payload = (
                await session.execute(
                    text(
                        "SELECT payload_json FROM callback_outbox "
                        "WHERE event_type = 'credits.released' "
                        "AND payload_json->>'hold_id' = :hid"
                    ),
                    {"hid": hid},
                )
            ).scalar_one()
            assert obx_payload["release_reason"] == "timeout_auto_release"
            assert obx_payload["note"] is None

        # Hold C remains ACTIVE untouched
        hc_status = (
            await session.execute(
                text("SELECT status FROM credit_holds WHERE id = :hid"),
                {"hid": holds["c"]["hold_id"]},
            )
        ).scalar_one()
        assert hc_status == "ACTIVE"
        lot_c_rem = (
            await session.execute(
                text("SELECT remaining_credits FROM credit_grants WHERE id = :lid"),
                {"lid": lot_c},
            )
        ).scalar_one()
        assert lot_c_rem == 2

    orphan_alerts = [
        a for a in alerts.alerts if a.category == "orphan_hold_auto_released"
    ]
    assert len(orphan_alerts) == 2


async def test_1_5b_04_atomic_profile_unlock_and_reading_lifecycle(
    db_engine: AsyncEngine,
    client: httpx.AsyncClient,
) -> None:
    """1.5b#04 (AT-PAY-06): Atomic 2-cr hold, unlock on commit, reject repeat."""
    user_id = "usr_01960000-0000-7000-8000-000000001504"
    await _seed_user_wallet(db_engine, user_id=user_id, credits=3)

    # (a) Missing/blank profile_id -> 400 Invalid Input
    for bad_pid in (None, "", "   "):
        r_bad = await client.post(
            "/v1/holds",
            headers=_headers(idempotency_key=f"bad-pid-{bad_pid!r}"),
            json={
                "user_id": user_id,
                "action_type": "profile_unlock_and_reading",
                "profile_id": bad_pid,
            },
        )
        assert r_bad.status_code == 400
        assert r_bad.json()["status"] == "Invalid Input"

    # (b) Reserve 2-credit hold for prof_mom -> not yet in unlocked_profiles
    r_res = await client.post(
        "/v1/holds",
        headers=_headers(idempotency_key="mom-hold-1"),
        json={
            "user_id": user_id,
            "action_type": "profile_unlock_and_reading",
            "profile_id": "prof_mom",
        },
    )
    assert r_res.status_code == 200
    d_res = r_res.json()["data"]
    assert d_res["credits_held"] == 2
    assert d_res["available_credits"] == 1
    assert d_res["held_credits"] == 2

    async with AsyncSession(db_engine) as session:
        pre_cnt = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM unlocked_profiles "
                    "WHERE user_id = :uid AND profile_id = 'prof_mom'"
                ),
                {"uid": user_id},
            )
        ).scalar_one()
        assert pre_cnt == 0

    # (c) Commit hold -> DELIVERED & (user_id, prof_mom, service_order_id) inserted
    r_com = await client.post(
        f"/v1/holds/{d_res['hold_id']}/commit",
        headers=_headers(idempotency_key="mom-com-1"),
    )
    assert r_com.status_code == 200
    d_com = r_com.json()["data"]
    assert d_com["status"] == "COMMITTED"
    assert d_com["credits_committed"] == 2
    assert d_com["available_credits"] == 1
    assert d_com["held_credits"] == 0

    async with AsyncSession(db_engine) as session:
        srv_status = (
            await session.execute(
                text("SELECT status FROM service_orders WHERE id = :sid"),
                {"sid": d_res["service_order_id"]},
            )
        ).scalar_one()
        assert srv_status == "DELIVERED"

        unlock_sid = (
            await session.execute(
                text(
                    "SELECT service_order_id FROM unlocked_profiles "
                    "WHERE user_id = :uid AND profile_id = 'prof_mom'"
                ),
                {"uid": user_id},
            )
        ).scalar_one()
        assert unlock_sid == d_res["service_order_id"]

    # (d) entitlements/check for prof_mom -> resolved to deep_question (1 credit)
    r_chk = await client.post(
        "/v1/entitlements/check",
        headers=_headers(),
        json={
            "user_id": user_id,
            "action_type": "profile_unlock_and_reading",
            "profile_id": "prof_mom",
        },
    )
    assert r_chk.status_code == 200
    d_chk = r_chk.json()["data"]
    assert d_chk["profile_already_unlocked"] is True
    assert d_chk["resolved_action_type"] == "deep_question"
    assert d_chk["credits_required"] == 1
    assert d_chk["eligible"] is True

    # (e) Repeat POST /v1/holds for profile_unlock_and_reading on prof_mom -> 400
    r_rep = await client.post(
        "/v1/holds",
        headers=_headers(idempotency_key="mom-hold-2"),
        json={
            "user_id": user_id,
            "action_type": "profile_unlock_and_reading",
            "profile_id": "prof_mom",
        },
    )
    assert r_rep.status_code == 400
    assert r_rep.json()["status"] == "Invalid Input"


async def test_1_5b_07_commit_and_release_idempotency_hash_mismatch_and_outbox(
    db_engine: AsyncEngine,
    client: httpx.AsyncClient,
) -> None:
    """1.5b#07: Commit/release replay, hash mismatch (400), 404 & outbox note."""
    user_1 = "usr_01960000-0000-7000-8000-000000001507"
    user_2 = "usr_01960000-0000-7000-8000-000000002507"
    await _seed_user_wallet(db_engine, user_id=user_1, credits=2)
    await _seed_user_wallet(db_engine, user_id=user_2, credits=2)

    r_h1 = await client.post(
        "/v1/holds",
        headers=_headers(idempotency_key="res-u1"),
        json={"user_id": user_1, "action_type": "deep_question"},
    )
    assert r_h1.status_code == 200
    h1 = r_h1.json()["data"]["hold_id"]

    r_h2 = await client.post(
        "/v1/holds",
        headers=_headers(idempotency_key="res-u2"),
        json={"user_id": user_2, "action_type": "deep_question"},
    )
    assert r_h2.status_code == 200
    h2 = r_h2.json()["data"]["hold_id"]

    # (a) Commit h1 twice with c1, once with c2 (404), once with c1 on h2 (400)
    rc1 = await client.post(
        f"/v1/holds/{h1}/commit",
        headers=_headers(idempotency_key="c1"),
    )
    assert rc1.status_code == 200
    dc1 = rc1.json()["data"]
    assert dc1["status"] == "COMMITTED"
    assert dc1["held_credits"] == 0

    rc1_replay = await client.post(
        f"/v1/holds/{h1}/commit",
        headers=_headers(idempotency_key="c1"),
    )
    assert rc1_replay.status_code == 200
    assert rc1_replay.json()["data"] == dc1

    rc2 = await client.post(
        f"/v1/holds/{h1}/commit",
        headers=_headers(idempotency_key="c2"),
    )
    assert rc2.status_code == 404
    assert rc2.json()["status"] == "Hold Expired / Not Found"

    rc1_other = await client.post(
        f"/v1/holds/{h2}/commit",
        headers=_headers(idempotency_key="c1"),
    )
    assert rc1_other.status_code == 400
    assert rc1_other.json()["status"] == "Invalid Input"

    # (b) Release h2 with r1 + reason="window_closed", replay r1, retry r2 (404)
    rr1 = await client.post(
        f"/v1/holds/{h2}/release",
        headers=_headers(idempotency_key="r1"),
        json={"reason": "window_closed"},
    )
    assert rr1.status_code == 200
    dr1 = rr1.json()["data"]
    assert dr1["status"] == "RELEASED"
    assert dr1["available_credits"] == 2
    assert dr1["held_credits"] == 0

    rr1_replay = await client.post(
        f"/v1/holds/{h2}/release",
        headers=_headers(idempotency_key="r1"),
        json={"reason": "window_closed"},
    )
    assert rr1_replay.status_code == 200
    assert rr1_replay.json()["data"] == dr1

    rr2 = await client.post(
        f"/v1/holds/{h2}/release",
        headers=_headers(idempotency_key="r2"),
        json={"reason": "window_closed"},
    )
    assert rr2.status_code == 404
    assert rr2.json()["status"] == "Hold Expired / Not Found"

    async with AsyncSession(db_engine) as session:
        rel_ledgers = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM credit_ledger_entries "
                    "WHERE hold_id = :hid AND entry_type = 'RELEASE'"
                ),
                {"hid": h2},
            )
        ).scalar_one()
        assert rel_ledgers == 1

        obx_rows = (
            await session.execute(
                text(
                    "SELECT payload_json FROM callback_outbox "
                    "WHERE event_type = 'credits.released' "
                    "AND payload_json->>'hold_id' = :hid"
                ),
                {"hid": h2},
            )
        ).fetchall()
        assert len(obx_rows) == 1
        assert obx_rows[0][0]["release_reason"] == "caller_release"
        assert obx_rows[0][0]["note"] == "window_closed"


async def test_1_5b_10_postgres_concurrency_single_active_hold_and_commit_vs_release(
    db_engine: AsyncEngine,
    client: httpx.AsyncClient,
) -> None:
    """1.5b#10: Concurrent holds (distinct & same key) and commit vs release race."""
    # (a) User A (5 credits): 5 concurrent holds with distinct keys -> 1 x 200, 4 x 409
    user_a = "usr_01960000-0000-7000-8000-000000001510"
    await _seed_user_wallet(db_engine, user_id=user_a, credits=5)

    res_a = await asyncio.gather(
        *[
            client.post(
                "/v1/holds",
                headers=_headers(idempotency_key=f"conc-a-{i}"),
                json={"user_id": user_a, "action_type": "deep_question"},
            )
            for i in range(5)
        ]
    )
    assert sorted(r.status_code for r in res_a) == [200, 409, 409, 409, 409]
    for r in res_a:
        if r.status_code == 409:
            assert r.json()["status"] == "Hold Already Active"

    async with AsyncSession(db_engine) as session:
        wa = (
            await session.execute(
                text(
                    "SELECT available_credits, held_credits "
                    "FROM user_wallets WHERE user_id = :uid"
                ),
                {"uid": user_a},
            )
        ).one()
        assert wa == (4, 1)

    # (b) User B (3 credits): 3 concurrent holds with SAME key -> single hold created
    user_b = "usr_01960000-0000-7000-8000-000000002510"
    await _seed_user_wallet(db_engine, user_id=user_b, credits=3)

    res_b = await asyncio.gather(
        *[
            client.post(
                "/v1/holds",
                headers=_headers(idempotency_key="conc-b-same"),
                json={"user_id": user_b, "action_type": "deep_question"},
            )
            for _ in range(3)
        ]
    )
    assert all(r.status_code == 200 for r in res_b)
    hold_ids_b = {r.json()["data"]["hold_id"] for r in res_b}
    assert len(hold_ids_b) == 1

    async with AsyncSession(db_engine) as session:
        wb = (
            await session.execute(
                text(
                    "SELECT available_credits, held_credits "
                    "FROM user_wallets WHERE user_id = :uid"
                ),
                {"uid": user_b},
            )
        ).one()
        assert wb == (2, 1)

    # (c) User C (3 credits, 1 active hold): concurrent commit vs release
    user_c = "usr_01960000-0000-7000-8000-000000003510"
    await _seed_user_wallet(db_engine, user_id=user_c, credits=3)
    hc = (
        await client.post(
            "/v1/holds",
            headers=_headers(idempotency_key="conc-c-res"),
            json={"user_id": user_c, "action_type": "deep_question"},
        )
    ).json()["data"]["hold_id"]

    r_com, r_rel = await asyncio.gather(
        client.post(
            f"/v1/holds/{hc}/commit",
            headers=_headers(idempotency_key="conc-c-com"),
        ),
        client.post(
            f"/v1/holds/{hc}/release",
            headers=_headers(idempotency_key="conc-c-rel"),
            json={"reason": "race"},
        ),
    )
    assert sorted([r_com.status_code, r_rel.status_code]) == [200, 404]

    async with AsyncSession(db_engine) as session:
        wc = (
            await session.execute(
                text(
                    "SELECT available_credits, held_credits "
                    "FROM user_wallets WHERE user_id = :uid"
                ),
                {"uid": user_c},
            )
        ).one()
        assert wc[1] == 0
        if r_com.status_code == 200:
            assert wc[0] == 2
        else:
            assert wc[0] == 3


async def test_1_5b_12_outbox_persistence_retry_across_sessions_and_skip_locked(
    db_engine: AsyncEngine,
    client: httpx.AsyncClient,
) -> None:
    """1.5b#12: Outbox row persists across sessions, retries on 503, delivers once."""
    user_id = "usr_01960000-0000-7000-8000-000000001512"
    await _seed_user_wallet(db_engine, user_id=user_id, credits=2)

    r_res = await client.post(
        "/v1/holds",
        headers=_headers(idempotency_key="obx-res-1"),
        json={"user_id": user_id, "action_type": "deep_question"},
    )
    assert r_res.status_code == 200
    hid = r_res.json()["data"]["hold_id"]

    r_rel = await client.post(
        f"/v1/holds/{hid}/release",
        headers=_headers(idempotency_key="obx-rel-1"),
        json={"reason": "restart_test"},
    )
    assert r_rel.status_code == 200

    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)
    t0 = datetime.now(UTC)

    # Session 1: fails transiently with 503 -> FAILED_RETRY with future run_at
    client_1 = FakeBrainCallbackClient(
        outcomes=[CallbackDeliveryError("503 down", status_code=503, is_transient=True)]
    )
    dispatch_1 = DispatchOutboxBatchUseCase(
        lambda: SqlAlchemyOrdersUnitOfWork(session_maker),
        client_1,
        clock=lambda: t0,
    )
    res_1 = await dispatch_1.execute()
    assert res_1.retried_count == 1
    assert res_1.delivered_count == 0

    async with AsyncSession(db_engine) as session:
        row_after_fail = (
            await session.execute(
                text(
                    "SELECT status, attempts, run_at FROM callback_outbox "
                    "WHERE payload_json->>'hold_id' = :hid"
                ),
                {"hid": hid},
            )
        ).one()
        assert row_after_fail[0] == "FAILED_RETRY"
        assert row_after_fail[1] == 1
        assert row_after_fail[2] > t0
        due_time = row_after_fail[2]

    # Session 2 (simulating restart once due): succeeds -> DELIVERED
    client_2 = FakeBrainCallbackClient(outcomes=[None])
    dispatch_2 = DispatchOutboxBatchUseCase(
        lambda: SqlAlchemyOrdersUnitOfWork(session_maker),
        client_2,
        clock=lambda: due_time + timedelta(seconds=1),
    )
    res_2 = await dispatch_2.execute()
    assert res_2.delivered_count == 1
    assert len(client_2.sent_credits_released) == 1

    async with AsyncSession(db_engine) as session:
        status_done = (
            await session.execute(
                text(
                    "SELECT status FROM callback_outbox "
                    "WHERE payload_json->>'hold_id' = :hid"
                ),
                {"hid": hid},
            )
        ).scalar_one()
        assert status_done == "DELIVERED"

    # Session 3: subsequent poll does not redeliver the DELIVERED row
    client_3 = FakeBrainCallbackClient(outcomes=[None])
    dispatch_3 = DispatchOutboxBatchUseCase(
        lambda: SqlAlchemyOrdersUnitOfWork(session_maker),
        client_3,
        clock=lambda: due_time + timedelta(minutes=1),
    )
    res_3 = await dispatch_3.execute()
    assert res_3.claimed_count == 0
    assert client_3.sent_credits_released == []
