"""Core generation use case (Task 1.3a)."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, NoReturn

from shared.alerts import AlertPayload, AlertSink
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id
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
    FormattingError,
    InvalidInputError,
    ProviderRefusedError,
)
from llm_service.domain.rules import (
    GenerateValidationInput,
    calculate_attempts_cost_micros,
    clean_and_validate_structured_json,
    compute_attempt_timeout_sec,
    compute_effective_ceiling_sec,
    parse_pricing_map,
    validate_generate_request,
)
from llm_service.ports.crypto import SecretCipher
from llm_service.ports.providers import (
    LlmProviderAdapter,
    ProviderCallRequest,
    ProviderCallResponse,
    ProviderError,
    ProviderRefusalError,
    ProviderRegistry,
    ProviderTimeoutError,
    ProviderUnsupportedOptionError,
)
from llm_service.ports.repositories import LlmUnitOfWork

MAX_EMPTY_RETRY_TOKENS = 16384


@dataclass
class _AttemptAccumulator:
    """Mutable billable token/attempt tracker across retries for one request."""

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


class GenerateUseCase:
    """Orchestrates validation, routing, targeted retries, cost accounting & logging."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], LlmUnitOfWork],
        provider_registry: ProviderRegistry,
        cipher: SecretCipher,
        config_store: RuntimeConfigStore,
        alert_sink: AlertSink,
        now_fn: Callable[[], datetime] | None = None,
        monotonic_fn: Callable[[], float] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._provider_registry = provider_registry
        self._cipher = cipher
        self._config_store = config_store
        self._alert_sink = alert_sink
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
        pricing_raw = await self._config_store.get("model_pricing_usd_per_1m_tokens")
        pricing_map = parse_pricing_map(pricing_raw)

        async with self._uow_factory() as uow:
            profile = await uow.task_profiles.get_by_task_type(command.task_type)

        try:
            validate_generate_request(
                GenerateValidationInput(
                    task_type=command.task_type,
                    instructions=command.instructions,
                    inputs=command.inputs,
                    expected_output_format=command.expected_output_format,
                    output_schema=command.output_schema,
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
            )

        assert profile is not None
        chain = (
            profile.live_chain
            if command.execution_mode == ExecutionMode.LIVE
            else profile.offline_chain
        )
        selected = await self._select_primary_target(chain)
        if selected is None:
            await self._fail_and_log(
                error=AllProvidersFailedError("No active provider key configured"),
                command=command,
                target=None,
                used_backup=False,
                accumulator=_AttemptAccumulator(),
                pricing_map=pricing_map,
                status=LlmStatus.ALL_PROVIDERS_FAILED,
                failure_reason="no_active_provider_key",
                started=started,
            )

        target, used_backup, api_key = selected
        adapter = self._provider_registry.get(target.provider)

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
        ceiling_sec = compute_effective_ceiling_sec(
            profile, command.custom_time_limit_sec
        )
        deadline = started + ceiling_sec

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

        return await self._execute_on_provider(
            command=command,
            profile=profile,
            target=target,
            used_backup=used_backup,
            adapter=adapter,
            api_key=api_key,
            base_request=base_request,
            pricing_map=pricing_map,
            started=started,
            deadline=deadline,
        )

    async def _select_primary_target(
        self, chain: tuple[ChainTarget, ...]
    ) -> tuple[ChainTarget, bool, str] | None:
        async with self._uow_factory() as uow:
            for idx, target in enumerate(chain):
                key_record = await uow.provider_keys.get_by_provider(target.provider)
                if (
                    key_record is not None
                    and key_record.status == ProviderKeyStatus.ACTIVE
                ):
                    plaintext_key = self._cipher.decrypt(key_record.encrypted_api_key)
                    return target, idx > 0, plaintext_key
        return None

    async def _execute_on_provider(
        self,
        *,
        command: GenerateCommand,
        profile: TaskProfile,
        target: ChainTarget,
        used_backup: bool,
        adapter: LlmProviderAdapter,
        api_key: str,
        base_request: ProviderCallRequest,
        pricing_map: dict[str, ModelPricing],
        started: float,
        deadline: float,
    ) -> GenerateResult:
        model_key = f"{target.provider.value}/{target.model}"
        acc = _AttemptAccumulator()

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

            if command.expected_output_format == ExpectedOutputFormat.STRUCTURED_JSON:
                assert command.output_schema is not None
                result_text = None
                result_json = await self._validate_or_retry_structured_json(
                    response_text=response.text,
                    output_schema=command.output_schema,
                    active_request=active_request,
                    call_once=call_once,
                )
                if result_json is None:
                    await self._fail_and_log(
                        error=FormattingError(),
                        command=command,
                        target=target,
                        used_backup=used_backup,
                        accumulator=acc,
                        pricing_map=pricing_map,
                        status=LlmStatus.FORMATTING_ERROR,
                        failure_reason="formatting_error",
                        started=started,
                    )
            else:
                if not response.text or not response.text.strip():
                    await self._fail_and_log(
                        error=AllProvidersFailedError(
                            "Provider returned empty response"
                        ),
                        command=command,
                        target=target,
                        used_backup=used_backup,
                        accumulator=acc,
                        pricing_map=pricing_map,
                        status=LlmStatus.ALL_PROVIDERS_FAILED,
                        failure_reason="empty_response",
                        started=started,
                    )
                result_text = response.text
                result_json = None

        except ProviderRefusalError:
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
            )
        except ProviderError as exc:
            await self._fail_and_log(
                error=AllProvidersFailedError(),
                command=command,
                target=target,
                used_backup=used_backup,
                accumulator=acc,
                pricing_map=pricing_map,
                status=LlmStatus.ALL_PROVIDERS_FAILED,
                failure_reason=type(exc).__name__,
                started=started,
            )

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
        )
        return GenerateResult(
            result_text=result_text,
            result_json=result_json,
            from_cache=False,
            input_tokens=acc.total_input,
            output_tokens=acc.total_output,
            estimated_cost_usd_micros=cost_micros,
            latency_ms=latency_ms,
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
    ) -> int:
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
            created_at=self._now(),
        )
        async with self._uow_factory() as uow:
            await uow.usage_logs.insert(record)
            await uow.commit()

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
