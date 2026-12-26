"""TranscribeVoiceUseCase implementing POST /v1/stt core orchestration."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import date, timedelta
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
from voice_speech.application.dto import TranscribeVoiceCommand, TranscribeVoiceResult
from voice_speech.domain.budget_rules import (
    calculate_provider_cost_usd_micros,
    can_run_stt,
)
from voice_speech.domain.entities import (
    SttCacheEntry,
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
from voice_speech.domain.transcript_rules import (
    is_needs_clarification,
    normalize_transcript,
)
from voice_speech.ports.clients import (
    MediaStorageClient,
    MediaStorageError,
    TempLinkInfo,
)
from voice_speech.ports.clock import Clock
from voice_speech.ports.providers import (
    AudioProcessor,
    ProviderSttOutput,
    SttProvider,
    SttProviderError,
    SttProviderRegistry,
)
from voice_speech.ports.repositories import VoiceUnitOfWork

_LOG = get_logger("voice_speech.application.transcribe_voice")

_DEFAULT_LEASE_POLL_INTERVAL_SEC = 0.5


class TranscribeVoiceUseCase:
    """Orchestrates STT transcription with dedup, lease locking, limits, and logging."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], VoiceUnitOfWork],
        config_store: RuntimeConfigStore,
        media_client: MediaStorageClient,
        audio_processor: AudioProcessor,
        provider_registry: SttProviderRegistry,
        alert_sink: AlertSink,
        clock: Clock,
        lease_poll_interval_sec: float = _DEFAULT_LEASE_POLL_INTERVAL_SEC,
    ) -> None:
        self._uow_factory = uow_factory
        self._config_store = config_store
        self._media_client = media_client
        self._audio_processor = audio_processor
        self._provider_registry = provider_registry
        self._alert_sink = alert_sink
        self._clock = clock
        self._lease_poll_interval_sec = lease_poll_interval_sec

    async def execute(self, cmd: TranscribeVoiceCommand) -> TranscribeVoiceResult:
        """Execute STT transcription for the given audio_media_id."""
        with bind_log_context(
            trace_id=cmd.trace_id,
            turn_id=cmd.turn_id,
            part_index=cmd.part_index,
        ):
            return await self._execute_inner(cmd)

    async def _execute_inner(
        self, cmd: TranscribeVoiceCommand
    ) -> TranscribeVoiceResult:
        start_mono = self._clock.monotonic()
        ist_date = self._clock.today_ist()
        config = await self._config_store.get_all()

        # 1. Kill switch check
        if not bool(config.get("stt_enabled", True)):
            await self._record_usage_only(
                status=VoiceStatus.SERVICE_DISABLED,
                provider_id=None,
                language=cmd.language_hint,
                duration_sec=None,
                cost_usd_micros=0,
                attempts_count=0,
                from_cache=False,
                start_mono=start_mono,
                cmd=cmd,
            )
            raise VoiceServiceDisabledError("STT service is disabled")

        # 2. Input validation
        media_id = cmd.audio_media_id.strip()
        if not media_id:
            raise InvalidVoiceInputError(
                "audio_media_id must not be empty", code="EMPTY_MEDIA_ID"
            )

        supported_languages = [
            str(lang).casefold()
            for lang in config.get(
                "supported_languages", ["hindi", "hinglish", "english"]
            )
        ]
        if (
            cmd.language_hint is not None
            and cmd.language_hint.casefold() not in supported_languages
        ):
            raise InvalidVoiceInputError(
                f"Unsupported language_hint: {cmd.language_hint}",
                code="UNSUPPORTED_LANGUAGE",
            )

        # 3. Dedup cache check
        cached = await self._lookup_cache(media_id)
        if cached is not None:
            return await self._return_cached(cached, start_mono=start_mono, cmd=cmd)

        # 4. Acquire STT dedup lease (or wait for in-flight holder to populate cache)
        retry_window_sec = int(config.get("stt_retry_window_sec", 180))
        lease_ttl_sec = max(retry_window_sec + 20, 200)
        holder_id = generate_id("job_")
        wait_deadline = start_mono + retry_window_sec

        acquired = False
        while not acquired:
            now = self._clock.now_utc()
            expires_at = now + timedelta(seconds=lease_ttl_sec)
            async with self._uow_factory() as uow:
                acquired = await uow.stt_cache.acquire_lease(
                    media_id,
                    holder_id=holder_id,
                    now=now,
                    expires_at=expires_at,
                )
                await uow.commit()
            if acquired:
                break

            if self._clock.monotonic() >= wait_deadline:
                raise VoiceProviderFailedError(
                    "Timed out waiting for in-flight STT transcription"
                )

            await asyncio.sleep(self._lease_poll_interval_sec)
            cached = await self._lookup_cache(media_id)
            if cached is not None:
                return await self._return_cached(cached, start_mono=start_mono, cmd=cmd)

        try:
            # Re-check cache after acquiring lease in case previous holder just finished
            cached = await self._lookup_cache(media_id)
            if cached is not None:
                return await self._return_cached(cached, start_mono=start_mono, cmd=cmd)

            return await self._transcribe_uncached(
                media_id=media_id,
                cmd=cmd,
                config=config,
                ist_date=ist_date,
                start_mono=start_mono,
            )
        finally:
            async with self._uow_factory() as uow:
                await uow.stt_cache.release_lease(media_id, holder_id=holder_id)
                await uow.commit()

    async def _lookup_cache(self, media_id: str) -> SttCacheEntry | None:
        now = self._clock.now_utc()
        async with self._uow_factory() as uow:
            return await uow.stt_cache.get_unexpired(media_id, now=now)

    async def _return_cached(
        self,
        entry: SttCacheEntry,
        *,
        start_mono: float,
        cmd: TranscribeVoiceCommand,
    ) -> TranscribeVoiceResult:
        latency_ms = self._elapsed_ms(start_mono)
        await self._record_usage_only(
            status=entry.status,
            provider_id=entry.provider_id,
            language=entry.detected_language,
            duration_sec=entry.audio_duration_sec,
            cost_usd_micros=0,
            attempts_count=0,
            from_cache=True,
            start_mono=start_mono,
            cmd=cmd,
        )
        _LOG.info(
            "stt_completed",
            operation="stt",
            provider_id=entry.provider_id,
            status=entry.status.value,
            from_cache=True,
            latency_ms=latency_ms,
            attempts_count=0,
        )
        return TranscribeVoiceResult(
            status=entry.status,
            transcript=entry.transcript or "",
            detected_language=entry.detected_language,
            audio_duration_sec=(
                float(entry.audio_duration_sec)
                if entry.audio_duration_sec is not None
                else None
            ),
            from_cache=True,
            turn_id=cmd.turn_id,
            part_index=cmd.part_index,
        )

    async def _transcribe_uncached(
        self,
        *,
        media_id: str,
        cmd: TranscribeVoiceCommand,
        config: dict[str, Any],
        ist_date: date,
        start_mono: float,
    ) -> TranscribeVoiceResult:
        max_file_bytes = int(config.get("stt_max_file_bytes", 6291456))
        max_duration_sec = float(config.get("stt_max_duration_sec", 180))
        max_transcript_chars = int(config.get("stt_max_transcript_chars", 3000))
        retry_window_sec = float(config.get("stt_retry_window_sec", 180))
        daily_cap_minutes = int(config.get("stt_daily_cap_minutes", 1000))

        # 4b. Pre-check daily STT budget (cache hits already bypassed this)
        async with self._uow_factory() as uow:
            counter = await uow.budget_counters.get_for_date(ist_date)
        used_seconds = float(counter.stt_seconds_used) if counter is not None else 0.0
        if not can_run_stt(
            seconds_used=used_seconds, daily_cap_minutes=daily_cap_minutes
        ):
            await emit_alert_safely(
                self._alert_sink,
                severity="warning",
                category="voice_budget_exceeded",
                message="Daily STT budget exceeded",
                trace_id=cmd.trace_id,
                context={
                    "operation": "stt",
                    "ist_date": ist_date.isoformat(),
                    "stt_seconds_used": used_seconds,
                    "stt_daily_cap_minutes": daily_cap_minutes,
                },
            )
            await self._record_usage_only(
                status=VoiceStatus.BUDGET_EXCEEDED,
                provider_id=None,
                language=cmd.language_hint,
                duration_sec=None,
                cost_usd_micros=0,
                attempts_count=0,
                from_cache=False,
                start_mono=start_mono,
                cmd=cmd,
            )
            raise VoiceBudgetExceededError("Daily STT budget exceeded")

        # 5. Fetch audio via media-storage
        temp_link = await self._fetch_temp_link(media_id, trace_id=cmd.trace_id)
        audio_bytes = b""
        try:
            audio_bytes = await self._download_audio(
                temp_link.temp_url,
                max_bytes=max_file_bytes,
                trace_id=cmd.trace_id,
            )

            # 6. Size & duration limit checks
            if len(audio_bytes) == 0:
                await self._record_usage_only(
                    status=VoiceStatus.NEEDS_CLARIFICATION,
                    provider_id=None,
                    language=None,
                    duration_sec=Decimal("0.00"),
                    cost_usd_micros=0,
                    attempts_count=0,
                    from_cache=False,
                    start_mono=start_mono,
                    cmd=cmd,
                )
                _LOG.info(
                    "stt_completed",
                    operation="stt",
                    status=VoiceStatus.NEEDS_CLARIFICATION.value,
                    from_cache=False,
                    latency_ms=self._elapsed_ms(start_mono),
                    attempts_count=0,
                )
                return TranscribeVoiceResult(
                    status=VoiceStatus.NEEDS_CLARIFICATION,
                    transcript="",
                    detected_language=None,
                    audio_duration_sec=0.0,
                    from_cache=False,
                    turn_id=cmd.turn_id,
                    part_index=cmd.part_index,
                )

            if len(audio_bytes) > max_file_bytes:
                raise InvalidVoiceInputError(
                    "Audio file exceeds maximum allowed size",
                    code="AUDIO_TOO_LARGE",
                )

            probed_duration = await asyncio.to_thread(
                self._audio_processor.probe_duration_sec,
                audio_bytes,
                temp_link.file_type,
            )
            if probed_duration is None:
                raise InvalidVoiceInputError(
                    "Audio file is corrupt or unprobeable",
                    code="AUDIO_UNPROBEABLE",
                )
            if probed_duration > max_duration_sec:
                raise InvalidVoiceInputError(
                    "Audio duration exceeds maximum allowed limit",
                    code="AUDIO_TOO_LONG",
                )

            # 7. Invoke configured STT provider(s) within retry window
            (
                output,
                winning_provider_id,
                attempts_count,
                failed_cost_micros,
            ) = await self._call_stt_providers(
                audio_bytes=audio_bytes,
                mime_type=temp_link.file_type,
                language_hint=cmd.language_hint,
                config=config,
                deadline=start_mono + retry_window_sec,
                ist_date=ist_date,
                start_mono=start_mono,
                cmd=cmd,
            )
        finally:
            audio_bytes = b""

        # 8. Transcript normalization & quality guard
        duration_sec = (
            output.audio_duration_sec
            if output.audio_duration_sec is not None
            else probed_duration
        )
        duration_decimal = Decimal(str(round(duration_sec, 2)))
        winning_cost_micros = self._estimate_cost_micros(
            output=output,
            provider_id=winning_provider_id,
            duration_sec=duration_sec,
            config=config,
        )
        cost_micros = failed_cost_micros + winning_cost_micros

        normalized = normalize_transcript(output.transcript)
        if is_needs_clarification(normalized):
            outcome_status = VoiceStatus.NEEDS_CLARIFICATION
            final_transcript = ""
        elif len(normalized) > max_transcript_chars:
            await self._record_usage_only(
                status=VoiceStatus.INVALID_INPUT,
                provider_id=winning_provider_id,
                language=output.detected_language,
                duration_sec=duration_decimal,
                cost_usd_micros=cost_micros,
                attempts_count=attempts_count,
                from_cache=False,
                start_mono=start_mono,
                cmd=cmd,
            )
            raise InvalidVoiceInputError(
                "Transcript exceeds maximum allowed character length",
                code="TRANSCRIPT_TOO_LONG",
            )
        else:
            outcome_status = VoiceStatus.SUCCESS
            final_transcript = normalized

        # 9. Single-UoW atomic persist: cache + daily counter + usage log
        now = self._clock.now_utc()
        latency_ms = self._elapsed_ms(start_mono)
        cache_entry = SttCacheEntry(
            audio_media_id=media_id,
            status=outcome_status,
            transcript=final_transcript,
            detected_language=output.detected_language,
            audio_duration_sec=duration_decimal,
            provider_id=winning_provider_id,
            expires_at=now + timedelta(days=30),
            created_at=now,
        )
        usage_log = self._build_usage_log(
            status=outcome_status,
            provider_id=winning_provider_id,
            language=output.detected_language,
            duration_sec=duration_decimal,
            cost_usd_micros=cost_micros,
            latency_ms=latency_ms,
            attempts_count=attempts_count,
            from_cache=False,
            cmd=cmd,
            created_at=now,
        )
        async with self._uow_factory() as uow:
            await uow.stt_cache.upsert_if_absent(cache_entry)
            await uow.budget_counters.record_stt_usage(
                ist_date,
                seconds_used=duration_decimal,
                cost_usd_micros=cost_micros,
            )
            await uow.usage_logs.insert(usage_log)
            await uow.commit()

        _LOG.info(
            "stt_completed",
            operation="stt",
            provider_id=winning_provider_id,
            status=outcome_status.value,
            from_cache=False,
            latency_ms=latency_ms,
            attempts_count=attempts_count,
        )
        return TranscribeVoiceResult(
            status=outcome_status,
            transcript=final_transcript,
            detected_language=output.detected_language,
            audio_duration_sec=float(duration_decimal),
            from_cache=False,
            turn_id=cmd.turn_id,
            part_index=cmd.part_index,
        )

    async def _fetch_temp_link(self, media_id: str, *, trace_id: str) -> TempLinkInfo:
        try:
            return await self._media_client.get_temp_link(media_id, trace_id=trace_id)
        except MediaStorageError as exc:
            await self._handle_media_error(exc, trace_id=trace_id)
        except Exception as exc:
            await self._emit_media_alert(
                message="media-storage temp-link network failure",
                context={"trace_id": trace_id, "error_type": type(exc).__name__},
            )
            raise VoiceProviderFailedError("Media storage unavailable") from exc

    async def _download_audio(
        self, temp_url: str, *, max_bytes: int, trace_id: str
    ) -> bytes:
        try:
            return await self._media_client.download_bytes(
                temp_url, max_bytes=max_bytes, trace_id=trace_id
            )
        except MediaStorageError as exc:
            await self._handle_media_error(exc, trace_id=trace_id)
        except Exception as exc:
            await self._emit_media_alert(
                message="media-storage download network failure",
                context={"trace_id": trace_id, "error_type": type(exc).__name__},
            )
            raise VoiceProviderFailedError("Media storage unavailable") from exc

    async def _emit_media_alert(self, *, message: str, context: dict[str, Any]) -> None:
        trace_id = str(context.get("trace_id", ""))
        await emit_alert_safely(
            self._alert_sink,
            severity="error",
            category="media_storage_unavailable",
            message=message,
            trace_id=trace_id,
            context=context,
        )

    async def _handle_media_error(
        self, exc: MediaStorageError, *, trace_id: str
    ) -> NoReturn:
        if exc.status in (
            "Not Found",
            "Expired / Deleted",
            "Invalid File / Limit Exceeded",
        ):
            raise InvalidVoiceInputError(exc.message, code="MEDIA_INVALID") from exc
        if exc.status == "Service Disabled":
            await self._emit_media_alert(
                message="media-storage service is disabled",
                context={"trace_id": trace_id, "media_status": exc.status},
            )
            raise VoiceServiceDisabledError(
                "Media storage service is disabled"
            ) from exc
        await self._emit_media_alert(
            message="media-storage storage unavailable",
            context={"trace_id": trace_id, "media_status": exc.status},
        )
        raise VoiceProviderFailedError("Media storage unavailable") from exc

    async def _call_stt_providers(
        self,
        *,
        audio_bytes: bytes,
        mime_type: str,
        language_hint: str | None,
        config: dict[str, Any],
        deadline: float,
        ist_date: date,
        start_mono: float,
        cmd: TranscribeVoiceCommand,
    ) -> tuple[ProviderSttOutput, str, int, int]:
        configured_order = [
            str(pid)
            for pid in config.get("stt_provider_order", ["navana_stt", "bolna_stt"])
        ]
        bypassed_cfg = {str(pid) for pid in config.get("bypassed_providers", [])}
        failure_threshold = int(config.get("provider_failure_threshold", 3))
        cooldown_sec = int(config.get("provider_cooldown_sec", 60))

        async with self._uow_factory() as uow:
            existing_health = await uow.provider_health.get_all("stt")
        health_map: dict[str, VoiceProviderHealth] = {
            h.provider_id: h for h in existing_health
        }

        non_bypassed_order = resolve_non_bypassed_order(
            registered_ids=self._provider_registry.list_stt_ids(),
            configured_order=configured_order,
            bypassed_cfg=bypassed_cfg,
            health_map=health_map,
        )
        if not non_bypassed_order:
            raise VoiceProviderFailedError("No non-bypassed STT providers configured")

        attempts = 0
        failed_cost_micros = 0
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
                provider: SttProvider = self._provider_registry.get_stt(pid)
                attempts += 1
                timeout_sec = max(
                    1.0, min(30.0, remaining_now if remaining_now > 0 else 1.0)
                )
                try:
                    output = await provider.transcribe(
                        audio_bytes,
                        mime_type,
                        language_hint,
                        True,
                        timeout_sec,
                    )
                    await persist_provider_success(
                        self._uow_factory,
                        health_map,
                        provider_id=pid,
                        operation="stt",
                    )
                    return output, provider.provider_id, attempts, failed_cost_micros
                except (SttProviderError, OSError, TimeoutError) as exc:
                    attempt_cost = int(
                        getattr(exc, "estimated_cost_usd_micros", 0) or 0
                    )
                    failed_cost_micros += max(0, attempt_cost)
                    err_code = getattr(exc, "code", type(exc).__name__)
                    await persist_provider_failure(
                        self._uow_factory,
                        health_map,
                        provider_id=pid,
                        operation="stt",
                        threshold=failure_threshold,
                        cooldown_sec=cooldown_sec,
                        now=self._clock.now_utc(),
                        error_code=str(err_code),
                    )

            remaining_after = deadline - self._clock.monotonic()
            if remaining_after <= 0:
                break
            await asyncio.sleep(compute_backoff_sleep(attempts, remaining_after))

        await emit_alert_safely(
            self._alert_sink,
            severity="error",
            category="voice_provider_retry_exhausted",
            message="All STT providers failed within retry window",
            trace_id=cmd.trace_id,
            context={"operation": "stt", "attempts_count": attempts},
        )
        usage = self._build_usage_log(
            status=VoiceStatus.PROVIDER_FAILED,
            provider_id=None,
            language=cmd.language_hint,
            duration_sec=None,
            cost_usd_micros=failed_cost_micros,
            latency_ms=self._elapsed_ms(start_mono),
            attempts_count=attempts,
            from_cache=False,
            cmd=cmd,
            created_at=self._clock.now_utc(),
        )
        async with self._uow_factory() as uow:
            await uow.usage_logs.insert(usage)
            if failed_cost_micros > 0:
                await uow.budget_counters.record_failed_cost(
                    ist_date,
                    cost_usd_micros=failed_cost_micros,
                )
            await uow.commit()
        raise VoiceProviderFailedError("All STT providers failed within retry window")

    def _estimate_cost_micros(
        self,
        *,
        output: ProviderSttOutput,
        provider_id: str,
        duration_sec: float,
        config: dict[str, Any],
    ) -> int:
        if output.estimated_cost_usd_micros > 0:
            return output.estimated_cost_usd_micros
        pricing = config.get("provider_pricing_usd_micros", {})
        cost, is_priced = calculate_provider_cost_usd_micros(
            pricing,
            provider_id=provider_id,
            operation="stt",
            duration_sec=duration_sec,
        )
        if not is_priced:
            _LOG.warning(
                "unpriced_provider",
                operation="stt",
                provider_id=provider_id,
                message="Provider missing from provider_pricing_usd_micros",
            )
        return cost

    def _elapsed_ms(self, start_mono: float) -> int:
        return max(0, int((self._clock.monotonic() - start_mono) * 1000))

    def _build_usage_log(
        self,
        *,
        status: VoiceStatus,
        provider_id: str | None,
        language: str | None,
        duration_sec: Decimal | None,
        cost_usd_micros: int,
        latency_ms: int,
        attempts_count: int,
        from_cache: bool,
        cmd: TranscribeVoiceCommand,
        created_at: Any,
    ) -> VoiceUsageLog:
        return VoiceUsageLog(
            log_id=generate_id("vlg_"),
            operation="stt",
            status=status,
            provider_id=provider_id,
            priority=None,
            language=language,
            persona_id=None,
            chars_billed=0,
            audio_duration_sec=duration_sec,
            estimated_cost_usd_micros=cost_usd_micros,
            latency_ms=latency_ms,
            attempts_count=attempts_count,
            from_cache=from_cache,
            trace_id=cmd.trace_id,
            turn_id=cmd.turn_id,
            part_index=cmd.part_index,
            created_at=created_at,
        )

    async def _record_usage_only(
        self,
        *,
        status: VoiceStatus,
        provider_id: str | None,
        language: str | None,
        duration_sec: Decimal | None,
        cost_usd_micros: int,
        attempts_count: int,
        from_cache: bool,
        start_mono: float,
        cmd: TranscribeVoiceCommand,
    ) -> None:
        usage = self._build_usage_log(
            status=status,
            provider_id=provider_id,
            language=language,
            duration_sec=duration_sec,
            cost_usd_micros=cost_usd_micros,
            latency_ms=self._elapsed_ms(start_mono),
            attempts_count=attempts_count,
            from_cache=from_cache,
            cmd=cmd,
            created_at=self._clock.now_utc(),
        )
        async with self._uow_factory() as uow:
            await uow.usage_logs.insert(usage)
            await uow.commit()
