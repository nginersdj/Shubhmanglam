"""Postgres 18 integration tests for Task 3.2c-fix2 (3.2c-fix2#12, #13)."""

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
from conversation_brain.domain.errors import OrdersPermanentError
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
)
from conversation_brain.ports.clients import (
    EntitlementCheckResult,
    ReserveHoldResult,
)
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


async def _enqueue_db_turn(
    session_factory: async_sessionmaker[AsyncSession],
    user_id: str,
    text_body: str,
    *,
    interactive_reply: dict[str, Any] | None = None,
) -> str:
    tid = generate_id("trn_")
    item: dict[str, Any] = {
        "item_type": "interactive" if interactive_reply else "text",
        "text": text_body,
    }
    if interactive_reply is not None:
        item["interactive_reply"] = interactive_reply
    async with session_factory() as session:
        session.add(
            TurnQueueItemModel(
                turn_id=tid,
                user_id=user_id,
                channel="whatsapp",
                channel_user_id="919876543210",
                trace_id=generate_id("trc_"),
                payload_json={"items": [item]},
                status="queued",
            )
        )
        await session.commit()
    return tid


def _find_button_id(
    gateway: FakeMessagingGatewayClient, *, contains: str
) -> str | None:
    for msg in reversed(gateway.sent_messages):
        if msg.interactive and isinstance(msg.interactive.get("buttons"), list):
            for btn in msg.interactive["buttons"]:
                btn_id = str(btn.get("id", ""))
                if contains in btn_id.lower():
                    return btn_id
    return None


class _StrictUnlockOrdersClient(FakeOrdersClient):
    """Mirrors orders-payments hold_use_case.py:291-300 HTTP 400 rule."""

    def __init__(self, *, unlocked_profile_ids: set[str]) -> None:
        super().__init__()
        self.unlocked_profile_ids = unlocked_profile_ids

    async def reserve_hold(
        self,
        *,
        user_id: str,
        action_type: str,
        idempotency_key: str,
        profile_id: str | None = None,
        turn_id: str | None = None,
        trace_id: str | None = None,
    ) -> ReserveHoldResult:
        if (
            action_type == "profile_unlock_and_reading"
            and profile_id is not None
            and profile_id in self.unlocked_profile_ids
        ):
            self.reserve_hold_calls.append(
                {
                    "user_id": user_id,
                    "action_type": action_type,
                    "idempotency_key": idempotency_key,
                    "profile_id": profile_id,
                    "turn_id": turn_id,
                    "trace_id": trace_id,
                }
            )
            raise OrdersPermanentError(
                f"Profile {profile_id} is already unlocked; use deep_question instead",
                status_code=400,
                domain_status="Invalid Input",
            )
        return await super().reserve_hold(
            user_id=user_id,
            action_type=action_type,
            idempotency_key=idempotency_key,
            profile_id=profile_id,
            turn_id=turn_id,
            trace_id=trace_id,
        )


async def test_3_2c_fix2_12_new_family_profile_full_flow_through_probing() -> None:
    """Case 3.2c-fix2#12: self -> daughter -> birth confirm (PROBING) -> unlock."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        await _truncate_all(engine)
        uid = generate_id("usr_")
        self_pid = generate_id("prf_")
        async with session_factory() as session:
            session.add(
                UserAccountModel(
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id="919876543210",
                    consent_status=ConsentStatus.ACCEPTED.value,
                    active_profile_id=self_pid,
                    reply_mode="text",
                )
            )
            await session.flush()
            session.add(
                BirthProfileModel(
                    profile_id=self_pid,
                    user_id=uid,
                    relationship="self",
                    display_name="Aarav Sharma",
                    birth_date=date(1985, 3, 10),
                    birth_time=time(7, 30),
                    time_accuracy="Exact",
                    resolved_city="Jaipur",
                    resolved_state="Rajasthan",
                    latitude=26.9124,
                    longitude=75.7873,
                    kundli_id="knd_self_1",
                    chart_media_id="med_self_1",
                    confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
                )
            )
            session.add(
                ConversationStateModel(
                    user_id=uid,
                    stage=FlowStage.POST_OVERVIEW.value,
                    has_received_free_overview=True,
                )
            )
            session.add(UserLongTermMemoryModel(user_id=uid, facts_json=[]))
            await session.commit()

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        gateway = FakeMessagingGatewayClient()
        orders = FakeOrdersClient()
        orders.default_entitlement = EntitlementCheckResult(
            eligible=True,
            credits_required=2,
            available_credits=5,
            held_credits=0,
            shortfall_credits=0,
            resolved_action_type="profile_unlock_and_reading",
            profile_already_unlocked=False,
        )
        llm = FakeLlmClient()
        llm.responses_by_task_type["paid_reading"] = [
            {
                "status": "Success",
                "result_text": "1. Daughter snapshot\n2. Education\n3. Guidance",
            }
        ]
        uc = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gateway,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders,
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            clock=lambda: FIXED_NOW,
        )

        # Turn 1: User asks about daughter with birth details
        await _enqueue_db_turn(
            session_factory,
            uid,
            "Meri beti ke baare mein jaanna hai, DOB 12-05-2005, 10:15 AM, Jaipur",
        )
        await uc.claim_and_process_next()

        # Turn 2: User confirms read-back (naturally lands in FlowStage.PROBING)
        rb_confirm_id = _find_button_id(gateway, contains="confirm")
        await _enqueue_db_turn(
            session_factory,
            uid,
            "Confirm" if rb_confirm_id else "Haan sahi hai",
            interactive_reply=(
                {"id": rb_confirm_id, "title": "Confirm"} if rb_confirm_id else None
            ),
        )
        await uc.claim_and_process_next()

        async with session_factory() as session:
            state_after_confirm = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid
                    )
                )
            ).scalar_one()
            assert state_after_confirm.stage == FlowStage.PROBING.value

        # Turn 4: Detailed/hurried probing turn triggers stop -> precautionary (0 hold)
        await _enqueue_db_turn(
            session_factory,
            uid,
            (
                "Jaldi batao please, beti ki padhai aur career ke baare mein "
                "bahut chinta ho rahi hai, poori detail mein turant batao"
            ),
        )
        await uc.claim_and_process_next()

        assert orders.reserve_hold_calls == []
        async with session_factory() as session:
            state_after_probe = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid
                    )
                )
            ).scalar_one()
            assert (
                state_after_probe.stage
                == FlowStage.AWAITING_PRECAUTIONARY_CONFIRM.value
            )
            assert state_after_probe.pending_precautionary_json is not None
            assert (
                state_after_probe.pending_precautionary_json["action_type"]
                == "profile_unlock_and_reading"
            )
            assert state_after_probe.pending_precautionary_json["credits_required"] == 2

        # Turn 5: Confirm precautionary -> reserves profile_unlock_and_reading & commits
        prec_confirm_id = _find_button_id(gateway, contains="confirm")
        assert prec_confirm_id is not None
        await _enqueue_db_turn(
            session_factory,
            uid,
            "Confirm",
            interactive_reply={"id": prec_confirm_id, "title": "Confirm"},
        )
        await uc.claim_and_process_next()

        assert len(orders.reserve_hold_calls) == 1
        assert (
            orders.reserve_hold_calls[0]["action_type"] == "profile_unlock_and_reading"
        )
        assert any(c.action == "commit" for c in orders.calls)
        async with session_factory() as session:
            final_state = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid
                    )
                )
            ).scalar_one()
            assert final_state.stage == FlowStage.POST_OVERVIEW.value
            assert final_state.pending_precautionary_json is None
    finally:
        await engine.dispose()


async def test_3_2c_fix2_13_post_payment_confirmed_unlocked_spouse_integration() -> (
    None
):
    """Case 3.2c-fix2#13: Postgres + strict unlock contract for spouse profile."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        await _truncate_all(engine)
        uid = generate_id("usr_")
        spouse_pid = generate_id("prf_")
        async with session_factory() as session:
            session.add(
                UserAccountModel(
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id="919876543210",
                    consent_status=ConsentStatus.ACCEPTED.value,
                    active_profile_id=spouse_pid,
                    reply_mode="text",
                )
            )
            await session.flush()
            session.add(
                BirthProfileModel(
                    profile_id=spouse_pid,
                    user_id=uid,
                    relationship="spouse",
                    display_name="Priya Sharma",
                    birth_date=date(1994, 4, 20),
                    birth_time=time(9, 15),
                    time_accuracy="Exact",
                    resolved_city="Jaipur",
                    resolved_state="Rajasthan",
                    latitude=26.9124,
                    longitude=75.7873,
                    kundli_id="knd_spouse_1",
                    chart_media_id="med_spouse_1",
                    confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
                )
            )
            session.add(
                ConversationStateModel(
                    user_id=uid,
                    stage=FlowStage.POST_OVERVIEW.value,
                    has_received_free_overview=True,
                )
            )
            session.add(UserLongTermMemoryModel(user_id=uid, facts_json=[]))
            await session.commit()

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        gateway = FakeMessagingGatewayClient()
        orders = _StrictUnlockOrdersClient(unlocked_profile_ids={spouse_pid})
        orders.default_entitlement = EntitlementCheckResult(
            eligible=True,
            credits_required=1,
            available_credits=5,
            held_credits=0,
            shortfall_credits=0,
            resolved_action_type="deep_question",
            profile_already_unlocked=True,
        )
        llm = FakeLlmClient()
        llm.responses_by_task_type["paid_reading"] = [
            {
                "status": "Success",
                "result_text": "1. Career timing\n2. Guidance",
            }
        ]
        uc = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gateway,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders,
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            clock=lambda: FIXED_NOW,
        )

        await uc.reading_orchestrator.start_post_payment_reading(
            user_id=uid,
            question="Priya ke career mein promotion kab hoga?",
            job_id=generate_id("djob_"),
            pre_payment_confirmed=True,
        )

        assert len(orders.entitlement_calls) == 1
        assert orders.entitlement_calls[0]["profile_id"] == spouse_pid
        assert len(orders.reserve_hold_calls) == 1
        assert orders.reserve_hold_calls[0]["action_type"] == "deep_question"
        assert orders.reserve_hold_calls[0]["profile_id"] == spouse_pid
        assert any(c.action == "commit" for c in orders.calls)
    finally:
        await engine.dispose()
