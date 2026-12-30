"""Integration tests for Task 3.3 (P8): Multi-Flow Engines against db_brain.

Covers cases 3.3#19 (conversation-brain#15), 3.3#20 (conversation-brain#17), and 3.3#21.
"""

from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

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
    ConversationStateModel,
    ShadowTrialLogModel,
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
from conversation_brain.main import create_app
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG, BrainSettings
from shared.config_store import PostgresConfigRepository, RuntimeConfigStore
from shared.ids import generate_id
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def _test_db_url() -> str:
    return os.environ["BRAIN_TEST_DATABASE_URL"]


async def _run_migrations(db_url: str) -> None:
    import asyncio
    import subprocess
    import sys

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


async def test_3_3_19_conv_v2_and_shadow_log_persistence_db_brain() -> None:
    """Case 3.3#19 (conversation-brain#15): live_sheet_json & shadow logs persisted."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async_sf: async_sessionmaker[AsyncSession] = session_factory

        def uow_factory() -> SqlAlchemyBrainUnitOfWork:
            return SqlAlchemyBrainUnitOfWork(async_sf)

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        await config_store.startup_seed()
        await config_store.set("agent_trial_mode", "shadow", updated_by="test")

        uid = generate_id("usr_")
        pid = generate_id("prf_")
        phone = f"91{uuid_digits()}"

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
            await uow.states.create(
                ConversationState(
                    user_id=uid,
                    active_flow="conv_v2",
                    stage=FlowStage.BIRTH_COLLECTION,
                    has_received_free_overview=False,
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid))
            await uow.profiles.create(
                BirthProfile(
                    profile_id=pid,
                    user_id=uid,
                    relationship="self",
                    display_name="Asha",
                    birth_date=date(1995, 8, 20),
                )
            )
            t1 = generate_id("trn_")
            await uow.turn_queue.insert_if_absent(
                TurnQueueItem(
                    turn_id=t1,
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id=phone,
                    payload_json={
                        "turn_id": t1,
                        "channel": "whatsapp",
                        "channel_user_id": phone,
                        "items": [{"type": "text", "text": "Mera naam Asha hai"}],
                    },
                    trace_id=generate_id("trc_"),
                    status=TurnStatus.QUEUED,
                )
            )
            await uow.commit()

        llm = FakeLlmClient()
        llm.responses_by_task_type["live_agent"] = [
            {
                "status": "Success",
                "result_json": {
                    "reply_text": (
                        "Namaste Asha ji, aapka janm samay aur shehar batayein?"
                    ),
                    "extracted": {"display_name": "Asha"},
                    "live_sheet": {"name": "Asha", "mood": "calm"},
                },
            },
            RuntimeError("conv_v2 temporary failure"),
            {
                "status": "Success",
                "result_json": {
                    "reply_text": "Shadow draft reply",
                    "actions": [],
                    "reasoning_summary": "shadow compare",
                },
            },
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

        # Turn 1: healthy conv_v2 turn updates live_sheet_json (skips shadow)
        await uc.claim_and_process_next()
        assert gw.sent_messages[-1].text is not None

        # Turn 2: conv_v2 error falls back to legacy without losing profile
        t2 = generate_id("trn_")
        async with uow_factory() as uow:
            await uow.turn_queue.insert_if_absent(
                TurnQueueItem(
                    turn_id=t2,
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id=phone,
                    payload_json={
                        "turn_id": t2,
                        "channel": "whatsapp",
                        "channel_user_id": phone,
                        "items": [{"type": "text", "text": "Pune mein janm hua"}],
                    },
                    trace_id=generate_id("trc_"),
                    status=TurnStatus.QUEUED,
                )
            )
            await uow.commit()

        await uc.claim_and_process_next()
        second_live_reply = gw.sent_messages[-1].text

        async with async_sf() as session:
            st = await session.get(ConversationStateModel, uid)
            assert st is not None
            assert st.live_sheet_json is not None
            prof = await session.get(BirthProfileModel, pid)
            assert prof is not None
            assert prof.display_name == "Asha"
            assert prof.birth_date == date(1995, 8, 20)
            shadow_rows = (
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
            assert len(shadow_rows) >= 1
            assert shadow_rows[0].trial_mode == "shadow"
            assert shadow_rows[0].live_reply_text == second_live_reply
            assert shadow_rows[0].shadow_reply_text != second_live_reply
    finally:
        await engine.dispose()


async def test_3_3_20_legacy_side_talk_mind_pass_and_anger_cooldown_db_brain() -> None:
    """Case 3.3#20 (conversation-brain#17): stage, empathy, <=14 facts, 6h alert."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async_sf: async_sessionmaker[AsyncSession] = session_factory

        def uow_factory() -> SqlAlchemyBrainUnitOfWork:
            return SqlAlchemyBrainUnitOfWork(async_sf)

        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        await config_store.startup_seed()
        await config_store.set("agent_trial_mode", "off", updated_by="test")

        uid = generate_id("usr_")
        phone = f"91{uuid_digits()}"
        t0 = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
        current_now = [t0]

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
            await uow.memories.create(
                UserLongTermMemory(
                    user_id=uid,
                    facts_json=[f"existing-{i}" for i in range(13)],
                )
            )
            await uow.commit()

        alerts = FakeAlertSink()
        gw = FakeMessagingGatewayClient()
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
            clock=lambda: current_now[0],
        )

        # Turn 1: worried side-talk
        for idx, (offset_min, msg) in enumerate(
            [
                (0, "Main bahut pareshaan hoon, kya mera data private rahega?"),
                (5, "Mujhe bahut gussa aa raha hai, human se baat karao!"),
                (65, "Phir se gussa aa raha hai, team se connect karo!"),
            ]
        ):
            current_now[0] = t0 + timedelta(minutes=offset_min)
            tid = generate_id("trn_")
            async with uow_factory() as uow:
                await uow.turn_queue.insert_if_absent(
                    TurnQueueItem(
                        turn_id=tid,
                        user_id=uid,
                        channel="whatsapp",
                        channel_user_id=phone,
                        payload_json={
                            "turn_id": tid,
                            "channel": "whatsapp",
                            "channel_user_id": phone,
                            "items": [{"type": "text", "text": msg}],
                        },
                        trace_id=generate_id("trc_"),
                        status=TurnStatus.QUEUED,
                    )
                )
                await uow.commit()
            await uc.claim_and_process_next()
            if idx == 0:
                assert gw.sent_messages[-1].text is not None

        async with async_sf() as session:
            st = await session.get(ConversationStateModel, uid)
            assert st is not None
            assert st.stage == FlowStage.BIRTH_COLLECTION.value
            assert st.last_angry_alert_at is not None
            mem = await session.get(UserLongTermMemoryModel, uid)
            assert mem is not None
            assert len(mem.facts_json) <= 14

        angry_alerts = [
            a
            for a in alerts.emitted
            if "angry" in a.category.lower() or "human" in a.category.lower()
        ]
        assert len(angry_alerts) == 1
    finally:
        await engine.dispose()


async def test_3_3_21_docker_compose_and_health_readyz() -> None:
    """Case 3.3#21: compose defines conversation-brain (:8004) and healthz/readyz."""
    repo_root = Path(__file__).resolve().parents[4]
    compose_path = repo_root / "docker-compose.yml"
    compose_text = compose_path.read_text(encoding="utf-8")
    assert "conversation-brain:" in compose_text
    assert "conversation-brain-worker:" in compose_text
    assert 'ENABLE_WORKERS: "false"' in compose_text
    assert "stop_grace_period: 40s" in compose_text
    assert "service_healthy" in compose_text
    assert "8004" in compose_text
    assert "db_brain" in compose_text

    db_url = _test_db_url()
    settings = BrainSettings(
        database_url=db_url,
        internal_api_key="k-int",
        admin_api_key="k-adm",
        enable_workers=False,
    )

    async def _db_ok() -> bool:
        return True

    app = create_app(settings=settings, db_healthcheck=_db_ok)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://conversation-brain:8004",
    ) as client:
        h = await client.get("/healthz")
        r = await client.get("/readyz")
        assert h.status_code == 200
        assert h.json().get("status") == "ok"
        assert r.status_code == 200
        assert r.json().get("status") == "ready"


def uuid_digits() -> str:
    import uuid

    return str(int(uuid.uuid4().hex[:10], 16))[-10:].zfill(10)
