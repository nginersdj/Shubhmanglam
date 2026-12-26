"""Postgres 18 integration tests for conversation-brain Task 3.1b."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeLlmClient,
    FakeMediaClient,
    FakeMessagingGatewayClient,
    FakeOrdersClient,
    FakeVoiceSpeechClient,
)
from conversation_brain.adapters.db.uow import SqlAlchemyBrainUnitOfWork
from conversation_brain.application.admin_user_use_case import AdminUserUseCase
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.entities import (
    ChatMessage,
    ConversationState,
    CrisisCheckInJob,
    DelayedFlowJob,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    TurnStatus,
)
from conversation_brain.main import create_app
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG, BrainSettings
from shared.config_store import PostgresConfigRepository, RuntimeConfigStore
from shared.ids import generate_id
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

SERVICE_DIR = Path(__file__).resolve().parents[2]
INTERNAL_KEY = "brain-integration-internal-key"
ADMIN_KEY = "brain-integration-admin-key"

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


async def test_3_1b_18_postgres_abuse_resume_and_consent_lifecycle() -> None:
    """Case 3.1b#18: Abuse 2-strike -> resume & consent lifecycle persist in PG."""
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

        now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
        uid_abuse = generate_id("usr_")
        uid_consent = generate_id("usr_")

        async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
            await uow.users.create(
                UserAccount(
                    user_id=uid_abuse,
                    channel="whatsapp",
                    channel_user_id="919876543210",
                    consent_status=ConsentStatus.ACCEPTED,
                )
            )
            await uow.states.create(ConversationState(user_id=uid_abuse))
            await uow.memories.create(UserLongTermMemory(user_id=uid_abuse))
            await uow.users.create(
                UserAccount(
                    user_id=uid_consent,
                    channel="whatsapp",
                    channel_user_id="919876543211",
                    consent_status=ConsentStatus.PENDING,
                )
            )
            await uow.states.create(
                ConversationState(user_id=uid_consent, stage=FlowStage.ONBOARDING)
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid_consent))
            await uow.commit()

        gateway = FakeMessagingGatewayClient()
        alerts = FakeAlertSink()
        process_uc = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gateway,
            alert_sink=alerts,
            config_store=config_store,
            clock=lambda: now,
        )
        admin_uc = AdminUserUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            media_client=FakeMediaClient(),
            alert_sink=alerts,
        )

        # (a) 2 abusive turns -> paused -> resume clears
        for idx, txt in enumerate(("fuck off idiot", "stupid asshole")):
            async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
                await uow.turn_queue.insert_if_absent(
                    TurnQueueItem(
                        turn_id=generate_id("trn_"),
                        user_id=uid_abuse,
                        channel="whatsapp",
                        channel_user_id="919876543210",
                        payload_json={
                            "items": [
                                {
                                    "item_index": 0,
                                    "original_modality": "text",
                                    "text": txt,
                                    "arrived_at": (
                                        now + timedelta(minutes=idx)
                                    ).isoformat(),
                                }
                            ]
                        },
                        trace_id=generate_id("trc_"),
                        status=TurnStatus.QUEUED,
                        created_at=now + timedelta(minutes=idx),
                    )
                )
                await uow.commit()
            await process_uc.claim_and_process_next()

        async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
            paused_user = await uow.users.get_by_id(uid_abuse)
            assert paused_user is not None
            assert paused_user.abuse_paused is True
            assert paused_user.abuse_strike_count >= 2
            assert paused_user.abuse_last_strike_at is not None

        await admin_uc.resume(
            user_id=uid_abuse, operator_id="op_int", trace_id="trc_res_1"
        )
        async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
            resumed_user = await uow.users.get_by_id(uid_abuse)
            assert resumed_user is not None
            assert resumed_user.abuse_paused is False
            assert resumed_user.abuse_strike_count == 0
            assert resumed_user.is_underage_blocked is False

        # (b) unconsented DOB -> decline -> return -> accept
        for idx, txt in enumerate(
            ("15/08/1995 Mumbai", "No, I decline", "Hi again", "Yes, I agree")
        ):
            async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
                await uow.turn_queue.insert_if_absent(
                    TurnQueueItem(
                        turn_id=generate_id("trn_"),
                        user_id=uid_consent,
                        channel="whatsapp",
                        channel_user_id="919876543211",
                        payload_json={
                            "items": [
                                {
                                    "item_index": 0,
                                    "original_modality": "text",
                                    "text": txt,
                                    "arrived_at": (
                                        now + timedelta(minutes=10 + idx)
                                    ).isoformat(),
                                }
                            ]
                        },
                        trace_id=generate_id("trc_"),
                        status=TurnStatus.QUEUED,
                        created_at=now + timedelta(minutes=10 + idx),
                    )
                )
                await uow.commit()
            await process_uc.claim_and_process_next()

        async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
            consented = await uow.users.get_by_id(uid_consent)
            assert consented is not None
            assert consented.consent_status == ConsentStatus.ACCEPTED
            assert consented.consent_accepted_at is not None
            assert consented.consent_declined_at is not None
            assert consented.held_first_message is None
    finally:
        await engine.dispose()


async def test_3_1b_19_postgres_admin_delete_cascades_and_audio_only_media_delete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 3.1b#19: DELETE cascades child rows & batch-deletes only audio IDs."""
    monkeypatch.setenv("ADMIN_API_KEY", ADMIN_KEY)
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
        media = FakeMediaClient()

        now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
        uid_a = generate_id("usr_")
        uid_b = generate_id("usr_")

        async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
            for uid, phone in ((uid_a, "919876543201"), (uid_b, "919876543202")):
                await uow.users.create(
                    UserAccount(user_id=uid, channel="whatsapp", channel_user_id=phone)
                )
                await uow.states.create(ConversationState(user_id=uid))
                await uow.memories.create(UserLongTermMemory(user_id=uid))
            await uow.chat_messages.create(
                ChatMessage(
                    id=generate_id("cmsg_"),
                    user_id=uid_a,
                    direction="inbound",
                    content_text="audio 1",
                    audio_media_id="med_audio_a1",
                )
            )
            await uow.chat_messages.create(
                ChatMessage(
                    id=generate_id("cmsg_"),
                    user_id=uid_a,
                    direction="outbound",
                    content_text="audio 2",
                    audio_media_id="med_audio_a2",
                )
            )
            await uow.chat_messages.create(
                ChatMessage(
                    id=generate_id("cmsg_"),
                    user_id=uid_a,
                    direction="outbound",
                    content_text="chart",
                    chart_media_id="med_chart_shared_a",
                )
            )
            await uow.turn_queue.insert_if_absent(
                TurnQueueItem(
                    turn_id=generate_id("trn_"),
                    user_id=uid_a,
                    channel="whatsapp",
                    channel_user_id="919876543201",
                    payload_json={"items": []},
                    trace_id=generate_id("trc_"),
                    created_at=now,
                )
            )
            await uow.crisis_jobs.create(
                CrisisCheckInJob(
                    job_id=generate_id("job_"),
                    user_id=uid_a,
                    turn_id="trn_x",
                    channel="whatsapp",
                    channel_user_id="919876543201",
                    run_at=now + timedelta(minutes=30),
                )
            )
            await uow.delayed_jobs.create(
                DelayedFlowJob(
                    job_id=generate_id("djob_"),
                    user_id=uid_a,
                    job_type="post_payment_settle",
                    run_at=now + timedelta(seconds=90),
                )
            )
            await uow.commit()

        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO birth_profiles "
                    "(profile_id, user_id, relationship, chart_media_id) "
                    "VALUES (:pid, :uid, 'self', 'med_chart_shared_a')"
                ),
                {"pid": generate_id("prf_"), "uid": uid_a},
            )

        app = create_app(
            settings=BrainSettings(
                internal_api_key=INTERNAL_KEY,
                admin_api_key=ADMIN_KEY,
                enable_workers=False,
            ),
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=FakeMessagingGatewayClient(),
            orders_client=FakeOrdersClient(),
            media_client=media,
            llm_client=FakeLlmClient(),
            voice_client=FakeVoiceSpeechClient(),
            alert_sink=FakeAlertSink(),
            config_store=config_store,
            db_healthcheck=lambda: _always_true(),
        )
        headers = {"X-Admin-Api-Key": ADMIN_KEY, "X-Operator-Id": "op_del"}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            resp_a = await client.delete(f"/v1/admin/users/{uid_a}", headers=headers)
            assert resp_a.status_code == 200
            assert resp_a.json()["data"]["media_deleted_count"] == 2

            resp_b = await client.delete(f"/v1/admin/users/{uid_b}", headers=headers)
            assert resp_b.status_code == 200
            assert resp_b.json()["data"]["media_deleted_count"] == 0

        assert len(media.batch_delete_calls) == 1
        assert set(media.batch_delete_calls[0].media_ids) == {
            "med_audio_a1",
            "med_audio_a2",
        }
        assert "med_chart_shared_a" not in media.batch_delete_calls[0].media_ids
        assert media.batch_delete_calls[0].idempotency_key == f"del-user:{uid_a}"

        async with engine.connect() as conn:
            for tbl in (
                "user_accounts",
                "birth_profiles",
                "conversation_states",
                "turn_queue_items",
                "user_long_term_memories",
                "chat_messages",
                "crisis_checkin_jobs",
                "delayed_flow_jobs",
            ):
                count = await conn.scalar(text(f"SELECT COUNT(*) FROM {tbl}"))
                assert count == 0
    finally:
        await engine.dispose()


async def test_3_1b_20_postgres_admin_routing_and_config_cache_invalidation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 3.1b#20: Routing & config PATCH persist and invalidate cache immediately."""
    monkeypatch.setenv("ADMIN_API_KEY", ADMIN_KEY)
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
        uid = generate_id("usr_")
        async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
            await uow.users.create(
                UserAccount(
                    user_id=uid, channel="whatsapp", channel_user_id="919876543299"
                )
            )
            await uow.states.create(ConversationState(user_id=uid))
            await uow.memories.create(UserLongTermMemory(user_id=uid))
            await uow.commit()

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
            db_healthcheck=lambda: _always_true(),
        )
        headers = {"X-Admin-Api-Key": ADMIN_KEY, "X-Operator-Id": "op_cfg"}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            r_patch = await client.patch(
                f"/v1/admin/users/{uid}/routing",
                json={"tester_group": "beta", "flow_override": "agent_trial"},
                headers=headers,
            )
            assert r_patch.status_code == 200

            c_patch = await client.patch(
                "/v1/admin/config",
                json={
                    "tester_flow_overrides": {"beta": "conv_v2"},
                    "abuse_handover_strikes": 3,
                },
                headers=headers,
            )
            assert c_patch.status_code == 200

            c_get = await client.get("/v1/admin/config", headers=headers)
            assert c_get.status_code == 200
            assert c_get.json()["data"]["abuse_handover_strikes"] == 3
            assert c_get.json()["data"]["tester_flow_overrides"] == {"beta": "conv_v2"}

        assert await config_store.get("abuse_handover_strikes") == 3
        fresh_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        assert await fresh_store.get("abuse_handover_strikes") == 3
        assert await fresh_store.get("tester_flow_overrides") == {"beta": "conv_v2"}

        async with SqlAlchemyBrainUnitOfWork(session_factory) as uow:
            saved_user = await uow.users.get_by_id(uid)
            assert saved_user is not None
            assert saved_user.tester_group == "beta"
            assert saved_user.flow_override == "agent_trial"
    finally:
        await engine.dispose()


async def _always_true() -> bool:
    return True
