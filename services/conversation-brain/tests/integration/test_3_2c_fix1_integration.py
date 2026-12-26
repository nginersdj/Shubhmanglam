"""Postgres 18 integration tests for Task 3.2c-fix1 (3.2c-fix1#03, #05, #06)."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, date, datetime, time, timedelta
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
    InMemoryConfigRepository,
)
from conversation_brain.adapters.db.models import (
    BirthProfileModel,
    ConversationStateModel,
    DelayedFlowJobModel,
    NotifiedReleasedHoldModel,
    TurnQueueItemModel,
    UserAccountModel,
    UserLongTermMemoryModel,
)
from conversation_brain.adapters.db.uow import SqlAlchemyBrainUnitOfWork
from conversation_brain.adapters.providers.fake_scripture_adapter import (
    FakeScriptureAdapter,
)
from conversation_brain.application.credits_released_use_case import (
    CreditsReleasedCommand,
    CreditsReleasedUseCase,
)
from conversation_brain.application.delayed_flow_use_case import DelayedFlowUseCase
from conversation_brain.application.payment_confirmed_use_case import (
    PaymentConfirmedCommand,
    PaymentConfirmedUseCase,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.errors import LlmError
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
)
from conversation_brain.ports.clients import EntitlementCheckResult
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


async def _seed_user_and_profile(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    channel_user_id: str = "919876543210",
    relationship: str = "self",
    stage: FlowStage = FlowStage.POST_OVERVIEW,
    pending_precautionary_json: dict[str, Any] | None = None,
    pending_payment_question: str | None = None,
) -> tuple[str, str]:
    uid = generate_id("usr_")
    pid = generate_id("prf_")
    async with session_factory() as session:
        session.add(
            UserAccountModel(
                user_id=uid,
                channel="whatsapp",
                channel_user_id=channel_user_id,
                consent_status=ConsentStatus.ACCEPTED.value,
                active_profile_id=pid,
                reply_mode="text",
            )
        )
        await session.flush()
        session.add(
            BirthProfileModel(
                profile_id=pid,
                user_id=uid,
                relationship=relationship,
                display_name="Priya Sharma",
                birth_date=date(1994, 4, 20),
                birth_time=time(9, 15),
                time_accuracy="Exact",
                resolved_city="Jaipur",
                resolved_state="Rajasthan",
                latitude=26.9124,
                longitude=75.7873,
                kundli_id="knd_int_1",
                chart_media_id="med_int_1",
                confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
            )
        )
        session.add(
            ConversationStateModel(
                user_id=uid,
                stage=stage.value,
                has_received_free_overview=True,
                pending_precautionary_json=pending_precautionary_json,
                pending_payment_question=pending_payment_question,
            )
        )
        session.add(UserLongTermMemoryModel(user_id=uid, facts_json=[]))
        await session.commit()
    return uid, pid


async def _enqueue_db_turn(
    session_factory: async_sessionmaker[AsyncSession],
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
                trace_id=generate_id("trc_"),
                payload_json={"items": [{"item_type": "text", "text": text_body}]},
                status="queued",
            )
        )
        await session.commit()
    return tid


async def test_3_2c_fix1_03_family_profile_reading_routes_through_orchestrator() -> (
    None
):
    """Case 3.2c-fix1#03: non-self family profile delivers reading & settles hold."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url)
    sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:
        await _truncate_all(engine)
        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine), defaults=DEFAULT_RUNTIME_CONFIG
        )

        # (a) Locked family profile -> profile_unlock_and_reading, commit, no orphan
        uid_a, pid_a = await _seed_user_and_profile(
            sf, relationship="spouse", stage=FlowStage.POST_OVERVIEW
        )
        orders_a = FakeOrdersClient()
        orders_a.default_entitlement = EntitlementCheckResult(
            eligible=True,
            credits_required=2,
            available_credits=5,
            held_credits=0,
            shortfall_credits=0,
            resolved_action_type="profile_unlock_and_reading",
            profile_already_unlocked=False,
        )
        gw_a = FakeMessagingGatewayClient()
        uc_a = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(sf),
            gateway_client=gw_a,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=FakeLlmClient(),
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders_a,
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            clock=lambda: FIXED_NOW,
        )
        await _enqueue_db_turn(
            sf, uid_a, "Inki shaadi aur career ke baare mein bataiye"
        )
        await uc_a.claim_and_process_next()
        # If precautionary prompt was sent, confirm it to execute reading
        async with sf() as session:
            st_a = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid_a
                    )
                )
            ).scalar_one()
        if st_a.stage == FlowStage.AWAITING_PRECAUTIONARY_CONFIRM.value:
            await _enqueue_db_turn(sf, uid_a, "confirm")
            await uc_a.claim_and_process_next()

        assert len(orders_a.reserve_hold_calls) == 1
        assert (
            orders_a.reserve_hold_calls[0]["action_type"]
            == "profile_unlock_and_reading"
        )
        assert any(c.action == "commit" for c in orders_a.calls)
        async with sf() as session:
            st_a_final = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid_a
                    )
                )
            ).scalar_one()
        assert st_a_final.active_hold_id is None
        assert pid_a is not None

        # (b) Already-unlocked family profile -> deep_question
        uid_b, _ = await _seed_user_and_profile(
            sf,
            channel_user_id="919876543211",
            relationship="spouse",
            stage=FlowStage.POST_OVERVIEW,
        )
        orders_b = FakeOrdersClient()
        orders_b.default_entitlement = EntitlementCheckResult(
            eligible=True,
            credits_required=1,
            available_credits=5,
            held_credits=0,
            shortfall_credits=0,
            resolved_action_type="deep_question",
            profile_already_unlocked=True,
        )
        gw_b = FakeMessagingGatewayClient()
        uc_b = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(sf),
            gateway_client=gw_b,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=FakeLlmClient(),
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders_b,
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            clock=lambda: FIXED_NOW,
        )
        await _enqueue_db_turn(sf, uid_b, "Inki naukri kab badlegi?")
        await uc_b.claim_and_process_next()
        async with sf() as session:
            st_b = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid_b
                    )
                )
            ).scalar_one()
        if st_b.stage == FlowStage.AWAITING_PRECAUTIONARY_CONFIRM.value:
            await _enqueue_db_turn(sf, uid_b, "confirm")
            await uc_b.claim_and_process_next()

        assert len(orders_b.reserve_hold_calls) == 1
        assert orders_b.reserve_hold_calls[0]["action_type"] == "deep_question"
        assert any(c.action == "commit" for c in orders_b.calls)
    finally:
        await engine.dispose()


async def test_3_2c_fix1_05_pg_post_payment_precautionary_gate() -> None:
    """Case 3.2c-fix1#05: DB persists pre_payment_confirmed=False until confirmed."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url)
    sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:
        await _truncate_all(engine)
        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine), defaults=DEFAULT_RUNTIME_CONFIG
        )
        uid, _ = await _seed_user_and_profile(
            sf,
            stage=FlowStage.POST_OVERVIEW,
            pending_payment_question="Meri shaadi kab hogi?",
        )
        gw = FakeMessagingGatewayClient()
        orders = FakeOrdersClient()
        orders.default_entitlement = EntitlementCheckResult(
            eligible=True,
            credits_required=1,
            available_credits=3,
            held_credits=0,
            shortfall_credits=0,
            resolved_action_type="deep_question",
        )
        pay_uc = PaymentConfirmedUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(sf),
            gateway_client=gw,
            config_store=config_store,
            clock=lambda: FIXED_NOW,
        )
        await pay_uc.execute(
            PaymentConfirmedCommand(
                event_id=generate_id("evt_"),
                order_id="ord_pay_1",
                user_id=uid,
                pack_id="pack_3_questions",
                credits_granted=3,
                new_available_balance=3,
                verification_source="automatic_gateway",
                amount_minor=9900,
                currency="INR",
                trace_id=generate_id("trc_"),
            )
        )
        async with sf() as session:
            job_row = (
                await session.execute(
                    select(DelayedFlowJobModel).where(
                        DelayedFlowJobModel.user_id == uid
                    )
                )
            ).scalar_one()
        assert job_row.payload_json.get("pre_payment_confirmed") is False

        pt_uc = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(sf),
            gateway_client=gw,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=FakeLlmClient(),
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders,
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            clock=lambda: FIXED_NOW + timedelta(seconds=120),
        )
        delayed_overrides = dict(DEFAULT_RUNTIME_CONFIG)
        delayed_overrides["paid_probe_enabled"] = False
        delayed_config_store = RuntimeConfigStore(
            InMemoryConfigRepository(delayed_overrides),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        delayed_uc = DelayedFlowUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(sf),
            gateway_client=gw,
            reading_orchestrator=pt_uc.reading_orchestrator,
            config_store=delayed_config_store,
            clock=lambda: FIXED_NOW + timedelta(seconds=120),
        )
        await delayed_uc.run_due_jobs()

        assert orders.reserve_hold_calls == []
        async with sf() as session:
            st = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid
                    )
                )
            ).scalar_one()
        assert st.stage == FlowStage.AWAITING_PRECAUTIONARY_CONFIRM.value
        assert st.active_hold_id is None

        # User confirms -> now hold is reserved & committed
        await _enqueue_db_turn(sf, uid, "confirm")
        await pt_uc.claim_and_process_next()
        assert len(orders.reserve_hold_calls) == 1
        assert any(c.action == "commit" for c in orders.calls)
    finally:
        await engine.dispose()


async def test_3_2c_fix1_06_in_turn_apology_releases_suppress_duplicate_callback() -> (
    None
):
    """Case 3.2c-fix1#06: apology release paths record notified_released_holds."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url)
    sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:
        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine), defaults=DEFAULT_RUNTIME_CONFIG
        )

        # (a) _release_and_apologize (LLM error during reading generation)
        await _truncate_all(engine)
        uid_a, pid_a = await _seed_user_and_profile(
            sf,
            stage=FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
            pending_precautionary_json={
                "action_type": "deep_question",
                "credits_required": 1,
                "profile_id": "placeholder",
                "question": "Meri naukri kab milegi?",
                "topic": "career",
            },
        )
        async with sf() as session:
            st_a = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid_a
                    )
                )
            ).scalar_one()
            st_a.pending_precautionary_json = {
                "action_type": "deep_question",
                "credits_required": 1,
                "profile_id": pid_a,
                "question": "Meri naukri kab milegi?",
                "topic": "career",
            }
            await session.commit()

        llm_err = FakeLlmClient(fail_with=LlmError("LLM unavailable", status_code=503))
        orders_a = FakeOrdersClient()
        gw_a = FakeMessagingGatewayClient()
        pt_a = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(sf),
            gateway_client=gw_a,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm_err,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders_a,
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            clock=lambda: FIXED_NOW,
        )
        await _enqueue_db_turn(sf, uid_a, "confirm")
        await pt_a.claim_and_process_next()

        rel_a = [c for c in orders_a.calls if c.action == "release"]
        assert len(rel_a) == 1
        hold_a = rel_a[0].hold_id
        msgs_before_cb_a = len(gw_a.sent_messages)

        async with sf() as session:
            notified_a = (
                await session.execute(
                    select(NotifiedReleasedHoldModel).where(
                        NotifiedReleasedHoldModel.hold_id == hold_a
                    )
                )
            ).scalar_one_or_none()
        assert notified_a is not None

        cb_a = CreditsReleasedUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(sf),
            gateway_client=gw_a,
        )
        res_a = await cb_a.execute(
            CreditsReleasedCommand(
                event_id=generate_id("evt_"),
                hold_id=hold_a,
                user_id=uid_a,
                credits_released=1,
                new_available_balance=5,
                release_reason="caller_release",
                trace_id=generate_id("trc_"),
            )
        )
        assert res_a == "suppressed_duplicate"
        assert len(gw_a.sent_messages) == msgs_before_cb_a

        # (b) LLM refusal path
        await _truncate_all(engine)
        uid_b, pid_b = await _seed_user_and_profile(
            sf, stage=FlowStage.AWAITING_PRECAUTIONARY_CONFIRM
        )
        async with sf() as session:
            st_b = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid_b
                    )
                )
            ).scalar_one()
            st_b.pending_precautionary_json = {
                "action_type": "deep_question",
                "credits_required": 1,
                "profile_id": pid_b,
                "question": "Meri naukri kab milegi?",
                "topic": "career",
            }
            await session.commit()

        llm_refusal = FakeLlmClient(
            fail_with=LlmError(
                "Model refused",
                status_code=422,
                domain_status="Refused",
            )
        )
        orders_b = FakeOrdersClient()
        gw_b = FakeMessagingGatewayClient()
        pt_b = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(sf),
            gateway_client=gw_b,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm_refusal,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders_b,
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            clock=lambda: FIXED_NOW,
        )
        await _enqueue_db_turn(sf, uid_b, "confirm")
        await pt_b.claim_and_process_next()

        rel_b = [c for c in orders_b.calls if c.action == "release"]
        assert len(rel_b) == 1
        hold_b = rel_b[0].hold_id
        msgs_before_cb_b = len(gw_b.sent_messages)

        async with sf() as session:
            notified_b = (
                await session.execute(
                    select(NotifiedReleasedHoldModel).where(
                        NotifiedReleasedHoldModel.hold_id == hold_b
                    )
                )
            ).scalar_one_or_none()
        assert notified_b is not None

        cb_b = CreditsReleasedUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(sf),
            gateway_client=gw_b,
        )
        res_b = await cb_b.execute(
            CreditsReleasedCommand(
                event_id=generate_id("evt_"),
                hold_id=hold_b,
                user_id=uid_b,
                credits_released=1,
                new_available_balance=5,
                release_reason="caller_release",
                trace_id=generate_id("trc_"),
            )
        )
        assert res_b == "suppressed_duplicate"
        assert len(gw_b.sent_messages) == msgs_before_cb_b

        # (c) Heartbeat 15m ceiling abort path
        await _truncate_all(engine)
        uid_c, pid_c = await _seed_user_and_profile(
            sf, stage=FlowStage.AWAITING_PRECAUTIONARY_CONFIRM
        )
        async with sf() as session:
            st_c = (
                await session.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid_c
                    )
                )
            ).scalar_one()
            st_c.pending_precautionary_json = {
                "action_type": "deep_question",
                "credits_required": 1,
                "profile_id": pid_c,
                "question": "Meri naukri kab milegi?",
                "topic": "career",
            }
            await session.commit()

        ceiling_overrides = dict(DEFAULT_RUNTIME_CONFIG)
        ceiling_overrides["hold_heartbeat_interval_sec"] = 0
        ceiling_overrides["hold_max_ceiling_sec"] = 0
        ceiling_config_store = RuntimeConfigStore(
            InMemoryConfigRepository(ceiling_overrides),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        orders_c = FakeOrdersClient()
        gw_c = FakeMessagingGatewayClient()
        llm_c = FakeLlmClient()
        llm_c.delay_sec = 0.05
        pt_c = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(sf),
            gateway_client=gw_c,
            alert_sink=FakeAlertSink(),
            config_store=ceiling_config_store,
            llm_client=llm_c,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders_c,
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            clock=lambda: FIXED_NOW,
        )
        await _enqueue_db_turn(sf, uid_c, "confirm")
        await pt_c.claim_and_process_next()

        rel_c = [c for c in orders_c.calls if c.action == "release"]
        assert len(rel_c) == 1
        hold_c = rel_c[0].hold_id
        msgs_before_cb_c = len(gw_c.sent_messages)
        async with sf() as session:
            notified_c = (
                await session.execute(
                    select(NotifiedReleasedHoldModel).where(
                        NotifiedReleasedHoldModel.hold_id == hold_c
                    )
                )
            ).scalar_one_or_none()
        assert notified_c is not None
        cb_c = CreditsReleasedUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(sf),
            gateway_client=gw_c,
        )
        res_c = await cb_c.execute(
            CreditsReleasedCommand(
                event_id=generate_id("evt_"),
                hold_id=hold_c,
                user_id=uid_c,
                credits_released=1,
                new_available_balance=5,
                release_reason="caller_release",
                trace_id=generate_id("trc_"),
            )
        )
        assert res_c == "suppressed_duplicate"
        assert len(gw_c.sent_messages) == msgs_before_cb_c
    finally:
        await engine.dispose()
