"""Integration tests for Task 3.3-fix3 (P8 verification fixes).

Covers cases 3.3-fix3#03, 3.3-fix3#04, 3.3-fix3#05, 3.3-fix3#06,
3.3-fix3#07, and 3.3-fix3#08.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from datetime import date, time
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
    ConversationStateModel,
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
from conversation_brain.ports.clients import (
    BalanceHistoryResult,
    LocationCandidate,
    LocationResolveResult,
)
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import PostgresConfigRepository, RuntimeConfigStore
from shared.ids import generate_id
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


async def test_3_3_fix3_03_legacy_prechecks_uses_balance_history_and_degrades() -> None:
    """Case 3.3-fix3#03: has_paid_credits from balance-history; degrades on error."""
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

        from conversation_brain.domain.flows.legacy_flow import (
            evaluate_legacy_prechecks as orig_precheck,
        )

        seen_has_paid: list[bool] = []

        def _spy_precheck(*args: Any, **kwargs: Any) -> Any:
            if "has_paid_credits" in kwargs:
                seen_has_paid.append(bool(kwargs.get("has_paid_credits")))
            return orig_precheck(*args, **kwargs)

        target = (
            "conversation_brain.application.process_turn_use_case."
            "evaluate_legacy_prechecks"
        )

        scenarios = [
            (
                "paid",
                BalanceHistoryResult(
                    available_credits=25, held_credits=0, welcome_granted=True
                ),
                None,
            ),
            (
                "zero",
                BalanceHistoryResult(
                    available_credits=0, held_credits=0, welcome_granted=True
                ),
                None,
            ),
            (
                "error",
                BalanceHistoryResult(
                    available_credits=99, held_credits=0, welcome_granted=True
                ),
                RuntimeError("orders down"),
            ),
        ]

        for _label, bh_result, bh_error in scenarios:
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
                text="Payment link bhejo",
            )
            orders = FakeOrdersClient()
            orders.default_balance_history = bh_result
            orders.balance_history_error = bh_error

            uc = ProcessTurnUseCase(
                uow_factory=uow_factory,
                gateway_client=FakeMessagingGatewayClient(),
                alert_sink=FakeAlertSink(),
                config_store=config_store,
                llm_client=FakeLlmClient(),
                voice_client=FakeVoiceSpeechClient(),
                astrology_client=FakeAstrologyClient(),
                orders_client=orders,
                media_client=FakeMediaClient(),
            )
            with patch(target, _spy_precheck):
                await uc.claim_and_process_next()

            assert not any(
                c.get("action_type") == "paid_probe" for c in orders.entitlement_calls
            )
            assert len(orders.balance_history_calls) == 1

        assert seen_has_paid == [True, False, False]
    finally:
        await engine.dispose()


async def test_3_3_fix3_04_conv_v2_coordinates_gate_resolves_and_confirms() -> None:
    """Case 3.3-fix3#04: Missing coords resolved via astrology before confirming."""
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
                    resolved_city=None,
                    latitude=None,
                    longitude=None,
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
            text="Subah lagbhag 7 baje, Jaipur",
        )
        astro = FakeAstrologyClient()
        astro.location_responses["jaipur"] = LocationResolveResult(
            match_type="exact",
            resolved=LocationCandidate(
                city="Jaipur",
                district="Jaipur",
                state="Rajasthan",
                latitude=26.9124,
                longitude=75.7873,
                timezone="Asia/Kolkata",
            ),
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
                        "raw_birthplace": "Jaipur",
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
            astrology_client=astro,
            orders_client=FakeOrdersClient(),
            media_client=FakeMediaClient(),
        )
        await uc.claim_and_process_next()

        assert any(
            c.get("query", "").strip().lower() == "jaipur" for c in astro.resolve_calls
        )
        async with async_sf() as session:
            prof = await session.get(BirthProfileModel, pid)
            assert prof is not None
            assert prof.resolved_city == "Jaipur"
            assert prof.latitude == 26.9124
            assert prof.longitude == 75.7873
            assert prof.timezone == "Asia/Kolkata"
            assert prof.confirmation_status == "confirmed"

            st = await session.get(ConversationStateModel, uid)
            assert st is not None
            assert st.stage == FlowStage.PROBING.value
    finally:
        await engine.dispose()


async def test_3_3_fix3_05_conv_v2_coordinates_gate_blocks_ambiguous_and_error() -> (
    None
):
    """Case 3.3-fix3#05: Ambiguous or failing resolve blocks confirm & PROBING."""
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

        outcomes: list[LocationResolveResult | Exception] = [
            LocationResolveResult(match_type="ambiguous", resolved=None, candidates=()),
            RuntimeError("astrology unavailable"),
        ]

        for outcome in outcomes:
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
                        display_name="Asha",
                        birth_date=date(1992, 5, 10),
                        birth_time=time(7, 0),
                        time_accuracy="Approximate",
                        raw_birthplace="Rampur",
                        resolved_city=None,
                        latitude=None,
                        longitude=None,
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
                text="Rampur, subah 7 baje lagbhag",
            )
            astro = FakeAstrologyClient()
            astro.location_responses["rampur"] = outcome
            llm = FakeLlmClient()
            llm.responses_by_task_type["live_agent"] = [
                {
                    "status": "Success",
                    "result_json": {
                        "reply_text": "Rampur kaunsa state hai ji?",
                        "extracted": {
                            "birth_time": "07:00",
                            "time_accuracy": "approximate",
                            "raw_birthplace": "Rampur",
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
                astrology_client=astro,
                orders_client=FakeOrdersClient(),
                media_client=FakeMediaClient(),
            )
            await uc.claim_and_process_next()

            async with async_sf() as session:
                prof = await session.get(BirthProfileModel, pid)
                assert prof is not None
                assert prof.confirmation_status == "collecting"
                assert prof.latitude is None

                st = await session.get(ConversationStateModel, uid)
                assert st is not None
                assert st.stage == FlowStage.BIRTH_COLLECTION.value
    finally:
        await engine.dispose()


async def test_3_3_fix3_06_orders_http_calls_run_outside_active_uow() -> None:
    """Case 3.3-fix3#06: No orders HTTP call runs inside an active DB UoW."""
    db_url = _test_db_url()
    await _run_migrations(db_url)
    engine = create_async_engine(db_url)
    async_sf: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, expire_on_commit=False
    )
    try:
        active_uow_count = 0

        class _InstrumentedUoW(SqlAlchemyBrainUnitOfWork):
            async def __aenter__(self) -> SqlAlchemyBrainUnitOfWork:
                nonlocal active_uow_count
                entered = await super().__aenter__()
                active_uow_count += 1
                return entered

            async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
                nonlocal active_uow_count
                try:
                    await super().__aexit__(exc_type, exc, tb)
                finally:
                    active_uow_count -= 1

        def uow_factory() -> SqlAlchemyBrainUnitOfWork:
            return _InstrumentedUoW(async_sf)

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
                    pending_payment_order_id="ord_prev_1",
                    live_sheet_json={"pending_payment_pack_id": "pack_3_questions"},
                )
            )
            await uow.memories.create(UserLongTermMemory(user_id=uid))
            await uow.commit()

        await _enqueue_text_turn(
            uow_factory,
            user_id=uid,
            phone=phone,
            text="Payment link dobara bhejo",
        )

        observed: list[tuple[str, int]] = []

        class _SpyOrdersClient(FakeOrdersClient):
            async def get_balance_history(
                self,
                *,
                user_id: str,
                limit: int = 1,
                trace_id: str | None = None,
            ) -> BalanceHistoryResult:
                observed.append(("get_balance_history", active_uow_count))
                return BalanceHistoryResult(
                    available_credits=0, held_credits=0, welcome_granted=True
                )

            async def get_catalog_offers(
                self,
                *,
                user_id: str | None = None,
                trace_id: str | None = None,
            ) -> list[dict[str, Any]]:
                observed.append(("get_catalog_offers", active_uow_count))
                return [
                    {"pack_id": "pack_1_question", "price_inr": 99},
                    {"pack_id": "pack_3_questions", "price_inr": 199},
                ]

            async def start_payment(
                self,
                *,
                user_id: str,
                pack_id: str,
                idempotency_key: str,
                trace_id: str | None = None,
            ) -> dict[str, Any]:
                observed.append(("start_payment", active_uow_count))
                return {
                    "status": "Success",
                    "order_id": "ord_resent_1",
                    "payment_url": "https://pay.example.com/ord_resent_1",
                }

        llm = FakeLlmClient()
        llm.responses_by_task_type["live_agent"] = [
            {
                "status": "Success",
                "result_json": {
                    "reply_text": "Shadow reply",
                    "actions": [],
                    "reasoning_summary": "shadow",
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
            orders_client=_SpyOrdersClient(),
            media_client=FakeMediaClient(),
        )
        await uc.claim_and_process_next()

        called_methods = {name for name, _ in observed}
        assert "get_balance_history" in called_methods
        assert "get_catalog_offers" in called_methods
        assert "start_payment" in called_methods
        for name, depth in observed:
            assert depth == 0, f"{name} ran inside active UoW (depth={depth})"
    finally:
        await engine.dispose()


async def test_3_3_fix3_07_resend_payment_link_preserves_prior_pack_id() -> None:
    """Case 3.3-fix3#07: Resend uses pending_payment_pack_id, else offers[0]."""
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

        class _RecordingOrdersClient(FakeOrdersClient):
            def __init__(self) -> None:
                super().__init__()
                self.started_pack_ids: list[str] = []

            async def get_catalog_offers(
                self,
                *,
                user_id: str | None = None,
                trace_id: str | None = None,
            ) -> list[dict[str, Any]]:
                return [
                    {"pack_id": "pack_1_question", "price_inr": 99},
                    {"pack_id": "pack_3_questions", "price_inr": 199},
                ]

            async def start_payment(
                self,
                *,
                user_id: str,
                pack_id: str,
                idempotency_key: str,
                trace_id: str | None = None,
            ) -> dict[str, Any]:
                self.started_pack_ids.append(pack_id)
                return {
                    "status": "Success",
                    "order_id": "ord_resent_2",
                    "payment_url": "https://pay.example.com/ord_resent_2",
                }

        cases = [
            (
                "ord_prev_3q",
                {"pending_payment_pack_id": "pack_3_questions"},
                "pack_3_questions",
            ),
            (
                "ord_prev_none",
                {},
                "pack_1_question",
            ),
        ]
        for pending_order_id, live_sheet, expected_pack in cases:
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
                        pending_payment_order_id=pending_order_id,
                        live_sheet_json=live_sheet,
                    )
                )
                await uow.memories.create(UserLongTermMemory(user_id=uid))
                await uow.commit()

            await _enqueue_text_turn(
                uow_factory,
                user_id=uid,
                phone=phone,
                text="Payment link dobara bhejo",
            )
            orders = _RecordingOrdersClient()
            uc = ProcessTurnUseCase(
                uow_factory=uow_factory,
                gateway_client=FakeMessagingGatewayClient(),
                alert_sink=FakeAlertSink(),
                config_store=config_store,
                llm_client=FakeLlmClient(),
                voice_client=FakeVoiceSpeechClient(),
                astrology_client=FakeAstrologyClient(),
                orders_client=orders,
                media_client=FakeMediaClient(),
            )
            await uc.claim_and_process_next()
            assert orders.started_pack_ids == [expected_pack]
    finally:
        await engine.dispose()


async def test_3_3_fix3_08_live_stack_readyz_and_balance_history() -> None:
    """Case 3.3-fix3#08: Live local stack /readyz and balance-history endpoint."""
    internal_api_key = os.environ.get("INTERNAL_API_KEY", "change-me-internal-api-key")
    async with httpx.AsyncClient(timeout=5.0) as client:
        for url in (
            "http://127.0.0.1:8003/readyz",
            "http://127.0.0.1:8004/readyz",
            "http://127.0.0.1:8006/readyz",
        ):
            resp = await client.get(url)
            assert resp.status_code == 200, f"{url} returned {resp.status_code}"

        bh_resp = await client.get(
            "http://127.0.0.1:8006/v1/users/usr_fix3_probe/balance-history",
            params={"limit": 1},
            headers={
                "X-Internal-Api-Key": internal_api_key,
                "X-Caller-Service": "conversation-brain",
                "X-Trace-Id": generate_id("trc_"),
            },
        )
        assert bh_resp.status_code == 200
        body = bh_resp.json()
        assert body["status"] == "Success"
        wallet = body["data"]["wallet"]
        assert wallet["available_credits"] == 0
        assert wallet["welcome_granted"] is False
