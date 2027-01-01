"""Postgres 18 integration tests for C3.4: topic lock & dead-end guardrail.

Covers approved case from docs/build/phases/C3/C3.4/cases.md:
- C3.4-11: Real Postgres 18 DB; goal_guided user:
  - Scenario A: collect_birth_details teaser-only dead end -> fallback, slots preserved
  - Scenario B: collect_birth_details multi-slot input -> all saved, PENDING_CONFIRM
  - Scenario C: post_overview_chat warm closing without ?/CTA -> sent verbatim
"""

from __future__ import annotations

import json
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
    goal_signal: str = "continue",
) -> dict[str, Any]:
    return {
        "status": "Success",
        "result_json": {
            "reply_text": reply_text,
            "extracted_slots": extracted_slots or {},
            "detour_handled": False,
            "selected_buttons": [],
            "goal_signal": goal_signal,
        },
    }


def _extract_turn_brief_payload(llm_call: dict[str, Any]) -> dict[str, Any]:
    raw_inputs = llm_call.get("inputs")
    if isinstance(raw_inputs, dict) and "turn_brief" in raw_inputs:
        tb = raw_inputs["turn_brief"]
        if isinstance(tb, str):
            return dict(json.loads(tb))
        if isinstance(tb, dict):
            return dict(tb)
    if isinstance(raw_inputs, list):
        for entry in raw_inputs:
            if not isinstance(entry, dict):
                continue
            content = entry.get("content")
            if isinstance(content, str) and "current_goal" in content:
                try:
                    parsed = json.loads(content)
                    if isinstance(parsed, dict) and "current_goal" in parsed:
                        return parsed
                except json.JSONDecodeError:
                    pass
    for key in ("user_prompt", "prompt"):
        val = llm_call.get(key)
        if isinstance(val, str) and "{" in val:
            start = val.find("{")
            end = val.rfind("}")
            if end > start:
                try:
                    parsed = json.loads(val[start : end + 1])
                    if isinstance(parsed, dict) and "current_goal" in parsed:
                        return parsed
                except json.JSONDecodeError:
                    pass
    return {}


async def _enqueue_db_turn(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    user_id: str,
    text_body: str,
) -> str:
    tid = generate_id("trn_")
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
                    "items": [{"type": "text", "text": text_body}],
                },
                trace_id=generate_id("trc_"),
                status="queued",
            )
        )
        await session.commit()
    return tid


async def test_c3_4_11_topic_lock_and_dead_end_guardrail_in_postgres() -> None:
    """Case C3.4-11 (CHG-003#8, CHG-003#9, conversation-brain#35, REQ-CONV-036)."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url, echo=False)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )

    try:
        await _truncate_all(engine)
        uid_a = generate_id("usr_")
        prof_a = generate_id("prf_")
        uid_c = generate_id("usr_")
        prof_c = generate_id("prf_")

        async with session_factory() as session:
            # User A: collect_birth_details with display_name already saved
            session.add(
                UserAccountModel(
                    user_id=uid_a,
                    channel="whatsapp",
                    channel_user_id="919876543210",
                    consent_status="accepted",
                    flow_override="goal_guided",
                    language="hinglish",
                    reply_mode="text",
                    active_profile_id=prof_a,
                )
            )
            await session.flush()
            session.add(
                BirthProfileModel(
                    profile_id=prof_a,
                    user_id=uid_a,
                    relationship="self",
                    display_name="Aarav",
                    confirmation_status="collecting",
                )
            )
            session.add(
                ConversationStateModel(
                    user_id=uid_a,
                    active_flow="goal_guided",
                    stage="birth_collection",
                )
            )
            session.add(UserLongTermMemoryModel(user_id=uid_a))

            # User C: post_overview_chat
            session.add(
                UserAccountModel(
                    user_id=uid_c,
                    channel="whatsapp",
                    channel_user_id="919876543211",
                    consent_status="accepted",
                    flow_override="goal_guided",
                    language="hinglish",
                    reply_mode="text",
                    active_profile_id=prof_c,
                )
            )
            await session.flush()
            session.add(
                BirthProfileModel(
                    profile_id=prof_c,
                    user_id=uid_c,
                    relationship="self",
                    display_name="Rohan",
                    birth_date=date(1995, 4, 12),
                    birth_time=time(7, 30),
                    raw_birthplace="Jaipur",
                    latitude=26.9124,
                    longitude=75.7873,
                    confirmation_status="confirmed",
                )
            )
            session.add(
                ConversationStateModel(
                    user_id=uid_c,
                    active_flow="goal_guided",
                    stage="post_overview",
                    has_received_free_overview=True,
                    probing_state_json={"topic": "career", "worry": "job stability"},
                )
            )
            session.add(UserLongTermMemoryModel(user_id=uid_c))
            await session.commit()

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        llm = FakeLlmClient()
        warm_closing = "Aap bilkul nishchint rahiye, samay ke saath sab achha hoga."
        llm.responses_by_task_type["live_agent"] = [
            # (a) teaser-only dead end
            _goal_response(
                reply_text="Aaiye dekhte hain graho ki sthiti kya kehti hai."
            ),
            # (b) multi-slot completion
            _goal_response(
                reply_text="Dhanyawad Aarav ji, kya aap yeh details confirm karein?",
                extracted_slots={
                    "birth_date": "1995-04-12",
                    "birth_time": "07:30",
                    "birthplace": "Jaipur",
                    "worry": "career ki chinta",
                },
                goal_signal="ready_for_confirm",
            ),
            # (c) post_overview_chat warm closing without ?/CTA
            _goal_response(reply_text=warm_closing),
        ]
        gw = FakeMessagingGatewayClient()
        uc = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gw,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=FakeOrdersClient(),
            media_client=FakeMediaClient(),
            stage_guard=StageTransitionGuard(strict=True),
            clock=lambda: FIXED_NOW,
        )

        # (a) teaser-only dead end rejected; saved slot preserved
        await _enqueue_db_turn(session_factory, user_id=uid_a, text_body="Namaste")
        await uc.claim_and_process_next()

        assert len(gw.sent_messages) == 1
        sent_a = str(gw.sent_messages[0].text or "")
        assert "Aaiye dekhte hain graho ki sthiti kya kehti hai." not in sent_a
        tb_a = _extract_turn_brief_payload(llm.calls[0])
        assert tb_a.get("active_topic") == "general"
        assert tb_a.get("current_step") == "collect_birth_details"
        assert tb_a.get("must_ask_for") == "birth_date"

        async with session_factory() as session:
            row_a = (
                await session.execute(
                    select(BirthProfileModel).where(
                        BirthProfileModel.profile_id == prof_a
                    )
                )
            ).scalar_one()
            assert row_a.display_name == "Aarav"

        # (b) multi-slot input saves all fields & advances to pending_confirm
        await _enqueue_db_turn(
            session_factory,
            user_id=uid_a,
            text_body="12 April 1995 subah 07:30 Jaipur, career ki chinta hai",
        )
        await uc.claim_and_process_next()

        async with session_factory() as session:
            row_b = (
                await session.execute(
                    select(BirthProfileModel).where(
                        BirthProfileModel.profile_id == prof_a
                    )
                )
            ).scalar_one()
            assert row_b.display_name == "Aarav"
            assert row_b.birth_date == date(1995, 4, 12)
            assert row_b.birth_time == time(7, 30)
            assert row_b.raw_birthplace == "Jaipur"
            assert row_b.confirmation_status == "pending_confirm"

        # (c) post_overview_chat warm closing sent verbatim
        await _enqueue_db_turn(
            session_factory, user_id=uid_c, text_body="Shukriya pandit ji"
        )
        await uc.claim_and_process_next()

        sent_c = str(gw.sent_messages[-1].text or "")
        assert sent_c == warm_closing
        tb_c = _extract_turn_brief_payload(llm.calls[-1])
        assert tb_c.get("active_topic") == "career"
        assert tb_c.get("current_step") == "post_overview_chat"
        assert tb_c.get("must_ask_for") is None
    finally:
        await engine.dispose()
