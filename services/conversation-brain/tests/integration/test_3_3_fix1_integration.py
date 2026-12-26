"""Integration tests for Task 3.3-fix1 (P8 verification fixes) against db_brain.

Covers cases 3.3-fix1#05, 3.3-fix1#07, 3.3-fix1#08, 3.3-fix1#09,
3.3-fix1#10, 3.3-fix1#12, and 3.3-fix1#15.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from datetime import UTC, date, datetime, timedelta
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
    ShadowTrialLogModel,
    UserAccountModel,
    UserLongTermMemoryModel,
)
from conversation_brain.adapters.db.uow import SqlAlchemyBrainUnitOfWork
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import ConsentStatus, FlowStage, TurnStatus
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import PostgresConfigRepository, RuntimeConfigStore
from shared.ids import generate_id
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def _test_db_url() -> str:
    return os.environ["BRAIN_TEST_DATABASE_URL"]


def _rand_phone() -> str:
    return "91" + str(int(uuid.uuid4().hex[:10], 16))[-10:].zfill(10)


async def _run_migrations(db_url: str) -> None:
    env = dict(os.environ)
    env["DATABASE_URL"] = db_url
    service_dir = Path(__file__).resolve().parents[2]
    proc = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(service_dir),
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"alembic upgrade failed: {proc.stderr}"


async def _enqueue_text_turn(
    uow_factory: Any,
    *,
    user_id: str,
    phone: str,
    text: str,
) -> str:
    tid = generate_id("trn_")
    async with uow_factory() as uow:
        await uow.turn_queue.insert_if_absent(
            TurnQueueItem(
                turn_id=tid,
                user_id=user_id,
                channel="whatsapp",
                channel_user_id=phone,
                payload_json={
                    "turn_id": tid,
                    "channel": "whatsapp",
                    "channel_user_id": phone,
                    "items": [{"type": "text", "text": text}],
                },
                trace_id=generate_id("trc_"),
                status=TurnStatus.QUEUED,
            )
        )
        await uow.commit()
    return tid


async def test_3_3_fix1_05_conv_v2_persists_all_verified_birth_fields() -> None:
    """Case 3.3-fix1#05: creates self profile if absent & saves all 6 birth fields."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    async_sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:

        def uow_factory() -> SqlAlchemyBrainUnitOfWork:
            return SqlAlchemyBrainUnitOfWork(async_sf)

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        await config_store.startup_seed()
        await config_store.set("agent_trial_mode", "off", updated_by="test")

        uid = generate_id("usr_")
        phone = _rand_phone()
        async with uow_factory() as uow:
            await uow.users.create(
                UserAccount(
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id=phone,
                    consent_status=ConsentStatus.ACCEPTED,
                    flow_override="conv_v2",
                    reply_mode="text",
                    active_profile_id=None,
                )
            )
            await uow.states.create(
                ConversationState(
                    user_id=uid,
                    active_flow="conv_v2",
                    stage=FlowStage.BIRTH_COLLECTION,
                    has_received_free_overview=False,
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid))
            await uow.commit()

        user_msg = "Mera naam Kiran, self, birth 1994-06-15, time 08:30 exact, Jaipur"
        await _enqueue_text_turn(uow_factory, user_id=uid, phone=phone, text=user_msg)

        llm = FakeLlmClient()
        llm.responses_by_task_type["live_agent"] = [
            {
                "status": "Success",
                "result_json": {
                    "reply_text": "Dhanyavaad Kiran ji, main details note kar li.",
                    "extracted": {
                        "display_name": "Kiran",
                        "birth_date": "1994-06-15",
                        "birth_time": "08:30",
                        "raw_birthplace": "Jaipur",
                        "relationship": "self",
                        "time_accuracy": "exact",
                    },
                    "live_sheet": {"name": "Kiran"},
                },
            }
        ]
        uc = ProcessTurnUseCase(
            uow_factory=uow_factory,
            gateway_client=FakeMessagingGatewayClient(),
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=FakeOrdersClient(),
            media_client=FakeMediaClient(),
        )

        await uc.claim_and_process_next()

        async with async_sf() as session:
            user_row = await session.get(UserAccountModel, uid)
            assert user_row is not None
            assert user_row.active_profile_id is not None
            prof = await session.get(BirthProfileModel, user_row.active_profile_id)
            assert prof is not None
            assert prof.display_name == "Kiran"
            assert prof.birth_date == date(1994, 6, 15)
            assert prof.birth_time is not None
            assert prof.birth_time.hour == 8 and prof.birth_time.minute == 30
            assert prof.raw_birthplace == "Jaipur"
            assert prof.relationship == "self"
            assert prof.time_accuracy == "exact"
    finally:
        await engine.dispose()


async def test_3_3_fix1_07_legacy_turn_runs_evaluate_legacy_prechecks() -> None:
    """Case 3.3-fix1#07: legacy incomplete-year input triggers pre-check reply."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    async_sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:

        def uow_factory() -> SqlAlchemyBrainUnitOfWork:
            return SqlAlchemyBrainUnitOfWork(async_sf)

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        await config_store.startup_seed()
        await config_store.set("agent_trial_mode", "off", updated_by="test")

        uid = generate_id("usr_")
        phone = _rand_phone()
        async with uow_factory() as uow:
            await uow.users.create(
                UserAccount(
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id=phone,
                    consent_status=ConsentStatus.ACCEPTED,
                    flow_override="legacy",
                    reply_mode="text",
                )
            )
            await uow.states.create(
                ConversationState(
                    user_id=uid,
                    active_flow="legacy",
                    stage=FlowStage.BIRTH_COLLECTION,
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid))
            await uow.commit()

        await _enqueue_text_turn(
            uow_factory, user_id=uid, phone=phone, text="Mera DOB 12/05/199 hai"
        )
        gw = FakeMessagingGatewayClient()
        uc = ProcessTurnUseCase(
            uow_factory=uow_factory,
            gateway_client=gw,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=FakeLlmClient(),
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=FakeOrdersClient(),
            media_client=FakeMediaClient(),
        )
        await uc.claim_and_process_next()

        assert gw.sent_messages
        reply = (gw.sent_messages[-1].text or "").lower()
        assert "4 digit" in reply or "adhoora" in reply
    finally:
        await engine.dispose()


async def test_3_3_fix1_08_mind_pass_empathy_facts_and_confirmed_anger_ack() -> None:
    """Case 3.3-fix1#08: empathy prefix, extracted facts persisted, angry ack."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    async_sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:

        def uow_factory() -> SqlAlchemyBrainUnitOfWork:
            return SqlAlchemyBrainUnitOfWork(async_sf)

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        await config_store.startup_seed()
        await config_store.set("agent_trial_mode", "off", updated_by="test")

        # (a) worried non-side-talk turn in BIRTH_COLLECTION + (b) fact extraction
        uid = generate_id("usr_")
        phone = _rand_phone()
        async with uow_factory() as uow:
            await uow.users.create(
                UserAccount(
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id=phone,
                    consent_status=ConsentStatus.ACCEPTED,
                    flow_override="legacy",
                    reply_mode="text",
                )
            )
            await uow.states.create(
                ConversationState(
                    user_id=uid,
                    active_flow="legacy",
                    stage=FlowStage.BIRTH_COLLECTION,
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid, facts_json=[]))
            await uow.commit()

        await _enqueue_text_turn(
            uow_factory,
            user_id=uid,
            phone=phone,
            text=(
                "Main bahut pareshaan hoon, mera naam Deepak hai aur main engineer hoon"
            ),
        )
        gw = FakeMessagingGatewayClient()
        alerts = FakeAlertSink()
        uc = ProcessTurnUseCase(
            uow_factory=uow_factory,
            gateway_client=gw,
            alert_sink=alerts,
            config_store=config_store,
            llm_client=FakeLlmClient(),
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=FakeOrdersClient(),
            media_client=FakeMediaClient(),
        )
        await uc.claim_and_process_next()
        reply_a = (gw.sent_messages[-1].text or "").lower()
        assert "chinta" in reply_a or "samajh sakta" in reply_a

        async with async_sf() as session:
            mem = await session.get(UserLongTermMemoryModel, uid)
            assert mem is not None
            assert len(mem.facts_json) >= 1

        # (c) angry user turn when profile_is_confirmed=True
        uid2 = generate_id("usr_")
        pid2 = generate_id("prf_")
        phone2 = _rand_phone()
        async with uow_factory() as uow:
            await uow.users.create(
                UserAccount(
                    user_id=uid2,
                    channel="whatsapp",
                    channel_user_id=phone2,
                    consent_status=ConsentStatus.ACCEPTED,
                    flow_override="legacy",
                    reply_mode="text",
                    active_profile_id=pid2,
                )
            )
            await uow.profiles.create(
                BirthProfile(
                    profile_id=pid2,
                    user_id=uid2,
                    relationship="self",
                    display_name="Suman",
                    birth_date=date(1990, 1, 1),
                    confirmation_status="confirmed",
                )
            )
            await uow.states.create(
                ConversationState(
                    user_id=uid2,
                    active_flow="legacy",
                    stage=FlowStage.POST_OVERVIEW,
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid2))
            await uow.commit()

        await _enqueue_text_turn(
            uow_factory,
            user_id=uid2,
            phone=phone2,
            text="Mujhe bahut gussa aa raha hai, team se connect karo!",
        )
        await uc.claim_and_process_next()
        reply_c = (gw.sent_messages[-1].text or "").lower()
        assert "maaf" in reply_c or "team" in reply_c or "shanti" in reply_c
    finally:
        await engine.dispose()


async def test_3_3_fix1_09_shadow_runner_executes_outside_uow_transaction() -> None:
    """Case 3.3-fix1#09: no DB UoW is open while ShadowTrialRunner awaits LLM."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    async_sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:
        open_uows = 0
        uow_open_during_shadow_llm: list[bool] = []

        class SpyUoW(SqlAlchemyBrainUnitOfWork):
            async def __aenter__(self) -> SqlAlchemyBrainUnitOfWork:
                nonlocal open_uows
                open_uows += 1
                return await super().__aenter__()

            async def __aexit__(self, *args: Any) -> None:
                nonlocal open_uows
                try:
                    await super().__aexit__(*args)
                finally:
                    open_uows -= 1

        def uow_factory() -> SpyUoW:
            return SpyUoW(async_sf)

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        await config_store.startup_seed()
        await config_store.set("agent_trial_mode", "shadow", updated_by="test")

        uid = generate_id("usr_")
        phone = _rand_phone()
        async with uow_factory() as uow:
            await uow.users.create(
                UserAccount(
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id=phone,
                    consent_status=ConsentStatus.ACCEPTED,
                    flow_override="legacy",
                    reply_mode="text",
                )
            )
            await uow.states.create(
                ConversationState(
                    user_id=uid,
                    active_flow="legacy",
                    stage=FlowStage.BIRTH_COLLECTION,
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid))
            await uow.commit()

        await _enqueue_text_turn(
            uow_factory, user_id=uid, phone=phone, text="Namaste Pandit ji"
        )

        llm = FakeLlmClient()

        def _spy_handler(call: dict[str, Any]) -> dict[str, Any]:
            if call["task_type"] == "live_agent":
                uow_open_during_shadow_llm.append(open_uows > 0)
                return {
                    "status": "Success",
                    "estimated_cost_usd_micros": 900,
                    "result_json": {
                        "reply_text": "Shadow reply outside UoW",
                        "actions": [],
                        "reasoning_summary": "spy",
                    },
                }
            return {
                "status": "Success",
                "result_json": {"passed": True, "flags": []},
            }

        llm.response_handler = _spy_handler
        uc = ProcessTurnUseCase(
            uow_factory=uow_factory,
            gateway_client=FakeMessagingGatewayClient(),
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=FakeOrdersClient(),
            media_client=FakeMediaClient(),
        )
        await uc.claim_and_process_next()

        assert uow_open_during_shadow_llm == [False]
        async with async_sf() as session:
            rows = (
                (
                    await session.execute(
                        select(ShadowTrialLogModel).where(
                            ShadowTrialLogModel.user_id == uid
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(rows) == 1
    finally:
        await engine.dispose()


async def test_3_3_fix1_10_shadow_skipped_on_probing_and_conv_v2() -> None:
    """Case 3.3-fix1#10: PROBING does not call shadow; conv_v2 skips double call."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    async_sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:

        def uow_factory() -> SqlAlchemyBrainUnitOfWork:
            return SqlAlchemyBrainUnitOfWork(async_sf)

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        await config_store.startup_seed()
        await config_store.set("agent_trial_mode", "shadow", updated_by="test")

        # (a) PROBING turn
        uid_probe = generate_id("usr_")
        pid_probe = generate_id("prf_")
        phone_probe = _rand_phone()
        async with uow_factory() as uow:
            await uow.users.create(
                UserAccount(
                    user_id=uid_probe,
                    channel="whatsapp",
                    channel_user_id=phone_probe,
                    consent_status=ConsentStatus.ACCEPTED,
                    flow_override="legacy",
                    reply_mode="text",
                    active_profile_id=pid_probe,
                )
            )
            await uow.profiles.create(
                BirthProfile(
                    profile_id=pid_probe,
                    user_id=uid_probe,
                    relationship="self",
                    display_name="Anita",
                    birth_date=date(1993, 2, 14),
                    confirmation_status="confirmed",
                )
            )
            await uow.states.create(
                ConversationState(
                    user_id=uid_probe,
                    active_flow="legacy",
                    stage=FlowStage.PROBING,
                    has_received_free_overview=True,
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid_probe))
            await uow.commit()

        await _enqueue_text_turn(
            uow_factory,
            user_id=uid_probe,
            phone=phone_probe,
            text="Career ke baare mein poochna hai",
        )
        llm_probe = FakeLlmClient()
        uc_probe = ProcessTurnUseCase(
            uow_factory=uow_factory,
            gateway_client=FakeMessagingGatewayClient(),
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm_probe,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=FakeOrdersClient(),
            media_client=FakeMediaClient(),
        )
        await uc_probe.claim_and_process_next()
        assert not any(c["task_type"] == "live_agent" for c in llm_probe.calls)

        # (b) conv_v2 turn
        uid_v2 = generate_id("usr_")
        phone_v2 = _rand_phone()
        async with uow_factory() as uow:
            await uow.users.create(
                UserAccount(
                    user_id=uid_v2,
                    channel="whatsapp",
                    channel_user_id=phone_v2,
                    consent_status=ConsentStatus.ACCEPTED,
                    flow_override="conv_v2",
                    reply_mode="text",
                )
            )
            await uow.states.create(
                ConversationState(
                    user_id=uid_v2,
                    active_flow="conv_v2",
                    stage=FlowStage.BIRTH_COLLECTION,
                    has_received_free_overview=False,
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid_v2))
            await uow.commit()

        await _enqueue_text_turn(
            uow_factory, user_id=uid_v2, phone=phone_v2, text="Mera naam Pooja hai"
        )
        llm_v2 = FakeLlmClient()
        llm_v2.responses_by_task_type["live_agent"] = [
            {
                "status": "Success",
                "result_json": {
                    "reply_text": "Namaste Pooja ji!",
                    "extracted": {"display_name": "Pooja"},
                    "live_sheet": {"name": "Pooja"},
                },
            }
        ]
        uc_v2 = ProcessTurnUseCase(
            uow_factory=uow_factory,
            gateway_client=FakeMessagingGatewayClient(),
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm_v2,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=FakeOrdersClient(),
            media_client=FakeMediaClient(),
        )
        await uc_v2.claim_and_process_next()
        live_agent_calls = [c for c in llm_v2.calls if c["task_type"] == "live_agent"]
        assert len(live_agent_calls) == 1
    finally:
        await engine.dispose()


async def test_3_3_fix1_12_llm_errors_emit_alert_sink_warning() -> None:
    """Case 3.3-fix1#12: LLM failures in shadow and conv_v2 emit AlertSink warnings."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    async_sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:

        def uow_factory() -> SqlAlchemyBrainUnitOfWork:
            return SqlAlchemyBrainUnitOfWork(async_sf)

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        await config_store.startup_seed()

        # (a) shadow LLM error
        await config_store.set("agent_trial_mode", "shadow", updated_by="test")
        uid_s = generate_id("usr_")
        phone_s = _rand_phone()
        async with uow_factory() as uow:
            await uow.users.create(
                UserAccount(
                    user_id=uid_s,
                    channel="whatsapp",
                    channel_user_id=phone_s,
                    consent_status=ConsentStatus.ACCEPTED,
                    flow_override="legacy",
                    reply_mode="text",
                )
            )
            await uow.states.create(
                ConversationState(
                    user_id=uid_s,
                    active_flow="legacy",
                    stage=FlowStage.BIRTH_COLLECTION,
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid_s))
            await uow.commit()
        await _enqueue_text_turn(
            uow_factory, user_id=uid_s, phone=phone_s, text="Namaste"
        )
        llm_s = FakeLlmClient()
        llm_s.responses_by_task_type["live_agent"] = [RuntimeError("shadow llm down")]
        alerts_s = FakeAlertSink()
        gw_s = FakeMessagingGatewayClient()
        uc_s = ProcessTurnUseCase(
            uow_factory=uow_factory,
            gateway_client=gw_s,
            alert_sink=alerts_s,
            config_store=config_store,
            llm_client=llm_s,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=FakeOrdersClient(),
            media_client=FakeMediaClient(),
        )
        await uc_s.claim_and_process_next()
        assert gw_s.sent_messages  # live turn not blocked
        assert len(alerts_s.emitted) >= 1

        # (b) conv_v2 LLM error
        await config_store.set("agent_trial_mode", "off", updated_by="test")
        uid_v = generate_id("usr_")
        phone_v = _rand_phone()
        async with uow_factory() as uow:
            await uow.users.create(
                UserAccount(
                    user_id=uid_v,
                    channel="whatsapp",
                    channel_user_id=phone_v,
                    consent_status=ConsentStatus.ACCEPTED,
                    flow_override="conv_v2",
                    reply_mode="text",
                )
            )
            await uow.states.create(
                ConversationState(
                    user_id=uid_v,
                    active_flow="conv_v2",
                    stage=FlowStage.BIRTH_COLLECTION,
                    has_received_free_overview=False,
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid_v))
            await uow.commit()
        await _enqueue_text_turn(
            uow_factory, user_id=uid_v, phone=phone_v, text="Namaste"
        )
        llm_v = FakeLlmClient()
        llm_v.responses_by_task_type["live_agent"] = [RuntimeError("conv_v2 down")]
        alerts_v = FakeAlertSink()
        gw_v = FakeMessagingGatewayClient()
        uc_v = ProcessTurnUseCase(
            uow_factory=uow_factory,
            gateway_client=gw_v,
            alert_sink=alerts_v,
            config_store=config_store,
            llm_client=llm_v,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=FakeOrdersClient(),
            media_client=FakeMediaClient(),
        )
        await uc_v.claim_and_process_next()
        assert gw_v.sent_messages  # fell back to legacy
        assert len(alerts_v.emitted) >= 1
    finally:
        await engine.dispose()


async def test_3_3_fix1_15_unified_angry_alert_category_and_6h_cooldown() -> None:
    """Case 3.3-fix1#15: unified alert category; suppressed at +1h, re-emits at +7h."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    async_sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:

        def uow_factory() -> SqlAlchemyBrainUnitOfWork:
            return SqlAlchemyBrainUnitOfWork(async_sf)

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        await config_store.startup_seed()
        await config_store.set("agent_trial_mode", "off", updated_by="test")

        uid = generate_id("usr_")
        phone = _rand_phone()
        t0 = datetime(2026, 12, 27, 8, 0, tzinfo=UTC)
        now = [t0]
        async with uow_factory() as uow:
            await uow.users.create(
                UserAccount(
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id=phone,
                    consent_status=ConsentStatus.ACCEPTED,
                    flow_override="legacy",
                    reply_mode="text",
                )
            )
            await uow.states.create(
                ConversationState(
                    user_id=uid,
                    active_flow="legacy",
                    stage=FlowStage.BIRTH_COLLECTION,
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid))
            await uow.commit()

        alerts = FakeAlertSink()
        uc = ProcessTurnUseCase(
            uow_factory=uow_factory,
            gateway_client=FakeMessagingGatewayClient(),
            alert_sink=alerts,
            config_store=config_store,
            llm_client=FakeLlmClient(),
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=FakeOrdersClient(),
            media_client=FakeMediaClient(),
            clock=lambda: now[0],
        )

        for offset_hours, text in [
            (0, "Mujhe bahut gussa aa raha hai, human se baat karao!"),
            (1, "Bahut gussa aa raha hai, team se connect karo!"),
            (7, "Abhi tak koi jawab nahi, human se baat karao!"),
        ]:
            now[0] = t0 + timedelta(hours=offset_hours)
            await _enqueue_text_turn(uow_factory, user_id=uid, phone=phone, text=text)
            await uc.claim_and_process_next()

        assert len(alerts.emitted) == 2
        categories = {a.category for a in alerts.emitted}
        assert len(categories) == 1
    finally:
        await engine.dispose()
