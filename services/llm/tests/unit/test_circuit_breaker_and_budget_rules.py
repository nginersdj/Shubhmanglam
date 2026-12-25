"""Unit tests for circuit breaker, cache keys, IST periods & budgets (1.3b#1-#3)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from llm_service.domain.entities import (
    BudgetCounter,
    BudgetPeriodType,
    BudgetPolicy,
    BudgetScopeType,
    ChatMessage,
    ExecutionMode,
    ExpectedOutputFormat,
    MessageRole,
)
from llm_service.domain.rules import (
    build_response_cache_key,
    compute_ist_period_keys,
    evaluate_budget_state,
)
from llm_service.domain.state_machine import (
    CircuitBreakerState,
    CircuitState,
    record_circuit_failure,
    record_circuit_success,
)


def test_1_3b_1_circuit_breaker_pure_state_transitions() -> None:
    """1.3b#1: Pure CircuitBreakerState transitions across CLOSED/OPEN/HALF_OPEN."""
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC)
    initial = CircuitBreakerState()

    # (a) 2 retryable failures from CLOSED -> stays CLOSED with consecutive_failures=2
    t1 = record_circuit_failure(initial, now=now, failure_threshold=3, cooldown_sec=60)
    assert t1.next_state.state == CircuitState.CLOSED
    assert t1.next_state.consecutive_failures == 1
    assert t1.next_state.open_until is None
    assert t1.opened is False

    t2 = record_circuit_failure(
        t1.next_state, now=now, failure_threshold=3, cooldown_sec=60
    )
    assert t2.next_state.state == CircuitState.CLOSED
    assert t2.next_state.consecutive_failures == 2
    assert t2.next_state.open_until is None
    assert t2.opened is False

    # (b) 3rd retryable failure from CLOSED -> OPEN with open_until = now + 60s
    t3 = record_circuit_failure(
        t2.next_state, now=now, failure_threshold=3, cooldown_sec=60
    )
    assert t3.next_state.state == CircuitState.OPEN
    assert t3.next_state.consecutive_failures == 3
    assert t3.next_state.open_until == now + timedelta(seconds=60)
    assert t3.opened is True

    # (c) 1 ProviderAuthError (immediate_open=True) from CLOSED -> OPEN immediately
    t_auth = record_circuit_failure(
        initial,
        now=now,
        failure_threshold=3,
        cooldown_sec=60,
        immediate_open=True,
    )
    assert t_auth.next_state.state == CircuitState.OPEN
    assert t_auth.next_state.open_until == now + timedelta(seconds=60)
    assert t_auth.opened is True

    # (d) HALF_OPEN probe success -> resets to CLOSED
    half_open = CircuitBreakerState(
        state=CircuitState.HALF_OPEN,
        consecutive_failures=3,
        open_until=now - timedelta(seconds=1),
        probe_expires_at=now + timedelta(seconds=90),
    )
    t_ok = record_circuit_success(half_open)
    assert t_ok.next_state.state == CircuitState.CLOSED
    assert t_ok.next_state.consecutive_failures == 0
    assert t_ok.next_state.open_until is None
    assert t_ok.next_state.probe_expires_at is None
    assert t_ok.opened is False

    # (e) HALF_OPEN probe failure -> returns to OPEN with open_until = now + 60s
    t_half_fail = record_circuit_failure(
        half_open, now=now, failure_threshold=3, cooldown_sec=60
    )
    assert t_half_fail.next_state.state == CircuitState.OPEN
    assert t_half_fail.next_state.open_until == now + timedelta(seconds=60)
    assert t_half_fail.opened is True

    # (f) ProviderRefusalError (ignore_failure=True) -> no increment, stays CLOSED
    t_refusal = record_circuit_failure(
        t2.next_state,
        now=now,
        failure_threshold=3,
        cooldown_sec=60,
        ignore_failure=True,
    )
    assert t_refusal.next_state.state == CircuitState.CLOSED
    assert t_refusal.next_state.consecutive_failures == 2
    assert t_refusal.next_state.open_until is None
    assert t_refusal.opened is False


def test_1_3b_2_cache_key_determinism_and_ist_period_rollover() -> None:
    """1.3b#2: Canonical JSON cache key + Asia/Kolkata midnight boundary."""
    base_inputs = (ChatMessage(role=MessageRole.USER, content="Namaste ji"),)
    schema_a = {
        "type": "object",
        "required": ["reply"],
        "properties": {"reply": {"type": "string"}, "score": {"type": "integer"}},
    }
    schema_b = {
        "properties": {"score": {"type": "integer"}, "reply": {"type": "string"}},
        "required": ["reply"],
        "type": "object",
    }

    k1 = build_response_cache_key(
        task_type="script_rewrite",
        execution_mode=ExecutionMode.LIVE,
        instructions="Rewrite into Devanagari.",
        inputs=base_inputs,
        expected_output_format=ExpectedOutputFormat.STRUCTURED_JSON,
        output_schema=schema_a,
        variability=0.2,
        max_output_tokens=600,
    )
    k2 = build_response_cache_key(
        task_type="script_rewrite",
        execution_mode=ExecutionMode.LIVE,
        instructions="Rewrite into Devanagari.",
        inputs=base_inputs,
        expected_output_format=ExpectedOutputFormat.STRUCTURED_JSON,
        output_schema=schema_b,
        variability=0.2,
        max_output_tokens=600,
    )
    assert k1.startswith("llm:cache:")
    assert len(k1.removeprefix("llm:cache:")) == 64
    assert k1 == k2

    # Changing variability, max_output_tokens, execution_mode, or inputs changes key
    k_var = build_response_cache_key(
        task_type="script_rewrite",
        execution_mode=ExecutionMode.LIVE,
        instructions="Rewrite into Devanagari.",
        inputs=base_inputs,
        expected_output_format=ExpectedOutputFormat.STRUCTURED_JSON,
        output_schema=schema_a,
        variability=0.5,
        max_output_tokens=600,
    )
    k_len = build_response_cache_key(
        task_type="script_rewrite",
        execution_mode=ExecutionMode.LIVE,
        instructions="Rewrite into Devanagari.",
        inputs=base_inputs,
        expected_output_format=ExpectedOutputFormat.STRUCTURED_JSON,
        output_schema=schema_a,
        variability=0.2,
        max_output_tokens=800,
    )
    k_mode = build_response_cache_key(
        task_type="script_rewrite",
        execution_mode=ExecutionMode.OFFLINE,
        instructions="Rewrite into Devanagari.",
        inputs=base_inputs,
        expected_output_format=ExpectedOutputFormat.STRUCTURED_JSON,
        output_schema=schema_a,
        variability=0.2,
        max_output_tokens=600,
    )
    k_inp = build_response_cache_key(
        task_type="script_rewrite",
        execution_mode=ExecutionMode.LIVE,
        instructions="Rewrite into Devanagari.",
        inputs=(ChatMessage(role=MessageRole.USER, content="Different input"),),
        expected_output_format=ExpectedOutputFormat.STRUCTURED_JSON,
        output_schema=schema_a,
        variability=0.2,
        max_output_tokens=600,
    )
    assert len({k1, k_var, k_len, k_mode, k_inp}) == 5

    # (b) IST midnight: 18:29:59Z = 23:59:59 IST; 18:30:00Z = 00:00:00 IST next day
    before_midnight = datetime(2026, 6, 1, 18, 29, 59, tzinfo=UTC)
    at_midnight = datetime(2026, 6, 1, 18, 30, 0, tzinfo=UTC)
    assert compute_ist_period_keys(before_midnight) == ("2026-06-01", "2026-06")
    assert compute_ist_period_keys(at_midnight) == ("2026-06-02", "2026-06")


def test_1_3b_3_budget_evaluation_thresholds_and_unlimited_caps() -> None:
    """1.3b#3: Budget evaluation at 74.9%, 75%, 90%, 100%, call cap, and unlimited."""
    stamped = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
    policy = BudgetPolicy(
        policy_id="pol_test_1",
        scope_type=BudgetScopeType.SOURCE_TAG,
        scope_value="whatsapp",
        period_type=BudgetPeriodType.DAILY,
        max_spend_usd_micros=1_000_000,
        max_call_count=10,
        warn_threshold_1_pct=75,
        warn_threshold_2_pct=90,
        is_enabled=True,
    )

    # (a) 749_999 -> no alerts, not exceeded
    ev_a = evaluate_budget_state(
        policy,
        BudgetCounter(
            policy_id=policy.policy_id,
            period_key="2026-06-01",
            spend_usd_micros=749_999,
            call_count=3,
        ),
    )
    assert ev_a.hard_stop_exceeded is False
    assert ev_a.trigger_warn_1 is False
    assert ev_a.trigger_warn_2 is False

    # (b) 750_000 -> warn_1 only when warn_1_alerted_at is None
    ev_b1 = evaluate_budget_state(
        policy,
        BudgetCounter(
            policy_id=policy.policy_id,
            period_key="2026-06-01",
            spend_usd_micros=750_000,
            call_count=4,
            warn_1_alerted_at=None,
        ),
    )
    assert ev_b1.hard_stop_exceeded is False
    assert ev_b1.trigger_warn_1 is True
    assert ev_b1.trigger_warn_2 is False

    ev_b2 = evaluate_budget_state(
        policy,
        BudgetCounter(
            policy_id=policy.policy_id,
            period_key="2026-06-01",
            spend_usd_micros=750_000,
            call_count=4,
            warn_1_alerted_at=stamped,
        ),
    )
    assert ev_b2.trigger_warn_1 is False

    # (c) 900_000 -> warn_2 only when warn_2_alerted_at is None
    ev_c1 = evaluate_budget_state(
        policy,
        BudgetCounter(
            policy_id=policy.policy_id,
            period_key="2026-06-01",
            spend_usd_micros=900_000,
            call_count=5,
            warn_1_alerted_at=stamped,
            warn_2_alerted_at=None,
        ),
    )
    assert ev_c1.hard_stop_exceeded is False
    assert ev_c1.trigger_warn_1 is False
    assert ev_c1.trigger_warn_2 is True

    ev_c2 = evaluate_budget_state(
        policy,
        BudgetCounter(
            policy_id=policy.policy_id,
            period_key="2026-06-01",
            spend_usd_micros=900_000,
            call_count=5,
            warn_1_alerted_at=stamped,
            warn_2_alerted_at=stamped,
        ),
    )
    assert ev_c2.trigger_warn_2 is False

    # (d) spend >= 1_000_000 OR call_count >= 10 -> hard stop exceeded
    ev_d_spend = evaluate_budget_state(
        policy,
        BudgetCounter(
            policy_id=policy.policy_id,
            period_key="2026-06-01",
            spend_usd_micros=1_000_000,
            call_count=5,
        ),
    )
    assert ev_d_spend.hard_stop_exceeded is True

    ev_d_calls = evaluate_budget_state(
        policy,
        BudgetCounter(
            policy_id=policy.policy_id,
            period_key="2026-06-01",
            spend_usd_micros=100_000,
            call_count=10,
        ),
    )
    assert ev_d_calls.hard_stop_exceeded is True

    # (e) None caps -> unlimited
    unlimited = BudgetPolicy(
        policy_id="pol_unlimited",
        scope_type=BudgetScopeType.GLOBAL,
        scope_value="*",
        period_type=BudgetPeriodType.MONTHLY,
        max_spend_usd_micros=None,
        max_call_count=None,
    )
    ev_e = evaluate_budget_state(
        unlimited,
        BudgetCounter(
            policy_id=unlimited.policy_id,
            period_key="2026-06",
            spend_usd_micros=999_999_999,
            call_count=999_999,
        ),
    )
    assert ev_e.hard_stop_exceeded is False
    assert ev_e.trigger_warn_1 is False
    assert ev_e.trigger_warn_2 is False
