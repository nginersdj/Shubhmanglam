"""Postgres 18 integration tests for orders-payments Task 1.5a."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from orders_payments.adapters.db.seed import seed_defaults
from orders_payments.bootstrap import build_container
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


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(SERVICE_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVICE_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _headers(
    *,
    idempotency_key: str | None = None,
    trace_id: str = "trc_int_15a",
) -> dict[str, str]:
    hdrs = {
        "X-Internal-Api-Key": "test-internal-key",
        "X-Caller-Service": "conversation-brain",
        "X-Trace-Id": trace_id,
    }
    if idempotency_key is not None:
        hdrs["X-Idempotency-Key"] = idempotency_key
    return hdrs


@pytest.fixture
async def db_engine(
    isolated_orders_test_database: str,
) -> AsyncIterator[AsyncEngine]:
    """Run Alembic upgrade head, seed defaults, and clean user tables per test."""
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
    free_edits_used: int = 0,
    welcome_granted: bool = True,
) -> None:
    now = datetime.now(UTC)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)
    async with session_maker() as session:
        await session.execute(
            text(
                "INSERT INTO user_wallets "
                "(user_id, available_credits, held_credits, welcome_granted, "
                "free_edits_used, paid_orders_count, is_anonymized, "
                "created_at, updated_at) "
                "VALUES (:uid, :cr, 0, :wg, :feu, 0, FALSE, :now, :now)"
            ),
            {
                "uid": user_id,
                "cr": credits,
                "wg": welcome_granted,
                "feu": free_edits_used,
                "now": now,
            },
        )
        if credits > 0:
            await session.execute(
                text(
                    "INSERT INTO credit_grants "
                    "(id, user_id, source_type, initial_credits, remaining_credits, "
                    "expires_at, created_at) "
                    "VALUES (:gid, :uid, 'purchase', :cr, :cr, NULL, :now)"
                ),
                {
                    "gid": f"grt_seed_{user_id[-8:]}",
                    "uid": user_id,
                    "cr": credits,
                    "now": now,
                },
            )
        await session.commit()


async def test_1_5a_14_alembic_schema_partial_indexes_and_idempotent_seed(
    db_engine: AsyncEngine,
) -> None:
    """1.5a#14: All 14 tables & partial unique indexes exist; seed is idempotent."""
    expected_tables = {
        "catalog_items",
        "discount_rules",
        "user_wallets",
        "unlocked_profiles",
        "credit_grants",
        "credit_holds",
        "service_orders",
        "payment_orders",
        "manual_payment_claims",
        "credit_ledger_entries",
        "idempotency_records",
        "webhook_jobs",
        "callback_outbox",
        "service_config",
    }

    session_maker = async_sessionmaker(db_engine, expire_on_commit=False)
    async with session_maker() as session:
        # Run seed_defaults a second time to verify idempotency
        await seed_defaults(session)
        await session.commit()

        tables_res = await session.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        )
        found_tables = {row[0] for row in tables_res.fetchall()}
        assert expected_tables.issubset(found_tables)

        idx_res = await session.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'"
            )
        )
        idx_map = {row[0]: row[1] for row in idx_res.fetchall()}
        assert "uq_credit_holds_single_active" in idx_map
        assert "uq_manual_claims_active_utr" in idx_map
        assert "uq_manual_claims_active_order" in idx_map
        assert any(
            "discount_rules" in defn and "UNIQUE" in defn and "code" in defn
            for defn in idx_map.values()
        )

        cat_count = (
            await session.execute(text("SELECT COUNT(*) FROM catalog_items"))
        ).scalar_one()
        assert cat_count == 8

        cfg_keys = {
            row[0]
            for row in (
                await session.execute(text("SELECT key FROM service_config"))
            ).fetchall()
        }
        assert {
            "service_enabled",
            "active_payment_mode",
            "razorpay_to_manual_fallback",
            "welcome_credits_amount",
            "free_post_confirm_edits_limit",
            "hold_orphan_timeout_minutes",
            "hold_max_ceiling_minutes",
        }.issubset(cfg_keys)


async def test_1_5a_01_lazy_wallet_and_welcome_credit_once(
    db_engine: AsyncEngine,
    client: httpx.AsyncClient,
) -> None:
    """1.5a#01 (AT-PAY-01): Lazy wallet + 1 welcome credit once, idempotent on 2nd."""
    user_id = "usr_01960000-0000-7000-8000-000000000101"

    r1 = await client.post(
        "/v1/entitlements/check",
        headers=_headers(trace_id="trc_15a_01_a"),
        json={"user_id": user_id, "action_type": "initial_overview"},
    )
    assert r1.status_code == 200
    d1 = r1.json()["data"]
    assert d1 == {
        "eligible": True,
        "credits_required": 1,
        "available_credits": 1,
        "held_credits": 0,
        "shortfall_credits": 0,
        "resolved_action_type": "initial_overview",
        "is_free_allowance": False,
        "welcome_just_granted": True,
        "profile_already_unlocked": False,
    }

    r2 = await client.post(
        "/v1/entitlements/check",
        headers=_headers(trace_id="trc_15a_01_b"),
        json={"user_id": user_id, "action_type": "initial_overview"},
    )
    assert r2.status_code == 200
    d2 = r2.json()["data"]
    assert d2["welcome_just_granted"] is False
    assert d2["available_credits"] == 1

    async with AsyncSession(db_engine) as session:
        ledger_rows = (
            await session.execute(
                text(
                    "SELECT entry_type, credits_delta FROM credit_ledger_entries "
                    "WHERE user_id = :uid"
                ),
                {"uid": user_id},
            )
        ).fetchall()
        assert len(ledger_rows) == 1
        assert ledger_rows[0] == ("WELCOME_GRANT", 1)

        grant_rows = (
            await session.execute(
                text(
                    "SELECT source_type, initial_credits, remaining_credits, "
                    "expires_at FROM credit_grants WHERE user_id = :uid"
                ),
                {"uid": user_id},
            )
        ).fetchall()
        assert len(grant_rows) == 1
        assert grant_rows[0] == ("welcome", 1, 1, None)


async def test_1_5a_06_direct_spend_free_then_paid_post_confirm_edit(
    db_engine: AsyncEngine,
    client: httpx.AsyncClient,
) -> None:
    """1.5a#06 (AT-PAY-05): 1st post_confirm_edit is free (0 cr); 2nd deducts 1 cr."""
    user_id = "usr_01960000-0000-7000-8000-000000000106"
    await _seed_user_wallet(db_engine, user_id=user_id, credits=2, free_edits_used=0)

    r1 = await client.post(
        "/v1/credits/spend",
        headers=_headers(idempotency_key="edit-key-1"),
        json={"user_id": user_id, "action_type": "post_confirm_edit"},
    )
    assert r1.status_code == 200
    d1 = r1.json()["data"]
    assert d1["credits_spent"] == 0
    assert d1["is_free_allowance"] is True
    assert d1["available_credits"] == 2
    assert d1["service_order_id"].startswith("srv_")

    r2 = await client.post(
        "/v1/credits/spend",
        headers=_headers(idempotency_key="edit-key-2"),
        json={"user_id": user_id, "action_type": "post_confirm_edit"},
    )
    assert r2.status_code == 200
    d2 = r2.json()["data"]
    assert d2["credits_spent"] == 1
    assert d2["is_free_allowance"] is False
    assert d2["available_credits"] == 1
    assert d2["service_order_id"] != d1["service_order_id"]

    async with AsyncSession(db_engine) as session:
        feu = (
            await session.execute(
                text("SELECT free_edits_used FROM user_wallets WHERE user_id = :uid"),
                {"uid": user_id},
            )
        ).scalar_one()
        assert feu == 1

        orders = (
            await session.execute(
                text(
                    "SELECT status, final_credits FROM service_orders "
                    "WHERE user_id = :uid ORDER BY created_at ASC, id ASC"
                ),
                {"uid": user_id},
            )
        ).fetchall()
        assert orders == [("DELIVERED", 0), ("DELIVERED", 1)]

        ledger = (
            await session.execute(
                text(
                    "SELECT entry_type, credits_delta FROM credit_ledger_entries "
                    "WHERE user_id = :uid ORDER BY id ASC"
                ),
                {"uid": user_id},
            )
        ).fetchall()
        assert ledger == [("DIRECT_SPEND", 0), ("DIRECT_SPEND", -1)]


async def test_1_5a_07_direct_spend_profile_unlock_validation_and_idempotency(
    db_engine: AsyncEngine,
    client: httpx.AsyncClient,
) -> None:
    """1.5a#07: profile_unlock requires profile_id and is idempotent across new keys."""
    user_id = "usr_01960000-0000-7000-8000-000000000107"
    await _seed_user_wallet(db_engine, user_id=user_id, credits=2)

    # (a) Missing/blank profile_id -> 400 Invalid Input
    r_bad = await client.post(
        "/v1/credits/spend",
        headers=_headers(idempotency_key="unlock-bad"),
        json={"user_id": user_id, "action_type": "profile_unlock", "profile_id": "  "},
    )
    assert r_bad.status_code == 400
    assert r_bad.json()["status"] == "Invalid Input"

    # (b) First unlock deducts 1 credit and inserts unlocked_profiles
    r1 = await client.post(
        "/v1/credits/spend",
        headers=_headers(idempotency_key="unlock-dad-1"),
        json={
            "user_id": user_id,
            "action_type": "profile_unlock",
            "profile_id": "prof_dad",
        },
    )
    assert r1.status_code == 200
    d1 = r1.json()["data"]
    assert d1["credits_spent"] == 1
    assert d1["available_credits"] == 1

    # (c) Repeat unlock with a NEW key returns 0 credits and same service_order_id
    r2 = await client.post(
        "/v1/credits/spend",
        headers=_headers(idempotency_key="unlock-dad-2"),
        json={
            "user_id": user_id,
            "action_type": "profile_unlock",
            "profile_id": "prof_dad",
        },
    )
    assert r2.status_code == 200
    d2 = r2.json()["data"]
    assert d2["credits_spent"] == 0
    assert d2["available_credits"] == 1
    assert d2["service_order_id"] == d1["service_order_id"]

    async with AsyncSession(db_engine) as session:
        unlocked = (
            await session.execute(
                text(
                    "SELECT service_order_id FROM unlocked_profiles "
                    "WHERE user_id = :uid AND profile_id = 'prof_dad'"
                ),
                {"uid": user_id},
            )
        ).scalar_one()
        assert unlocked == d1["service_order_id"]


async def test_1_5a_10_spend_idempotency_replay_hash_mismatch_and_no_4xx_caching(
    db_engine: AsyncEngine,
    client: httpx.AsyncClient,
) -> None:
    """1.5a#10: Same key replays 200; differing payload -> 400; 409 is not cached."""
    user_id = "usr_01960000-0000-7000-8000-000000000110"
    await _seed_user_wallet(db_engine, user_id=user_id, credits=1)

    r1 = await client.post(
        "/v1/credits/spend",
        headers=_headers(idempotency_key="k1"),
        json={
            "user_id": user_id,
            "action_type": "profile_unlock",
            "profile_id": "prof_a",
        },
    )
    assert r1.status_code == 200
    d1 = r1.json()["data"]
    assert d1["available_credits"] == 0

    # (a) Identical payload + k1 replays exact 200 & service_order_id
    r1_replay = await client.post(
        "/v1/credits/spend",
        headers=_headers(idempotency_key="k1"),
        json={
            "user_id": user_id,
            "action_type": "profile_unlock",
            "profile_id": "prof_a",
        },
    )
    assert r1_replay.status_code == 200
    assert r1_replay.json()["data"] == d1

    # (b) Different payload + k1 -> 400 Invalid Input
    r1_mismatch = await client.post(
        "/v1/credits/spend",
        headers=_headers(idempotency_key="k1"),
        json={
            "user_id": user_id,
            "action_type": "profile_unlock",
            "profile_id": "prof_b",
        },
    )
    assert r1_mismatch.status_code == 400
    assert r1_mismatch.json()["status"] == "Invalid Input"

    # (c) 409 Insufficient Credits on k2 is NOT cached; retry succeeds after top-up
    r2_fail = await client.post(
        "/v1/credits/spend",
        headers=_headers(idempotency_key="k2"),
        json={
            "user_id": user_id,
            "action_type": "profile_unlock",
            "profile_id": "prof_b",
        },
    )
    assert r2_fail.status_code == 409
    assert r2_fail.json()["status"] == "Insufficient Credits"

    now = datetime.now(UTC)
    async with AsyncSession(db_engine) as session:
        await session.execute(
            text("UPDATE user_wallets SET available_credits = 2 WHERE user_id = :uid"),
            {"uid": user_id},
        )
        await session.execute(
            text(
                "INSERT INTO credit_grants "
                "(id, user_id, source_type, initial_credits, remaining_credits, "
                "expires_at, created_at) "
                "VALUES ('grt_topup_110', :uid, 'purchase', 2, 2, NULL, :now)"
            ),
            {"uid": user_id, "now": now},
        )
        await session.commit()

    r2_retry = await client.post(
        "/v1/credits/spend",
        headers=_headers(idempotency_key="k2"),
        json={
            "user_id": user_id,
            "action_type": "profile_unlock",
            "profile_id": "prof_b",
        },
    )
    assert r2_retry.status_code == 200
    assert r2_retry.json()["data"]["credits_spent"] == 1
    assert r2_retry.json()["data"]["available_credits"] == 1


async def test_1_5a_11_catalog_offers_ordering_active_filter_and_noop_discounts(
    db_engine: AsyncEngine,
    client: httpx.AsyncClient,
) -> None:
    """1.5a#11 (AT-PAY-08): Active packs/actions ordered; DiscountEngine returns 0."""
    now = datetime.now(UTC)
    async with AsyncSession(db_engine) as session:
        await session.execute(
            text(
                "INSERT INTO catalog_items "
                "(id, item_kind, display_name, display_order, is_active, price_minor, "
                "currency, credits_amount, metadata_json, created_at, updated_at) "
                "VALUES ('pack_inactive', 'credit_pack', 'Hidden Pack', 99, FALSE, "
                "1000, 'INR', 5, '{}'::jsonb, :now, :now)"
            ),
            {"now": now},
        )
        await session.execute(
            text(
                "INSERT INTO discount_rules "
                "(id, code, name, rule_type, applies_to_kind, discount_mode, "
                "discount_value, is_active, created_at, updated_at) "
                "VALUES ('dsc_save20', 'SAVE20', '20% Off', 'promo_code', "
                "'credit_pack', 'percentage', 20, TRUE, :now, :now)"
            ),
            {"now": now},
        )
        await session.commit()

    resp = await client.get(
        "/v1/catalog/offers?user_id=usr_1&promo_code=SAVE20",
        headers=_headers(trace_id="trc_15a_11"),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "Success"

    packs = body["data"]["packs"]
    assert [p["id"] for p in packs] == [
        "pack_1_question",
        "pack_3_questions",
        "pack_10_questions",
    ]
    assert packs[0]["final_amount"] == {"amount_minor": 4900, "currency": "INR"}
    assert packs[0]["credits_amount"] == 1
    assert packs[1]["final_amount"] == {"amount_minor": 9900, "currency": "INR"}
    assert packs[1]["credits_amount"] == 3
    assert packs[1]["badge"] == "Most Popular"
    assert packs[2]["final_amount"] == {"amount_minor": 29900, "currency": "INR"}
    assert packs[2]["credits_amount"] == 10

    for pack in packs:
        assert pack["discount_amount"] == {"amount_minor": 0, "currency": "INR"}
        assert pack["applied_discounts"] == []

    actions = body["data"]["actions"]
    assert len(actions) == 5
    for action in actions:
        assert action["discount_amount"] == {"amount_minor": 0, "currency": "INR"}
        assert action["applied_discounts"] == []


async def test_1_5a_12_live_price_update_does_not_mutate_completed_orders(
    db_engine: AsyncEngine,
    client: httpx.AsyncClient,
) -> None:
    """1.5a#12: Updating catalog_items price leaves historical orders intact."""
    user_id = "usr_01960000-0000-7000-8000-000000000112"
    await _seed_user_wallet(db_engine, user_id=user_id, credits=5, free_edits_used=1)

    r_spend = await client.post(
        "/v1/credits/spend",
        headers=_headers(idempotency_key="edit-price-snap-1"),
        json={"user_id": user_id, "action_type": "post_confirm_edit"},
    )
    assert r_spend.status_code == 200
    srv_id = r_spend.json()["data"]["service_order_id"]

    async with AsyncSession(db_engine) as session:
        await session.execute(
            text(
                "UPDATE catalog_items SET credits_amount = 3 "
                "WHERE id = 'post_confirm_edit'"
            )
        )
        await session.commit()

        row = (
            await session.execute(
                text(
                    "SELECT original_credits, final_credits, applied_discounts_json "
                    "FROM service_orders WHERE id = :sid"
                ),
                {"sid": srv_id},
            )
        ).one()
        assert row == (1, 1, [])

        ledger_delta = (
            await session.execute(
                text(
                    "SELECT credits_delta FROM credit_ledger_entries "
                    "WHERE service_order_id = :sid"
                ),
                {"sid": srv_id},
            )
        ).scalar_one()
        assert ledger_delta == -1

    r_check = await client.post(
        "/v1/entitlements/check",
        headers=_headers(),
        json={"user_id": user_id, "action_type": "post_confirm_edit"},
    )
    assert r_check.status_code == 200
    assert r_check.json()["data"]["credits_required"] == 3


async def test_1_5a_13_balance_history_virtual_unknown_wallet_and_cursor_pagination(
    db_engine: AsyncEngine,
    client: httpx.AsyncClient,
) -> None:
    """1.5a#13: Unknown user returns virtual 0-balance wallet; known paginates DESC."""
    # (a) Unknown user returns virtual 0-balance wallet and does NOT insert a row
    r_unk = await client.get(
        "/v1/users/usr_unknown/balance-history",
        headers=_headers(),
    )
    assert r_unk.status_code == 200
    d_unk = r_unk.json()["data"]
    assert d_unk["wallet"] == {
        "user_id": "usr_unknown",
        "available_credits": 0,
        "held_credits": 0,
        "welcome_granted": False,
    }
    assert d_unk["items"] == []
    assert d_unk["has_more"] is False
    assert d_unk["next_cursor"] is None

    async with AsyncSession(db_engine) as session:
        cnt = (
            await session.execute(
                text("SELECT COUNT(*) FROM user_wallets WHERE user_id = 'usr_unknown'")
            )
        ).scalar_one()
        assert cnt == 0

    # (b) User with 5 ledger entries paginated with limit=2
    user_id = "usr_01960000-0000-7000-8000-000000000113"
    await _seed_user_wallet(db_engine, user_id=user_id, credits=5)
    now = datetime.now(UTC)
    entry_ids = [f"ldg_01960000-0000-7000-8000-00000000000{i}" for i in range(1, 6)]
    async with AsyncSession(db_engine) as session:
        for idx, eid in enumerate(entry_ids, start=1):
            await session.execute(
                text(
                    "INSERT INTO credit_ledger_entries "
                    "(id, user_id, entry_type, credits_delta, held_delta, "
                    "balance_available_after, balance_held_after, actor, reason, "
                    "metadata_json, created_at) "
                    "VALUES (:eid, :uid, 'PURCHASE_GRANT', 1, 0, :bal, 0, "
                    "'system', :reason, '{}'::jsonb, :now)"
                ),
                {
                    "eid": eid,
                    "uid": user_id,
                    "bal": idx,
                    "reason": f"grant-{idx}",
                    "now": now,
                },
            )
        await session.commit()

    collected_ids: list[str] = []
    cursor: str | None = None
    pages = 0
    while True:
        url = f"/v1/users/{user_id}/balance-history?limit=2"
        if cursor:
            url += f"&cursor={cursor}"
        resp = await client.get(url, headers=_headers())
        assert resp.status_code == 200
        page = resp.json()["data"]
        pages += 1
        for item in page["items"]:
            assert {
                "id",
                "entry_type",
                "credits_delta",
                "held_delta",
                "balance_available_after",
                "balance_held_after",
                "actor",
                "reason",
                "created_at",
            }.issubset(item.keys())
            collected_ids.append(item["id"])
        if not page["has_more"]:
            assert page["next_cursor"] is None
            break
        assert page["next_cursor"] is not None
        cursor = page["next_cursor"]

    assert pages == 3
    assert collected_ids == list(reversed(entry_ids))


async def test_1_5a_17_postgres_concurrency_welcome_and_direct_spend(
    db_engine: AsyncEngine,
    client: httpx.AsyncClient,
) -> None:
    """1.5a#17: Concurrent welcome checks and direct spends preserve invariants."""
    # (a) 5 concurrent POST /v1/entitlements/check for a brand-new user
    user_new = "usr_01960000-0000-7000-8000-000000000117"
    r_checks = await asyncio.gather(
        *[
            client.post(
                "/v1/entitlements/check",
                headers=_headers(trace_id=f"trc_conc_w_{i}"),
                json={"user_id": user_new, "action_type": "initial_overview"},
            )
            for i in range(5)
        ]
    )
    assert all(r.status_code == 200 for r in r_checks)

    async with AsyncSession(db_engine) as session:
        w_cnt = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM credit_ledger_entries "
                    "WHERE user_id = :uid AND entry_type = 'WELCOME_GRANT'"
                ),
                {"uid": user_new},
            )
        ).scalar_one()
        assert w_cnt == 1
        avail = (
            await session.execute(
                text("SELECT available_credits FROM user_wallets WHERE user_id = :uid"),
                {"uid": user_new},
            )
        ).scalar_one()
        assert avail == 1

    # (b) 3 concurrent spends with distinct keys (available=1, free_edits_used=1)
    user_race = "usr_01960000-0000-7000-8000-000000000217"
    await _seed_user_wallet(db_engine, user_id=user_race, credits=1, free_edits_used=1)

    r_spends = await asyncio.gather(
        *[
            client.post(
                "/v1/credits/spend",
                headers=_headers(idempotency_key=f"race-key-{i}"),
                json={"user_id": user_race, "action_type": "post_confirm_edit"},
            )
            for i in range(3)
        ]
    )
    codes = sorted(r.status_code for r in r_spends)
    assert codes == [200, 409, 409]

    async with AsyncSession(db_engine) as session:
        avail_race = (
            await session.execute(
                text("SELECT available_credits FROM user_wallets WHERE user_id = :uid"),
                {"uid": user_race},
            )
        ).scalar_one()
        assert avail_race == 0

    # (c) 3 concurrent spends with the SAME idempotency key -> exactly 1 debit total
    user_idem = "usr_01960000-0000-7000-8000-000000000317"
    await _seed_user_wallet(db_engine, user_id=user_idem, credits=1, free_edits_used=1)

    r_same = await asyncio.gather(
        *[
            client.post(
                "/v1/credits/spend",
                headers=_headers(idempotency_key="same-race-key"),
                json={"user_id": user_idem, "action_type": "post_confirm_edit"},
            )
            for _ in range(3)
        ]
    )
    assert all(r.status_code == 200 for r in r_same)
    order_ids = {r.json()["data"]["service_order_id"] for r in r_same}
    assert len(order_ids) == 1

    async with AsyncSession(db_engine) as session:
        avail_idem = (
            await session.execute(
                text("SELECT available_credits FROM user_wallets WHERE user_id = :uid"),
                {"uid": user_idem},
            )
        ).scalar_one()
        assert avail_idem == 0
