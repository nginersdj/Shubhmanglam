"""Postgres 18 integration tests for C3.3: probing cap & overview trigger.

Covers approved case from docs/build/phases/C3/C3.3/cases.md:
- C3.3-10: Real Postgres 18 DB; goal_guided user in PROBING with confirmed
  profile and captured worry.
  - Scenario A: "pandit ji jldi btayiye" triggers initial_overview reading
  - Scenario B: probe_count = 2 + normal brief reply triggers initial_overview
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any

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
from conversation_brain.adapters.providers.fake_scripture_adapter import (
    FakeScriptureAdapter,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.flows.transitions import StageTransitionGuard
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
FIXED_NOW = datetime(2026, 6, 15, 10, 0, tzinfo=UTC)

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


def _goal_response(reply_text: str) -> dict[str, Any]:
    return {
        "status": "Success",
        "result_json": {
            "reply_text": reply_text,
            "extracted_slots": {},
            "detour_handled": False,
            "selected_buttons": [],
            "goal_signal": "continue",
        },
    }


async def _seed_and_enqueue(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    channel_user_id: str,
    probing_state_json: dict[str, Any],
    message_text: str,
) -> tuple[str, str]:
    uid = generate_id("usr_")
    pid = generate_id("prf_")
    tid = generate_id("trn_")
    async with session_factory() as session:
        session.add(
            UserAccountModel(
                user_id=uid,
                channel="whatsapp",
                channel_user_id=channel_user_id,
                consent_status="accepted",
                flow_override="goal_guided",
                language="hinglish",
                reply_mode="text",
            )
        )
        await session.flush()
        session.add(
            BirthProfileModel(
                profile_id=pid,
                user_id=uid,
                relationship="self",
                display_name="Rohan Sharma",
                birth_date=date(1995, 4, 12),
                birth_time=time(19, 30),
                time_accuracy="Exact",
                raw_birthplace="Jaipur",
                resolved_city="Jaipur",
                resolved_state="Rajasthan",
                latitude=26.9124,
                longitude=75.7873,
                timezone="Asia/Kolkata",
                kundli_id=generate_id("knd_"),
                chart_media_id=generate_id("med_"),
                confirmation_status="confirmed",
                readback_count=1,
            )
        )
        await session.flush()
        user_row = await session.get(UserAccountModel, uid)
        assert user_row is not None
        user_row.active_profile_id = pid
        session.add(
            ConversationStateModel(
                user_id=uid,
                active_flow="goal_guided",
                stage="probing",
                has_received_free_overview=False,
                probing_state_json=dict(probing_state_json),
            )
        )
        session.add(UserLongTermMemoryModel(user_id=uid, facts_json=[]))
        session.add(
            TurnQueueItemModel(
                turn_id=tid,
                user_id=uid,
                channel="whatsapp",
                channel_user_id=channel_user_id,
                payload_json={
                    "turn_id": tid,
                    "channel": "whatsapp",
                    "channel_user_id": channel_user_id,
                    "items": [{"type": "text", "text": message_text}],
                },
                trace_id=generate_id("trc_"),
                status="queued",
            )
        )
        await session.commit()
    return uid, tid


async def test_c3_3_10_pg_hurry_and_cap_trigger_initial_overview() -> None:
    """Case C3.3-10 (CHG-003#7, conversation-brain#34, REQ-CONV-035, D-085)."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url, echo=False)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )

    try:
        await _truncate_all(engine)
        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )

        # Scenario A: hurry text with worry captured & probe_count = 0
        uid_a, _ = await _seed_and_enqueue(
            session_factory,
            channel_user_id="919876543211",
            probing_state_json={
                "probe_count": 0,
                "topic": "career",
                "user_worry": "career growth",
                "worry": "career growth",
            },
            message_text="pandit ji jldi btayiye",
        )
        llm_a = FakeLlmClient()
        llm_a.responses_by_task_type["free_reading"] = [
            {
                "status": "Success",
                "result_text": "Career ke liye shubh samay aa raha hai.",
            }
        ]
        llm_a.responses_by_task_type["live_agent"] = [
            _goal_response("Ek aur sawaal poochhna chahunga?")
        ]
        orders_a = FakeOrdersClient()
        gw_a = FakeMessagingGatewayClient()
        uc_a = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gw_a,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm_a,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders_a,
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            stage_guard=StageTransitionGuard(strict=True),
            clock=lambda: FIXED_NOW,
        )
        await uc_a.claim_and_process_next()

        async with session_factory() as session:
            state_a = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid_a
                    )
                )
            ).scalar_one()
        assert state_a.has_received_free_overview is True
        assert state_a.stage == "post_overview"
        assert any(c.get("task_type") == "free_reading" for c in llm_a.calls)
        assert len(orders_a.reserve_hold_calls) == 1
        assert orders_a.reserve_hold_calls[0]["action_type"] == "initial_overview"

        # Scenario B: probe_count = 2 with normal brief reply
        uid_b, _ = await _seed_and_enqueue(
            session_factory,
            channel_user_id="919876543212",
            probing_state_json={
                "probe_count": 2,
                "topic": "career",
                "user_worry": "career growth",
                "worry": "career growth",
            },
            message_text="promotion",
        )
        llm_b = FakeLlmClient()
        llm_b.responses_by_task_type["free_reading"] = [
            {
                "status": "Success",
                "result_text": "Promotion ke yog aane wale 3 mahino mein hain.",
            }
        ]
        llm_b.responses_by_task_type["live_agent"] = [
            _goal_response("Kya aap kuch aur batana chahte hain?")
        ]
        orders_b = FakeOrdersClient()
        gw_b = FakeMessagingGatewayClient()
        uc_b = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gw_b,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm_b,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders_b,
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            stage_guard=StageTransitionGuard(strict=True),
            clock=lambda: FIXED_NOW,
        )
        await uc_b.claim_and_process_next()

        async with session_factory() as session:
            state_b = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid_b
                    )
                )
            ).scalar_one()
        assert state_b.has_received_free_overview is True
        assert state_b.stage == "post_overview"
        assert any(c.get("task_type") == "free_reading" for c in llm_b.calls)
        assert len(orders_b.reserve_hold_calls) == 1
        assert orders_b.reserve_hold_calls[0]["action_type"] == "initial_overview"
    finally:
        await engine.dispose()
