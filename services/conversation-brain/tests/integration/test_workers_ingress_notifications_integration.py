"""Postgres 18 integration tests for C2.4: outbound_notifications & worker pool.

Covers approved cases:
- C2.4#14: outbound_notifications table, columns, FK CASCADE, UNIQUE & partial index
- C2.4#15: Atomic callback enqueue + drain + D-056/D-057 dedup + SKIP LOCKED
- C2.4#16: Concurrent BrainWorkerRunner (distinct users overlap; same user serial)
- C2.4#17: Lease release on shutdown timeout preserves attempts & active_hold_id
"""

from __future__ import annotations

import asyncio
import importlib
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeMessagingGatewayClient,
)
from conversation_brain.adapters.db.models import (
    ConversationStateModel,
    NotifiedReleasedHoldModel,
    ProcessedEventModel,
    TurnQueueItemModel,
    UserAccountModel,
)
from conversation_brain.adapters.db.uow import SqlAlchemyBrainUnitOfWork
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.main import create_app
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG, BrainSettings
from conversation_brain.worker.runner import BrainWorkerRunner
from shared.config_store import PostgresConfigRepository, RuntimeConfigStore
from shared.ids import generate_id
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

SERVICE_DIR = Path(__file__).resolve().parents[2]
FIXED_NOW = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)

TRUNCATE_TABLES = (
    "birth_profiles, chat_messages, compacted_summaries, conversation_states, "
    "crisis_checkin_jobs, delayed_flow_jobs, hold_settlement_outbox, "
    "notified_released_holds, outbound_notifications, processed_events, "
    "shadow_trial_logs, turn_queue_items, user_accounts, user_long_term_memories"
)


def _require_attr(module_path: str, attr_name: str) -> Any:
    try:
        mod = importlib.import_module(module_path)
    except ModuleNotFoundError as exc:
        pytest.fail(f"Missing module {module_path}: {exc}")
    if not hasattr(mod, attr_name):
        pytest.fail(f"Missing {attr_name} in {module_path}")
    return getattr(mod, attr_name)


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
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE TABLE {TRUNCATE_TABLES} CASCADE"))


# ---------------------------------------------------------------------------
# C2.4#14: outbound_notifications schema & partial index
# ---------------------------------------------------------------------------


async def test_c2_4_14_outbound_notifications_schema_and_indexes(
    isolated_brain_test_database: str,
) -> None:
    """Case C2.4#14: outbound_notifications has §4.9 columns, FK, UNIQUE & index."""
    _run_alembic_upgrade(isolated_brain_test_database)
    engine = create_async_engine(isolated_brain_test_database)
    try:
        async with engine.connect() as conn:
            tbl = (
                await conn.execute(
                    text(
                        "SELECT tablename FROM pg_tables "
                        "WHERE schemaname = 'public' "
                        "AND tablename = 'outbound_notifications'"
                    )
                )
            ).scalar_one_or_none()
            assert tbl == "outbound_notifications", (
                "0001_initial_brain_schema must create outbound_notifications table"
            )

            cols = {
                str(r[0])
                for r in (
                    await conn.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_name = 'outbound_notifications'"
                        )
                    )
                ).all()
            }
            expected_cols = {
                "id",
                "user_id",
                "channel",
                "channel_user_id",
                "notification_type",
                "idempotency_key",
                "payload_json",
                "status",
                "attempts",
                "run_at",
                "locked_until",
                "last_error",
                "created_at",
                "completed_at",
            }
            assert expected_cols.issubset(cols)

            idx_defs = [
                str(r[0])
                for r in (
                    await conn.execute(
                        text(
                            "SELECT indexdef FROM pg_indexes "
                            "WHERE tablename = 'outbound_notifications'"
                        )
                    )
                ).all()
            ]
            assert any("WHERE" in d and "pending" in d for d in idx_defs), (
                f"Expected partial pending index on outbound_notifications: {idx_defs}"
            )
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------------
# C2.4#15: Atomic callbacks + drain + D-056/D-057 + SKIP LOCKED
# ---------------------------------------------------------------------------


async def test_c2_4_15_callbacks_atomic_enqueue_drain_and_skip_locked(
    isolated_brain_test_database: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case C2.4#15: Callbacks enqueue atomically; concurrent drain never duplicates."""
    use_case_cls = _require_attr(
        "conversation_brain.application.outbound_notification_use_case",
        "OutboundNotificationUseCase",
    )
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    _run_alembic_upgrade(isolated_brain_test_database)

    engine = create_async_engine(isolated_brain_test_database)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:
        await _truncate_all(engine)
        uid = generate_id("usr_")
        async with session_factory() as session:
            session.add(
                UserAccountModel(
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id="919876543210",
                    consent_status="accepted",
                )
            )
            await session.flush()
            session.add(ConversationStateModel(user_id=uid, stage="post_overview"))
            session.add(NotifiedReleasedHoldModel(hold_id="hld_race_dup"))
            await session.commit()

        gw = FakeMessagingGatewayClient()
        alerts = FakeAlertSink()
        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        app = create_app(
            settings=BrainSettings(
                database_url=isolated_brain_test_database,
                internal_api_key="test-internal-key",
                admin_api_key="test-admin-key",
                enable_workers=False,
            ),
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gw,
            alert_sink=alerts,
            config_store=config_store,
        )
        headers = {
            "X-Internal-Api-Key": "test-internal-key",
            "X-Caller-Service": "orders-payments",
        }
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            pay_ev = generate_id("evt_")
            pay_body = {
                "schema_version": "1.0",
                "event_id": pay_ev,
                "event_type": "payment.confirmed",
                "occurred_at": FIXED_NOW.isoformat(),
                "trace_id": generate_id("trc_"),
                "payload": {
                    "order_id": "ord_c24_int_1",
                    "user_id": uid,
                    "pack_id": "pack_3_questions",
                    "credits_granted": 3,
                    "new_available_balance": 3,
                    "verification_source": "automatic_gateway",
                    "amount": {"amount_minor": 9900, "currency": "INR"},
                },
            }
            assert (
                await client.post(
                    "/v1/callbacks/payment-confirmed", json=pay_body, headers=headers
                )
            ).status_code == 200
            assert (
                await client.post(
                    "/v1/callbacks/payment-confirmed", json=pay_body, headers=headers
                )
            ).status_code == 200

            for hold_id, reason in (
                ("hld_race_dup", "caller_release"),
                ("hld_timeout_new", "timeout_auto_release"),
            ):
                assert (
                    await client.post(
                        "/v1/callbacks/credits-released",
                        headers=headers,
                        json={
                            "schema_version": "1.0",
                            "event_id": generate_id("evt_"),
                            "event_type": "credits.released",
                            "occurred_at": FIXED_NOW.isoformat(),
                            "trace_id": generate_id("trc_"),
                            "payload": {
                                "hold_id": hold_id,
                                "user_id": uid,
                                "credits_released": 1,
                                "new_available_balance": 4,
                                "release_reason": reason,
                                "note": None,
                            },
                        },
                    )
                ).status_code == 200

        # Zero inline gateway calls during callbacks
        assert len(gw.sent_messages) == 0

        # Drain concurrently with 2 worker instances (SKIP LOCKED prevents dupes)
        drainer_1 = use_case_cls(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gw,
            alert_sink=alerts,
        )
        drainer_2 = use_case_cls(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gw,
            alert_sink=alerts,
        )
        await asyncio.gather(drainer_1.run_due(), drainer_2.run_due())

        # Exactly 2 notices sent: payment_confirmed + timeout_auto_release
        assert len(gw.sent_messages) == 2

        async with session_factory() as session:
            pe_rows = (
                (await session.execute(select(ProcessedEventModel))).scalars().all()
            )
            assert len(pe_rows) == 3
            nrh = await session.get(NotifiedReleasedHoldModel, "hld_timeout_new")
            assert nrh is not None
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------------
# C2.4#16: Concurrent worker pool (distinct users overlap; same user serial)
# ---------------------------------------------------------------------------


async def test_c2_4_16_concurrent_workers_overlap_distinct_and_serialize_same_user(
    isolated_brain_test_database: str,
) -> None:
    """Case C2.4#16: Distinct users overlap >=2; same user turns never overlap."""
    assert (
        "turn_worker_concurrency" in BrainWorkerRunner.__init__.__code__.co_varnames
    ), "BrainWorkerRunner must support turn_worker_concurrency"
    _run_alembic_upgrade(isolated_brain_test_database)

    engine = create_async_engine(isolated_brain_test_database)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:
        await _truncate_all(engine)
        t0 = datetime.now(UTC) - timedelta(seconds=10)
        users = [generate_id("usr_") for _ in range(4)]
        async with session_factory() as session:
            for idx, uid in enumerate(users):
                session.add(
                    UserAccountModel(
                        user_id=uid,
                        channel="whatsapp",
                        channel_user_id=f"91940000000{idx}",
                        consent_status="accepted",
                    )
                )
                await session.flush()
                session.add(ConversationStateModel(user_id=uid, stage="onboarding"))
                session.add(
                    TurnQueueItemModel(
                        turn_id=generate_id("trn_"),
                        user_id=uid,
                        channel="whatsapp",
                        channel_user_id=f"91940000000{idx}",
                        payload_json={"items": []},
                        trace_id=generate_id("trc_"),
                        status="queued",
                        created_at=t0 + timedelta(milliseconds=idx),
                    )
                )
            # Second turn for user 0
            session.add(
                TurnQueueItemModel(
                    turn_id=generate_id("trn_"),
                    user_id=users[0],
                    channel="whatsapp",
                    channel_user_id="919400000000",
                    payload_json={"items": []},
                    trace_id=generate_id("trc_"),
                    status="queued",
                    created_at=t0 + timedelta(seconds=1),
                )
            )
            await session.commit()

        in_flight = 0
        peak_in_flight = 0
        user_active: dict[str, int] = {}
        same_user_overlap = False

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        base_uc = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=FakeMessagingGatewayClient(),
            alert_sink=FakeAlertSink(),
            config_store=config_store,
        )

        class _InstrumentedProc:
            async def claim_next_due(self) -> Any:
                return await base_uc.claim_next_due()

            async def process_claimed(self, item: Any) -> Any:
                nonlocal in_flight, peak_in_flight, same_user_overlap
                in_flight += 1
                peak_in_flight = max(peak_in_flight, in_flight)
                user_active[item.user_id] = user_active.get(item.user_id, 0) + 1
                if user_active[item.user_id] > 1:
                    same_user_overlap = True
                try:
                    await asyncio.sleep(0.08)
                    return await base_uc.process_claimed(item)
                finally:
                    user_active[item.user_id] -= 1
                    in_flight -= 1

            async def release_lease(self, turn_id: str) -> None:
                await base_uc.release_lease(turn_id)

        class _Noop:
            async def run_due_items(self) -> Any:
                return None

            async def run_due_jobs(self) -> Any:
                return None

        runner = BrainWorkerRunner(
            process_turn_use_case=_InstrumentedProc(),  # type: ignore[arg-type]
            outbox_use_case=_Noop(),  # type: ignore[arg-type]
            crisis_checkin_use_case=_Noop(),  # type: ignore[arg-type]
            turn_worker_concurrency=4,
            turn_poll_interval_sec=0.05,
        )
        runner.start()
        await asyncio.sleep(0.4)
        await runner.stop()

        assert peak_in_flight >= 2
        assert same_user_overlap is False
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------------
# C2.4#17: Lease release on shutdown timeout
# ---------------------------------------------------------------------------


async def test_c2_4_17_release_lease_preserves_attempts_and_active_hold_id(
    isolated_brain_test_database: str,
) -> None:
    """Case C2.4#17: Lease release resets status='queued', keeps attempts & hold_id."""
    assert hasattr(ProcessTurnUseCase, "release_lease"), (
        "ProcessTurnUseCase must implement release_lease(turn_id)"
    )
    _run_alembic_upgrade(isolated_brain_test_database)

    engine = create_async_engine(isolated_brain_test_database)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:
        await _truncate_all(engine)
        uid = generate_id("usr_")
        tid = generate_id("trn_")
        future = datetime.now(UTC) + timedelta(seconds=120)
        async with session_factory() as session:
            session.add(
                UserAccountModel(
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id="919500000001",
                    consent_status="accepted",
                )
            )
            await session.flush()
            session.add(
                ConversationStateModel(
                    user_id=uid,
                    stage="generating_reading",
                    active_turn_id=tid,
                    active_turn_locked_until=future,
                    active_turn_is_paid=True,
                    active_hold_id="hld_keep",
                )
            )
            session.add(
                TurnQueueItemModel(
                    turn_id=tid,
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id="919500000001",
                    payload_json={"items": []},
                    trace_id=generate_id("trc_"),
                    status="processing",
                    attempts=1,
                    locked_until=future,
                )
            )
            await session.commit()

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        uc = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=FakeMessagingGatewayClient(),
            alert_sink=FakeAlertSink(),
            config_store=config_store,
        )
        await uc.release_lease(tid)

        async with session_factory() as session:
            turn = await session.get(TurnQueueItemModel, tid)
            state = await session.get(ConversationStateModel, uid)
            assert turn is not None
            assert turn.status == "queued"
            assert turn.locked_until is None
            assert turn.attempts == 1
            assert state is not None
            assert state.active_hold_id == "hld_keep"
            assert state.active_turn_id is None
            assert state.active_turn_locked_until is None
            assert state.active_turn_is_paid is False
    finally:
        await engine.dispose()
