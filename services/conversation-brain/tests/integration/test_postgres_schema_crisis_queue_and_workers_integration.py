"""Postgres 18 integration tests for conversation-brain Task 3.1a."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeLlmClient,
    FakeMessagingGatewayClient,
    FakeOrdersClient,
    FakeVoiceSpeechClient,
)
from conversation_brain.adapters.db.uow import SqlAlchemyBrainUnitOfWork
from conversation_brain.application.crisis_checkin_use_case import CrisisCheckInUseCase
from conversation_brain.application.hold_settlement_outbox_use_case import (
    HoldSettlementOutboxUseCase,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.errors import OrdersPermanentError
from conversation_brain.main import create_app
from conversation_brain.ports.clients import ReachabilityResult
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG, BrainSettings
from conversation_brain.worker.tasks import (
    run_crisis_checkin_tick,
    run_outbox_tick,
    run_turn_queue_tick,
)
from shared.config_store import PostgresConfigRepository, RuntimeConfigStore
from shared.ids import generate_id
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

SERVICE_DIR = Path(__file__).resolve().parents[2]
INTERNAL_KEY = "brain-integration-internal-key"
ADMIN_KEY = "brain-integration-admin-key"

EXPECTED_TABLES: frozenset[str] = frozenset(
    {
        "user_accounts",
        "birth_profiles",
        "conversation_states",
        "turn_queue_items",
        "user_long_term_memories",
        "chat_messages",
        "compacted_summaries",
        "shadow_trial_logs",
        "crisis_checkin_jobs",
        "delayed_flow_jobs",
        "processed_events",
        "hold_settlement_outbox",
        "outbound_notifications",
        "notified_released_holds",
        "service_config",
    }
)


def _run_alembic_upgrade(database_url: str) -> None:
    env = dict(os.environ)
    env["DATABASE_URL"] = database_url
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(SERVICE_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"alembic upgrade head failed (rc={result.returncode}):\n"
            f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )


async def _truncate_all(engine: AsyncEngine) -> None:
    tables_csv = ", ".join(sorted(EXPECTED_TABLES - {"service_config"}))
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE TABLE {tables_csv} CASCADE"))


async def test_3_1a_15_alembic_schema_constraints_indexes_and_config_seed(
    isolated_brain_test_database: str,
) -> None:
    """Case 3.1a#15: Alembic creates all 15 tables, constraints, indexes & seed."""
    _run_alembic_upgrade(isolated_brain_test_database)

    engine = create_async_engine(isolated_brain_test_database)
    try:
        config_repo = PostgresConfigRepository(engine)
        config_store = RuntimeConfigStore(config_repo, defaults=DEFAULT_RUNTIME_CONFIG)
        await config_store.startup_seed()

        async with engine.connect() as conn:
            tables_res = await conn.execute(
                text(
                    "SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
                )
            )
            actual_tables = {str(row[0]) for row in tables_res.all()}
            assert EXPECTED_TABLES.issubset(actual_tables)

            # Verify unique constraints on user_accounts(channel, channel_user_id)
            # and hold_settlement_outbox(idempotency_key)
            uniq_res = await conn.execute(
                text(
                    "SELECT tc.table_name, kcu.column_name "
                    "FROM information_schema.table_constraints tc "
                    "JOIN information_schema.key_column_usage kcu "
                    "  ON tc.constraint_name = kcu.constraint_name "
                    "WHERE tc.constraint_type = 'UNIQUE'"
                )
            )
            uniq_cols = {(str(r[0]), str(r[1])) for r in uniq_res.all()}
            assert ("user_accounts", "channel") in uniq_cols
            assert ("user_accounts", "channel_user_id") in uniq_cols
            assert ("hold_settlement_outbox", "idempotency_key") in uniq_cols

            # Verify partial indexes exist on queue & job tables
            idx_res = await conn.execute(
                text(
                    "SELECT tablename, indexdef FROM pg_indexes "
                    "WHERE schemaname = 'public'"
                )
            )
            idx_defs = [(str(r[0]), str(r[1])) for r in idx_res.all()]
            assert any(t == "turn_queue_items" and "WHERE" in d for t, d in idx_defs)
            assert any(t == "crisis_checkin_jobs" and "WHERE" in d for t, d in idx_defs)
            assert any(t == "delayed_flow_jobs" and "WHERE" in d for t, d in idx_defs)

            # Verify FK cascade from child tables -> user_accounts
            fk_res = await conn.execute(
                text(
                    "SELECT tc.table_name, rc.delete_rule "
                    "FROM information_schema.table_constraints tc "
                    "JOIN information_schema.referential_constraints rc "
                    "  ON tc.constraint_name = rc.constraint_name "
                    "WHERE tc.constraint_type = 'FOREIGN KEY'"
                )
            )
            fks = {(str(r[0]), str(r[1])) for r in fk_res.all()}
            assert ("birth_profiles", "CASCADE") in fks
            assert ("conversation_states", "CASCADE") in fks
            assert ("turn_queue_items", "CASCADE") in fks

        seeded = await config_store.get_all()
        assert seeded["default_flow"] == "legacy"
        assert seeded["crisis_helplines"]["self_harm"] == "14416"
        assert seeded["crisis_helplines"]["emergency"] == "112"
        assert seeded["crisis_helplines"]["women"] == "181"
    finally:
        await engine.dispose()


async def test_3_1a_16_postgres_crisis_bypass_atomicity_and_dedup(
    isolated_brain_test_database: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 3.1a#16: Crisis POST /v1/turns atomically persists rows & deduplicates."""
    monkeypatch.setenv("INTERNAL_API_KEY", INTERNAL_KEY)
    _run_alembic_upgrade(isolated_brain_test_database)

    engine = create_async_engine(isolated_brain_test_database)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine,
        expire_on_commit=False,
    )
    try:
        await _truncate_all(engine)
        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        await config_store.startup_seed()

        user_id = generate_id("usr_")
        hold_id = "hld_1"
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO user_accounts "
                    "(user_id, channel, channel_user_id, is_opted_out, abuse_paused) "
                    "VALUES (:uid, 'whatsapp', '919876543210', TRUE, TRUE)"
                ),
                {"uid": user_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO conversation_states "
                    "(user_id, active_hold_id, suppress_delivery) "
                    "VALUES (:uid, :hid, FALSE)"
                ),
                {"uid": user_id, "hid": hold_id},
            )
            await conn.execute(
                text("INSERT INTO user_long_term_memories (user_id) VALUES (:uid)"),
                {"uid": user_id},
            )

        gateway = FakeMessagingGatewayClient()
        alerts = FakeAlertSink()
        app = create_app(
            settings=BrainSettings(
                database_url=isolated_brain_test_database,
                internal_api_key=INTERNAL_KEY,
                admin_api_key=ADMIN_KEY,
                enable_workers=False,
            ),
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gateway,
            orders_client=FakeOrdersClient(),
            llm_client=FakeLlmClient(),
            voice_client=FakeVoiceSpeechClient(),
            alert_sink=alerts,
            config_store=config_store,
        )

        now_iso = datetime.now(UTC).isoformat()
        turn_id = generate_id("trn_")
        payload = {
            "schema_version": "1.0",
            "event_id": generate_id("evt_"),
            "event_type": "user.turn.received",
            "occurred_at": now_iso,
            "trace_id": generate_id("trc_"),
            "turn_id": turn_id,
            "payload": {
                "turn_id": turn_id,
                "channel": "whatsapp",
                "channel_user_id": "919876543210",
                "is_burst_combined": False,
                "received_at": now_iso,
                "items": [
                    {
                        "item_index": 0,
                        "original_modality": "text",
                        "text": "I want to end my life",
                        "arrived_at": now_iso,
                    }
                ],
            },
        }
        headers = {
            "X-Internal-Api-Key": INTERNAL_KEY,
            "X-Caller-Service": "messaging-gateway",
        }

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            resp1 = await client.post("/v1/turns", json=payload, headers=headers)
            assert resp1.status_code == 200
            assert resp1.json()["data"]["disposition"] == "crisis_bypassed"

            # Duplicate POST /v1/turns with same turn_id -> Duplicate Turn, no dup rows
            resp2 = await client.post("/v1/turns", json=payload, headers=headers)
            assert resp2.status_code == 200
            assert resp2.json()["status"] == "Duplicate Turn"
            assert resp2.json()["data"]["disposition"] == "deduplicated"

        async with engine.connect() as conn:
            tqi = (
                await conn.execute(
                    text("SELECT status FROM turn_queue_items WHERE turn_id = :tid"),
                    {"tid": turn_id},
                )
            ).one()
            assert tqi[0] == "crisis_bypassed"

            state = (
                await conn.execute(
                    text(
                        "SELECT active_hold_id, suppress_delivery "
                        "FROM conversation_states WHERE user_id = :uid"
                    ),
                    {"uid": user_id},
                )
            ).one()
            assert state[0] is None
            assert state[1] is True

            outbox_rows = (
                await conn.execute(
                    text(
                        "SELECT hold_id, action, reason, status "
                        "FROM hold_settlement_outbox"
                    )
                )
            ).all()
            assert len(outbox_rows) == 1
            assert outbox_rows[0] == ("hld_1", "release", "safety_turn", "pending")

            checkin_rows = (
                await conn.execute(
                    text("SELECT status, run_at FROM crisis_checkin_jobs")
                )
            ).all()
            assert len(checkin_rows) == 1
            assert checkin_rows[0][0] == "pending"
            delta_sec = (checkin_rows[0][1] - datetime.now(UTC)).total_seconds()
            assert 1700 <= delta_sec <= 1900
    finally:
        await engine.dispose()


async def test_3_1a_17_postgres_concurrent_per_user_turn_serialization(
    isolated_brain_test_database: str,
) -> None:
    """Case 3.1a#17: FOR UPDATE SKIP LOCKED runs A1 & B1 concurrently; A2 waits."""
    _run_alembic_upgrade(isolated_brain_test_database)

    engine = create_async_engine(isolated_brain_test_database)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine,
        expire_on_commit=False,
    )
    try:
        await _truncate_all(engine)
        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        await config_store.startup_seed()

        user_a = generate_id("usr_")
        user_b = generate_id("usr_")
        turn_a1 = generate_id("trn_")
        turn_a2 = generate_id("trn_")
        turn_b1 = generate_id("trn_")
        t0 = datetime.now(UTC) - timedelta(seconds=10)

        async with engine.begin() as conn:
            for uid, phone in ((user_a, "919111111111"), (user_b, "919222222222")):
                await conn.execute(
                    text(
                        "INSERT INTO user_accounts (user_id, channel, channel_user_id) "
                        "VALUES (:uid, 'whatsapp', :phone)"
                    ),
                    {"uid": uid, "phone": phone},
                )
                await conn.execute(
                    text("INSERT INTO conversation_states (user_id) VALUES (:uid)"),
                    {"uid": uid},
                )
            for tid, uid, phone, created in (
                (turn_a1, user_a, "919111111111", t0),
                (turn_a2, user_a, "919111111111", t0 + timedelta(seconds=1)),
                (turn_b1, user_b, "919222222222", t0 + timedelta(seconds=2)),
            ):
                await conn.execute(
                    text(
                        "INSERT INTO turn_queue_items "
                        "(turn_id, user_id, channel, channel_user_id, payload_json, "
                        "status, trace_id, created_at) "
                        "VALUES (:tid, :uid, 'whatsapp', :phone, "
                        "'{\"items\":[]}'::jsonb, 'queued', :trc, :created)"
                    ),
                    {
                        "tid": tid,
                        "uid": uid,
                        "phone": phone,
                        "trc": generate_id("trc_"),
                        "created": created,
                    },
                )

        process_uc = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=FakeMessagingGatewayClient(),
            alert_sink=FakeAlertSink(),
            config_store=config_store,
        )

        # Two concurrent ticks should claim A1 and B1, leaving A2 queued
        r1, r2 = await asyncio.gather(
            run_turn_queue_tick(process_uc),
            run_turn_queue_tick(process_uc),
        )
        claimed_ids = {r.turn_id for r in (r1, r2) if r is not None}
        assert claimed_ids == {turn_a1, turn_b1}

        async with engine.connect() as conn:
            a2_status = (
                await conn.execute(
                    text("SELECT status FROM turn_queue_items WHERE turn_id = :tid"),
                    {"tid": turn_a2},
                )
            ).scalar_one()
            assert a2_status == "queued"

        # Next tick claims and completes A2
        r3 = await run_turn_queue_tick(process_uc)
        assert r3 is not None
        assert r3.turn_id == turn_a2

        async with engine.connect() as conn:
            statuses = {
                str(r[0]): str(r[1])
                for r in (
                    await conn.execute(
                        text("SELECT turn_id, status FROM turn_queue_items")
                    )
                ).all()
            }
            assert statuses == {
                turn_a1: "completed",
                turn_b1: "completed",
                turn_a2: "completed",
            }
    finally:
        await engine.dispose()


async def test_3_1a_18_postgres_crisis_checkin_and_outbox_workers(
    isolated_brain_test_database: str,
) -> None:
    """Case 3.1a#18: Real Postgres worker ticks for check-in jobs and outbox rows."""
    _run_alembic_upgrade(isolated_brain_test_database)

    engine = create_async_engine(isolated_brain_test_database)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine,
        expire_on_commit=False,
    )
    try:
        await _truncate_all(engine)
        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        await config_store.startup_seed()

        u_ok = generate_id("usr_")
        u_closed = generate_id("usr_")
        job_ok = generate_id("job_")
        job_closed = generate_id("job_")
        obx_ok = generate_id("obx_")
        obx_404 = generate_id("obx_")
        past = datetime.now(UTC) - timedelta(seconds=30)

        async with engine.begin() as conn:
            for uid, phone in ((u_ok, "919333333331"), (u_closed, "919333333332")):
                await conn.execute(
                    text(
                        "INSERT INTO user_accounts (user_id, channel, channel_user_id) "
                        "VALUES (:uid, 'whatsapp', :phone)"
                    ),
                    {"uid": uid, "phone": phone},
                )
            await conn.execute(
                text(
                    "INSERT INTO crisis_checkin_jobs "
                    "(job_id, user_id, turn_id, channel, channel_user_id, "
                    "run_at, status) "
                    "VALUES (:jid, :uid, :tid, 'whatsapp', '919333333331', "
                    ":run_at, 'pending')"
                ),
                {
                    "jid": job_ok,
                    "uid": u_ok,
                    "tid": generate_id("trn_"),
                    "run_at": past,
                },
            )
            await conn.execute(
                text(
                    "INSERT INTO crisis_checkin_jobs "
                    "(job_id, user_id, turn_id, channel, channel_user_id, "
                    "run_at, status) "
                    "VALUES (:jid, :uid, :tid, 'whatsapp', '919333333332', "
                    ":run_at, 'pending')"
                ),
                {
                    "jid": job_closed,
                    "uid": u_closed,
                    "tid": generate_id("trn_"),
                    "run_at": past,
                },
            )
            await conn.execute(
                text(
                    "INSERT INTO hold_settlement_outbox "
                    "(id, hold_id, action, idempotency_key, reason, status, run_at) "
                    "VALUES (:id, 'hld_ok', 'release', 'release:crisis:t1', "
                    "'safety_turn', 'pending', :run_at)"
                ),
                {"id": obx_ok, "run_at": past},
            )
            await conn.execute(
                text(
                    "INSERT INTO hold_settlement_outbox "
                    "(id, hold_id, action, idempotency_key, reason, status, run_at) "
                    "VALUES (:id, 'hld_404', 'release', 'release:crisis:t2', "
                    "'safety_turn', 'pending', :run_at)"
                ),
                {"id": obx_404, "run_at": past},
            )

        gateway = FakeMessagingGatewayClient()
        gateway.reachability_by_user[("whatsapp", "919333333331")] = ReachabilityResult(
            reachable=True,
            reason="Window Open",
        )
        gateway.reachability_by_user[("whatsapp", "919333333332")] = ReachabilityResult(
            reachable=False,
            reason="Window Closed",
        )
        orders = FakeOrdersClient()
        orders.set_outcomes(
            "hld_404",
            [OrdersPermanentError("Not Found", status_code=404)],
        )
        alerts = FakeAlertSink()

        checkin_uc = CrisisCheckInUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gateway,
            alert_sink=alerts,
            config_store=config_store,
        )
        outbox_uc = HoldSettlementOutboxUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            orders_client=orders,
            alert_sink=alerts,
        )

        checkin_res = await run_crisis_checkin_tick(checkin_uc)
        assert checkin_res.sent == 1
        assert checkin_res.skipped_unreachable == 1

        outbox_res = await run_outbox_tick(outbox_uc)
        assert outbox_res.delivered == 1
        assert outbox_res.dead_lettered == 1
        assert any(a.severity == "critical" for a in alerts.emitted)

        async with engine.connect() as conn:
            job_rows = {
                str(r[0]): (str(r[1]), r[2])
                for r in (
                    await conn.execute(
                        text(
                            "SELECT job_id, status, completed_at "
                            "FROM crisis_checkin_jobs"
                        )
                    )
                ).all()
            }
            assert job_rows[job_ok][0] == "sent"
            assert job_rows[job_ok][1] is not None
            assert job_rows[job_closed][0] == "skipped_unreachable"

            outbox_rows = {
                str(r[0]): str(r[1])
                for r in (
                    await conn.execute(
                        text("SELECT id, status FROM hold_settlement_outbox")
                    )
                ).all()
            }
            assert outbox_rows == {obx_ok: "delivered", obx_404: "dead_letter"}
    finally:
        await engine.dispose()
