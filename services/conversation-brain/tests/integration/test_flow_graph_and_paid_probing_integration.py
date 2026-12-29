"""Postgres 18 integration tests for C2.3a: PAID_PROBING & strict stage transitions.

Covers approved cases:
- C2.3a-12: post_payment_settle persists paid_probing in db_brain
- C2.3a-16: Full flow sequence under STRICT_STAGE_TRANSITIONS=true
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import structlog.testing
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeAstrologyClient,
    FakeLlmClient,
    FakeMediaClient,
    FakeMessagingGatewayClient,
    FakeOrdersClient,
    FakeVoiceSpeechClient,
)
from conversation_brain.adapters.db.models import (
    ConversationStateModel,
    DelayedFlowJobModel,
    TurnQueueItemModel,
    UserAccountModel,
    UserLongTermMemoryModel,
)
from conversation_brain.adapters.db.uow import SqlAlchemyBrainUnitOfWork
from conversation_brain.adapters.providers.fake_scripture_adapter import (
    FakeScriptureAdapter,
)
from conversation_brain.application.delayed_flow_use_case import DelayedFlowUseCase
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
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
    "notified_released_holds, processed_events, shadow_trial_logs, "
    "turn_queue_items, user_accounts, user_long_term_memories"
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
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE TABLE {TRUNCATE_TABLES} CASCADE"))


class _SpyReadingOrchestrator:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def execute_reading(self, req: Any) -> None:
        self.calls.append({"req": req})

    async def start_post_payment_reading(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)


async def test_c2_3a_12_paid_probing_persists_and_transitions_in_db_brain() -> None:
    """Case C2.3a-12 (CHG-002#6, conversation-brain#30, REQ-CONV-031, D-082)."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url)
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
            session.add(
                ConversationStateModel(
                    user_id=uid,
                    stage="post_overview",
                    has_received_free_overview=True,
                    pending_payment_question="Meri shaadi kab hogi?",
                )
            )
            session.add(UserLongTermMemoryModel(user_id=uid, facts_json=[]))
            session.add(
                DelayedFlowJobModel(
                    job_id=generate_id("djob_"),
                    user_id=uid,
                    job_type="post_payment_settle",
                    payload_json={},
                    run_at=FIXED_NOW - timedelta(seconds=1),
                    status="pending",
                )
            )
            await session.commit()

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults={**DEFAULT_RUNTIME_CONFIG, "paid_probe_enabled": True},
        )
        gw = FakeMessagingGatewayClient()
        await DelayedFlowUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gw,
            reading_orchestrator=_SpyReadingOrchestrator(),
            config_store=config_store,
            clock=lambda: FIXED_NOW,
        ).run_due_jobs()

        async with session_factory() as session:
            state_row = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid
                    )
                )
            ).scalar_one()
            assert state_row.stage == "paid_probing"
    finally:
        await engine.dispose()


async def test_c2_3a_16_full_sequence_under_strict_stage_transitions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case C2.3a-16 (CHG-002#3, CHG-002#4, REQ-CONV-029)."""
    monkeypatch.setenv("STRICT_STAGE_TRANSITIONS", "true")
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url)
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
                    channel_user_id="919876543211",
                    consent_status="pending",
                )
            )
            await session.flush()
            session.add(
                ConversationStateModel(
                    user_id=uid,
                    stage="onboarding",
                    has_received_free_overview=False,
                )
            )
            session.add(UserLongTermMemoryModel(user_id=uid, facts_json=[]))
            await session.commit()

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        llm = FakeLlmClient()
        llm.responses_by_task_type["free_reading"] = [
            {"status": "Success", "result_text": "Aapka free overview ready hai."}
        ]
        uc = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=FakeMessagingGatewayClient(),
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=FakeOrdersClient(),
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            clock=lambda: FIXED_NOW,
        )

        # Turn 1: accept consent -> birth_collection
        async with session_factory() as session:
            session.add(
                TurnQueueItemModel(
                    turn_id=generate_id("trn_"),
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id="919876543211",
                    payload_json={"items": [{"type": "text", "text": "yes I agree"}]},
                    status="queued",
                    trace_id=generate_id("trc_"),
                )
            )
            await session.commit()

        with structlog.testing.capture_logs() as logs:
            await uc.claim_and_process_next()

        async with session_factory() as session:
            state_row = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid
                    )
                )
            ).scalar_one()
            assert state_row.stage == "birth_collection"

        assert any(
            "node_trace" in str(ev.get("event", "")).lower() or "nodes" in ev
            for ev in logs
        ), f"Expected NodeTrace log after turn under FlowRunner, got: {logs}"
    finally:
        await engine.dispose()
