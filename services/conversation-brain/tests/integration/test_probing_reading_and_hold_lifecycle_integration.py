"""Postgres 18 integration tests for conversation-brain Task 3.2b (3.2b#15-#16)."""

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
)
from conversation_brain.adapters.db.models import (
    ChatMessageModel,
    ConversationStateModel,
    HoldSettlementOutboxModel,
    NotifiedReleasedHoldModel,
)
from conversation_brain.adapters.db.uow import SqlAlchemyBrainUnitOfWork
from conversation_brain.adapters.providers.fake_scripture_adapter import (
    FakeScriptureAdapter,
)
from conversation_brain.application.hold_settlement_outbox_use_case import (
    HoldSettlementOutboxUseCase,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.errors import OrdersPermanentError, OrdersTransientError
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    OutboxStatus,
    ProfileConfirmStatus,
    TurnStatus,
)
from conversation_brain.ports.clients import EntitlementCheckResult, ReserveHoldResult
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


async def _seed_db_user(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    stage: FlowStage = FlowStage.PROBING,
    has_received_free_overview: bool = False,
    pending_precautionary_json: dict[str, Any] | None = None,
    channel_user_id: str | None = None,
) -> tuple[str, str]:
    uid = generate_id("usr_")
    pid = generate_id("prf_")
    resolved_channel_user_id = channel_user_id or f"9198{uid[-8:]}"
    async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
        await uow.users.create(
            UserAccount(
                user_id=uid,
                channel="whatsapp",
                channel_user_id=resolved_channel_user_id,
                consent_status=ConsentStatus.ACCEPTED,
                active_profile_id=pid,
                reply_mode="text",
            )
        )
        await uow.profiles.create(
            BirthProfile(
                profile_id=pid,
                user_id=uid,
                relationship="self",
                display_name="Ananya Verma",
                birth_date=date(1992, 8, 15),
                birth_time=time(14, 30),
                time_accuracy="Exact",
                resolved_city="Jaipur",
                resolved_state="Rajasthan",
                latitude=26.9124,
                longitude=75.7873,
                kundli_id="knd_pg_1",
                chart_media_id="med_chart_pg_1",
                confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
            )
        )
        await uow.states.create(
            ConversationState(
                user_id=uid,
                stage=stage,
                has_received_free_overview=has_received_free_overview,
                pending_precautionary_json=pending_precautionary_json,
            )
        )
        await uow.memories.create(UserLongTermMemory(user_id=uid))
        await uow.commit()
    return uid, pid


async def _enqueue_db_turn(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    user_id: str,
    turn_id: str | None = None,
    text_body: str = "",
    interactive_reply: dict[str, Any] | None = None,
    now: datetime = FIXED_NOW,
    channel_user_id: str | None = None,
) -> str:
    tid = turn_id or generate_id("trn_")
    item: dict[str, Any] = {
        "item_type": "interactive" if interactive_reply else "text",
        "text": text_body,
    }
    if interactive_reply is not None:
        item["interactive_reply"] = interactive_reply
    async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
        resolved_channel_user_id = channel_user_id
        if resolved_channel_user_id is None:
            user = await uow.users.get_by_id(user_id)
            resolved_channel_user_id = (
                user.channel_user_id if user is not None else "919876543210"
            )
        await uow.turn_queue.insert_if_absent(
            TurnQueueItem(
                turn_id=tid,
                user_id=user_id,
                channel="whatsapp",
                channel_user_id=resolved_channel_user_id,
                payload_json={"items": [item]},
                trace_id=generate_id("trc_"),
                status=TurnStatus.QUEUED,
                created_at=now,
            )
        )
        await uow.commit()
    return tid


async def test_3_2b_15_pg_probing_overview_followup_and_paid_reading() -> None:
    """Case 3.2b#15: Full multi-turn lifecycle persisted across separate PG sessions."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:
        await _truncate_all(engine)
        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults={
                **DEFAULT_RUNTIME_CONFIG,
                "hold_heartbeat_interval_sec": 0.05,
                "max_free_probes": 2,
            },
        )
        await config_store.startup_seed()

        uid, _ = await _seed_db_user(session_factory, stage=FlowStage.PROBING)
        gateway = FakeMessagingGatewayClient()
        orders = FakeOrdersClient()
        astro = FakeAstrologyClient()
        llm = FakeLlmClient()
        scripture = FakeScriptureAdapter()

        llm.responses_by_task_type["free_reading"] = [
            {
                "status": "Success",
                "result_text": "Overview: Aapki kundli mein Guru shubh hain.",
            }
        ]
        llm.responses_by_task_type["context_empathy"] = [
            {
                "status": "Success",
                "result_json": {
                    "is_in_context_followup": True,
                    "detected_topic": "career",
                },
            },
            {
                "status": "Success",
                "result_json": {
                    "is_in_context_followup": False,
                    "detected_topic": "marriage",
                },
            },
        ]
        llm.responses_by_task_type["chat"] = [
            {
                "status": "Success",
                "result_text": "Guru ki dasha mein naya avsar milega.",
            }
        ]
        llm.responses_by_task_type["paid_reading"] = [
            {
                "status": "Success",
                "result_text": "Part 1: Shaadi ke yog.\n\nPart 2: Remedies.",
            },
            {"status": "Success", "result_text": "SAAR: 2027 shubh hai."},
        ]

        clock_ref = [FIXED_NOW]
        uc = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gateway,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=astro,
            orders_client=orders,
            media_client=FakeMediaClient(),
            scripture_port=scripture,
            clock=lambda: clock_ref[0],
        )

        # (1) 2 probing turns (0 hold during probe 1) -> initial_overview on probe 2
        await _enqueue_db_turn(
            session_factory,
            user_id=uid,
            text_body="Career ke baare mein",
            now=clock_ref[0],
        )
        await uc.claim_and_process_next()
        assert len(orders.reserve_hold_calls) == 0

        clock_ref[0] = FIXED_NOW + timedelta(hours=2)
        await _enqueue_db_turn(
            session_factory,
            user_id=uid,
            text_body="Promotion kab hoga?",
            now=clock_ref[0],
        )
        await uc.claim_and_process_next()

        async with session_factory() as s:
            st1 = (
                await s.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid
                    )
                )
            ).scalar_one()
            assert st1.has_received_free_overview is True
            assert st1.stage == FlowStage.POST_OVERVIEW.value
            assert st1.last_reading_cache_json is not None
            assert st1.fetched_chart_context_json is not None
            assert st1.fetched_chart_context_json.get("free_followups_used") == 0

        # (2) In-context follow-up (0 credits, free_followups_used increments to 1)
        clock_ref[0] = FIXED_NOW + timedelta(hours=3)
        await _enqueue_db_turn(
            session_factory,
            user_id=uid,
            text_body="Isme koi upay bhi hai?",
            now=clock_ref[0],
        )
        await uc.claim_and_process_next()

        async with session_factory() as s:
            st2 = (
                await s.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid
                    )
                )
            ).scalar_one()
            assert st2.fetched_chart_context_json is not None
            assert st2.fetched_chart_context_json["free_followups_used"] == 1

        # (3) New paid genre -> precautionary -> Confirm -> paid reading + SAAR
        orders.default_entitlement = EntitlementCheckResult(
            eligible=True,
            credits_required=1,
            available_credits=5,
            held_credits=0,
            shortfall_credits=0,
            resolved_action_type="deep_question",
        )
        clock_ref[0] = FIXED_NOW + timedelta(hours=4)
        await _enqueue_db_turn(
            session_factory,
            user_id=uid,
            text_body="Meri shaadi kab hogi?",
            now=clock_ref[0],
        )
        await uc.claim_and_process_next()

        async with session_factory() as s:
            st3 = (
                await s.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid
                    )
                )
            ).scalar_one()
            assert st3.stage == FlowStage.AWAITING_PRECAUTIONARY_CONFIRM.value
            assert st3.pending_precautionary_json is not None

        llm.delay_sec = 0.08
        clock_ref[0] = FIXED_NOW + timedelta(hours=4, minutes=1)
        await _enqueue_db_turn(
            session_factory,
            user_id=uid,
            text_body="Confirm",
            interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
            now=clock_ref[0],
        )
        await uc.claim_and_process_next()

        async with session_factory() as s:
            st4 = (
                await s.execute(
                    select(ConversationStateModel).where(
                        ConversationStateModel.user_id == uid
                    )
                )
            ).scalar_one()
            assert st4.pending_precautionary_json is None
            assert st4.active_hold_id is None
            assert st4.active_turn_is_paid is False
            assert st4.stage == FlowStage.POST_OVERVIEW.value
            assert st4.fetched_chart_context_json is not None
            assert st4.fetched_chart_context_json["free_followups_used"] == 0

            msgs = (
                (
                    await s.execute(
                        select(ChatMessageModel).where(ChatMessageModel.user_id == uid)
                    )
                )
                .scalars()
                .all()
            )
            assert len(msgs) >= 4
    finally:
        await engine.dispose()


async def test_3_2b_16_pg_part1_failures_outbox_and_suppress_delivery() -> None:
    """Case 3.2b#16: notified_released_holds, Window Closed, outbox & suppress."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:
        await _truncate_all(engine)
        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        await config_store.startup_seed()

        # (a) Part 1 Failed -> notified_released_holds persisted before release
        uid_a, pid_a = await _seed_db_user(
            session_factory,
            stage=FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
            has_received_free_overview=True,
            pending_precautionary_json={
                "action_type": "deep_question",
                "credits_required": 1,
                "profile_id": "placeholder",
                "question": "Career",
                "topic": "career",
            },
        )
        async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
            st = await uow.states.get(uid_a)
            assert st is not None and st.pending_precautionary_json is not None
            st.pending_precautionary_json["profile_id"] = pid_a
            await uow.states.save(st)
            await uow.commit()

        gateway_a = FakeMessagingGatewayClient()
        gateway_a.send_outcomes = ["Failed", "Accepted"]
        orders_a = FakeOrdersClient()
        orders_a.reserve_hold_outcomes = [
            ReserveHoldResult(status="Success", hold_id="hld_pg_fail", credits_held=1)
        ]
        llm_a = FakeLlmClient()
        llm_a.responses_by_task_type["paid_reading"] = [
            {"status": "Success", "result_text": "Part 1: Reading."},
            {"status": "Success", "result_text": "SAAR: Summary."},
        ]
        uc_a = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gateway_a,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm_a,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders_a,
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            clock=lambda: FIXED_NOW,
        )
        await _enqueue_db_turn(
            session_factory,
            user_id=uid_a,
            interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
        )
        await uc_a.claim_and_process_next()

        async with session_factory() as s:
            row_a = (
                await s.execute(
                    select(NotifiedReleasedHoldModel).where(
                        NotifiedReleasedHoldModel.hold_id == "hld_pg_fail"
                    )
                )
            ).scalar_one_or_none()
            assert row_a is not None

        # (b) Part 1 Window Closed -> release_hold with NO notified_released_holds
        uid_b, pid_b = await _seed_db_user(
            session_factory,
            stage=FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
            has_received_free_overview=True,
            pending_precautionary_json={
                "action_type": "deep_question",
                "credits_required": 1,
                "profile_id": "placeholder",
                "question": "Career",
                "topic": "career",
            },
        )
        async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
            st = await uow.states.get(uid_b)
            assert st is not None and st.pending_precautionary_json is not None
            st.pending_precautionary_json["profile_id"] = pid_b
            await uow.states.save(st)
            await uow.commit()

        gateway_b = FakeMessagingGatewayClient()
        gateway_b.send_outcomes = ["Window Closed"]
        orders_b = FakeOrdersClient()
        orders_b.reserve_hold_outcomes = [
            ReserveHoldResult(status="Success", hold_id="hld_pg_wc", credits_held=1)
        ]
        llm_b = FakeLlmClient()
        llm_b.responses_by_task_type["paid_reading"] = [
            {"status": "Success", "result_text": "Part 1: Reading."},
            {"status": "Success", "result_text": "SAAR: Summary."},
        ]
        uc_b = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gateway_b,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm_b,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders_b,
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            clock=lambda: FIXED_NOW,
        )
        await _enqueue_db_turn(
            session_factory,
            user_id=uid_b,
            interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
        )
        await uc_b.claim_and_process_next()

        async with session_factory() as s:
            row_b = (
                await s.execute(
                    select(NotifiedReleasedHoldModel).where(
                        NotifiedReleasedHoldModel.hold_id == "hld_pg_wc"
                    )
                )
            ).scalar_one_or_none()
            assert row_b is None
        assert any(
            c.action == "release" and c.hold_id == "hld_pg_wc" for c in orders_b.calls
        )

        # (c) Transient commit_hold 5xx -> outbox recovers to delivered;
        #     404 transitions to dead_letter
        uid_c, pid_c = await _seed_db_user(
            session_factory,
            stage=FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
            has_received_free_overview=True,
            pending_precautionary_json={
                "action_type": "deep_question",
                "credits_required": 1,
                "profile_id": "placeholder",
                "question": "Career",
                "topic": "career",
            },
        )
        async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
            st = await uow.states.get(uid_c)
            assert st is not None and st.pending_precautionary_json is not None
            st.pending_precautionary_json["profile_id"] = pid_c
            await uow.states.save(st)
            await uow.commit()

        orders_c = FakeOrdersClient()
        orders_c.reserve_hold_outcomes = [
            ReserveHoldResult(status="Success", hold_id="hld_pg_obx", credits_held=1)
        ]
        orders_c.set_outcomes(
            "hld_pg_obx",
            [
                OrdersTransientError("503 #1"),
                OrdersTransientError("503 #2"),
                OrdersTransientError("503 #3"),
                None,  # succeeds when outbox worker runs
            ],
        )
        llm_c = FakeLlmClient()
        llm_c.responses_by_task_type["paid_reading"] = [
            {"status": "Success", "result_text": "Part 1: Reading."},
            {"status": "Success", "result_text": "SAAR: Summary."},
        ]
        uc_c = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=FakeMessagingGatewayClient(),
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm_c,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders_c,
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            clock=lambda: FIXED_NOW,
        )
        await _enqueue_db_turn(
            session_factory,
            user_id=uid_c,
            turn_id="trn_pg_obx",
            interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
        )
        await uc_c.claim_and_process_next()

        outbox_uc = HoldSettlementOutboxUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            orders_client=orders_c,
            alert_sink=FakeAlertSink(),
            clock=lambda: FIXED_NOW + timedelta(seconds=10),
        )
        await outbox_uc.process_due_items()

        async with session_factory() as s:
            obx_row = (
                await s.execute(
                    select(HoldSettlementOutboxModel).where(
                        HoldSettlementOutboxModel.idempotency_key == "commit:trn_pg_obx"
                    )
                )
            ).scalar_one()
            assert obx_row.status == OutboxStatus.DELIVERED.value

        # Also verify 404 -> dead_letter in PG
        uid_c2, pid_c2 = await _seed_db_user(
            session_factory,
            stage=FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
            has_received_free_overview=True,
            pending_precautionary_json={
                "action_type": "deep_question",
                "credits_required": 1,
                "profile_id": "placeholder",
                "question": "Career",
                "topic": "career",
            },
        )
        async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
            st = await uow.states.get(uid_c2)
            assert st is not None and st.pending_precautionary_json is not None
            st.pending_precautionary_json["profile_id"] = pid_c2
            await uow.states.save(st)
            await uow.commit()

        orders_c2 = FakeOrdersClient()
        orders_c2.reserve_hold_outcomes = [
            ReserveHoldResult(status="Success", hold_id="hld_pg_404", credits_held=1)
        ]
        orders_c2.set_outcomes(
            "hld_pg_404",
            [
                OrdersTransientError("503 #1"),
                OrdersTransientError("503 #2"),
                OrdersTransientError("503 #3"),
                OrdersPermanentError("404", status_code=404),
            ],
        )
        llm_c2 = FakeLlmClient()
        llm_c2.responses_by_task_type["paid_reading"] = [
            {"status": "Success", "result_text": "Part 1: Reading."},
            {"status": "Success", "result_text": "SAAR: Summary."},
        ]
        uc_c2 = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=FakeMessagingGatewayClient(),
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm_c2,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders_c2,
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            clock=lambda: FIXED_NOW,
        )
        await _enqueue_db_turn(
            session_factory,
            user_id=uid_c2,
            turn_id="trn_pg_404",
            interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
        )
        await uc_c2.claim_and_process_next()

        outbox_uc2 = HoldSettlementOutboxUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            orders_client=orders_c2,
            alert_sink=FakeAlertSink(),
            clock=lambda: FIXED_NOW + timedelta(seconds=10),
        )
        await outbox_uc2.process_due_items()

        async with session_factory() as s:
            obx_404 = (
                await s.execute(
                    select(HoldSettlementOutboxModel).where(
                        HoldSettlementOutboxModel.idempotency_key == "commit:trn_pg_404"
                    )
                )
            ).scalar_one()
            assert obx_404.status == OutboxStatus.DEAD_LETTER.value

        # (d) Mid-reading suppress_delivery=True prevents delivery
        uid_d, pid_d = await _seed_db_user(
            session_factory,
            stage=FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
            has_received_free_overview=True,
            pending_precautionary_json={
                "action_type": "deep_question",
                "credits_required": 1,
                "profile_id": "placeholder",
                "question": "Career",
                "topic": "career",
            },
        )
        async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
            st = await uow.states.get(uid_d)
            assert st is not None and st.pending_precautionary_json is not None
            st.pending_precautionary_json["profile_id"] = pid_d
            await uow.states.save(st)
            await uow.commit()

        gateway_d = FakeMessagingGatewayClient()
        orders_d = FakeOrdersClient()
        llm_d = FakeLlmClient()

        async def _flip_suppress(call: dict[str, Any]) -> dict[str, Any]:
            async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
                st = await uow.states.get(uid_d)
                assert st is not None
                st.suppress_delivery = True
                await uow.states.save(st)
                await uow.commit()
            return {"status": "Success", "result_text": "Part 1: Must not deliver."}

        llm_d.response_handler = _flip_suppress
        uc_d = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gateway_d,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm_d,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders_d,
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            clock=lambda: FIXED_NOW,
        )
        await _enqueue_db_turn(
            session_factory,
            user_id=uid_d,
            interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
        )
        await uc_d.claim_and_process_next()

        assert len(gateway_d.sent_messages) == 0
        assert not any(c.action == "commit" for c in orders_d.calls)
    finally:
        await engine.dispose()
