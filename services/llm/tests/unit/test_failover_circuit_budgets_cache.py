"""Unit tests for failover, circuit, kill switches, budgets, cache (1.3b#4-#10)."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
import structlog.testing
from llm_service.adapters.db.fake_uow import (
    build_test_harness,
    make_chat_profile,
    make_evaluation_profile,
    make_paid_reading_profile,
    make_script_rewrite_profile,
)
from llm_service.application.dto import GenerateCommand
from llm_service.domain.entities import (
    BudgetPeriodType,
    BudgetPolicy,
    BudgetScopeType,
    ChainTarget,
    ChatMessage,
    ExecutionMode,
    ExpectedOutputFormat,
    LlmStatus,
    MessageRole,
    ProviderName,
)
from llm_service.domain.errors import (
    AllProvidersFailedError,
    BudgetExceededError,
    FormattingError,
    ServiceDisabledError,
)
from llm_service.ports.providers import (
    ProviderAuthError,
    ProviderCallRequest,
    ProviderCallResponse,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)


def _cmd(
    *,
    task_type: str = "chat",
    execution_mode: ExecutionMode = ExecutionMode.LIVE,
    instructions: str = "Reply warmly as Pandit-ji.",
    user_text: str = "Namaste",
    expected_output_format: ExpectedOutputFormat = ExpectedOutputFormat.PLAIN_TEXT,
    output_schema: dict[str, object] | None = None,
    custom_time_limit_sec: int | None = None,
    allow_response_caching: bool = False,
    source_tag: str = "whatsapp",
    trace_id: str = "trc_unit_13b",
    turn_id: str | None = "trn_unit_13b",
) -> GenerateCommand:
    return GenerateCommand(
        task_type=task_type,
        execution_mode=execution_mode,
        instructions=instructions,
        inputs=(ChatMessage(role=MessageRole.USER, content=user_text),),
        expected_output_format=expected_output_format,
        output_schema=output_schema,
        variability=None,
        max_output_length=None,
        custom_time_limit_sec=custom_time_limit_sec,
        allow_response_caching=allow_response_caching,
        source_tag=source_tag,
        caller_service="conversation-brain",
        trace_id=trace_id,
        turn_id=turn_id,
    )


async def test_1_3b_4_ordered_3_provider_failover_and_all_failed_exhaustion() -> None:
    """1.3b#4: Primary->Backup1->Backup2 failover succeeds; exhaustion raises 503."""
    # (a) Primary timeout -> Backup 1 unavailable -> Backup 2 (gemini) succeeds
    harness_a = build_test_harness()
    harness_a.providers[ProviderName.ANTHROPIC].enqueue(
        ProviderTimeoutError("anthropic timeout")
    )
    harness_a.providers[ProviderName.OPENAI].enqueue(
        ProviderUnavailableError("openai 503")
    )
    harness_a.providers[ProviderName.GEMINI].enqueue(
        ProviderCallResponse(
            text="Backup 2 answer",
            input_tokens=120,
            cached_input_tokens=0,
            output_tokens=30,
        )
    )

    res = await harness_a.generate_use_case.execute(_cmd())
    assert res.result_text == "Backup 2 answer"
    log_a = harness_a.db.usage_logs[-1]
    assert log_a.status == LlmStatus.SUCCESS
    assert log_a.used_backup is True
    assert log_a.attempts_count == 3
    assert log_a.provider_used == ProviderName.GEMINI

    # Gemini circuit should be CLOSED after success
    cb_raw = await harness_a.kv_store.get("llm:cb:gemini")
    if cb_raw is not None:
        cb_data = json.loads(cb_raw)
        assert cb_data["state"] == "CLOSED"
        assert cb_data["consecutive_failures"] == 0

    # (b) All 3 fail -> AllProvidersFailedError (503) + critical alert + log
    harness_b = build_test_harness()
    harness_b.providers[ProviderName.ANTHROPIC].enqueue(
        ProviderTimeoutError("anthropic timeout")
    )
    harness_b.providers[ProviderName.OPENAI].enqueue(
        ProviderUnavailableError("openai 503")
    )
    harness_b.providers[ProviderName.GEMINI].enqueue(
        ProviderRateLimitError("gemini 429")
    )

    with pytest.raises(AllProvidersFailedError) as exc_info:
        await harness_b.generate_use_case.execute(_cmd())
    assert exc_info.value.http_status == 503
    assert exc_info.value.domain_status == LlmStatus.ALL_PROVIDERS_FAILED
    assert harness_b.db.usage_logs[-1].status == LlmStatus.ALL_PROVIDERS_FAILED
    assert any(
        a.category == "llm_all_providers_failed" and a.severity == "critical"
        for a in harness_b.alert_sink.alerts
    )


async def test_1_3b_5_auth_trip_formatting_precedence_deadline_and_skip_disabled() -> (
    None
):
    """1.3b#5: Auth trips on 1 fail; 502>503; <2s deadline; skip disabled/no-key."""
    two_step_profile = replace(
        make_chat_profile(),
        live_chain=(
            ChainTarget(ProviderName.ANTHROPIC, "claude-sonnet-4-5"),
            ChainTarget(ProviderName.OPENAI, "gpt-4o-mini"),
        ),
    )

    # (a) Primary ProviderAuthError -> immediate OPEN + alert once + Backup 1 ok
    harness_a = build_test_harness(profiles=[two_step_profile])
    harness_a.providers[ProviderName.ANTHROPIC].enqueue(
        ProviderAuthError("401 invalid key")
    )
    harness_a.providers[ProviderName.OPENAI].enqueue(
        ProviderCallResponse(
            text="Recovered on backup",
            input_tokens=100,
            cached_input_tokens=0,
            output_tokens=20,
        )
    )
    res_a = await harness_a.generate_use_case.execute(_cmd())
    assert res_a.result_text == "Recovered on backup"
    auth_alerts = [
        a
        for a in harness_a.alert_sink.alerts
        if a.category == "llm_provider_auth_error" and a.severity == "critical"
    ]
    assert len(auth_alerts) == 1
    cb_raw = await harness_a.kv_store.get("llm:cb:anthropic")
    assert cb_raw is not None
    assert json.loads(cb_raw)["state"] == "OPEN"

    # (b) Primary invalid JSON + Backup 1 timeout -> 502, Primary NOT tripped
    schema: dict[str, object] = {
        "type": "object",
        "required": ["ok"],
        "properties": {"ok": {"type": "boolean"}},
    }
    harness_b = build_test_harness(profiles=[two_step_profile])
    harness_b.providers[ProviderName.ANTHROPIC].enqueue(
        ProviderCallResponse(
            text="not json 1", input_tokens=500, cached_input_tokens=0, output_tokens=50
        ),
        ProviderCallResponse(
            text="not json 2", input_tokens=500, cached_input_tokens=0, output_tokens=50
        ),
    )
    harness_b.providers[ProviderName.OPENAI].enqueue(
        ProviderTimeoutError("backup timeout")
    )
    with pytest.raises(FormattingError) as exc_b:
        await harness_b.generate_use_case.execute(
            _cmd(
                expected_output_format=ExpectedOutputFormat.STRUCTURED_JSON,
                output_schema=schema,
            )
        )
    assert exc_b.value.http_status == 502
    assert harness_b.db.usage_logs[-1].status == LlmStatus.FORMATTING_ERROR
    assert harness_b.db.usage_logs[-1].estimated_cost_usd_micros > 0
    cb_ant_b = await harness_b.kv_store.get("llm:cb:anthropic")
    if cb_ant_b is not None:
        assert json.loads(cb_ant_b)["state"] == "CLOSED"

    # (c) Remaining deadline < 2s before Backup 1 -> stops without invoking Backup 1
    harness_c = build_test_harness(profiles=[two_step_profile])
    orig_generate = harness_c.providers[ProviderName.ANTHROPIC].generate

    async def _slow_fail(
        request: ProviderCallRequest, api_key: str, timeout_sec: float
    ) -> ProviderCallResponse:
        harness_c.advance_time(4.0)
        return await orig_generate(request, api_key, timeout_sec)

    harness_c.providers[ProviderName.ANTHROPIC].enqueue(
        ProviderTimeoutError("slow primary")
    )
    harness_c.providers[ProviderName.ANTHROPIC].generate = _slow_fail  # type: ignore[method-assign]
    with pytest.raises(AllProvidersFailedError):
        await harness_c.generate_use_case.execute(_cmd(custom_time_limit_sec=5))
    assert len(harness_c.providers[ProviderName.OPENAI].calls) == 0

    # (d) Primary disabled or missing active key -> skipped, Backup 1 called
    harness_d1 = build_test_harness(
        profiles=[two_step_profile],
        service_config_overrides={"disabled_providers": ["anthropic"]},
    )
    harness_d1.providers[ProviderName.OPENAI].enqueue(
        ProviderCallResponse(
            text="From backup (disabled primary)",
            input_tokens=50,
            cached_input_tokens=0,
            output_tokens=10,
        )
    )
    res_d1 = await harness_d1.generate_use_case.execute(_cmd())
    assert res_d1.result_text == "From backup (disabled primary)"
    assert len(harness_d1.providers[ProviderName.ANTHROPIC].calls) == 0
    assert len(harness_d1.providers[ProviderName.OPENAI].calls) == 1

    harness_d2 = build_test_harness(
        profiles=[two_step_profile],
        api_keys={ProviderName.OPENAI: "sk-oai-only-2222"},
    )
    harness_d2.providers[ProviderName.OPENAI].enqueue(
        ProviderCallResponse(
            text="From backup (no primary key)",
            input_tokens=50,
            cached_input_tokens=0,
            output_tokens=10,
        )
    )
    res_d2 = await harness_d2.generate_use_case.execute(_cmd())
    assert res_d2.result_text == "From backup (no primary key)"
    assert len(harness_d2.providers[ProviderName.ANTHROPIC].calls) == 0
    assert len(harness_d2.providers[ProviderName.OPENAI].calls) == 1


async def test_1_3b_6_circuit_breaker_open_cooldown_and_half_open_recovery() -> None:
    """1.3b#6: 3 fails -> OPEN + alert; skip in cooldown; HALF_OPEN resets CLOSED."""
    two_step = replace(
        make_chat_profile(),
        live_chain=(
            ChainTarget(ProviderName.ANTHROPIC, "claude-sonnet-4-5"),
            ChainTarget(ProviderName.OPENAI, "gpt-4o-mini"),
        ),
    )
    harness = build_test_harness(
        profiles=[two_step],
        service_config_overrides={
            "circuit_breaker_failure_threshold": 3,
            "circuit_breaker_cooldown_sec": 60,
        },
    )

    # Calls 1-3 fail on Primary, succeed on Backup 1
    for i in range(3):
        harness.providers[ProviderName.ANTHROPIC].enqueue(
            ProviderUnavailableError(f"outage {i}")
        )
        harness.providers[ProviderName.OPENAI].enqueue(
            ProviderCallResponse(
                text=f"backup-{i}",
                input_tokens=50,
                cached_input_tokens=0,
                output_tokens=10,
            )
        )
        res = await harness.generate_use_case.execute(_cmd())
        assert res.result_text == f"backup-{i}"

    assert len(harness.providers[ProviderName.ANTHROPIC].calls) == 3
    open_alerts = [
        a
        for a in harness.alert_sink.alerts
        if a.category == "llm_circuit_open" and a.severity == "warning"
    ]
    assert len(open_alerts) == 1
    cb_after_3 = await harness.kv_store.get("llm:cb:anthropic")
    assert cb_after_3 is not None
    assert json.loads(cb_after_3)["state"] == "OPEN"

    # Call 4 at t + 30s -> skips Primary (still 3 total calls), uses Backup 1
    harness.advance_time(30.0)
    harness.providers[ProviderName.OPENAI].enqueue(
        ProviderCallResponse(
            text="backup-during-cooldown",
            input_tokens=50,
            cached_input_tokens=0,
            output_tokens=10,
        )
    )
    res_4 = await harness.generate_use_case.execute(_cmd())
    assert res_4.result_text == "backup-during-cooldown"
    assert len(harness.providers[ProviderName.ANTHROPIC].calls) == 3

    # Call 5 at t + 61s -> HALF_OPEN probe calls Primary, succeeds, resets CLOSED
    harness.advance_time(31.0)
    harness.providers[ProviderName.ANTHROPIC].enqueue(
        ProviderCallResponse(
            text="primary-recovered",
            input_tokens=50,
            cached_input_tokens=0,
            output_tokens=10,
        )
    )
    res_5 = await harness.generate_use_case.execute(_cmd())
    assert res_5.result_text == "primary-recovered"
    assert len(harness.providers[ProviderName.ANTHROPIC].calls) == 4
    cb_after_5 = await harness.kv_store.get("llm:cb:anthropic")
    assert cb_after_5 is not None
    assert json.loads(cb_after_5)["state"] == "CLOSED"
    assert json.loads(cb_after_5)["consecutive_failures"] == 0


async def test_1_3b_7_three_level_kill_switches() -> None:
    """1.3b#7: L1 global, L2 offline_mode, L3 per-task kill switches return 503."""
    # (a) global_enabled=False blocks both Live and Offline
    harness_a = build_test_harness(service_config_overrides={"global_enabled": False})
    for mode in (ExecutionMode.LIVE, ExecutionMode.OFFLINE):
        with pytest.raises(ServiceDisabledError) as exc_a:
            await harness_a.generate_use_case.execute(
                _cmd(task_type="evaluation", execution_mode=mode)
            )
        assert exc_a.value.http_status == 503
        assert harness_a.db.usage_logs[-1].status == LlmStatus.SERVICE_DISABLED
    assert len(harness_a.providers[ProviderName.ANTHROPIC].calls) == 0
    assert len(harness_a.providers[ProviderName.GROQ].calls) == 0

    # (b) global_enabled=True, offline_mode_enabled=False blocks Offline only
    harness_b = build_test_harness(
        service_config_overrides={
            "global_enabled": True,
            "offline_mode_enabled": False,
        }
    )
    with pytest.raises(ServiceDisabledError) as exc_b:
        await harness_b.generate_use_case.execute(
            _cmd(task_type="evaluation", execution_mode=ExecutionMode.OFFLINE)
        )
    assert exc_b.value.http_status == 503
    assert len(harness_b.providers[ProviderName.GROQ].calls) == 0
    assert harness_b.db.usage_logs[-1].status == LlmStatus.SERVICE_DISABLED

    live_res = await harness_b.generate_use_case.execute(
        _cmd(task_type="evaluation", execution_mode=ExecutionMode.LIVE)
    )
    assert live_res.result_text is not None

    # (c) task_profile("evaluation").is_enabled=False blocks evaluation, allows chat
    disabled_eval = replace(make_evaluation_profile(), is_enabled=False)
    harness_c = build_test_harness(profiles=[make_chat_profile(), disabled_eval])
    with pytest.raises(ServiceDisabledError) as exc_c:
        await harness_c.generate_use_case.execute(_cmd(task_type="evaluation"))
    assert exc_c.value.http_status == 503
    assert len(harness_c.providers[ProviderName.ANTHROPIC].calls) == 0
    assert harness_c.db.usage_logs[-1].status == LlmStatus.SERVICE_DISABLED

    chat_res = await harness_c.generate_use_case.execute(_cmd(task_type="chat"))
    assert chat_res.result_text is not None


async def test_1_3b_8_budget_warnings_hard_stop_scope_isolation_and_call_cap() -> None:
    """1.3b#8: 75%/90% alerts once, >=$1.00 raises 429, Offline isolated, call cap."""
    # Price anthropic/claude-sonnet-4-5 at $1.00 / 1M input (1_000_000 micros):
    # 400_000 input tokens = $0.40, 150_000 = $0.15, 100_000 = $0.10.
    whatsapp_policy = BudgetPolicy(
        policy_id="pol_wa_daily",
        scope_type=BudgetScopeType.SOURCE_TAG,
        scope_value="whatsapp",
        period_type=BudgetPeriodType.DAILY,
        max_spend_usd_micros=1_000_000,
        max_call_count=None,
        warn_threshold_1_pct=75,
        warn_threshold_2_pct=90,
    )
    offline_policy = BudgetPolicy(
        policy_id="pol_offline_daily",
        scope_type=BudgetScopeType.EXECUTION_MODE,
        scope_value="Offline",
        period_type=BudgetPeriodType.DAILY,
        max_spend_usd_micros=5_000_000,
        max_call_count=None,
    )
    pricing_override = {
        "anthropic/claude-sonnet-4-5": {
            "input_micros": 1_000_000,
            "cached_input_micros": 0,
            "output_micros": 0,
        },
        "groq/llama-3.3-70b-versatile": {
            "input_micros": 1_000_000,
            "cached_input_micros": 0,
            "output_micros": 0,
        },
    }
    harness = build_test_harness(
        budget_policies=[whatsapp_policy, offline_policy],
        service_config_overrides={"model_pricing_usd_per_1m_tokens": pricing_override},
    )

    ant = harness.providers[ProviderName.ANTHROPIC]
    ant.enqueue(
        ProviderCallResponse(
            "c1", input_tokens=400_000, cached_input_tokens=0, output_tokens=0
        ),
        ProviderCallResponse(
            "c2", input_tokens=400_000, cached_input_tokens=0, output_tokens=0
        ),
        ProviderCallResponse(
            "c3", input_tokens=150_000, cached_input_tokens=0, output_tokens=0
        ),
        ProviderCallResponse(
            "c4", input_tokens=100_000, cached_input_tokens=0, output_tokens=0
        ),
    )

    # Call 1: $0.40 (40%) -> no warning
    await harness.generate_use_case.execute(_cmd(source_tag="whatsapp"))
    assert len(harness.alert_sink.alerts) == 0

    # Call 2: $0.80 (80% >= 75%) -> llm_budget_warning_75 fires once
    await harness.generate_use_case.execute(_cmd(source_tag="whatsapp"))
    assert [a.category for a in harness.alert_sink.alerts] == ["llm_budget_warning_75"]
    assert harness.alert_sink.alerts[0].severity == "warning"

    # Call 3: $0.95 (>= 90%) -> llm_budget_warning_90 once (75% not duplicated)
    await harness.generate_use_case.execute(_cmd(source_tag="whatsapp"))
    assert [a.category for a in harness.alert_sink.alerts] == [
        "llm_budget_warning_75",
        "llm_budget_warning_90",
    ]
    assert harness.alert_sink.alerts[1].severity == "critical"

    # Call 4: $1.05 (>= $1.00) completes, then Call 5 immediately hits 429 hard stop
    await harness.generate_use_case.execute(_cmd(source_tag="whatsapp"))
    calls_before_block = len(ant.calls)
    with pytest.raises(BudgetExceededError) as exc_5:
        await harness.generate_use_case.execute(_cmd(source_tag="whatsapp"))
    assert exc_5.value.http_status == 429
    assert len(ant.calls) == calls_before_block
    exceeded_alerts = [
        a
        for a in harness.alert_sink.alerts
        if a.category == "llm_budget_exceeded" and a.severity == "critical"
    ]
    assert len(exceeded_alerts) == 1

    # Second blocked call does NOT duplicate llm_budget_exceeded alert
    with pytest.raises(BudgetExceededError):
        await harness.generate_use_case.execute(_cmd(source_tag="whatsapp"))
    assert (
        len(
            [
                a
                for a in harness.alert_sink.alerts
                if a.category == "llm_budget_exceeded"
            ]
        )
        == 1
    )

    # Offline call with source_tag="eval-cli" does not touch whatsapp spend
    wa_spend_before = next(
        c.spend_usd_micros
        for (pid, _), c in harness.db.budget_counters.items()
        if pid == "pol_wa_daily"
    )
    harness.providers[ProviderName.GROQ].enqueue(
        ProviderCallResponse(
            "offline-ok", input_tokens=500_000, cached_input_tokens=0, output_tokens=0
        )
    )
    offline_res = await harness.generate_use_case.execute(
        _cmd(
            task_type="evaluation",
            execution_mode=ExecutionMode.OFFLINE,
            source_tag="eval-cli",
        )
    )
    assert offline_res.result_text == "offline-ok"
    wa_spend_after = next(
        c.spend_usd_micros
        for (pid, _), c in harness.db.budget_counters.items()
        if pid == "pol_wa_daily"
    )
    assert wa_spend_after == wa_spend_before

    # max_call_count cap exhaustion returns 429 Budget Exceeded
    cap_policy = BudgetPolicy(
        policy_id="pol_call_cap",
        scope_type=BudgetScopeType.GLOBAL,
        scope_value="*",
        period_type=BudgetPeriodType.DAILY,
        max_spend_usd_micros=None,
        max_call_count=2,
    )
    harness_cap = build_test_harness(budget_policies=[cap_policy])
    await harness_cap.generate_use_case.execute(_cmd())
    await harness_cap.generate_use_case.execute(_cmd())
    with pytest.raises(BudgetExceededError) as exc_cap:
        await harness_cap.generate_use_case.execute(_cmd())
    assert exc_cap.value.http_status == 429


async def test_1_3b_9_response_cache_24h_ttl_and_bypass_rules() -> None:
    """1.3b#9: script_rewrite caches 24h (0 cost, 0 call_count); expires; chat skips."""
    global_policy = BudgetPolicy(
        policy_id="pol_global_cache",
        scope_type=BudgetScopeType.GLOBAL,
        scope_value="*",
        period_type=BudgetPeriodType.DAILY,
        max_spend_usd_micros=None,
        max_call_count=100,
    )
    harness = build_test_harness(
        profiles=[make_script_rewrite_profile(), make_chat_profile()],
        budget_policies=[global_policy],
    )
    # script_rewrite primary is openai
    oai = harness.providers[ProviderName.OPENAI]
    oai.enqueue(
        ProviderCallResponse(
            "Devanagari-1", input_tokens=100, cached_input_tokens=0, output_tokens=40
        ),
        ProviderCallResponse(
            "Devanagari-after-ttl",
            input_tokens=100,
            cached_input_tokens=0,
            output_tokens=40,
        ),
        ProviderCallResponse(
            "Devanagari-nocache",
            input_tokens=100,
            cached_input_tokens=0,
            output_tokens=40,
        ),
    )

    # (a) 1st call hits provider; 2nd identical call hits cache
    cmd_cached = _cmd(
        task_type="script_rewrite",
        instructions="Convert Hinglish to Devanagari.",
        user_text="Aapka din shubh ho",
        allow_response_caching=True,
    )
    r1 = await harness.generate_use_case.execute(cmd_cached)
    assert r1.from_cache is False
    assert r1.result_text == "Devanagari-1"
    assert len(oai.calls) == 1

    r2 = await harness.generate_use_case.execute(cmd_cached)
    assert r2.from_cache is True
    assert r2.result_text == "Devanagari-1"
    assert r2.estimated_cost_usd_micros == 0
    assert len(oai.calls) == 1
    counter = next(iter(harness.db.budget_counters.values()))
    assert counter.call_count == 1  # cache hit did NOT increment call_count

    # (b) After 24h + 1s -> cache expired, calls provider again
    harness.advance_time(86401.0)
    r3 = await harness.generate_use_case.execute(cmd_cached)
    assert r3.from_cache is False
    assert r3.result_text == "Devanagari-after-ttl"
    assert len(oai.calls) == 2

    # (c) allow_response_caching=False bypasses cache
    r4 = await harness.generate_use_case.execute(
        _cmd(
            task_type="script_rewrite",
            instructions="Convert Hinglish to Devanagari.",
            user_text="Aapka din shubh ho",
            allow_response_caching=False,
        )
    )
    assert r4.from_cache is False
    assert len(oai.calls) == 3

    # (d) chat (cache_enabled=False) with allow_response_caching=True bypasses cache
    ant = harness.providers[ProviderName.ANTHROPIC]
    cmd_chat = _cmd(task_type="chat", allow_response_caching=True)
    await harness.generate_use_case.execute(cmd_chat)
    await harness.generate_use_case.execute(cmd_chat)
    assert len(ant.calls) == 2


async def test_1_3b_10_pii_zero_usage_log_and_structlog_on_paid_reading() -> None:
    """1.3b#10: paid_reading logs metadata only and ZERO raw prompt or output text."""
    birth_pii = "Aarav Sharma, 1995-08-15, Jaipur"
    sensitive_reading = "Aarav Sharma ki kundli mein Shani Sade Sati chal rahi hai."

    harness = build_test_harness(profiles=[make_paid_reading_profile()])
    harness.providers[ProviderName.ANTHROPIC].enqueue(
        ProviderCallResponse(
            text=sensitive_reading,
            input_tokens=800,
            cached_input_tokens=200,
            output_tokens=300,
        )
    )

    with structlog.testing.capture_logs() as captured:
        res = await harness.generate_use_case.execute(
            _cmd(
                task_type="paid_reading",
                instructions="Generate detailed Vedic reading.",
                user_text=f"Native: {birth_pii}",
                trace_id="trc_pii_13b_10",
                turn_id="trn_pii_13b_10",
            )
        )

    assert res.result_text == sensitive_reading
    log_row = harness.db.usage_logs[-1]
    assert log_row.trace_id == "trc_pii_13b_10"
    assert log_row.turn_id == "trn_pii_13b_10"
    assert log_row.caller_service == "conversation-brain"
    assert log_row.task_type == "paid_reading"
    assert log_row.status == LlmStatus.SUCCESS
    assert log_row.from_cache is False
    assert log_row.used_backup is False
    assert log_row.attempts_count == 1
    assert log_row.latency_ms >= 0
    assert log_row.estimated_cost_usd_micros > 0

    assert birth_pii not in repr(log_row)
    assert sensitive_reading not in repr(log_row)

    serialized = json.dumps(captured, default=str)
    for required_field in (
        "trc_pii_13b_10",
        "trn_pii_13b_10",
        "conversation-brain",
        "paid_reading",
        "Success",
        "from_cache",
        "used_backup",
        "attempts_count",
        "latency_ms",
        "estimated_cost_usd_micros",
    ):
        assert required_field in serialized
    assert birth_pii not in serialized
    assert sensitive_reading not in serialized
