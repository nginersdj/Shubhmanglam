"""Core generation use case: failover, circuit breaker, budgets, 24h cache & logs."""

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, NoReturn

from shared.alerts import AlertPayload, AlertSink
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id
from shared.kv_store import KeyValueStore
from shared.logging import get_logger

from llm_service.application.dto import GenerateCommand, GenerateResult
from llm_service.domain.entities import (
    ChainTarget,
    ChatMessage,
    ExecutionMode,
    ExpectedOutputFormat,
    LlmStatus,
    LlmUsageLogRecord,
    MessageRole,
    ModelPricing,
    ProviderKeyStatus,
    ProviderName,
    TaskProfile,
    ThinkingEffort,
    TokenUsage,
)
from llm_service.domain.errors import (
    AllProvidersFailedError,
    BudgetExceededError,
    FormattingError,
    InvalidInputError,
    ProviderRefusedError,
    ServiceDisabledError,
)
from llm_service.domain.rules import (
    GenerateValidationInput,
    build_response_cache_key,
    calculate_attempts_cost_micros,
    clean_and_validate_structured_json,
    compute_attempt_timeout_sec,
    compute_effective_ceiling_sec,
    parse_pricing_map,
    validate_generate_request,
)
from llm_service.domain.state_machine import (
    CircuitBreakerState,
    CircuitState,
    record_circuit_failure,
    record_circuit_success,
)
from llm_service.ports.crypto import SecretCipher
from llm_service.ports.providers import (
    LlmProviderAdapter,
    ProviderAuthError,
    ProviderCallRequest,
    ProviderCallResponse,
    ProviderError,
    ProviderRefusalError,
    ProviderRegistry,
    ProviderTimeoutError,
    ProviderUnsupportedOptionError,
)
from llm_service.ports.repositories import (
    BudgetAlertEvent,
    CircuitBreakerStore,
    LlmUnitOfWork,
)

MAX_EMPTY_RETRY_TOKENS = 16384
HALF_OPEN_LEASE_SECONDS = 90


@dataclass
class _AttemptAccumulator:
    """Mutable billable token/attempt tracker across retries & failover."""

    billable_attempts: list[tuple[str, TokenUsage]] = field(default_factory=list)
    total_input: int = 0
    total_cached: int = 0
    total_output: int = 0
    attempts_count: int = 0

    def record(self, model_key: str, response: ProviderCallResponse) -> None:
        self.billable_attempts.append(
            (
                model_key,
                TokenUsage(
                    input_tokens=response.input_tokens,
                    cached_input_tokens=response.cached_input_tokens,
                    output_tokens=response.output_tokens,
                ),
            )
        )
        self.total_input += response.input_tokens
        self.total_cached += response.cached_input_tokens
        self.total_output += response.output_tokens


@dataclass(frozen=True, slots=True)
class _ProviderOutcome:
    """Result of executing against one provider target in the chain."""

    succeeded: bool
    result_text: str | None = None
    result_json: dict[str, Any] | list[Any] | None = None
    formatting_error: bool = False
    refused: bool = False
    auth_error: bool = False
    failure_reason: str | None = None


class GenerateUseCase:
    """Orchestrates validation, kill switches, cache, budgets, failover & logging."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], LlmUnitOfWork],
        provider_registry: ProviderRegistry,
        cipher: SecretCipher,
        config_store: RuntimeConfigStore,
        alert_sink: AlertSink,
        kv_store: KeyValueStore | None = None,
        circuit_store: CircuitBreakerStore | None = None,
        now_fn: Callable[[], datetime] | None = None,
        monotonic_fn: Callable[[], float] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._provider_registry = provider_registry
        self._cipher = cipher
        self._config_store = config_store
        self._alert_sink = alert_sink
        self._kv_store = kv_store
        self._circuit_store = circuit_store
        self._now_fn = now_fn
        self._monotonic_fn = monotonic_fn

    def _now(self) -> datetime:
        return self._now_fn() if self._now_fn is not None else datetime.now(UTC)

    def _monotonic(self) -> float:
        return (
            self._monotonic_fn() if self._monotonic_fn is not None else time.monotonic()
        )

    async def execute(self, command: GenerateCommand) -> GenerateResult:
        started = self._monotonic()
        config = await self._config_store.get_all()
        pricing_map = parse_pricing_map(config.get("model_pricing_usd_per_1m_tokens"))

        async with self._uow_factory() as uow:
            profile = await uow.task_profiles.get_by_task_type(command.task_type)

        # Step 2: Upfront input validation
        try:
            validate_generate_request(
                GenerateValidationInput(
                    task_type=command.task_type,
                    instructions=command.instructions,
                    inputs=command.inputs,
                    expected_output_format=command.expected_output_format,
                    output_schema=command.output_schema,
                    source_tag=command.source_tag,
                ),
                profile,
            )
        except InvalidInputError as exc:
            await self._fail_and_log(
                error=exc,
                command=command,
                target=None,
                used_backup=False,
                accumulator=_AttemptAccumulator(),
                pricing_map=pricing_map,
                status=LlmStatus.INVALID_INPUT,
                failure_reason="invalid_input",
                started=started,
                reconcile_budgets=False,
            )

        assert profile is not None

        # Step 3: 3-level kill switches (global -> offline -> task)
        await self._check_kill_switches(
            command=command,
            profile=profile,
            config=config,
            pricing_map=pricing_map,
            started=started,
        )

        variability = (
            command.variability
            if command.variability is not None
            else profile.default_variability
        )
        max_output_tokens = (
            command.max_output_length
            if command.max_output_length is not None
            else profile.default_max_output_tokens
        )

        # Step 4: Optional 24h response cache lookup (bypasses budgets on hit)
        cache_key, cached_result = await self._lookup_cache(
            command=command,
            profile=profile,
            variability=variability,
            max_output_tokens=max_output_tokens,
            started=started,
        )
        if cached_result is not None:
            return cached_result

        # Step 5: Pre-call budget hard-stop check & upfront call_count reservation
        async with self._uow_factory() as uow:
            reservation = await uow.budgets.check_and_reserve_call(
                execution_mode=command.execution_mode,
                source_tag=command.source_tag,
                now=self._now(),
            )
            await uow.commit()

        if not reservation.allowed:
            await self._emit_budget_alerts(
                reservation.hard_stop_alerts, trace_id=command.trace_id
            )
            await self._fail_and_log(
                error=BudgetExceededError(),
                command=command,
                target=None,
                used_backup=False,
                accumulator=_AttemptAccumulator(),
                pricing_map=pricing_map,
                status=LlmStatus.BUDGET_EXCEEDED,
                failure_reason="budget_exceeded",
                started=started,
                reconcile_budgets=False,
            )

        # Step 6: Ordered provider failover loop
        chain = (
            profile.live_chain
            if command.execution_mode == ExecutionMode.LIVE
            else profile.offline_chain
        )
        disabled_providers = {str(p) for p in (config.get("disabled_providers") or [])}
        failure_threshold = int(config.get("circuit_breaker_failure_threshold", 3))
        cooldown_sec = int(config.get("circuit_breaker_cooldown_sec", 60))

        ceiling_sec = compute_effective_ceiling_sec(
            profile, command.custom_time_limit_sec
        )
        deadline = started + ceiling_sec

        async with self._uow_factory() as uow:
            active_keys = {
                rec.provider_name: rec.encrypted_api_key
                for rec in await uow.provider_keys.list_all()
                if rec.status == ProviderKeyStatus.ACTIVE
            }

        acc = _AttemptAccumulator()
        saw_formatting_error = False
        last_target: ChainTarget | None = None
        last_used_backup = False
        last_failure_reason = "no_active_provider_key"

        for idx, target in enumerate(chain):
            if target.provider.value in disabled_providers:
                last_failure_reason = "provider_disabled"
                continue
            encrypted_key = active_keys.get(target.provider)
            if encrypted_key is None:
                last_failure_reason = "no_active_provider_key"
                continue

            remaining_timeout = compute_attempt_timeout_sec(
                profile, deadline - self._monotonic()
            )
            if remaining_timeout is None:
                last_failure_reason = "deadline_exhausted"
                break

            cb_state = await self._acquire_circuit_slot(target.provider)
            if cb_state is None:
                last_failure_reason = "circuit_open"
                continue

            plaintext_key = self._cipher.decrypt(encrypted_key)
            adapter = self._provider_registry.get(target.provider)
            used_backup = idx > 0
            last_target = target
            last_used_backup = used_backup

            base_request = ProviderCallRequest(
                model=target.model,
                instructions=command.instructions,
                inputs=command.inputs,
                expected_output_format=command.expected_output_format,
                output_schema=command.output_schema,
                variability=variability,
                max_output_tokens=max_output_tokens,
                thinking_effort=profile.thinking_effort,
            )

            outcome = await self._try_provider(
                command=command,
                profile=profile,
                target=target,
                adapter=adapter,
                api_key=plaintext_key,
                base_request=base_request,
                acc=acc,
                deadline=deadline,
            )

            if outcome.refused:
                await self._fail_and_log(
                    error=ProviderRefusedError(),
                    command=command,
                    target=target,
                    used_backup=used_backup,
                    accumulator=acc,
                    pricing_map=pricing_map,
                    status=LlmStatus.REFUSED,
                    failure_reason="provider_refusal",
                    started=started,
                    reconcile_budgets=True,
                )

            if outcome.succeeded:
                if self._circuit_store is not None:
                    success_transition = record_circuit_success(cb_state)
                    await self._circuit_store.save_state(
                        target.provider, success_transition.next_state
                    )

                # Step 7: Post-call accounting, cache write & alerts
                cost_micros = await self._finalize_cost_and_alerts(
                    acc.billable_attempts, pricing_map, command.trace_id
                )
                latency_ms = await self._persist_and_log(
                    command=command,
                    provider_used=target.provider,
                    model_used=target.model,
                    used_backup=used_backup,
                    attempts_count=acc.attempts_count,
                    from_cache=False,
                    status=LlmStatus.SUCCESS,
                    failure_reason=None,
                    input_tokens=acc.total_input,
                    cached_input_tokens=acc.total_cached,
                    output_tokens=acc.total_output,
                    cost_usd_micros=cost_micros,
                    started=started,
                    reconcile_budgets=True,
                )
                await self._write_cache(
                    cache_key=cache_key,
                    profile=profile,
                    outcome=outcome,
                    acc=acc,
                )
                return GenerateResult(
                    result_text=outcome.result_text,
                    result_json=outcome.result_json,
                    from_cache=False,
                    input_tokens=acc.total_input,
                    output_tokens=acc.total_output,
                    estimated_cost_usd_micros=cost_micros,
                    latency_ms=latency_ms,
                )

            if outcome.formatting_error:
                saw_formatting_error = True
                last_failure_reason = "formatting_error"
                continue

            last_failure_reason = await self._handle_provider_failure(
                provider=target.provider,
                cb_state=cb_state,
                outcome=outcome,
                failure_threshold=failure_threshold,
                cooldown_sec=cooldown_sec,
                trace_id=command.trace_id,
            )

        # Exhaustion precedence: 502 Formatting Error > 503 All Providers Failed
        if saw_formatting_error:
            await self._fail_and_log(
                error=FormattingError(),
                command=command,
                target=last_target,
                used_backup=last_used_backup,
                accumulator=acc,
                pricing_map=pricing_map,
                status=LlmStatus.FORMATTING_ERROR,
                failure_reason="formatting_error",
                started=started,
                reconcile_budgets=True,
            )

        await self._alert_sink.emit(
            AlertPayload(
                service="llm",
                severity="critical",
                category="llm_all_providers_failed",
                message=(
                    f"All providers failed for task_type={command.task_type} "
                    f"mode={command.execution_mode.value}"
                ),
                context={
                    "trace_id": command.trace_id,
                    "task_type": command.task_type,
                    "execution_mode": command.execution_mode.value,
                    "attempts_count": acc.attempts_count,
                },
            )
        )
        await self._fail_and_log(
            error=AllProvidersFailedError(),
            command=command,
            target=last_target,
            used_backup=last_used_backup,
            accumulator=acc,
            pricing_map=pricing_map,
            status=LlmStatus.ALL_PROVIDERS_FAILED,
            failure_reason=last_failure_reason,
            started=started,
            reconcile_budgets=True,
        )

    async def _check_kill_switches(
        self,
        *,
        command: GenerateCommand,
        profile: TaskProfile,
        config: dict[str, Any],
        pricing_map: dict[str, ModelPricing],
        started: float,
    ) -> None:
        disabled_reason: tuple[str, str] | None = None
        if not bool(config.get("global_enabled", True)):
            disabled_reason = ("LLM service is globally disabled", "global_disabled")
        elif command.execution_mode == ExecutionMode.OFFLINE and not bool(
            config.get("offline_mode_enabled", True)
        ):
            disabled_reason = ("LLM Offline mode is disabled", "offline_mode_disabled")
        elif not profile.is_enabled:
            disabled_reason = (
                f"LLM task '{profile.task_type}' is disabled",
                "task_disabled",
            )
        if disabled_reason is not None:
            message, reason = disabled_reason
            await self._fail_and_log(
                error=ServiceDisabledError(message),
                command=command,
                target=None,
                used_backup=False,
                accumulator=_AttemptAccumulator(),
                pricing_map=pricing_map,
                status=LlmStatus.SERVICE_DISABLED,
                failure_reason=reason,
                started=started,
                reconcile_budgets=False,
            )

    async def _lookup_cache(
        self,
        *,
        command: GenerateCommand,
        profile: TaskProfile,
        variability: float,
        max_output_tokens: int,
        started: float,
    ) -> tuple[str | None, GenerateResult | None]:
        if (
            self._kv_store is None
            or not command.allow_response_caching
            or not profile.cache_enabled
        ):
            return None, None
        cache_key = build_response_cache_key(
            task_type=command.task_type,
            execution_mode=command.execution_mode,
            instructions=command.instructions,
            inputs=command.inputs,
            expected_output_format=command.expected_output_format,
            output_schema=command.output_schema,
            variability=variability,
            max_output_tokens=max_output_tokens,
        )
        cached_raw = await self._kv_store.get(cache_key)
        if cached_raw is None:
            return cache_key, None
        cached = json.loads(cached_raw)
        input_tokens = int(cached.get("input_tokens", 0))
        output_tokens = int(cached.get("output_tokens", 0))
        latency_ms = await self._persist_and_log(
            command=command,
            provider_used=None,
            model_used=None,
            used_backup=False,
            attempts_count=0,
            from_cache=True,
            status=LlmStatus.SUCCESS,
            failure_reason=None,
            input_tokens=input_tokens,
            cached_input_tokens=0,
            output_tokens=output_tokens,
            cost_usd_micros=0,
            started=started,
            reconcile_budgets=False,
        )
        return cache_key, GenerateResult(
            result_text=cached.get("result_text"),
            result_json=cached.get("result_json"),
            from_cache=True,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd_micros=0,
            latency_ms=latency_ms,
        )

    async def _write_cache(
        self,
        *,
        cache_key: str | None,
        profile: TaskProfile,
        outcome: _ProviderOutcome,
        acc: _AttemptAccumulator,
    ) -> None:
        if cache_key is None or self._kv_store is None:
            return
        await self._kv_store.set(
            cache_key,
            json.dumps(
                {
                    "result_text": outcome.result_text,
                    "result_json": outcome.result_json,
                    "input_tokens": acc.total_input,
                    "output_tokens": acc.total_output,
                }
            ),
            ttl_seconds=profile.cache_ttl_sec,
        )

    async def _acquire_circuit_slot(
        self, provider: ProviderName
    ) -> CircuitBreakerState | None:
        if self._circuit_store is None:
            return CircuitBreakerState()
        now = self._now()
        cb_state = await self._circuit_store.get_state(provider)
        if cb_state.state == CircuitState.CLOSED:
            return cb_state
        block_until = (
            cb_state.open_until
            if cb_state.state == CircuitState.OPEN
            else cb_state.probe_expires_at
        )
        if block_until is not None and block_until > now:
            return None
        leased = await self._circuit_store.try_acquire_half_open_lease(
            provider,
            now=now,
            lease_seconds=HALF_OPEN_LEASE_SECONDS,
        )
        if not leased:
            return None
        return await self._circuit_store.get_state(provider)

    async def _handle_provider_failure(
        self,
        *,
        provider: ProviderName,
        cb_state: CircuitBreakerState,
        outcome: _ProviderOutcome,
        failure_threshold: int,
        cooldown_sec: int,
        trace_id: str,
    ) -> str:
        is_auth = outcome.auth_error
        reason = outcome.failure_reason or (
            "ProviderAuthError" if is_auth else "provider_error"
        )
        if self._circuit_store is None:
            return reason
        transition = record_circuit_failure(
            cb_state,
            now=self._now(),
            failure_threshold=failure_threshold,
            cooldown_sec=cooldown_sec,
            immediate_open=is_auth,
        )
        await self._circuit_store.save_state(provider, transition.next_state)
        if transition.opened:
            if is_auth:
                await self._alert_sink.emit(
                    AlertPayload(
                        service="llm",
                        severity="critical",
                        category="llm_provider_auth_error",
                        message=(
                            f"Provider {provider.value} returned "
                            "authentication error; circuit opened"
                        ),
                        context={
                            "trace_id": trace_id,
                            "provider": provider.value,
                        },
                    )
                )
            else:
                await self._alert_sink.emit(
                    AlertPayload(
                        service="llm",
                        severity="warning",
                        category="llm_circuit_open",
                        message=f"Circuit opened for provider {provider.value}",
                        context={
                            "trace_id": trace_id,
                            "provider": provider.value,
                            "cooldown_sec": cooldown_sec,
                        },
                    )
                )
        return reason

    async def _try_provider(
        self,
        *,
        command: GenerateCommand,
        profile: TaskProfile,
        target: ChainTarget,
        adapter: LlmProviderAdapter,
        api_key: str,
        base_request: ProviderCallRequest,
        acc: _AttemptAccumulator,
        deadline: float,
    ) -> _ProviderOutcome:
        model_key = f"{target.provider.value}/{target.model}"

        async def call_once(req: ProviderCallRequest) -> ProviderCallResponse:
            remaining = deadline - self._monotonic()
            timeout_sec = compute_attempt_timeout_sec(profile, remaining)
            if timeout_sec is None:
                raise ProviderTimeoutError("Remaining deadline below 2s minimum")
            acc.attempts_count += 1
            resp = await adapter.generate(req, api_key=api_key, timeout_sec=timeout_sec)
            acc.record(model_key, resp)
            return resp

        active_request = base_request
        try:
            try:
                response = await call_once(active_request)
            except ProviderUnsupportedOptionError as exc:
                active_request = _strip_unsupported_option(
                    active_request, exc.unsupported_option
                )
                response = await call_once(active_request)

            if not response.text or not response.text.strip():
                bumped_max = min(
                    int(active_request.max_output_tokens * 1.5),
                    MAX_EMPTY_RETRY_TOKENS,
                )
                active_request = replace(active_request, max_output_tokens=bumped_max)
                response = await call_once(active_request)

            if not response.text or not response.text.strip():
                return _ProviderOutcome(
                    succeeded=False,
                    failure_reason="empty_response",
                )

            if command.expected_output_format == ExpectedOutputFormat.STRUCTURED_JSON:
                assert command.output_schema is not None
                result_json = await self._validate_or_retry_structured_json(
                    response_text=response.text,
                    output_schema=command.output_schema,
                    active_request=active_request,
                    call_once=call_once,
                )
                if result_json is None:
                    return _ProviderOutcome(
                        succeeded=False,
                        formatting_error=True,
                        failure_reason="formatting_error",
                    )
                return _ProviderOutcome(
                    succeeded=True,
                    result_text=None,
                    result_json=result_json,
                )

            return _ProviderOutcome(
                succeeded=True,
                result_text=response.text,
                result_json=None,
            )

        except ProviderRefusalError:
            return _ProviderOutcome(
                succeeded=False,
                refused=True,
                failure_reason="provider_refusal",
            )
        except ProviderAuthError as exc:
            return _ProviderOutcome(
                succeeded=False,
                auth_error=True,
                failure_reason=type(exc).__name__,
            )
        except ProviderError as exc:
            return _ProviderOutcome(
                succeeded=False,
                failure_reason=type(exc).__name__,
            )

    @staticmethod
    async def _validate_or_retry_structured_json(
        *,
        response_text: str,
        output_schema: dict[str, Any],
        active_request: ProviderCallRequest,
        call_once: Callable[[ProviderCallRequest], Awaitable[ProviderCallResponse]],
    ) -> dict[str, Any] | list[Any] | None:
        validation = clean_and_validate_structured_json(response_text, output_schema)
        if validation.error is None:
            return validation.parsed

        fix_msg = ChatMessage(
            role=MessageRole.USER,
            content=(
                "Your previous output failed JSON validation: "
                f"{validation.error}. Return only valid JSON matching "
                "the required schema."
            ),
        )
        retry_req = replace(
            active_request,
            inputs=(*active_request.inputs, fix_msg),
        )
        retry_response = await call_once(retry_req)
        validation = clean_and_validate_structured_json(
            retry_response.text, output_schema
        )
        return validation.parsed if validation.error is None else None

    async def _fail_and_log(
        self,
        *,
        error: Exception,
        command: GenerateCommand,
        target: ChainTarget | None,
        used_backup: bool,
        accumulator: _AttemptAccumulator,
        pricing_map: dict[str, ModelPricing],
        status: LlmStatus,
        failure_reason: str,
        started: float,
        reconcile_budgets: bool,
    ) -> NoReturn:
        cost_micros = (
            await self._finalize_cost_and_alerts(
                accumulator.billable_attempts, pricing_map, command.trace_id
            )
            if accumulator.billable_attempts
            else 0
        )
        await self._persist_and_log(
            command=command,
            provider_used=target.provider if target is not None else None,
            model_used=target.model if target is not None else None,
            used_backup=used_backup,
            attempts_count=accumulator.attempts_count,
            from_cache=False,
            status=status,
            failure_reason=failure_reason,
            input_tokens=accumulator.total_input,
            cached_input_tokens=accumulator.total_cached,
            output_tokens=accumulator.total_output,
            cost_usd_micros=cost_micros,
            started=started,
            reconcile_budgets=reconcile_budgets,
        )
        raise error from None

    async def _finalize_cost_and_alerts(
        self,
        billable_attempts: list[tuple[str, TokenUsage]],
        pricing_map: dict[str, ModelPricing],
        trace_id: str,
    ) -> int:
        cost_result = calculate_attempts_cost_micros(billable_attempts, pricing_map)
        for unpriced_model in cost_result.unpriced_models:
            await self._alert_sink.emit(
                AlertPayload(
                    service="llm",
                    severity="warning",
                    category="llm_unpriced_model",
                    message=f"Model {unpriced_model} not found in pricing table",
                    context={"trace_id": trace_id, "model": unpriced_model},
                )
            )
        return cost_result.cost_usd_micros

    async def _emit_budget_alerts(
        self,
        alerts: list[BudgetAlertEvent] | tuple[BudgetAlertEvent, ...],
        *,
        trace_id: str,
    ) -> None:
        for ev in alerts:
            await self._alert_sink.emit(
                AlertPayload(
                    service="llm",
                    severity=ev.severity,
                    category=ev.category,
                    message=(
                        f"Budget policy {ev.policy_id} "
                        f"({ev.scope_type}:{ev.scope_value}/{ev.period_type}) "
                        f"triggered {ev.category}"
                    ),
                    context={
                        "trace_id": trace_id,
                        "policy_id": ev.policy_id,
                        "scope_type": ev.scope_type,
                        "scope_value": ev.scope_value,
                        "period_type": ev.period_type,
                        "period_key": ev.period_key,
                        "spend_usd_micros": ev.spend_usd_micros,
                        "call_count": ev.call_count,
                    },
                )
            )

    async def _persist_and_log(
        self,
        *,
        command: GenerateCommand,
        provider_used: ProviderName | None,
        model_used: str | None,
        used_backup: bool,
        attempts_count: int,
        from_cache: bool,
        status: LlmStatus,
        failure_reason: str | None,
        input_tokens: int,
        cached_input_tokens: int,
        output_tokens: int,
        cost_usd_micros: int,
        started: float,
        reconcile_budgets: bool,
    ) -> int:
        now = self._now()
        latency_ms = max(0, int((self._monotonic() - started) * 1000))
        record = LlmUsageLogRecord(
            log_id=generate_id("llg_"),
            trace_id=command.trace_id,
            turn_id=command.turn_id,
            caller_service=command.caller_service,
            task_type=command.task_type,
            execution_mode=command.execution_mode,
            source_tag=command.source_tag,
            provider_used=provider_used,
            model_used=model_used,
            used_backup=used_backup,
            attempts_count=attempts_count,
            from_cache=from_cache,
            status=status,
            failure_reason=failure_reason,
            input_tokens=input_tokens,
            cached_input_tokens=cached_input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd_micros=cost_usd_micros,
            latency_ms=latency_ms,
            created_at=now,
        )
        budget_alerts: list[BudgetAlertEvent] = []
        async with self._uow_factory() as uow:
            await uow.usage_logs.insert(record)
            if reconcile_budgets:
                budget_alerts = await uow.budgets.add_spend_and_collect_warnings(
                    execution_mode=command.execution_mode,
                    source_tag=command.source_tag,
                    spend_usd_micros=cost_usd_micros,
                    now=now,
                )
            await uow.commit()

        if budget_alerts:
            await self._emit_budget_alerts(budget_alerts, trace_id=command.trace_id)

        get_logger("llm_service.generate").info(
            "llm_generate_completed",
            service="llm",
            trace_id=command.trace_id,
            turn_id=command.turn_id,
            caller_service=command.caller_service,
            task_type=command.task_type,
            execution_mode=command.execution_mode.value,
            source_tag=command.source_tag,
            status=status.value,
            from_cache=from_cache,
            used_backup=used_backup,
            attempts_count=attempts_count,
            input_tokens=input_tokens,
            cached_input_tokens=cached_input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd_micros=cost_usd_micros,
            latency_ms=latency_ms,
        )
        return latency_ms


def _strip_unsupported_option(
    request: ProviderCallRequest, unsupported_option: str | None
) -> ProviderCallRequest:
    if unsupported_option == "structured_output":
        return replace(
            request,
            expected_output_format=ExpectedOutputFormat.PLAIN_TEXT,
            output_schema=None,
        )
    if unsupported_option == "thinking_effort":
        return replace(request, thinking_effort=ThinkingEffort.OFF)
    return replace(
        request,
        thinking_effort=ThinkingEffort.OFF,
        expected_output_format=ExpectedOutputFormat.PLAIN_TEXT,
        output_schema=None,
    )
