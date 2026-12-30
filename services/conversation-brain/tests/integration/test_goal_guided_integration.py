"""Postgres 18 integration tests for C2.3b: Opt-in Goal-Guided Responder.

Covers approved cases:
- C2.3b#16: Routed goal_guided user runs multi-slot birth turn + detour turn in Postgres
- C2.3b#17: Underage <18 block, LLM fallback & skipped shadow overlay in Postgres
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any

import httpx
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
    BirthProfileModel,
    ConversationStateModel,
    ShadowTrialLogModel,
    TurnQueueItemModel,
    UserAccountModel,
    UserLongTermMemoryModel,
)
from conversation_brain.adapters.db.uow import SqlAlchemyBrainUnitOfWork
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.flows.transitions import StageTransitionGuard
from conversation_brain.main import create_app
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG, BrainSettings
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
ADMIN_KEY = "test-admin-key-c2-3b-int"
INTERNAL_KEY = "test-internal-key-c2-3b-int"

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


async def test_c2_3b_16_goal_guided_multi_slot_and_detour_in_postgres(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case C2.3b#16 (CHG-002#5, conversation-brain#29, D-082, D-083)."""
    monkeypatch.setenv("ADMIN_API_KEY", ADMIN_KEY)
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url, echo=False)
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
                    reply_mode="text",
                )
            )
            await session.flush()
            session.add(
                ConversationStateModel(
                    user_id=uid,
                    active_flow="legacy",
                    stage="birth_collection",
                )
            )
            session.add(UserLongTermMemoryModel(user_id=uid))
            await session.commit()

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )

        async def _db_ok() -> bool:
            return True

        app = create_app(
            settings=BrainSettings(
                internal_api_key=INTERNAL_KEY,
                admin_api_key=ADMIN_KEY,
                enable_workers=False,
            ),
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=FakeMessagingGatewayClient(),
            orders_client=FakeOrdersClient(),
            media_client=FakeMediaClient(),
            llm_client=FakeLlmClient(),
            voice_client=FakeVoiceSpeechClient(),
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            db_healthcheck=_db_ok,
        )
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            patch_resp = await client.patch(
                f"/v1/admin/users/{uid}/routing",
                json={"flow_override": "goal_guided"},
                headers={
                    "X-Admin-Api-Key": ADMIN_KEY,
                    "X-Operator-Id": "op_c2_3b",
                },
            )
            assert patch_resp.status_code == 200
            assert patch_resp.json()["data"]["flow_override"] == "goal_guided"

        llm = FakeLlmClient()
        llm.responses_by_task_type["live_agent"] = [
            _goal_response(
                reply_text="Dhanyavaad Rohan ji, maine details note kar li hain.",
                extracted_slots={
                    "display_name": "Rohan",
                    "birth_date": "1995-04-12",
                    "birth_time": "07:30",
                    "birthplace": "Jaipur",
                    "worry": "career",
                },
                goal_signal="ready_for_confirm",
            ),
            _goal_response(
                reply_text="Samajh sakta hoon Rohan ji, thoda aaram kijiye.",
                extracted_slots={},
                detour_handled=True,
                goal_signal="continue",
            ),
        ]
        astro = FakeAstrologyClient()
        gw = FakeMessagingGatewayClient()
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

        # Turn 1: multi-slot birth details
        tid1 = generate_id("trn_")
        async with session_factory() as session:
            session.add(
                TurnQueueItemModel(
                    turn_id=tid1,
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id="919876543210",
                    payload_json={
                        "turn_id": tid1,
                        "channel": "whatsapp",
                        "channel_user_id": "919876543210",
                        "items": [
                            {
                                "type": "text",
                                "text": (
                                    "Mera naam Rohan hai, janam 12 April 1995 "
                                    "subah 07:30 Jaipur, career ki chinta hai"
                                ),
                            }
                        ],
                    },
                    trace_id=generate_id("trc_"),
                    status="queued",
                )
            )
            await session.commit()

        with structlog.testing.capture_logs() as logs:
            await uc.claim_and_process_next()

        assert len(astro.resolve_calls) == 1
        assert any(
            e.get("event") == "turn_node_trace"
            and any(n.get("node") == "goal_guided" for n in e.get("nodes", []))
            for e in logs
        )

        # Turn 2: detour tangent
        tid2 = generate_id("trn_")
        async with session_factory() as session:
            session.add(
                TurnQueueItemModel(
                    turn_id=tid2,
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id="919876543210",
                    payload_json={
                        "turn_id": tid2,
                        "channel": "whatsapp",
                        "channel_user_id": "919876543210",
                        "items": [
                            {
                                "type": "text",
                                "text": "Aaj bahut thak gaya hoon office mein",
                            }
                        ],
                    },
                    trace_id=generate_id("trc_"),
                    status="queued",
                )
            )
            await session.commit()

        await uc.claim_and_process_next()

        async with session_factory() as session:
            state_row = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid
                    )
                )
            ).scalar_one()
            profile_row = (
                await session.execute(
                    select(BirthProfileModel).where(BirthProfileModel.user_id == uid)
                )
            ).scalar_one()

        assert state_row.active_flow == "goal_guided"
        assert profile_row.display_name == "Rohan"
        assert profile_row.birth_date == date(1995, 4, 12)
        assert profile_row.birth_time == time(7, 30)
        assert profile_row.raw_birthplace == "Jaipur"
        assert profile_row.confirmation_status == "pending_confirm"
    finally:
        await engine.dispose()


async def test_c2_3b_17_underage_fallback_no_shadow_in_postgres() -> None:
    """Case C2.3b#17 (CHG-002#5, conversation-brain#29, D-082, D-083)."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url, echo=False)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )

    try:
        await _truncate_all(engine)
        uid_underage = generate_id("usr_")
        uid_fail = generate_id("usr_")
        prf_fail = generate_id("prf_")

        async with session_factory() as session:
            for uid, phone in (
                (uid_underage, "919800000001"),
                (uid_fail, "919800000002"),
            ):
                session.add(
                    UserAccountModel(
                        user_id=uid,
                        channel="whatsapp",
                        channel_user_id=phone,
                        consent_status="accepted",
                        flow_override="goal_guided",
                        reply_mode="text",
                    )
                )
                await session.flush()
                session.add(
                    ConversationStateModel(
                        user_id=uid,
                        active_flow="goal_guided",
                        stage="birth_collection",
                    )
                )
                session.add(UserLongTermMemoryModel(user_id=uid))
            session.add(
                BirthProfileModel(
                    profile_id=prf_fail,
                    user_id=uid_fail,
                    relationship="self",
                    display_name="Karan",
                    confirmation_status="collecting",
                )
            )
            await session.flush()
            fail_user = (
                await session.execute(
                    select(UserAccountModel).where(UserAccountModel.user_id == uid_fail)
                )
            ).scalar_one()
            fail_user.active_profile_id = prf_fail

            session.add(
                TurnQueueItemModel(
                    turn_id=generate_id("trn_"),
                    user_id=uid_underage,
                    channel="whatsapp",
                    channel_user_id="919800000001",
                    payload_json={
                        "turn_id": "t_under",
                        "channel": "whatsapp",
                        "channel_user_id": "919800000001",
                        "items": [
                            {"type": "text", "text": "Mera janam 15 May 2012 hai"}
                        ],
                    },
                    trace_id=generate_id("trc_"),
                    status="queued",
                )
            )
            await session.commit()

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        await config_store.patch({"agent_trial_mode": "shadow"}, updated_by="test")

        llm = FakeLlmClient()
        llm.responses_by_task_type["live_agent"] = [
            _goal_response(
                reply_text="UNSAFE_UNDERAGE_REPLY",
                extracted_slots={"birth_date": "2012-05-15"},
            ),
            RuntimeError("llm down"),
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

        # Turn 1: underage user
        await uc.claim_and_process_next()

        # Turn 2: LLM failure fallback user
        async with session_factory() as session:
            session.add(
                TurnQueueItemModel(
                    turn_id=generate_id("trn_"),
                    user_id=uid_fail,
                    channel="whatsapp",
                    channel_user_id="919800000002",
                    payload_json={
                        "turn_id": "t_fail",
                        "channel": "whatsapp",
                        "channel_user_id": "919800000002",
                        "items": [{"type": "text", "text": "jaan kari chahiye"}],
                    },
                    trace_id=generate_id("trc_"),
                    status="queued",
                )
            )
            await session.commit()

        await uc.claim_and_process_next()

        async with session_factory() as session:
            underage_user = (
                await session.execute(
                    select(UserAccountModel).where(
                        UserAccountModel.user_id == uid_underage
                    )
                )
            ).scalar_one()
            fail_profile = (
                await session.execute(
                    select(BirthProfileModel).where(
                        BirthProfileModel.profile_id == prf_fail
                    )
                )
            ).scalar_one()
            shadow_rows = (
                (await session.execute(select(ShadowTrialLogModel))).scalars().all()
            )

        assert underage_user.is_underage_blocked is True
        assert fail_profile.display_name == "Karan"
        assert shadow_rows == []
        underage_msgs = [
            m for m in gw.sent_messages if m.channel_user_id == "919800000001"
        ]
        assert underage_msgs
        assert "UNSAFE_UNDERAGE_REPLY" not in (underage_msgs[-1].text or "")
    finally:
        await engine.dispose()
