"""Postgres integration tests for C3.4-fix2.

Covers approved cases from docs/build/phases/C3/C3.4-fix2/cases.md:
- C3.4-fix2-09: Failed confirm turn rolls back and succeeds when re-claimed
- C3.4-fix2-10: Typed "Confirm" is not persisted as the worry
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pytest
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
    BirthProfileModel,
    ConversationStateModel,
    TurnQueueItemModel,
    UserAccountModel,
    UserLongTermMemoryModel,
)
from conversation_brain.adapters.db.uow import SqlAlchemyBrainUnitOfWork
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.flows.transitions import StageTransitionGuard
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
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
FIXED_NOW = datetime(2026, 6, 15, 10, 0, tzinfo=UTC)

TRUNCATE_TABLES = (
    "birth_profiles, chat_messages, compacted_summaries, conversation_states, "
    "crisis_checkin_jobs, delayed_flow_jobs, hold_settlement_outbox, "
    "notified_released_holds, processed_events, shadow_trial_logs, "
    "turn_queue_items, user_accounts, user_long_term_memories"
)

Db = tuple[AsyncEngine, async_sessionmaker[AsyncSession]]


@pytest.fixture
async def db() -> AsyncIterator[Db]:
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(SERVICE_DIR),
        env={**os.environ, "DATABASE_URL": db_url},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    engine = create_async_engine(db_url, echo=False)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE TABLE {TRUNCATE_TABLES} CASCADE"))
    try:
        yield engine, async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


async def _seed(
    sessions: async_sessionmaker[AsyncSession], probing: dict[str, Any]
) -> tuple[str, str]:
    uid = generate_id("usr_")
    profile_id = generate_id("prf_")
    async with sessions() as session:
        session.add(
            UserAccountModel(
                user_id=uid,
                channel="whatsapp",
                channel_user_id="919876543210",
                consent_status="accepted",
                flow_override="goal_guided",
                language="hinglish",
                reply_mode="text",
                active_profile_id=profile_id,
            )
        )
        await session.flush()
        session.add(
            BirthProfileModel(
                profile_id=profile_id,
                user_id=uid,
                relationship="self",
                display_name="Rohan",
                birth_date=date(1995, 4, 12),
                birth_time=time(19, 30),
                raw_birthplace="Jaipur",
                resolved_city="Jaipur",
                latitude=26.9124,
                longitude=75.7873,
                confirmation_status="pending_confirm",
                readback_count=1,
            )
        )
        session.add(
            ConversationStateModel(
                user_id=uid,
                active_flow="goal_guided",
                stage="birth_collection",
                probing_state_json=probing,
            )
        )
        session.add(UserLongTermMemoryModel(user_id=uid))
        await session.commit()
    return uid, profile_id


async def _enqueue(
    sessions: async_sessionmaker[AsyncSession], user_id: str, body: str
) -> str:
    tid = generate_id("trn_")
    async with sessions() as session:
        session.add(
            TurnQueueItemModel(
                turn_id=tid,
                user_id=user_id,
                channel="whatsapp",
                channel_user_id="919876543210",
                payload_json={
                    "turn_id": tid,
                    "channel": "whatsapp",
                    "channel_user_id": "919876543210",
                    "items": [{"type": "text", "text": body}],
                },
                trace_id=generate_id("trc_"),
                status="queued",
            )
        )
        await session.commit()
    return tid


def _use_case(
    db: Db, astrology: FakeAstrologyClient, clock: list[datetime]
) -> tuple[ProcessTurnUseCase, FakeMessagingGatewayClient]:
    engine, sessions = db
    gateway = FakeMessagingGatewayClient()
    use_case = ProcessTurnUseCase(
        uow_factory=lambda: SqlAlchemyBrainUnitOfWork(sessions),
        gateway_client=gateway,
        alert_sink=FakeAlertSink(),
        config_store=RuntimeConfigStore(
            PostgresConfigRepository(engine), defaults=DEFAULT_RUNTIME_CONFIG
        ),
        llm_client=FakeLlmClient(),
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=astrology,
        orders_client=FakeOrdersClient(),
        media_client=FakeMediaClient(),
        stage_guard=StageTransitionGuard(strict=True),
        clock=lambda: clock[0],
    )
    return use_case, gateway


async def _rows(
    sessions: async_sessionmaker[AsyncSession],
    user_id: str,
    profile_id: str,
    turn_id: str,
) -> tuple[BirthProfileModel, ConversationStateModel, TurnQueueItemModel]:
    async with sessions() as session:
        profile = await session.get(BirthProfileModel, profile_id)
        state = await session.get(ConversationStateModel, user_id)
        turn = await session.get(TurnQueueItemModel, turn_id)
    assert profile is not None and state is not None and turn is not None
    return profile, state, turn


async def test_c3_4_fix2_09_failed_confirm_rolls_back_and_retry_succeeds(
    db: Db,
) -> None:
    """Case C3.4-fix2-09 (D-025, CHG-003#4)."""
    _, sessions = db
    uid, profile_id = await _seed(sessions, {})
    turn_id = await _enqueue(sessions, uid, "Confirm")
    astrology = FakeAstrologyClient()
    astrology.chart_error = RuntimeError("boom")
    clock = [FIXED_NOW]
    use_case, gateway = _use_case(db, astrology, clock)

    with pytest.raises(RuntimeError):
        await use_case.claim_and_process_next()

    profile, state, turn = await _rows(sessions, uid, profile_id, turn_id)
    assert profile.confirmation_status == "pending_confirm"
    assert profile.kundli_id is None
    assert state.stage == "birth_collection"
    assert turn.status != "completed"
    assert gateway.sent_messages == []

    astrology.chart_error = None
    clock[0] = FIXED_NOW + timedelta(seconds=121)
    result = await use_case.claim_and_process_next()

    assert result is not None
    assert result.turn_id == turn_id
    profile, state, turn = await _rows(sessions, uid, profile_id, turn_id)
    assert profile.confirmation_status == "confirmed"
    assert profile.kundli_id is not None
    assert state.stage == "probing"
    assert turn.status == "completed"
    assert turn.attempts == 2


async def test_c3_4_fix2_10_typed_confirm_is_not_persisted_as_worry(db: Db) -> None:
    """Case C3.4-fix2-10 (CHG-003#4, D-088, D-090)."""
    _, sessions = db
    uid, profile_id = await _seed(sessions, {"topic": "career", "worry": ""})
    turn_id = await _enqueue(sessions, uid, "Confirm")
    use_case, gateway = _use_case(db, FakeAstrologyClient(), [FIXED_NOW])

    await use_case.claim_and_process_next()

    profile, state, turn = await _rows(sessions, uid, profile_id, turn_id)
    assert turn.status == "completed"
    assert profile.confirmation_status == "confirmed"
    assert state.stage == "probing"
    assert not state.probing_state_json.get("worry")
    assert state.probing_state_json.get("topic") == "career"
    assert [m.text for m in gateway.sent_messages] == [
        "Dhanyawad! Aapki janam kundli taiyaar ho gayi hai. "
        "Is vishay mein aapki sabse badi chinta ya sawaal kya hai?"
    ]
