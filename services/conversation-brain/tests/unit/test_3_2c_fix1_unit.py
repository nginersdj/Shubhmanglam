"""Unit tests for Task 3.2c-fix1 (3.2c-fix1#02, #04, #08, #10)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Any

import structlog.testing
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeAstrologyClient,
    FakeLlmClient,
    FakeMediaClient,
    FakeMessagingGatewayClient,
    FakeOrdersClient,
    FakeVoiceSpeechClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.adapters.providers.fake_scripture_adapter import (
    FakeScriptureAdapter,
)
from conversation_brain.application.compaction_service import CompactionService
from conversation_brain.application.delayed_flow_use_case import DelayedFlowUseCase
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.bootstrap import build_container
from conversation_brain.domain.entities import (
    BirthProfile,
    ChatMessage,
    ConversationState,
    DelayedFlowJob,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    DelayedJobStatus,
    FlowStage,
    ProfileConfirmStatus,
    TurnStatus,
)
from conversation_brain.ports.clients import EntitlementCheckResult
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG, BrainSettings
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

FIXED_NOW = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)


def _make_config_store(overrides: dict[str, Any] | None = None) -> RuntimeConfigStore:
    merged = dict(DEFAULT_RUNTIME_CONFIG)
    if overrides:
        merged.update(overrides)
    return RuntimeConfigStore(
        InMemoryConfigRepository(merged),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )


def _seed_user_with_profile(
    store: InMemoryBrainStore,
    *,
    stage: FlowStage = FlowStage.POST_OVERVIEW,
    pending_payment_question: str | None = "Meri shaadi kab hogi?",
    active_paywall_order_id: str | None = None,
) -> tuple[str, str]:
    uid = generate_id("usr_")
    pid = generate_id("prf_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        active_profile_id=pid,
        reply_mode="text",
    )
    store.profiles[pid] = BirthProfile(
        profile_id=pid,
        user_id=uid,
        relationship="self",
        display_name="Aarav Sharma",
        birth_date=date(1992, 8, 15),
        birth_time=time(14, 30),
        time_accuracy="Exact",
        resolved_city="Jaipur",
        resolved_state="Rajasthan",
        latitude=26.9124,
        longitude=75.7873,
        kundli_id="knd_fix1_1",
        chart_media_id="med_chart_1",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        stage=stage,
        has_received_free_overview=True,
        pending_payment_question=pending_payment_question,
        pending_utr_claim=active_paywall_order_id is not None,
        pending_payment_order_id=active_paywall_order_id,
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid)
    return uid, pid


def test_3_2c_fix1_02_bootstrap_http_client_timeouts() -> None:
    """Case 3.2c-fix1#02: llm_http timeout is 130s and astro_http timeout is 25s."""
    store = InMemoryBrainStore()
    settings = BrainSettings(
        database_url="postgresql+asyncpg://postgres:postgres@localhost:5433/db_brain",
        internal_api_key="test-internal-key",
        admin_api_key="test-admin-key",
    )
    container = build_container(
        settings=settings,
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=FakeMessagingGatewayClient(),
        orders_client=FakeOrdersClient(),
        media_client=FakeMediaClient(),
        voice_client=FakeVoiceSpeechClient(),
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store(),
        db_healthcheck=lambda: _always_true(),
    )
    timeouts_by_base_url = {
        client._base_url: client._timeout_seconds
        for client in container.owned_http_clients
    }
    assert timeouts_by_base_url[settings.llm_service_url] == 130.0
    assert timeouts_by_base_url[settings.astrology_kundli_url] == 25.0


async def _always_true() -> bool:
    return True


async def test_3_2c_fix1_04_delayed_post_payment_respects_pre_payment_confirm() -> None:
    """Case 3.2c-fix1#04: real ReadingOrchestrator gates post-payment reading."""
    # Subcase (a): pre_payment_confirmed=False -> precautionary prompt, 0 hold reserved
    store_a = InMemoryBrainStore()
    uid_a, _ = _seed_user_with_profile(store_a)
    job_a = DelayedFlowJob(
        job_id=generate_id("djob_"),
        user_id=uid_a,
        job_type="post_payment_settle",
        payload_json={
            "question": "Meri shaadi kab hogi?",
            "pre_payment_confirmed": False,
        },
        run_at=FIXED_NOW,
        status=DelayedJobStatus.PENDING,
        created_at=FIXED_NOW,
    )
    store_a.delayed_jobs[job_a.job_id] = job_a
    gw_a = FakeMessagingGatewayClient()
    orders_a = FakeOrdersClient()
    orders_a.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=1,
        available_credits=3,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="deep_question",
    )
    pt_a = ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store_a),
        gateway_client=gw_a,
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store({"paid_probe_enabled": False}),
        llm_client=FakeLlmClient(),
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=FakeAstrologyClient(),
        orders_client=orders_a,
        media_client=FakeMediaClient(),
        scripture_port=FakeScriptureAdapter(),
        clock=lambda: FIXED_NOW,
    )
    uc_a = DelayedFlowUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store_a),
        gateway_client=gw_a,
        reading_orchestrator=pt_a.reading_orchestrator,
        config_store=_make_config_store({"paid_probe_enabled": False}),
        clock=lambda: FIXED_NOW,
    )
    processed_a = await uc_a.run_due_jobs()
    assert processed_a == 1
    assert orders_a.reserve_hold_calls == []
    assert store_a.states[uid_a].stage == FlowStage.AWAITING_PRECAUTIONARY_CONFIRM
    assert store_a.states[uid_a].active_hold_id is None
    assert len(gw_a.sent_messages) >= 1

    # Subcase (b): pre_payment_confirmed=True -> executes reading directly
    store_b = InMemoryBrainStore()
    uid_b, _ = _seed_user_with_profile(store_b)
    job_b = DelayedFlowJob(
        job_id=generate_id("djob_"),
        user_id=uid_b,
        job_type="post_payment_settle",
        payload_json={
            "question": "Meri shaadi kab hogi?",
            "pre_payment_confirmed": True,
        },
        run_at=FIXED_NOW,
        status=DelayedJobStatus.PENDING,
        created_at=FIXED_NOW,
    )
    store_b.delayed_jobs[job_b.job_id] = job_b
    gw_b = FakeMessagingGatewayClient()
    orders_b = FakeOrdersClient()
    orders_b.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=1,
        available_credits=3,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="deep_question",
    )
    pt_b = ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store_b),
        gateway_client=gw_b,
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store({"paid_probe_enabled": False}),
        llm_client=FakeLlmClient(),
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=FakeAstrologyClient(),
        orders_client=orders_b,
        media_client=FakeMediaClient(),
        scripture_port=FakeScriptureAdapter(),
        clock=lambda: FIXED_NOW,
    )
    uc_b = DelayedFlowUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store_b),
        gateway_client=gw_b,
        reading_orchestrator=pt_b.reading_orchestrator,
        config_store=_make_config_store({"paid_probe_enabled": False}),
        clock=lambda: FIXED_NOW,
    )
    processed_b = await uc_b.run_due_jobs()
    assert processed_b == 1
    assert len(orders_b.reserve_hold_calls) == 1
    assert store_b.states[uid_b].stage != FlowStage.AWAITING_PRECAUTIONARY_CONFIRM


async def test_3_2c_fix1_08_compaction_forwards_trace_and_turn_ids() -> None:
    """Case 3.2c-fix1#08: CompactionService.maybe_compact forwards trace/turn ids."""
    store = InMemoryBrainStore()
    uid, _ = _seed_user_with_profile(store)
    long_text = "x" * 20_000
    for idx in range(12):
        store.chat_messages.append(
            ChatMessage(
                id=generate_id("cmsg_"),
                user_id=uid,
                direction="inbound" if idx % 2 == 0 else "outbound",
                content_text=long_text,
                created_at=FIXED_NOW,
            )
        )
    llm = FakeLlmClient()
    service = CompactionService(
        llm_client=llm,
        alert_sink=FakeAlertSink(),
        context_window_tokens=16_000,
    )
    async with InMemoryBrainUnitOfWork(store) as uow:
        summary = await service.maybe_compact(
            uow,
            user_id=uid,
            trace_id="trc_1",
            turn_id="trn_1",
            threshold_pct=60,
        )
        await uow.commit()
    assert summary is not None
    assert len(llm.calls) == 1
    assert llm.calls[0]["trace_id"] == "trc_1"
    assert llm.calls[0]["turn_id"] == "trn_1"


class _SpyOrdersForUtr(FakeOrdersClient):
    async def submit_manual_claim(
        self,
        *,
        order_id: str,
        user_id: str,
        utr: str,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        return {"status": "Success", "order_id": order_id}


async def test_3_2c_fix1_10_utr_submission_does_not_log_raw_utr() -> None:
    """Case 3.2c-fix1#10: Raw UTR string never appears in captured INFO logs."""
    store = InMemoryBrainStore()
    uid, _ = _seed_user_with_profile(
        store,
        active_paywall_order_id="ord_utr_1",
    )
    raw_utr = "UTR123456789012"
    turn = TurnQueueItem(
        turn_id=generate_id("trn_"),
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        trace_id=generate_id("trc_"),
        payload_json={"items": [{"item_type": "text", "text": raw_utr}]},
        status=TurnStatus.QUEUED,
        created_at=FIXED_NOW,
    )
    store.turn_queue[turn.turn_id] = turn
    uc = ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=FakeMessagingGatewayClient(),
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store(),
        llm_client=FakeLlmClient(),
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=FakeAstrologyClient(),
        orders_client=_SpyOrdersForUtr(),
        media_client=FakeMediaClient(),
        scripture_port=FakeScriptureAdapter(),
        clock=lambda: FIXED_NOW,
    )
    with structlog.testing.capture_logs() as captured:
        await uc.claim_and_process_next()
    info_logs = [entry for entry in captured if entry.get("log_level") == "info"]
    assert info_logs
    for entry in info_logs:
        assert raw_utr not in str(entry)
