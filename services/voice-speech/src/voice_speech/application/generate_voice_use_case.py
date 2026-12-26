"""GenerateVoiceUseCase implementing POST /v1/tts core orchestration."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from decimal import Decimal
from typing import Any, NoReturn

from shared.alerts import AlertSink
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id
from shared.logging import bind_log_context, get_logger

from voice_speech.application._failover import (
    compute_backoff_sleep,
    emit_alert_safely,
    persist_provider_failure,
    persist_provider_success,
    resolve_non_bypassed_order,
    select_eligible_candidates,
)
from voice_speech.application.dto import GenerateVoiceCommand, GenerateVoiceResult
from voice_speech.domain import meaning_guard, script_prep
from voice_speech.domain.budget_rules import calculate_provider_cost_usd_micros
from voice_speech.domain.entities import (
    PersonaProfile,
    VoiceProviderHealth,
    VoiceUsageLog,
)
from voice_speech.domain.errors import (
    InvalidVoiceInputError,
    VoiceBudgetExceededError,
    VoiceProviderFailedError,
    VoiceServiceDisabledError,
)
from voice_speech.domain.state_machine import VoiceStatus
from voice_speech.ports.clients import (
    LlmClient,
    MediaStorageClient,
    MediaStorageError,
    MediaUploadResult,
)
from voice_speech.ports.clock import Clock
from voice_speech.ports.providers import (
    AudioProcessor,
    TtsProvider,
    TtsProviderError,
    TtsProviderRegistry,
)
from voice_speech.ports.repositories import VoiceUnitOfWork

_LOG = get_logger("voice_speech.application.generate_voice")


class _TtsFailoverExhaustedError(VoiceProviderFailedError):
    """Internal error carrying accumulated failed-attempt cost and attempts."""

    def __init__(self, *, attempts: int, cost_usd_micros: int) -> None:
        super().__init__(
            "All TTS providers failed within retry window",
            code="TTS_PROVIDER_FAILED",
        )
        self.attempts = attempts
        self.cost_usd_micros = cost_usd_micros


_REWRITE_BASE_INSTRUCTIONS = (
    "Rewrite the following Hinglish text into natural, warm, elder-mentor spoken "
    "Devanagari Hindi suitable for TTS. Preserve ALL exact digits/numbers, negations, "
    "uncertainty words, protected names, and question marks verbatim. "
    "Output plain text only."
)


class GenerateVoiceUseCase:
    """Orchestrates TTS script prep, meaning guard, synthesis, stitching, and upload."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], VoiceUnitOfWork],
        config_store: RuntimeConfigStore,
        media_client: MediaStorageClient,
        llm_client: LlmClient | None,
        audio_processor: AudioProcessor,
        provider_registry: TtsProviderRegistry,
        alert_sink: AlertSink,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._config_store = config_store
        self._media_client = media_client
        self._llm_client = llm_client
        self._audio_processor = audio_processor
        self._provider_registry = provider_registry
        self._alert_sink = alert_sink
        self._clock = clock

    async def execute(self, cmd: GenerateVoiceCommand) -> GenerateVoiceResult:
        """Execute TTS generation for the given command."""
        with bind_log_context(
            trace_id=cmd.trace_id,
            turn_id=cmd.turn_id,
            part_index=cmd.part_index,
        ):
            return await self._execute_inner(cmd)

    async def _execute_inner(self, cmd: GenerateVoiceCommand) -> GenerateVoiceResult:
        start_mono = self._clock.monotonic()
        ist_date = self._clock.today_ist()
        config = await self._config_store.get_all()

        # 1. Kill switch check
        if not bool(config.get("tts_enabled", True)):
            await self._record_usage_only(
                status=VoiceStatus.SERVICE_DISABLED,
                provider_id=None,
                priority=cmd.priority,
                language=cmd.language,
                persona_id=cmd.persona_profile_id,
                chars_billed=0,
                duration_sec=None,
                cost_usd_micros=0,
                attempts_count=0,
                start_mono=start_mono,
                cmd=cmd,
            )
            raise VoiceServiceDisabledError("TTS service is disabled")

        # 2. Input validation
        raw_text = cmd.text.strip()
        if not raw_text:
            raise InvalidVoiceInputError("text must not be empty", code="EMPTY_TEXT")

        language = cmd.language.strip().lower()
        supported_languages = [
            str(lang).casefold()
            for lang in config.get(
                "supported_languages", ["hindi", "hinglish", "english"]
            )
        ]
        if language not in supported_languages:
            raise InvalidVoiceInputError(
                f"Unsupported language: {cmd.language}",
                code="UNSUPPORTED_LANGUAGE",
            )

        priority = cmd.priority.strip().lower()
        if priority not in ("paid", "free"):
            raise InvalidVoiceInputError(
                f"Invalid priority: {cmd.priority}",
                code="INVALID_PRIORITY",
            )

        max_chars = int(
            config.get("tts_max_chars_extended", 12000)
            if cmd.extended_mode
            else config.get("tts_max_chars_standard", 4000)
        )
        if len(raw_text) > max_chars:
            raise InvalidVoiceInputError(
                f"Script length {len(raw_text)} exceeds limit {max_chars}",
                code="SCRIPT_TOO_LONG",
            )

        # 3. Load and validate persona profile
        persona = await self._load_persona(cmd.persona_profile_id)
        if persona is None or not persona.is_active:
            raise InvalidVoiceInputError(
                "Persona profile not found or inactive",
                code="INVALID_PERSONA",
            )

        retry_window_sec = float(config.get("tts_retry_window_sec", 180))
        deadline = start_mono + retry_window_sec

        # 3b. Upfront TTS char budget reservation (pinned ist_date, FOR UPDATE)
        reserved_chars = len(raw_text)
        daily_cap = int(config.get("tts_daily_char_cap", 120000))
        paid_reserve_pct = int(config.get("tts_paid_reserve_pct", 30))
        async with self._uow_factory() as uow:
            reserved_ok = await uow.budget_counters.reserve_tts_chars(
                ist_date,
                reserved_chars=reserved_chars,
                priority=priority,
                daily_cap=daily_cap,
                paid_reserve_pct=paid_reserve_pct,
            )
            await uow.commit()
        if not reserved_ok:
            await self._emit_alert(
                category="voice_budget_exceeded",
                severity="warning",
                message="Daily TTS budget exceeded",
                trace_id=cmd.trace_id,
                context={
                    "operation": "tts",
                    "priority": priority,
                    "reserved_chars": reserved_chars,
                    "ist_date": ist_date.isoformat(),
                    "tts_daily_char_cap": daily_cap,
                    "tts_paid_reserve_pct": paid_reserve_pct,
                },
            )
            await self._record_usage_only(
                status=VoiceStatus.BUDGET_EXCEEDED,
                provider_id=None,
                priority=priority,
                language=language,
                persona_id=persona.persona_id,
                chars_billed=0,
                duration_sec=None,
                cost_usd_micros=0,
                attempts_count=0,
                start_mono=start_mono,
                cmd=cmd,
            )
            raise VoiceBudgetExceededError("Daily TTS budget exceeded")

        total_cost_usd_micros = 0
        committed_budget = False
        try:
            # 4. Script prep step 5a: deterministic non-spoken cleanup
            cleaned = script_prep.clean_script(raw_text)

            # 5. Step 5b: Hinglish -> Devanagari LLM rewrite (BEFORE verbalization)
            if script_prep.needs_script_rewrite(cleaned, language):
                rewritten = await self._rewrite_with_meaning_guard(
                    cleaned=cleaned,
                    protected_terms=cmd.protected_terms,
                    deadline=deadline,
                    persona=persona,
                    priority=priority,
                    language=language,
                    start_mono=start_mono,
                    cmd=cmd,
                )
            else:
                rewritten = cleaned

            # 6. Script prep 5c & 5d: verbalization, pronunciation & pause segments
            verbalized = script_prep.verbalize_script(rewritten, language=language)
            final_spoken_script = script_prep.apply_pronunciation(
                verbalized, persona.pronunciation_dict_json
            )
            segments = script_prep.segment_with_pauses(final_spoken_script, persona)
            if not segments:
                segments = [(final_spoken_script, 0.0)]

            # 7. Synthesize segments with 180s failover & circuit breaker
            audio_segments: list[tuple[bytes, float]] = []
            winning_provider_id = ""
            attempts_count = 0
            try:
                for seg_text, trailing_pause in segments:
                    (
                        seg_audio,
                        seg_provider_id,
                        seg_attempts,
                        seg_cost,
                    ) = await self._synthesize_segment_with_failover(
                        seg_text=seg_text,
                        language=language,
                        persona=persona,
                        config=config,
                        deadline=deadline,
                        trace_id=cmd.trace_id,
                    )
                    audio_segments.append((seg_audio, trailing_pause))
                    winning_provider_id = seg_provider_id
                    attempts_count += seg_attempts
                    total_cost_usd_micros += seg_cost

                concat_result = await asyncio.to_thread(
                    self._audio_processor.concat_with_pauses, audio_segments
                )
            except VoiceProviderFailedError as exc:
                if isinstance(exc, _TtsFailoverExhaustedError):
                    attempts_count += exc.attempts
                    total_cost_usd_micros += exc.cost_usd_micros
                await self._record_usage_only(
                    status=VoiceStatus.PROVIDER_FAILED,
                    provider_id=winning_provider_id or None,
                    priority=priority,
                    language=language,
                    persona_id=persona.persona_id,
                    chars_billed=0,
                    duration_sec=None,
                    cost_usd_micros=total_cost_usd_micros,
                    attempts_count=attempts_count,
                    start_mono=start_mono,
                    cmd=cmd,
                )
                raise
            finally:
                audio_segments.clear()

            final_audio_bytes = concat_result.audio_bytes
            final_duration_sec = concat_result.audio_duration_sec
            del concat_result

            # 8. Upload to media-storage with single idempotency key & 1 transient retry
            upload_idempotency_key = (
                f"tts-upload:{generate_id('trc_').removeprefix('trc_')}"
            )
            try:
                upload_res = await self._upload_with_retry(
                    audio_bytes=final_audio_bytes,
                    idempotency_key=upload_idempotency_key,
                    provider_id=winning_provider_id,
                    persona_id=persona.persona_id,
                    priority=priority,
                    language=language,
                    cost_usd_micros=total_cost_usd_micros,
                    attempts_count=attempts_count,
                    start_mono=start_mono,
                    cmd=cmd,
                )
            finally:
                # Drop reference to raw audio bytes immediately after upload attempt.
                final_audio_bytes = b""

            chars_billed = len(final_spoken_script)
            latency_ms = max(0, int((self._clock.monotonic() - start_mono) * 1000))

            # 9. Reconcile daily counter (delta = final - reserved) + privacy-safe log
            async with self._uow_factory() as uow:
                await uow.budget_counters.reconcile_tts_commit(
                    ist_date,
                    reserved_chars=reserved_chars,
                    final_chars=chars_billed,
                    priority=priority,
                    cost_usd_micros=total_cost_usd_micros,
                )
                await uow.usage_logs.insert(
                    VoiceUsageLog(
                        log_id=generate_id("vlg_"),
                        operation="tts",
                        status=VoiceStatus.SUCCESS,
                        provider_id=winning_provider_id,
                        priority=priority,
                        language=language,
                        persona_id=persona.persona_id,
                        chars_billed=chars_billed,
                        audio_duration_sec=Decimal(f"{final_duration_sec:.2f}"),
                        estimated_cost_usd_micros=total_cost_usd_micros,
                        latency_ms=latency_ms,
                        attempts_count=attempts_count,
                        from_cache=False,
                        trace_id=cmd.trace_id,
                        turn_id=cmd.turn_id,
                        part_index=cmd.part_index,
                        created_at=self._clock.now_utc(),
                    )
                )
                await uow.commit()
            committed_budget = True
        finally:
            if not committed_budget:
                async with self._uow_factory() as uow:
                    await uow.budget_counters.refund_tts_chars(
                        ist_date,
                        reserved_chars=reserved_chars,
                        priority=priority,
                        cost_usd_micros=total_cost_usd_micros,
                    )
                    await uow.commit()

        _LOG.info(
            "tts_completed",
            operation="tts",
            status=VoiceStatus.SUCCESS.value,
            provider_id=winning_provider_id,
            persona_id=persona.persona_id,
            priority=priority,
            language=language,
            chars_billed=chars_billed,
            audio_duration_sec=final_duration_sec,
            latency_ms=latency_ms,
            attempts_count=attempts_count,
        )

        return GenerateVoiceResult(
            status=VoiceStatus.SUCCESS,
            audio_media_id=upload_res.media_id,
            audio_duration_sec=final_duration_sec,
            final_spoken_script=(
                final_spoken_script if cmd.include_final_script else None
            ),
            turn_id=cmd.turn_id,
            part_index=cmd.part_index,
        )

    async def _load_persona(
        self, persona_profile_id: str | None
    ) -> PersonaProfile | None:
        async with self._uow_factory() as uow:
            if persona_profile_id is None or not persona_profile_id.strip():
                return await uow.personas.get_default()
            return await uow.personas.get_by_id(persona_profile_id.strip())

    async def _synthesize_segment_with_failover(
        self,
        *,
        seg_text: str,
        language: str,
        persona: PersonaProfile,
        config: dict[str, Any],
        deadline: float,
        trace_id: str,
    ) -> tuple[bytes, str, int, int]:
        configured_order = [
            str(pid)
            for pid in config.get("tts_provider_order", ["navana_tts", "bolna_tts"])
        ]
        bypassed_cfg = {str(pid) for pid in config.get("bypassed_providers", [])}
        failure_threshold = int(config.get("provider_failure_threshold", 3))
        cooldown_sec = int(config.get("provider_cooldown_sec", 60))
        pricing = config.get("provider_pricing_usd_micros", {})
        speaking_pace = float(persona.speaking_pace)

        async with self._uow_factory() as uow:
            existing_health = await uow.provider_health.get_all("tts")
        health_map: dict[str, VoiceProviderHealth] = {
            h.provider_id: h for h in existing_health
        }

        non_bypassed_order = resolve_non_bypassed_order(
            registered_ids=self._provider_registry.list_tts_ids(),
            configured_order=configured_order,
            bypassed_cfg=bypassed_cfg,
            health_map=health_map,
        )
        if not non_bypassed_order:
            raise VoiceProviderFailedError(
                "No non-bypassed TTS provider registered", code="NO_TTS_PROVIDER"
            )

        attempts = 0
        total_cost = 0
        while True:
            remaining = deadline - self._clock.monotonic()
            if remaining <= 0 and attempts > 0:
                break
            candidates = select_eligible_candidates(
                non_bypassed_order,
                health_map,
                now=self._clock.now_utc(),
            )
            for pid in candidates:
                remaining_now = deadline - self._clock.monotonic()
                if remaining_now <= 0 and attempts > 0:
                    break
                provider: TtsProvider = self._provider_registry.get_tts(pid)
                voice_id = persona.provider_voice_map_json.get(pid)
                attempts += 1
                timeout_sec = max(
                    1.0, min(30.0, remaining_now if remaining_now > 0 else 1.0)
                )
                try:
                    out = await provider.synthesize(
                        seg_text,
                        language=language,
                        voice_id=voice_id,
                        speaking_pace=speaking_pace,
                        timeout_sec=timeout_sec,
                    )
                    await persist_provider_success(
                        self._uow_factory,
                        health_map,
                        provider_id=pid,
                        operation="tts",
                    )
                    seg_cost = out.estimated_cost_usd_micros
                    if seg_cost <= 0:
                        seg_cost, is_priced = calculate_provider_cost_usd_micros(
                            pricing,
                            provider_id=pid,
                            operation="tts",
                            chars=len(seg_text),
                        )
                        if not is_priced:
                            _LOG.warning(
                                "unpriced_provider",
                                operation="tts",
                                provider_id=pid,
                                message=(
                                    "Provider missing from provider_pricing_usd_micros"
                                ),
                            )
                    total_cost += max(0, seg_cost)
                    return out.audio_bytes, pid, attempts, total_cost
                except (TtsProviderError, OSError, TimeoutError) as exc:
                    attempt_cost = int(
                        getattr(exc, "estimated_cost_usd_micros", 0) or 0
                    )
                    total_cost += max(0, attempt_cost)
                    err_code = getattr(exc, "code", type(exc).__name__)
                    await persist_provider_failure(
                        self._uow_factory,
                        health_map,
                        provider_id=pid,
                        operation="tts",
                        threshold=failure_threshold,
                        cooldown_sec=cooldown_sec,
                        now=self._clock.now_utc(),
                        error_code=str(err_code),
                    )

            remaining_after = deadline - self._clock.monotonic()
            if remaining_after <= 0:
                break
            await asyncio.sleep(compute_backoff_sleep(attempts, remaining_after))

        await self._emit_alert(
            category="voice_provider_retry_exhausted",
            severity="error",
            message="All TTS providers failed within retry window",
            trace_id=trace_id,
            context={"operation": "tts", "attempts_count": attempts},
        )
        raise _TtsFailoverExhaustedError(
            attempts=attempts,
            cost_usd_micros=total_cost,
        )

    async def _rewrite_with_meaning_guard(
        self,
        *,
        cleaned: str,
        protected_terms: list[str],
        deadline: float,
        persona: PersonaProfile,
        priority: str,
        language: str,
        start_mono: float,
        cmd: GenerateVoiceCommand,
    ) -> str:
        llm_client = self._llm_client
        if llm_client is None:
            await self._fail_script_rewrite(
                reason="LLM client not configured",
                persona_id=persona.persona_id,
                priority=priority,
                language=language,
                start_mono=start_mono,
                cmd=cmd,
            )

        chunks = script_prep.split_paragraph_chunks(cleaned, max_chars=1200)
        if not chunks:
            return cleaned

        semaphore = asyncio.Semaphore(3)
        results: list[str] = [""] * len(chunks)

        async def _process_chunk(idx: int, chunk: str) -> None:
            async with semaphore:
                results[idx] = await self._rewrite_single_chunk(
                    llm_client=llm_client,
                    chunk=chunk,
                    protected_terms=protected_terms,
                    deadline=deadline,
                    persona_id=persona.persona_id,
                    priority=priority,
                    language=language,
                    start_mono=start_mono,
                    cmd=cmd,
                )

        try:
            async with asyncio.TaskGroup() as tg:
                for idx, chunk in enumerate(chunks):
                    tg.create_task(_process_chunk(idx, chunk))
        except* VoiceProviderFailedError as exc_group:
            raise exc_group.exceptions[0] from None
        return "\n\n".join(results)

    async def _rewrite_single_chunk(
        self,
        *,
        llm_client: LlmClient,
        chunk: str,
        protected_terms: list[str],
        deadline: float,
        persona_id: str,
        priority: str,
        language: str,
        start_mono: float,
        cmd: GenerateVoiceCommand,
    ) -> str:
        first_text = await self._call_llm(
            llm_client=llm_client,
            source_text=chunk,
            instructions=_REWRITE_BASE_INSTRUCTIONS,
            deadline=deadline,
            persona_id=persona_id,
            priority=priority,
            language=language,
            start_mono=start_mono,
            cmd=cmd,
        )
        check1 = meaning_guard.verify(chunk, first_text, protected_terms)
        if check1.passed:
            return first_text

        feedback = "; ".join(check1.reasons)
        retry_instructions = (
            f"{_REWRITE_BASE_INSTRUCTIONS}\n"
            f"IMPORTANT FIX: Your previous attempt failed meaning checks ({feedback}). "
            "Preserve every single one of those elements verbatim."
        )
        second_text = await self._call_llm(
            llm_client=llm_client,
            source_text=chunk,
            instructions=retry_instructions,
            deadline=deadline,
            persona_id=persona_id,
            priority=priority,
            language=language,
            start_mono=start_mono,
            cmd=cmd,
        )
        check2 = meaning_guard.verify(chunk, second_text, protected_terms)
        if check2.passed:
            return second_text

        # Second meaning_guard failure -> sentence-by-sentence rewrite & verify.
        sentences = script_prep.split_into_sentences(chunk)
        rewritten_sentences: list[str] = []
        for sent in sentences:
            sent_out = await self._call_llm(
                llm_client=llm_client,
                source_text=sent,
                instructions=_REWRITE_BASE_INSTRUCTIONS,
                deadline=deadline,
                persona_id=persona_id,
                priority=priority,
                language=language,
                start_mono=start_mono,
                cmd=cmd,
            )
            sent_check = meaning_guard.verify(sent, sent_out, protected_terms)
            if not sent_check.passed:
                await self._fail_script_rewrite(
                    reason=(
                        f"sentence meaning_guard failed: "
                        f"{'; '.join(sent_check.reasons)}"
                    ),
                    persona_id=persona_id,
                    priority=priority,
                    language=language,
                    start_mono=start_mono,
                    cmd=cmd,
                )
            rewritten_sentences.append(sent_out)
        return " ".join(rewritten_sentences)

    async def _call_llm(
        self,
        *,
        llm_client: LlmClient,
        source_text: str,
        instructions: str,
        deadline: float,
        persona_id: str,
        priority: str,
        language: str,
        start_mono: float,
        cmd: GenerateVoiceCommand,
    ) -> str:
        remaining = max(1, int(deadline - self._clock.monotonic()))
        timeout_sec = min(45, remaining)
        try:
            res = await llm_client.rewrite_script(
                instructions=instructions,
                source_text=source_text,
                trace_id=cmd.trace_id,
                turn_id=cmd.turn_id,
                timeout_sec=timeout_sec,
                max_output_length=2500,
            )
        except Exception as exc:
            await self._fail_script_rewrite(
                reason=f"llm exception: {type(exc).__name__}",
                persona_id=persona_id,
                priority=priority,
                language=language,
                start_mono=start_mono,
                cmd=cmd,
            )

        if res.status != "Success" or not res.text:
            await self._fail_script_rewrite(
                reason=f"llm status={res.status}",
                persona_id=persona_id,
                priority=priority,
                language=language,
                start_mono=start_mono,
                cmd=cmd,
            )
        return res.text

    async def _fail_script_rewrite(
        self,
        *,
        reason: str,
        persona_id: str,
        priority: str,
        language: str,
        start_mono: float,
        cmd: GenerateVoiceCommand,
    ) -> NoReturn:
        await self._emit_alert(
            category="voice_script_rewrite_failed",
            severity="warning",
            message=f"script_rewrite failed: {reason}",
            trace_id=cmd.trace_id,
            context={"operation": "tts", "reason": reason},
        )
        await self._record_usage_only(
            status=VoiceStatus.PROVIDER_FAILED,
            provider_id=None,
            priority=priority,
            language=language,
            persona_id=persona_id,
            chars_billed=0,
            duration_sec=None,
            cost_usd_micros=0,
            attempts_count=0,
            start_mono=start_mono,
            cmd=cmd,
        )
        raise VoiceProviderFailedError(
            "Script rewrite failed; refusing degraded fallback",
            code="SCRIPT_REWRITE_FAILED",
        )

    async def _upload_with_retry(
        self,
        *,
        audio_bytes: bytes,
        idempotency_key: str,
        provider_id: str,
        persona_id: str,
        priority: str,
        language: str,
        cost_usd_micros: int,
        attempts_count: int,
        start_mono: float,
        cmd: GenerateVoiceCommand,
    ) -> MediaUploadResult:
        last_exc: MediaStorageError | None = None
        for attempt in range(2):
            try:
                return await self._media_client.store_media(
                    audio_bytes,
                    category="generated_voice_replies",
                    file_type="audio/ogg; codecs=opus",
                    filename="reply.ogg",
                    idempotency_key=idempotency_key,
                    trace_id=cmd.trace_id,
                )
            except MediaStorageError as exc:
                last_exc = exc
                if exc.status in (
                    "Invalid File / Limit Exceeded",
                    "Not Found",
                    "Expired / Deleted",
                ):
                    await self._record_usage_only(
                        status=VoiceStatus.INVALID_INPUT,
                        provider_id=provider_id,
                        priority=priority,
                        language=language,
                        persona_id=persona_id,
                        chars_billed=0,
                        duration_sec=None,
                        cost_usd_micros=cost_usd_micros,
                        attempts_count=attempts_count,
                        start_mono=start_mono,
                        cmd=cmd,
                    )
                    raise InvalidVoiceInputError(
                        exc.message, code="MEDIA_UPLOAD_INVALID"
                    ) from exc

                if exc.status == "Service Disabled":
                    await self._emit_alert(
                        category="media_storage_unavailable",
                        severity="error",
                        message=(
                            f"media-storage disabled during TTS upload: {exc.message}"
                        ),
                        trace_id=cmd.trace_id,
                        context={"status": exc.status},
                    )
                    await self._record_usage_only(
                        status=VoiceStatus.SERVICE_DISABLED,
                        provider_id=provider_id,
                        priority=priority,
                        language=language,
                        persona_id=persona_id,
                        chars_billed=0,
                        duration_sec=None,
                        cost_usd_micros=cost_usd_micros,
                        attempts_count=attempts_count,
                        start_mono=start_mono,
                        cmd=cmd,
                    )
                    raise VoiceServiceDisabledError(
                        "Media storage service is disabled"
                    ) from exc

                # Transient Storage Unavailable -> retry once reusing exact same key.
                if attempt == 0:
                    continue

        await self._emit_alert(
            category="media_storage_unavailable",
            severity="error",
            message=(
                f"media-storage unavailable during TTS upload: "
                f"{last_exc.message if last_exc else 'unknown'}"
            ),
            trace_id=cmd.trace_id,
            context={"status": last_exc.status if last_exc else "Storage Unavailable"},
        )
        await self._record_usage_only(
            status=VoiceStatus.PROVIDER_FAILED,
            provider_id=provider_id,
            priority=priority,
            language=language,
            persona_id=persona_id,
            chars_billed=0,
            duration_sec=None,
            cost_usd_micros=cost_usd_micros,
            attempts_count=attempts_count,
            start_mono=start_mono,
            cmd=cmd,
        )
        raise VoiceProviderFailedError(
            "Media storage unavailable during TTS upload",
            code="MEDIA_STORAGE_UNAVAILABLE",
        )

    async def _emit_alert(
        self,
        *,
        category: str,
        severity: str,
        message: str,
        trace_id: str,
        context: dict[str, Any],
    ) -> None:
        await emit_alert_safely(
            self._alert_sink,
            category=category,
            severity=severity,
            message=message,
            trace_id=trace_id,
            context=context,
        )

    async def _record_usage_only(
        self,
        *,
        status: VoiceStatus,
        provider_id: str | None,
        priority: str | None,
        language: str | None,
        persona_id: str | None,
        chars_billed: int,
        duration_sec: Decimal | None,
        cost_usd_micros: int,
        attempts_count: int,
        start_mono: float,
        cmd: GenerateVoiceCommand,
    ) -> None:
        latency_ms = max(0, int((self._clock.monotonic() - start_mono) * 1000))
        async with self._uow_factory() as uow:
            await uow.usage_logs.insert(
                VoiceUsageLog(
                    log_id=generate_id("vlg_"),
                    operation="tts",
                    status=status,
                    provider_id=provider_id,
                    priority=priority,
                    language=language,
                    persona_id=persona_id,
                    chars_billed=chars_billed,
                    audio_duration_sec=duration_sec,
                    estimated_cost_usd_micros=cost_usd_micros,
                    latency_ms=latency_ms,
                    attempts_count=attempts_count,
                    from_cache=False,
                    trace_id=cmd.trace_id,
                    turn_id=cmd.turn_id,
                    part_index=cmd.part_index,
                    created_at=self._clock.now_utc(),
                )
            )
            await uow.commit()
