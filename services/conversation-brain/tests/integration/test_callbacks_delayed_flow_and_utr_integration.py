"""Postgres 18 integration tests for conversation-brain Task 3.2c (3.2c#18-#20)."""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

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
    ChatMessageModel,
    ConversationStateModel,
    DelayedFlowJobModel,
    NotifiedReleasedHoldModel,
    ProcessedEventModel,
    TurnQueueItemModel,
    UserAccountModel,
)
from conversation_brain.adapters.db.uow import SqlAlchemyBrainUnitOfWork
from conversation_brain.adapters.providers.fake_scripture_adapter import (
    FakeScriptureAdapter,
)
from conversation_brain.application.delayed_flow_use_case import DelayedFlowUseCase
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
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
FIXED_NOW = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)

TRUNCATE_TABLES = (
    "birth_profiles, chat_messages, compacted_summaries, conversation_states, "
    "crisis_checkin_jobs, delayed_flow_jobs, hold_settlement_outbox, "
    "notified_released_holds, outbound_notifications, processed_events, "
    "shadow_trial_logs, turn_queue_items, user_accounts, user_long_term_memories"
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


class _SpyOrdersForUtr(FakeOrdersClient):
    def __init__(self) -> None:
        super().__init__()
        self.manual_claim_calls: list[dict[str, Any]] = []

    async def submit_manual_claim(
        self,
        *,
        order_id: str,
        user_id: str,
        utr: str,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        self.manual_claim_calls.append(
            {"order_id": order_id, "user_id": user_id, "utr": utr}
        )
        return {"status": "Success", "order_id": order_id}


async def test_3_2c_18_payment_confirmed_dedup_delayed_job_and_cancel() -> None:
    """Case 3.2c#18: Dedup payment-confirmed in processed_events; delayed job runs."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url)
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
                )
            )
            await session.flush()
            session.add(
                ConversationStateModel(
                    user_id=uid,
                    stage="post_overview",
                    has_received_free_overview=True,
                    pending_payment_question="Meri shaadi kab hogi?",
                )
            )
            await session.commit()

        settings = BrainSettings(
            database_url=db_url,
            internal_api_key="test-internal-key",
            admin_api_key="test-admin-key",
        )
        gw = FakeMessagingGatewayClient()
        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        app = create_app(
            settings=settings,
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gw,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
        )
        os.environ["INTERNAL_API_KEY"] = "test-internal-key"
        os.environ["ADMIN_API_KEY"] = "test-admin-key"

        event_id = generate_id("evt_")
        payload = {
            "schema_version": "1.0",
            "event_id": event_id,
            "event_type": "payment.confirmed",
            "occurred_at": FIXED_NOW.isoformat(),
            "trace_id": generate_id("trc_"),
            "payload": {
                "order_id": "ord_int_1",
                "user_id": uid,
                "pack_id": "pack_3_questions",
                "credits_granted": 3,
                "new_available_balance": 3,
                "verification_source": "automatic_gateway",
                "amount": {"amount_minor": 9900, "currency": "INR"},
            },
        }
        headers = {
            "X-Internal-Api-Key": "test-internal-key",
            "X-Caller-Service": "orders-payments",
        }
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            r1 = await client.post(
                "/v1/callbacks/payment-confirmed", json=payload, headers=headers
            )
            r2 = await client.post(
                "/v1/callbacks/payment-confirmed", json=payload, headers=headers
            )
        assert r1.status_code == 200
        assert r2.status_code == 200

        async with session_factory() as session:
            pe_rows = (
                (await session.execute(select(ProcessedEventModel))).scalars().all()
            )
            dj_rows = (
                (await session.execute(select(DelayedFlowJobModel))).scalars().all()
            )
        assert len(pe_rows) == 1
        assert len(dj_rows) == 1
        assert dj_rows[0].job_type == "post_payment_settle"
        assert dj_rows[0].status == "pending"

        # Worker runs after run_at -> completed
        async with session_factory() as session:
            job = await session.get(DelayedFlowJobModel, dj_rows[0].job_id)
            assert job is not None
            job.run_at = datetime.now(UTC) - timedelta(seconds=1)
            await session.commit()

        class _NoopOrch:
            async def start_post_payment_reading(self, **kwargs: Any) -> None:
                return None

        await DelayedFlowUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gw,
            reading_orchestrator=_NoopOrch(),
            config_store=config_store,
        ).run_due_jobs()

        async with session_factory() as session:
            refreshed = await session.get(DelayedFlowJobModel, dj_rows[0].job_id)
        assert refreshed is not None
        assert refreshed.status == "completed"
    finally:
        await engine.dispose()


async def test_3_2c_19_credits_released_race_suppression_in_db() -> None:
    """Case 3.2c#19: caller_release suppressed if already notified; others send."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url)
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
                )
            )
            await session.flush()
            session.add(ConversationStateModel(user_id=uid, stage="post_overview"))
            session.add(NotifiedReleasedHoldModel(hold_id="hld_race"))
            await session.commit()

        settings = BrainSettings(
            database_url=db_url,
            internal_api_key="test-internal-key",
            admin_api_key="test-admin-key",
        )
        gw = FakeMessagingGatewayClient()
        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        app = create_app(
            settings=settings,
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gw,
            alert_sink=FakeAlertSink(),
            config_store=config_store,
        )
        os.environ["INTERNAL_API_KEY"] = "test-internal-key"
        os.environ["ADMIN_API_KEY"] = "test-admin-key"
        headers = {
            "X-Internal-Api-Key": "test-internal-key",
            "X-Caller-Service": "orders-payments",
        }

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            for hold_id, reason in (
                ("hld_race", "caller_release"),
                ("hld_timeout", "timeout_auto_release"),
                (None, "admin_refund"),
            ):
                resp = await client.post(
                    "/v1/callbacks/credits-released",
                    headers=headers,
                    json={
                        "schema_version": "1.0",
                        "event_id": generate_id("evt_"),
                        "event_type": "credits.released",
                        "occurred_at": FIXED_NOW.isoformat(),
                        "trace_id": generate_id("trc_"),
                        "payload": {
                            "hold_id": hold_id,
                            "user_id": uid,
                            "credits_released": 1,
                            "new_available_balance": 3,
                            "release_reason": reason,
                            "note": None,
                        },
                    },
                )
                assert resp.status_code == 200

        async with session_factory() as session:
            pe_rows = (
                (await session.execute(select(ProcessedEventModel))).scalars().all()
            )
        assert len(pe_rows) == 3
        assert len(gw.sent_messages) == 0

        notif_uc_cls = importlib.import_module(
            "conversation_brain.application.outbound_notification_use_case"
        ).OutboundNotificationUseCase
        notif_uc = notif_uc_cls(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gw,
            alert_sink=FakeAlertSink(),
        )
        await notif_uc.run_due()
        assert len(gw.sent_messages) == 2
    finally:
        await engine.dispose()


async def test_3_2c_20_delivery_status_monotonic_and_utr_clears_db_flags() -> None:
    """Case 3.2c#20: Monotonic delivery, Failed alert, and UTR clears DB flags."""
    db_url = os.environ["BRAIN_TEST_DATABASE_URL"]
    _run_alembic_upgrade(db_url)
    engine = create_async_engine(db_url)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:
        await _truncate_all(engine)
        uid = generate_id("usr_")
        cmsg_id = generate_id("cmsg_")
        tid = generate_id("trn_")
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
                    stage="post_overview",
                    has_received_free_overview=True,
                    pending_utr_claim=True,
                    pending_payment_order_id="ord_utr_int",
                )
            )
            session.add(
                ChatMessageModel(
                    id=cmsg_id,
                    user_id=uid,
                    direction="outbound",
                    content_text="Namaste",
                    gateway_message_id="msg_int_1",
                    delivery_status="Accepted",
                )
            )
            session.add(
                TurnQueueItemModel(
                    turn_id=tid,
                    user_id=uid,
                    channel="whatsapp",
                    channel_user_id="919876543210",
                    payload_json={
                        "turn_id": tid,
                        "items": [
                            {
                                "item_index": 0,
                                "original_modality": "text",
                                "text": "412345678901",
                            }
                        ],
                    },
                    trace_id=generate_id("trc_"),
                    status="queued",
                )
            )
            await session.commit()

        settings = BrainSettings(
            database_url=db_url,
            internal_api_key="test-internal-key",
            admin_api_key="test-admin-key",
        )
        gw = FakeMessagingGatewayClient()
        alerts = FakeAlertSink()
        config_store = RuntimeConfigStore(
            PostgresConfigRepository(engine),
            defaults=DEFAULT_RUNTIME_CONFIG,
        )
        app = create_app(
            settings=settings,
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gw,
            alert_sink=alerts,
            config_store=config_store,
        )
        os.environ["INTERNAL_API_KEY"] = "test-internal-key"
        os.environ["ADMIN_API_KEY"] = "test-admin-key"
        headers = {
            "X-Internal-Api-Key": "test-internal-key",
            "X-Caller-Service": "messaging-gateway",
        }

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            for status in ("Delivered", "Read", "Delivered", "Failed"):
                resp = await client.post(
                    "/v1/callbacks/delivery-status",
                    headers=headers,
                    json={
                        "schema_version": "1.0",
                        "event_id": generate_id("evt_"),
                        "event_type": "message.delivery.updated",
                        "occurred_at": FIXED_NOW.isoformat(),
                        "trace_id": generate_id("trc_"),
                        "payload": {
                            "message_id": "msg_int_1",
                            "turn_id": tid,
                            "channel": "whatsapp",
                            "channel_user_id": "919876543210",
                            "status": status,
                            "failure_reason": "err" if status == "Failed" else None,
                            "updated_at": FIXED_NOW.isoformat(),
                        },
                    },
                )
                assert resp.status_code == 200

        assert len(alerts.emitted) == 1
        async with session_factory() as session:
            row = await session.get(ChatMessageModel, cmsg_id)
        assert row is not None
        assert row.delivery_status == "Failed"

        # UTR submission clears DB flags
        orders = _SpyOrdersForUtr()
        proc_uc = ProcessTurnUseCase(
            uow_factory=lambda: SqlAlchemyBrainUnitOfWork(session_factory),
            gateway_client=gw,
            voice_client=FakeVoiceSpeechClient(),
            llm_client=FakeLlmClient(),
            astrology_client=FakeAstrologyClient(),
            orders_client=orders,
            media_client=FakeMediaClient(),
            scripture_port=FakeScriptureAdapter(),
            alert_sink=alerts,
            config_store=config_store,
        )
        await proc_uc.claim_and_process_next()
        assert len(orders.manual_claim_calls) == 1

        async with session_factory() as session:
            st = await session.get(ConversationStateModel, uid)
        assert st is not None
        assert st.pending_utr_claim is False
        assert st.pending_payment_order_id is None
    finally:
        await engine.dispose()
