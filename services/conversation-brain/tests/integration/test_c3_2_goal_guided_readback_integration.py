"""Postgres 18 integration test for C3.2: goal_guided read-back, worry & confirm.

Covers approved case:
- C3.2-13: Full 3-turn Postgres flow:
  Turn 1 completes final birth slot -> PENDING_CONFIRM, readback_count=1, both buttons
  Turn 2 shares worry -> worry persisted, warm ack + exact read-back + both buttons
  Turn 3 taps birth_confirm -> CONFIRMED, stage=probing, kundli_id saved on same turn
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


def _goal_response(
    *,
    reply_text: str,
    extracted_slots: dict[str, Any] | None = None,
    detour_handled: bool = False,
    goal_signal: str = "continue",
) -> dict[str, Any]:
    return {
        "status": "Success",
        "result_json": {
            "reply_text": reply_text,
            "extracted_slots": extracted_slots or {},
            "detour_handled": detour_handled,
            "selected_buttons": [],
            "goal_signal": goal_signal,
        },
    }


async def _insert_turn(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    user_id: str,
    text_body: str = "",
    interactive_reply: dict[str, Any] | None = None,
) -> str:
    tid = generate_id("trn_")
    item_payload: dict[str, Any] = {"type": "text", "text": text_body}
    if interactive_reply is not None:
        item_payload = {"type": "interactive", "interactive_reply": interactive_reply}
    async with session_factory() as session:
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
                    "items": [item_payload],
                },
                trace_id=generate_id("trc_"),
                status="queued",
            )
        )
        await session.commit()
    return tid


async def test_c3_2_13_goal_guided_readback_worry_confirm_in_postgres() -> None:
    """Case C3.2-13 (CHG-003#3..#6, conversation-brain#33)."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url, echo=False)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )

    try:
        await _truncate_all(engine)
        uid = generate_id("usr_")
        pid = generate_id("prf_")
        async with session_factory() as session:
            session.add(
                UserAccountModel(
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id="919876543210",
                    consent_status="accepted",
                    flow_override="goal_guided",
                    language="hinglish",
                    reply_mode="text",
                    active_profile_id=pid,
                )
            )
            await session.flush()
            session.add(
                BirthProfileModel(
                    profile_id=pid,
                    user_id=uid,
                    relationship="self",
                    display_name="Rohan",
                    birth_date=date(1995, 4, 12),
                    birth_time=time(19, 30),
                    time_accuracy="Exact",
                    confirmation_status="collecting",
                    readback_count=0,
                )
            )
            session.add(
                ConversationStateModel(
                    user_id=uid,
                    active_flow="goal_guided",
                    stage="birth_collection",
                )
            )
            session.add(UserLongTermMemoryModel(user_id=uid))
            await session.commit()

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        gw = FakeMessagingGatewayClient()
        llm = FakeLlmClient()
        astro = FakeAstrologyClient()
        uc = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gw,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=astro,
            orders_client=FakeOrdersClient(),
            media_client=FakeMediaClient(),
            stage_guard=StageTransitionGuard(strict=True),
            clock=lambda: FIXED_NOW,
        )

        # Turn 1: final birth slot -> pending_confirm, readback_count=1, both buttons
        llm.responses_by_task_type["live_agent"] = [
            _goal_response(
                reply_text="Jaipur save kar liya, details confirm karein?",
                extracted_slots={"birthplace": "Jaipur"},
                goal_signal="ready_for_confirm",
            )
        ]
        await _insert_turn(session_factory, user_id=uid, text_body="Jaipur")
        await uc.claim_and_process_next()

        async with session_factory() as session:
            prf1 = (
                await session.execute(
                    select(BirthProfileModel).where(BirthProfileModel.profile_id == pid)
                )
            ).scalar_one()
            assert prf1.confirmation_status == "pending_confirm"
            assert prf1.readback_count == 1

        msg1 = gw.sent_messages[-1]
        assert msg1.message_type == "interactive"
        assert [b["id"] for b in (msg1.interactive or {})["buttons"]] == [
            "birth_confirm",
            "birth_fix",
        ]
        assert "07:30 PM" in (msg1.interactive or {})["body_text"].upper()

        # Turn 2: worry while pending_confirm -> persists worry, ack + read-back
        llm.responses_by_task_type["live_agent"] = [
            _goal_response(
                reply_text=(
                    "Job ki chinta samajh sakta hoon, pehle details confirm kar dein?"
                ),
                extracted_slots={"worry": "job ki problem"},
                detour_handled=True,
                goal_signal="continue",
            )
        ]
        await _insert_turn(
            session_factory,
            user_id=uid,
            text_body="Meri job ki problem chal rahi hai",
        )
        await uc.claim_and_process_next()

        async with session_factory() as session:
            prf2 = (
                await session.execute(
                    select(BirthProfileModel).where(BirthProfileModel.profile_id == pid)
                )
            ).scalar_one()
            st2 = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid
                    )
                )
            ).scalar_one()
            assert prf2.confirmation_status == "pending_confirm"
            assert st2.probing_state_json.get("worry") or st2.probing_state_json.get(
                "topic"
            )

        msg2 = gw.sent_messages[-1]
        assert msg2.message_type == "interactive"
        assert [b["id"] for b in (msg2.interactive or {})["buttons"]] == [
            "birth_confirm",
            "birth_fix",
        ]
        body2 = (msg2.interactive or {})["body_text"]
        assert "Job ki chinta" in body2
        assert "Rohan" in body2
        assert "07:30 PM" in body2.upper()
        assert "Jaipur" in body2

        # Turn 3: tap birth_confirm -> confirmed, probing, kundli_id on same turn
        await _insert_turn(
            session_factory,
            user_id=uid,
            interactive_reply={"id": "birth_confirm", "title": "Confirm"},
        )
        await uc.claim_and_process_next()

        async with session_factory() as session:
            prf3 = (
                await session.execute(
                    select(BirthProfileModel).where(BirthProfileModel.profile_id == pid)
                )
            ).scalar_one()
            st3 = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid
                    )
                )
            ).scalar_one()
            assert prf3.confirmation_status == "confirmed"
            assert st3.stage == "probing"
            assert prf3.kundli_id is not None
    finally:
        await engine.dispose()
