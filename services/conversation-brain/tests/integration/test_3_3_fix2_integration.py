"""Integration tests for Task 3.3-fix2 (P8 verification fixes).

Covers cases 3.3-fix2#04, 3.3-fix2#05, 3.3-fix2#06, 3.3-fix2#07,
3.3-fix2#08, 3.3-fix2#09, 3.3-fix2#10, 3.3-fix2#11, and 3.3-fix2#14.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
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
    ChatMessageModel,
    ConversationStateModel,
)
from conversation_brain.adapters.db.uow import SqlAlchemyBrainUnitOfWork
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.application.shadow_trial_runner import ShadowTrialRunner
from conversation_brain.domain.entities import (
    BirthProfile,
    ChatMessage,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import ConsentStatus, FlowStage, TurnStatus
from conversation_brain.ports.clients import EntitlementCheckResult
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


async def _make_config_store(engine: Any) -> RuntimeConfigStore:
    store = RuntimeConfigStore(
        PostgresConfigRepository(engine),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )
    await store.startup_seed()
    return store


async def test_3_3_fix2_04_05_conv_v2_estimate_confirms_and_advances_to_probing() -> (
    None
):
    """Cases 3.3-fix2#04 & #05: skip_readback confirms profile & stop advances stage."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    async_sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:

        def uow_factory() -> SqlAlchemyBrainUnitOfWork:
            return SqlAlchemyBrainUnitOfWork(async_sf)

        config_store = await _make_config_store(engine)
        await config_store.set("agent_trial_mode", "off", updated_by="test")

        uid = generate_id("usr_")
        pid = generate_id("prf_")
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
                    active_profile_id=pid,
                )
            )
            await uow.profiles.create(
                BirthProfile(
                    profile_id=pid,
                    user_id=uid,
                    relationship="self",
                    display_name="Meera",
                    birth_date=date(1992, 5, 10),
                    birth_time=time(7, 0),
                    time_accuracy="Approximate",
                    raw_birthplace="Jaipur",
                    resolved_city="Jaipur",
                    latitude=26.9124,
                    longitude=75.7873,
                    timezone="Asia/Kolkata",
                    confirmation_status="collecting",
                )
            )
            await uow.states.create(
                ConversationState(
                    user_id=uid,
                    active_flow="conv_v2",
                    stage=FlowStage.BIRTH_COLLECTION,
                    has_received_free_overview=False,
                    live_sheet_json={"probe_count": 2, "exchange_count": 4},
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid))
            await uow.commit()

        await _enqueue_text_turn(
            uow_factory,
            user_id=uid,
            phone=phone,
            text="Subah lagbhag 7 baje, andaza hai",
        )
        llm = FakeLlmClient()
        llm.responses_by_task_type["live_agent"] = [
            {
                "status": "Success",
                "result_json": {
                    "reply_text": "Samajh gaya Meera ji, ab aapka sawal batayein.",
                    "extracted": {
                        "birth_time": "07:00",
                        "time_accuracy": "approximate",
                    },
                    "live_sheet": {
                        "estimate_applied": True,
                        "probe_count": 2,
                        "exchange_count": 4,
                        "should_stop": True,
                    },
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
            prof = await session.get(BirthProfileModel, pid)
            assert prof is not None
            assert prof.confirmation_status == "confirmed"
            assert prof.time_accuracy == "Approximate"

            st = await session.get(ConversationStateModel, uid)
            assert st is not None
            assert st.stage == FlowStage.PROBING.value
    finally:
        await engine.dispose()


async def test_3_3_fix2_06_shadow_runner_receives_live_guardrail_context() -> None:
    """Case 3.3-fix2#06: ProcessTurnUseCase forwards context & fallback to runner."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    async_sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:

        def uow_factory() -> SqlAlchemyBrainUnitOfWork:
            return SqlAlchemyBrainUnitOfWork(async_sf)

        config_store = await _make_config_store(engine)
        await config_store.set("agent_trial_mode", "shadow", updated_by="test")

        uid = generate_id("usr_")
        pid = generate_id("prf_")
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
                    active_profile_id=pid,
                )
            )
            await uow.profiles.create(
                BirthProfile(
                    profile_id=pid,
                    user_id=uid,
                    relationship="self",
                    display_name="Sonia",
                    birth_date=date(1995, 3, 20),
                    birth_time=time(10, 15),
                    time_accuracy="Exact",
                    raw_birthplace="Delhi",
                    resolved_city="Delhi",
                    latitude=28.6139,
                    longitude=77.2090,
                    timezone="Asia/Kolkata",
                    confirmation_status="collecting",
                    kundli_id="knd_ctx_001",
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
            await uow.chat_messages.create(
                ChatMessage(
                    id=generate_id("msg_"),
                    user_id=uid,
                    direction="outbound",
                    content_text="Namaste Sonia ji, aapka janm samay batayein.",
                    created_at=datetime.now(UTC),
                )
            )
            await uow.commit()

        await _enqueue_text_turn(
            uow_factory,
            user_id=uid,
            phone=phone,
            text="Main bahut pareshaan hoon, mera samay kab badlega?",
        )

        class _OffersOrdersClient(FakeOrdersClient):
            async def get_catalog_offers(
                self,
                *,
                user_id: str | None = None,
                trace_id: str | None = None,
            ) -> list[dict[str, Any]]:
                return [{"pack_id": "p1", "price_inr": 199, "credits": 10}]

        captured_kwargs: list[dict[str, Any]] = []
        orig_run = ShadowTrialRunner.run

        async def _spy_run(self: ShadowTrialRunner, **kwargs: Any) -> Any:
            captured_kwargs.append(kwargs)
            return await orig_run(self, **kwargs)

        llm = FakeLlmClient()
        llm.responses_by_task_type["live_agent"] = [
            {
                "status": "Success",
                "result_json": {
                    "reply_text": "Sonia ji, sab theek hoga.",
                    "actions": [],
                    "reasoning_summary": "spy ctx",
                },
            }
        ]
        llm.responses_by_task_type["quality_judge"] = [
            {"status": "Success", "result_json": {"passed": True, "flags": []}}
        ]
        uc = ProcessTurnUseCase(
            uow_factory=uow_factory,
            gateway_client=FakeMessagingGatewayClient(),
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=_OffersOrdersClient(),
            media_client=FakeMediaClient(),
        )
        with patch.object(ShadowTrialRunner, "run", _spy_run):
            await uc.claim_and_process_next()

        assert len(captured_kwargs) == 1
        kw = captured_kwargs[0]
        assert kw.get("recent_bot_replies"), "recent_bot_replies must be forwarded"
        assert kw.get("known_chart_facts"), "known_chart_facts must be forwarded"
        assert kw.get("listed_prices"), "listed_prices must be forwarded"
        assert kw.get("allowed_numbers"), "allowed_numbers must be forwarded"
        assert kw.get("mind_pass_fallback_text"), (
            "mind_pass_fallback_text must be forwarded"
        )
    finally:
        await engine.dispose()


async def test_3_3_fix2_07_live_mode_updates_outbound_message_and_interactive() -> None:
    """Case 3.3-fix2#07: live/lead replacement updates chat_messages & interactive."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    async_sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:

        def uow_factory() -> SqlAlchemyBrainUnitOfWork:
            return SqlAlchemyBrainUnitOfWork(async_sf)

        config_store = await _make_config_store(engine)
        await config_store.set("agent_trial_mode", "live", updated_by="test")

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
                    language="hinglish",
                    non_hinglish_streak=1,
                    last_detected_non_hinglish="english",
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
            uow_factory,
            user_id=uid,
            phone=phone,
            text="Hello, please tell me about my future and career",
        )
        live_text = "Live agent ka naya jawab ji!"
        llm = FakeLlmClient()
        llm.responses_by_task_type["live_agent"] = [
            {
                "status": "Success",
                "result_json": {
                    "reply_text": live_text,
                    "actions": [],
                    "reasoning_summary": "live replace",
                },
            }
        ]
        llm.responses_by_task_type["quality_judge"] = [
            {"status": "Success", "result_json": {"passed": True, "flags": []}}
        ]
        gw = FakeMessagingGatewayClient()
        uc = ProcessTurnUseCase(
            uow_factory=uow_factory,
            gateway_client=gw,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=FakeOrdersClient(),
            media_client=FakeMediaClient(),
        )
        await uc.claim_and_process_next()

        assert gw.sent_messages
        sent = gw.sent_messages[-1]
        assert sent.text == live_text
        assert isinstance(sent.interactive, dict)
        assert sent.interactive.get("body_text") == live_text

        async with async_sf() as session:
            msgs = (
                (
                    await session.execute(
                        select(ChatMessageModel).where(
                            ChatMessageModel.user_id == uid,
                            ChatMessageModel.direction == "outbound",
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert msgs
            assert msgs[-1].content_text == live_text
    finally:
        await engine.dispose()


async def test_3_3_fix2_08_shadow_mode_keeps_persisted_legacy_reply() -> None:
    """Case 3.3-fix2#08: shadow mode does not mutate persisted or delivered reply."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    async_sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:

        def uow_factory() -> SqlAlchemyBrainUnitOfWork:
            return SqlAlchemyBrainUnitOfWork(async_sf)

        config_store = await _make_config_store(engine)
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
        shadow_text = "SHOULD_NOT_BE_SENT_SHADOW_TEXT"
        llm = FakeLlmClient()
        llm.responses_by_task_type["live_agent"] = [
            {
                "status": "Success",
                "result_json": {
                    "reply_text": shadow_text,
                    "actions": [],
                    "reasoning_summary": "shadow only",
                },
            }
        ]
        llm.responses_by_task_type["quality_judge"] = [
            {"status": "Success", "result_json": {"passed": True, "flags": []}}
        ]
        gw = FakeMessagingGatewayClient()
        uc = ProcessTurnUseCase(
            uow_factory=uow_factory,
            gateway_client=gw,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=llm,
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=FakeOrdersClient(),
            media_client=FakeMediaClient(),
        )
        await uc.claim_and_process_next()

        assert gw.sent_messages
        delivered = gw.sent_messages[-1].text
        assert delivered != shadow_text

        async with async_sf() as session:
            msgs = (
                (
                    await session.execute(
                        select(ChatMessageModel).where(
                            ChatMessageModel.user_id == uid,
                            ChatMessageModel.direction == "outbound",
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert msgs
            assert msgs[-1].content_text == delivered
            assert msgs[-1].content_text != shadow_text
    finally:
        await engine.dispose()


async def test_3_3_fix2_09_angry_message_matching_precheck_still_runs_mind_pass() -> (
    None
):
    """Case 3.3-fix2#09: precheck trigger does not suppress Mind Pass anger alert."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    async_sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:

        def uow_factory() -> SqlAlchemyBrainUnitOfWork:
            return SqlAlchemyBrainUnitOfWork(async_sf)

        config_store = await _make_config_store(engine)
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
            uow_factory,
            user_id=uid,
            phone=phone,
            text=(
                "Mujhe bahut gussa aa raha hai, team se connect karo, "
                "payment link dobara bhejo!"
            ),
        )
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
        )
        await uc.claim_and_process_next()

        assert any(a.category == "angry_human_request" for a in alerts.emitted)
    finally:
        await engine.dispose()


async def test_3_3_fix2_10_legacy_prechecks_uses_real_paid_credits() -> None:
    """Case 3.3-fix2#10: has_paid_credits comes from orders_client, not False."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    async_sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:

        def uow_factory() -> SqlAlchemyBrainUnitOfWork:
            return SqlAlchemyBrainUnitOfWork(async_sf)

        config_store = await _make_config_store(engine)
        await config_store.set("agent_trial_mode", "off", updated_by="test")

        # (a) User with paid credits (> 0)
        uid_paid = generate_id("usr_")
        phone_paid = _rand_phone()
        async with uow_factory() as uow:
            await uow.users.create(
                UserAccount(
                    user_id=uid_paid,
                    channel="whatsapp",
                    channel_user_id=phone_paid,
                    consent_status=ConsentStatus.ACCEPTED,
                    flow_override="legacy",
                    reply_mode="text",
                )
            )
            await uow.states.create(
                ConversationState(
                    user_id=uid_paid,
                    active_flow="legacy",
                    stage=FlowStage.BIRTH_COLLECTION,
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid_paid))
            await uow.commit()

        await _enqueue_text_turn(
            uow_factory,
            user_id=uid_paid,
            phone=phone_paid,
            text="Payment link bhejo",
        )
        orders_paid = FakeOrdersClient()
        orders_paid.default_entitlement = EntitlementCheckResult(
            eligible=True,
            credits_required=0,
            available_credits=25,
            held_credits=0,
            shortfall_credits=0,
            resolved_action_type="paid_probe",
            is_free_allowance=False,
            welcome_just_granted=False,
            profile_already_unlocked=False,
        )
        seen_has_paid: list[bool] = []
        from conversation_brain.domain.flows.legacy_flow import (
            evaluate_legacy_prechecks as orig_precheck,
        )

        def _spy_precheck(*args: Any, **kwargs: Any) -> Any:
            if "has_paid_credits" in kwargs:
                seen_has_paid.append(bool(kwargs.get("has_paid_credits")))
            return orig_precheck(*args, **kwargs)

        uc_paid = ProcessTurnUseCase(
            uow_factory=uow_factory,
            gateway_client=FakeMessagingGatewayClient(),
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=FakeLlmClient(),
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders_paid,
            media_client=FakeMediaClient(),
        )
        target = (
            "conversation_brain.application.process_turn_use_case."
            "evaluate_legacy_prechecks"
        )
        with patch(target, _spy_precheck):
            await uc_paid.claim_and_process_next()

        # (b) User with zero paid credits (balance == 0)
        uid_zero = generate_id("usr_")
        phone_zero = _rand_phone()
        async with uow_factory() as uow:
            await uow.users.create(
                UserAccount(
                    user_id=uid_zero,
                    channel="whatsapp",
                    channel_user_id=phone_zero,
                    consent_status=ConsentStatus.ACCEPTED,
                    flow_override="legacy",
                    reply_mode="text",
                )
            )
            await uow.states.create(
                ConversationState(
                    user_id=uid_zero,
                    active_flow="legacy",
                    stage=FlowStage.BIRTH_COLLECTION,
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid_zero))
            await uow.commit()

        await _enqueue_text_turn(
            uow_factory,
            user_id=uid_zero,
            phone=phone_zero,
            text="Payment link bhejo",
        )
        orders_zero = FakeOrdersClient()
        orders_zero.default_entitlement = EntitlementCheckResult(
            eligible=False,
            credits_required=5,
            available_credits=0,
            held_credits=0,
            shortfall_credits=5,
            resolved_action_type="paid_probe",
            is_free_allowance=False,
            welcome_just_granted=False,
            profile_already_unlocked=False,
        )
        uc_zero = ProcessTurnUseCase(
            uow_factory=uow_factory,
            gateway_client=FakeMessagingGatewayClient(),
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=FakeLlmClient(),
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders_zero,
            media_client=FakeMediaClient(),
        )
        with patch(target, _spy_precheck):
            await uc_zero.claim_and_process_next()

        assert seen_has_paid == [True, False]
    finally:
        await engine.dispose()


async def test_3_3_fix2_11_resend_payment_link_calls_orders_and_handles_failure() -> (
    None
):
    """Case 3.3-fix2#11: returns real link on success; no false claim on failure."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    async_sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:

        def uow_factory() -> SqlAlchemyBrainUnitOfWork:
            return SqlAlchemyBrainUnitOfWork(async_sf)

        config_store = await _make_config_store(engine)
        await config_store.set("agent_trial_mode", "off", updated_by="test")

        # (a) Success with payment_url
        class _LinkOrdersClient(FakeOrdersClient):
            def __init__(self, fail: bool = False) -> None:
                super().__init__()
                self.fail = fail
                self.start_payment_calls: list[dict[str, Any]] = []

            async def get_catalog_offers(
                self,
                *,
                user_id: str | None = None,
                trace_id: str | None = None,
            ) -> list[dict[str, Any]]:
                return [{"pack_id": "pack_basic", "price_inr": 199, "credits": 10}]

            async def start_payment(
                self,
                *,
                user_id: str,
                pack_id: str,
                idempotency_key: str,
                trace_id: str | None = None,
            ) -> dict[str, Any]:
                self.start_payment_calls.append(
                    {"user_id": user_id, "pack_id": pack_id}
                )
                if self.fail:
                    raise RuntimeError("razorpay down")
                return {
                    "status": "Success",
                    "order_id": "ord_resend_1",
                    "payment_url": "https://pay.example.com/ord_resend_1",
                }

        uid1 = generate_id("usr_")
        phone1 = _rand_phone()
        async with uow_factory() as uow:
            await uow.users.create(
                UserAccount(
                    user_id=uid1,
                    channel="whatsapp",
                    channel_user_id=phone1,
                    consent_status=ConsentStatus.ACCEPTED,
                    flow_override="legacy",
                    reply_mode="text",
                )
            )
            await uow.states.create(
                ConversationState(
                    user_id=uid1,
                    active_flow="legacy",
                    stage=FlowStage.BIRTH_COLLECTION,
                    pending_payment_order_id="ord_prev_1",
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid1))
            await uow.commit()

        await _enqueue_text_turn(
            uow_factory,
            user_id=uid1,
            phone=phone1,
            text="Payment link dobara bhejo",
        )
        orders_ok = _LinkOrdersClient(fail=False)
        gw_ok = FakeMessagingGatewayClient()
        uc_ok = ProcessTurnUseCase(
            uow_factory=uow_factory,
            gateway_client=gw_ok,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=FakeLlmClient(),
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders_ok,
            media_client=FakeMediaClient(),
        )
        await uc_ok.claim_and_process_next()
        assert orders_ok.start_payment_calls
        assert "https://pay.example.com/ord_resend_1" in (
            gw_ok.sent_messages[-1].text or ""
        )

        # (b) Failure when orders client errors
        uid2 = generate_id("usr_")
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
                )
            )
            await uow.states.create(
                ConversationState(
                    user_id=uid2,
                    active_flow="legacy",
                    stage=FlowStage.BIRTH_COLLECTION,
                    pending_payment_order_id="ord_prev_2",
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid2))
            await uow.commit()

        await _enqueue_text_turn(
            uow_factory,
            user_id=uid2,
            phone=phone2,
            text="Payment link dobara bhejo",
        )
        orders_fail = _LinkOrdersClient(fail=True)
        gw_fail = FakeMessagingGatewayClient()
        uc_fail = ProcessTurnUseCase(
            uow_factory=uow_factory,
            gateway_client=gw_fail,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            llm_client=FakeLlmClient(),
            voice_client=FakeVoiceSpeechClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders_fail,
            media_client=FakeMediaClient(),
        )
        await uc_fail.claim_and_process_next()
        fail_reply = (gw_fail.sent_messages[-1].text or "").lower()
        assert "bhej diya" not in fail_reply
        assert "dobara bhej diya" not in fail_reply
        assert "https://pay.example.com/" not in fail_reply
    finally:
        await engine.dispose()


async def test_3_3_fix2_14_live_container_health_and_metrics() -> None:
    """Case 3.3-fix2#14: :8004 /healthz, /readyz, /v1/admin/metrics include shadow."""
    admin_key = os.environ.get("ADMIN_API_KEY", "").strip()
    if not admin_key:
        env_path = Path(__file__).resolve().parents[4] / ".env"
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                if line.startswith("ADMIN_API_KEY="):
                    admin_key = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break
    async with httpx.AsyncClient(base_url="http://localhost:8004", timeout=5.0) as c:
        hz = await c.get("/healthz")
        rz = await c.get("/readyz")
        assert hz.status_code == 200
        assert rz.status_code == 200
        headers = {
            "X-Admin-Api-Key": admin_key,
            "X-Operator-Id": "op_fix2_probe",
            "X-Trace-Id": "trc_fix2_14",
        }
        metrics = await c.get("/v1/admin/metrics", headers=headers)
        assert metrics.status_code == 200
        data = metrics.json()["data"]
        assert "shadow_trial_logs" in data
        assert "turn_queue" in data
        assert "crisis_checkin_jobs" in data
