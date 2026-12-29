"""Unit tests for C2.3a: FlowNode graph, FlowRunner, StageTransitionGuard.

Covers approved cases:
- C2.3a-01: Declarative default flow sequence & Mermaid diagram export
- C2.3a-02: FlowRunner order, short-circuit on handled=True, NodeTrace structlog
- C2.3a-04: ALLOWED_STAGE_TRANSITIONS valid edges & idempotent self-transitions
- C2.3a-05: Disallowed transition with STRICT_STAGE_TRANSITIONS=true raises error
- C2.3a-06: Disallowed transition with strict=false logs, alerts & applies
- C2.3a-08: DelayedFlowUseCase post_payment_settle transitions to PAID_PROBING
- C2.3a-15: Unexpected FlowNode / Phase B error releases DB lock & logs trace/turn
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import structlog.testing
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeMessagingGatewayClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.application.delayed_flow_use_case import DelayedFlowUseCase
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.copy import MessageKey, render_reply
from conversation_brain.domain.entities import (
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
    TurnStatus,
)
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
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


def _seed_user(
    store: InMemoryBrainStore,
    *,
    stage: FlowStage = FlowStage.POST_OVERVIEW,
    has_received_free_overview: bool = True,
    consent_status: ConsentStatus = ConsentStatus.ACCEPTED,
    pending_payment_question: str | None = "Mera career kaisa rahega?",
) -> str:
    uid = generate_id("usr_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=consent_status,
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        stage=stage,
        has_received_free_overview=has_received_free_overview,
        pending_payment_question=pending_payment_question,
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid)
    return uid


class _SpyReadingOrchestrator:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def execute_reading(self, req: Any) -> None:
        self.calls.append({"req": req})

    async def start_post_payment_reading(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)


class _LockTrackingUoW(InMemoryBrainUnitOfWork):
    """Wraps InMemoryBrainUnitOfWork to track whether a FOR UPDATE lock is active."""

    def __init__(self, store: InMemoryBrainStore, lock_tracker: list[bool]) -> None:
        super().__init__(store)
        self._lock_tracker = lock_tracker
        self.in_lock = False
        self.rolled_back = False

        orig_get_for_update = self.states.get_for_update

        async def _tracked_get_for_update(user_id: str) -> Any:
            self.in_lock = True
            self._lock_tracker.append(True)
            return await orig_get_for_update(user_id)

        self.states.get_for_update = _tracked_get_for_update  # type: ignore[method-assign]

    async def commit(self) -> None:
        await super().commit()
        self.in_lock = False
        self._lock_tracker.append(False)

    async def rollback(self) -> None:
        await super().rollback()
        self.in_lock = False
        self.rolled_back = True
        self._lock_tracker.append(False)


def test_c2_3a_01_default_flow_graph_and_mermaid_export() -> None:
    """Case C2.3a-01 (CHG-002#3, conversation-brain#28, REQ-CONV-029)."""
    from conversation_brain.domain.flows.engine import export_mermaid
    from conversation_brain.domain.flows.graph_default import build_default_flow

    nodes = build_default_flow()
    assert len(nodes) >= 8, "Expected ordered FlowNodes covering all turn steps"

    node_names = [node.name for node in nodes]
    assert len(node_names) == len(set(node_names)), "FlowNode names must be unique"

    # Verify major domain steps are represented in the default flow sequence.
    joined = " ".join(name.lower() for name in node_names)
    for keyword in ("gate", "language", "utr", "birth", "probing", "reading"):
        assert keyword in joined, f"Missing '{keyword}' node in {node_names}"

    mermaid = export_mermaid(nodes)
    first_line = mermaid.strip().splitlines()[0]
    assert first_line.startswith(("flowchart", "graph")), (
        f"Mermaid export must start with flowchart/graph, got: {first_line!r}"
    )
    for name in node_names:
        assert name in mermaid, f"Node {name!r} missing from Mermaid export:\n{mermaid}"
    assert "-->" in mermaid, "Mermaid export must contain directed edges"


async def test_c2_3a_02_flow_runner_short_circuit_and_node_trace() -> None:
    """Case C2.3a-02 (CHG-002#3, conversation-brain#28, D-082)."""
    from conversation_brain.domain.flows.engine import (
        FlowRunner,
        NodeOutcome,
        NodeResult,
        TurnContext,
    )

    executed: list[str] = []

    class _ContinueNode:
        name = "step_one_continue"

        async def run(self, ctx: TurnContext) -> NodeResult:
            executed.append(self.name)
            return NodeResult(outcome=NodeOutcome.CONTINUE)

    class _HandleNode:
        name = "step_two_handle"

        async def run(self, ctx: TurnContext) -> NodeResult:
            executed.append(self.name)
            return NodeResult(outcome=NodeOutcome.HANDLED)

    class _SkippedNode:
        name = "step_three_skipped"

        async def run(self, ctx: TurnContext) -> NodeResult:
            executed.append(self.name)
            return NodeResult(outcome=NodeOutcome.CONTINUE)

    runner = FlowRunner([_ContinueNode(), _HandleNode(), _SkippedNode()])
    ctx = TurnContext(turn_id="trn_test_1", user_id="usr_test_1", trace_id="trc_test_1")

    with structlog.testing.capture_logs() as logs:
        trace = await runner.run(ctx)

    assert executed == ["step_one_continue", "step_two_handle"]
    assert len(trace.entries) == 3
    by_name = {entry.node: entry for entry in trace.entries}
    assert by_name["step_one_continue"].outcome == NodeOutcome.CONTINUE
    assert by_name["step_two_handle"].outcome == NodeOutcome.HANDLED
    assert by_name["step_three_skipped"].outcome == NodeOutcome.SKIP
    assert by_name["step_one_continue"].elapsed_ms >= 0.0
    assert by_name["step_two_handle"].elapsed_ms >= 0.0

    # Ensure structured trace log emitted by FlowRunner/use case carries trace info.
    assert any(
        "node_trace" in str(ev.get("event", "")).lower() or "nodes" in ev for ev in logs
    ), f"Expected structured node_trace log entry, got: {logs}"


def test_c2_3a_04_allowed_stage_transitions_and_self_transitions() -> None:
    """Case C2.3a-04 (CHG-002#4, conversation-brain.md §7.3, D-083)."""
    from conversation_brain.domain.flows.transitions import (
        ALLOWED_STAGE_TRANSITIONS,
        StageTransitionGuard,
    )

    valid_edges: list[tuple[FlowStage, FlowStage]] = [
        (FlowStage.ONBOARDING, FlowStage.BIRTH_COLLECTION),
        (FlowStage.BIRTH_COLLECTION, FlowStage.CITY_DISAMBIGUATION),
        (FlowStage.CITY_DISAMBIGUATION, FlowStage.BIRTH_COLLECTION),
        (FlowStage.BIRTH_COLLECTION, FlowStage.PROBING),
        (FlowStage.BIRTH_COLLECTION, FlowStage.POST_OVERVIEW),
        (FlowStage.PROBING, FlowStage.BIRTH_COLLECTION),
        (FlowStage.PROBING, FlowStage.GENERATING_READING),
        (FlowStage.GENERATING_READING, FlowStage.POST_OVERVIEW),
        (FlowStage.POST_OVERVIEW, FlowStage.BIRTH_COLLECTION),
        (FlowStage.POST_OVERVIEW, FlowStage.GENERATING_READING),
        (FlowStage.POST_OVERVIEW, FlowStage.AWAITING_PRECAUTIONARY_CONFIRM),
        (FlowStage.POST_OVERVIEW, FlowStage.PAID_PROBING),
        (FlowStage.AWAITING_PRECAUTIONARY_CONFIRM, FlowStage.GENERATING_READING),
        (FlowStage.AWAITING_PRECAUTIONARY_CONFIRM, FlowStage.POST_OVERVIEW),
        (FlowStage.PAID_PROBING, FlowStage.AWAITING_PRECAUTIONARY_CONFIRM),
        (FlowStage.PAID_PROBING, FlowStage.GENERATING_READING),
        (FlowStage.PAID_PROBING, FlowStage.POST_OVERVIEW),
    ]

    for src, dst in valid_edges:
        assert dst in ALLOWED_STAGE_TRANSITIONS[src], (
            f"Missing edge {src.value} -> {dst.value} in ALLOWED_STAGE_TRANSITIONS"
        )

    for strict in (True, False):
        guard = StageTransitionGuard(strict=strict)
        for src, dst in valid_edges:
            state = ConversationState(user_id="usr_1", stage=src)
            guard.transition(state, dst, reason=f"test_{src.value}_to_{dst.value}")
            assert state.stage == dst

        # Idempotent self-transitions always succeed.
        for stage in FlowStage:
            state = ConversationState(user_id="usr_1", stage=stage)
            guard.transition(state, stage, reason="idempotent_self")
            assert state.stage == stage


def test_c2_3a_05_disallowed_transition_strict_raises_and_preserves_stage() -> None:
    """Case C2.3a-05 (CHG-002#4, D-082, D-083): strict=True raises."""
    from conversation_brain.domain.flows.transitions import (
        InvalidStageTransitionError,
        StageTransitionGuard,
    )

    guard = StageTransitionGuard(strict=True)
    for src, dst in [
        (FlowStage.ONBOARDING, FlowStage.PAID_PROBING),
        (FlowStage.ONBOARDING, FlowStage.GENERATING_READING),
    ]:
        state = ConversationState(user_id="usr_strict", stage=src)
        with pytest.raises(InvalidStageTransitionError):
            guard.transition(state, dst, reason="illegal_jump")
        assert state.stage == src


def test_c2_3a_06_disallowed_transition_non_strict_logs_alerts_and_applies() -> None:
    """Case C2.3a-06 (CHG-002#4, D-082, D-083): strict=False logs, alerts, applies."""
    from conversation_brain.domain.flows.transitions import StageTransitionGuard

    alerts = FakeAlertSink()
    guard = StageTransitionGuard(strict=False, alert_sink=alerts)
    state = ConversationState(user_id="usr_prod", stage=FlowStage.ONBOARDING)

    with structlog.testing.capture_logs() as logs:
        guard.transition(state, FlowStage.PAID_PROBING, reason="prod_recovery")

    assert state.stage == FlowStage.PAID_PROBING
    assert any(
        ev.get("log_level") == "error" or "invalid" in str(ev.get("event", "")).lower()
        for ev in logs
    ), f"Expected structured error log, got: {logs}"
    assert len(alerts.emitted) == 1, "Expected AlertSink to receive 1 alert"


async def test_c2_3a_08_delayed_flow_post_payment_settle_paid_probing() -> None:
    """Case C2.3a-08 (CHG-002#4, conversation-brain.md §6.7, D-082)."""
    store = InMemoryBrainStore()
    uid = _seed_user(store, stage=FlowStage.POST_OVERVIEW)
    store.delayed_jobs["djob_probe"] = DelayedFlowJob(
        job_id="djob_probe",
        user_id=uid,
        job_type="post_payment_settle",
        run_at=FIXED_NOW - timedelta(seconds=1),
        status=DelayedJobStatus.PENDING,
    )
    gw = FakeMessagingGatewayClient()
    spy = _SpyReadingOrchestrator()

    await DelayedFlowUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        reading_orchestrator=spy,
        config_store=_make_config_store(
            {"paid_probe_enabled": True, "paid_probe_timeout_sec": 120}
        ),
        clock=lambda: FIXED_NOW,
    ).run_due_jobs()

    assert store.states[uid].stage == FlowStage.PAID_PROBING
    assert len(gw.sent_messages) == 1
    expected_copy = render_reply(MessageKey.PROBING_PAID_PROBE, "hinglish").text
    assert gw.sent_messages[0].text == expected_copy
    timeout_jobs = [
        j for j in store.delayed_jobs.values() if j.job_type == "paid_probe_timeout"
    ]
    assert len(timeout_jobs) == 1
    assert timeout_jobs[0].run_at == FIXED_NOW + timedelta(seconds=120)
    assert spy.calls == []


async def test_c2_3a_15_flow_node_error_releases_lock_and_logs_trace() -> None:
    """Case C2.3a-15 (CHG-002#3, CHG-002#6): Failure never leaks FOR UPDATE lock."""
    store = InMemoryBrainStore()
    uid = _seed_user(store, stage=FlowStage.BIRTH_COLLECTION)
    turn_id = generate_id("trn_")
    trace_id = generate_id("trc_")
    store.turn_queue[turn_id] = TurnQueueItem(
        turn_id=turn_id,
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        payload_json={"items": [{"type": "text", "text": "hello"}]},
        status=TurnStatus.QUEUED,
        trace_id=trace_id,
    )

    active_uows: list[_LockTrackingUoW] = []
    lock_events: list[bool] = []

    def _uow_factory() -> _LockTrackingUoW:
        uow = _LockTrackingUoW(store, lock_events)
        active_uows.append(uow)
        return uow

    class _BoomGateway(FakeMessagingGatewayClient):
        async def send_message(self, **kwargs: Any) -> Any:
            raise RuntimeError("boom in phase B")

    uc = ProcessTurnUseCase(
        uow_factory=_uow_factory,
        gateway_client=_BoomGateway(),
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store(),
        clock=lambda: FIXED_NOW,
    )

    with (
        structlog.testing.capture_logs() as logs,
        contextlib.suppress(RuntimeError),
    ):
        await uc.claim_and_process_next()

    assert all(not uow.in_lock for uow in active_uows), (
        "A FOR UPDATE UoW lock remained active after turn error"
    )
    assert any(
        ev.get("trace_id") == trace_id or ev.get("turn_id") == turn_id for ev in logs
    ), f"Expected log with trace_id/turn_id on error, got: {logs}"
