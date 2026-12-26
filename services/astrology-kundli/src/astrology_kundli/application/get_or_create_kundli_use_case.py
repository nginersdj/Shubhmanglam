"""GetOrCreateKundliUseCase — fingerprint dedup, quota/failover, and persistence."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime

from shared.alerts import AlertPayload, AlertSink
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

from astrology_kundli.application.dto import (
    GetOrCreateKundliCommand,
    KundliResult,
    build_kundli_result,
)
from astrology_kundli.application.saturn_transit import (
    ist_to_utc,
    resolve_saturn_transit_sign,
)
from astrology_kundli.domain.chart_assembly import (
    assemble_chart_data,
    assemble_static_chart_data,
    deserialize_raw_positions,
    merge_dynamic_chart_data,
    serialize_raw_positions,
)
from astrology_kundli.domain.entities import (
    BirthInput,
    KundliSnapshotRecord,
    QuotaCounterRecord,
    RawPlanetarySnapshot,
)
from astrology_kundli.domain.errors import (
    AllProvidersFailedError,
    BoundaryReviewError,
    ProviderCalculationError,
    QuotaExceededError,
    ServiceDisabledError,
)
from astrology_kundli.domain.fingerprint import build_birth_fingerprint, parse_hms
from astrology_kundli.domain.validation import (
    IST,
    detect_boundary_cautions,
    validate_birth_input,
)
from astrology_kundli.ports.calculation_engine import AstrologyCalculationEngine
from astrology_kundli.ports.repositories import UnitOfWork


class GetOrCreateKundliUseCase:
    """Get or create an immutable deduplicated Kundli snapshot."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], UnitOfWork],
        primary_engine: AstrologyCalculationEngine,
        backup_engine: AstrologyCalculationEngine,
        config_store: RuntimeConfigStore,
        alert_sink: AlertSink,
    ) -> None:
        self._uow_factory = uow_factory
        self._primary_engine = primary_engine
        self._backup_engine = backup_engine
        self._config_store = config_store
        self._alert_sink = alert_sink

    async def _increment_both_periods(
        self,
        uow: UnitOfWork,
        *,
        daily_key: str,
        monthly_key: str,
        provider_name: str,
        call_delta: int = 0,
        error_delta: int = 0,
        fallback_delta: int = 0,
    ) -> tuple[QuotaCounterRecord, QuotaCounterRecord]:
        daily = await uow.quota_counters.increment(
            "daily",
            daily_key,
            provider_name,
            call_delta=call_delta,
            error_delta=error_delta,
            fallback_delta=fallback_delta,
        )
        monthly = await uow.quota_counters.increment(
            "monthly",
            monthly_key,
            provider_name,
            call_delta=call_delta,
            error_delta=error_delta,
            fallback_delta=fallback_delta,
        )
        return daily, monthly

    async def _collect_quota_alerts(
        self,
        uow: UnitOfWork,
        *,
        period_type: str,
        period_key: str,
        provider_name: str,
        call_count: int,
        limit: int,
    ) -> list[AlertPayload]:
        if limit <= 0:
            return []
        pending: list[AlertPayload] = []
        ratio = call_count / limit
        for threshold, fraction in ((75, 0.75), (90, 0.90)):
            if ratio >= fraction:
                flipped = await uow.quota_counters.mark_alert_sent(
                    period_type,
                    period_key,
                    provider_name,
                    threshold=threshold,
                )
                if flipped:
                    pending.append(
                        AlertPayload(
                            service="astrology-kundli",
                            severity="warning",
                            category="prokerala_quota_threshold",
                            message=(
                                f"{provider_name} {period_type} quota reached "
                                f"{threshold}% ({call_count}/{limit})"
                            ),
                            context={
                                "provider": provider_name,
                                "period_type": period_type,
                                "period_key": period_key,
                                "threshold_percent": threshold,
                                "call_count": call_count,
                                "limit": limit,
                            },
                        )
                    )
        return pending

    async def _try_cache_hit(
        self,
        *,
        fingerprint: str,
        today_ist: date,
        daily_key: str,
        monthly_key: str,
    ) -> KundliResult | None:
        async with self._uow_factory() as uow:
            existing = await uow.kundlis.get_by_fingerprint(fingerprint)
            if existing is None:
                return None
            await self._increment_both_periods(
                uow,
                daily_key=daily_key,
                monthly_key=monthly_key,
                provider_name="cache",
                call_delta=1,
            )
            await uow.commit()
        raw_snap = deserialize_raw_positions(existing.raw_positions_json)
        saturn_sign = await resolve_saturn_transit_sign(
            target_date=today_ist,
            uow_factory=self._uow_factory,
            local_engine=self._backup_engine,
            ayanamsa=existing.ayanamsa,
            check_daily_cache=True,
        )
        chart_data = assemble_chart_data(
            raw_snap,
            existing.birth_date,
            today_ist,
            saturn_transit_sign_number=saturn_sign,
        )
        return build_kundli_result(existing, chart_data, cache_hit=True)

    async def _run_backup(
        self,
        *,
        birth_utc: datetime,
        latitude: float,
        longitude: float,
        ayanamsa: str,
        daily_key: str,
        monthly_key: str,
        reason: str,
    ) -> RawPlanetarySnapshot:
        try:
            snapshot = await self._backup_engine.calculate_planetary_positions(
                birth_utc, latitude, longitude, ayanamsa
            )
        except Exception as exc:
            async with self._uow_factory() as uow:
                await self._increment_both_periods(
                    uow,
                    daily_key=daily_key,
                    monthly_key=monthly_key,
                    provider_name=self._backup_engine.provider_name,
                    error_delta=1,
                )
                await uow.commit()
            await self._alert_sink.emit(
                AlertPayload(
                    service="astrology-kundli",
                    severity="critical",
                    category="astrology_all_providers_failed",
                    message=(
                        f"Both primary ({self._primary_engine.provider_name}) and "
                        f"backup ({self._backup_engine.provider_name}) failed"
                    ),
                    context={
                        "primary_provider": self._primary_engine.provider_name,
                        "backup_provider": self._backup_engine.provider_name,
                        "reason": reason,
                    },
                )
            )
            raise AllProvidersFailedError() from exc

        async with self._uow_factory() as uow:
            await self._increment_both_periods(
                uow,
                daily_key=daily_key,
                monthly_key=monthly_key,
                provider_name=self._backup_engine.provider_name,
                call_delta=1,
                fallback_delta=1,
            )
            await uow.commit()

        await self._alert_sink.emit(
            AlertPayload(
                service="astrology-kundli",
                severity="warning",
                category="astrology_provider_fallback",
                message=(
                    f"Fell back from {self._primary_engine.provider_name} to "
                    f"{self._backup_engine.provider_name}: {reason}"
                ),
                context={
                    "primary_provider": self._primary_engine.provider_name,
                    "backup_provider": self._backup_engine.provider_name,
                    "reason": reason,
                },
            )
        )
        return snapshot

    async def _fetch_raw_snapshot(
        self,
        *,
        birth_input: BirthInput,
        daily_key: str,
        monthly_key: str,
        daily_limit: int,
        monthly_limit: int,
        backup_engine_enabled: bool,
        quota_fallback_on_cap: bool,
    ) -> RawPlanetarySnapshot:
        primary_name = self._primary_engine.provider_name
        async with self._uow_factory() as uow:
            daily_counter = await uow.quota_counters.get_counter(
                "daily", daily_key, primary_name
            )
            monthly_counter = await uow.quota_counters.get_counter(
                "monthly", monthly_key, primary_name
            )

        quota_exceeded = (
            daily_counter.call_count >= daily_limit
            or monthly_counter.call_count >= monthly_limit
        )

        hh, mm, ss = parse_hms(birth_input.birth_time)
        birth_utc = ist_to_utc(birth_input.birth_date, hh, mm, ss)

        if quota_exceeded:
            if not quota_fallback_on_cap or not backup_engine_enabled:
                raise QuotaExceededError(
                    f"{primary_name} quota exceeded "
                    f"(daily={daily_counter.call_count}/{daily_limit}, "
                    f"monthly={monthly_counter.call_count}/{monthly_limit})"
                )
            return await self._run_backup(
                birth_utc=birth_utc,
                latitude=birth_input.latitude,
                longitude=birth_input.longitude,
                ayanamsa=birth_input.ayanamsa,
                daily_key=daily_key,
                monthly_key=monthly_key,
                reason="primary_quota_exceeded",
            )

        try:
            raw_snapshot = await self._primary_engine.calculate_planetary_positions(
                birth_utc,
                birth_input.latitude,
                birth_input.longitude,
                birth_input.ayanamsa,
            )
        except ProviderCalculationError as exc:
            async with self._uow_factory() as uow:
                await self._increment_both_periods(
                    uow,
                    daily_key=daily_key,
                    monthly_key=monthly_key,
                    provider_name=primary_name,
                    error_delta=1,
                )
                await uow.commit()
            if not backup_engine_enabled:
                raise AllProvidersFailedError() from exc
            return await self._run_backup(
                birth_utc=birth_utc,
                latitude=birth_input.latitude,
                longitude=birth_input.longitude,
                ayanamsa=birth_input.ayanamsa,
                daily_key=daily_key,
                monthly_key=monthly_key,
                reason=str(exc),
            )

        pending_alerts: list[AlertPayload] = []
        async with self._uow_factory() as uow:
            new_daily, new_monthly = await self._increment_both_periods(
                uow,
                daily_key=daily_key,
                monthly_key=monthly_key,
                provider_name=primary_name,
                call_delta=1,
            )
            pending_alerts.extend(
                await self._collect_quota_alerts(
                    uow,
                    period_type="daily",
                    period_key=daily_key,
                    provider_name=primary_name,
                    call_count=new_daily.call_count,
                    limit=daily_limit,
                )
            )
            pending_alerts.extend(
                await self._collect_quota_alerts(
                    uow,
                    period_type="monthly",
                    period_key=monthly_key,
                    provider_name=primary_name,
                    call_count=new_monthly.call_count,
                    limit=monthly_limit,
                )
            )
            await uow.commit()

        for alert in pending_alerts:
            await self._alert_sink.emit(alert)

        return raw_snapshot

    async def _persist_snapshot(
        self,
        *,
        birth_input: BirthInput,
        fingerprint: str,
        raw_snapshot: RawPlanetarySnapshot,
        caution_reasons: list[str],
        today_ist: date,
    ) -> KundliResult:
        saturn_sign = await resolve_saturn_transit_sign(
            target_date=today_ist,
            uow_factory=self._uow_factory,
            local_engine=self._backup_engine,
            ayanamsa=birth_input.ayanamsa,
            check_daily_cache=True,
        )
        static_chart_data = assemble_static_chart_data(
            raw_snapshot, birth_input.birth_date
        )
        record = KundliSnapshotRecord(
            kundli_id=generate_id("knd_"),
            birth_fingerprint=fingerprint,
            birth_date=birth_input.birth_date,
            birth_time=birth_input.birth_time,
            time_accuracy=birth_input.time_accuracy,
            latitude=birth_input.latitude,
            longitude=birth_input.longitude,
            timezone=birth_input.timezone,
            ayanamsa=birth_input.ayanamsa,
            source_provider=raw_snapshot.provider_name,
            boundary_caution=len(caution_reasons) > 0,
            boundary_caution_reasons=caution_reasons,
            raw_positions_json=serialize_raw_positions(raw_snapshot),
            chart_data_json=static_chart_data,
        )

        async with self._uow_factory() as uow:
            saved, created = await uow.kundlis.insert_if_absent(record)
            await uow.commit()

        if created:
            final_chart = merge_dynamic_chart_data(
                static_chart_data,
                raw_snapshot.planets["Moon"].longitude,
                saved.birth_date,
                today_ist,
                saturn_transit_sign_number=saturn_sign,
            )
        else:
            final_chart = assemble_chart_data(
                deserialize_raw_positions(saved.raw_positions_json),
                saved.birth_date,
                today_ist,
                saturn_transit_sign_number=saturn_sign,
            )
        return build_kundli_result(saved, final_chart, cache_hit=not created)

    async def execute(self, cmd: GetOrCreateKundliCommand) -> KundliResult:
        if not bool(await self._config_store.get("service_enabled")):
            raise ServiceDisabledError()

        birth_input = validate_birth_input(
            birth_date=cmd.birth_date,
            birth_time=cmd.birth_time,
            time_accuracy=cmd.time_accuracy,
            latitude=cmd.latitude,
            longitude=cmd.longitude,
            timezone=cmd.timezone,
            ayanamsa=cmd.ayanamsa,
        )
        fingerprint = build_birth_fingerprint(birth_input)

        today_ist = datetime.now(IST).date()
        daily_key = today_ist.isoformat()
        monthly_key = today_ist.strftime("%Y-%m")

        cached = await self._try_cache_hit(
            fingerprint=fingerprint,
            today_ist=today_ist,
            daily_key=daily_key,
            monthly_key=monthly_key,
        )
        if cached is not None:
            return cached

        raw_snapshot = await self._fetch_raw_snapshot(
            birth_input=birth_input,
            daily_key=daily_key,
            monthly_key=monthly_key,
            daily_limit=int(await self._config_store.get("prokerala_daily_limit")),
            monthly_limit=int(await self._config_store.get("prokerala_monthly_limit")),
            backup_engine_enabled=bool(
                await self._config_store.get("backup_engine_enabled")
            ),
            quota_fallback_on_cap=bool(
                await self._config_store.get("quota_fallback_on_cap")
            ),
        )

        caution_reasons = detect_boundary_cautions(
            raw_snapshot,
            planet_cusp_degrees=float(
                await self._config_store.get("planet_cusp_degrees")
            ),
            ascendant_cusp_degrees=float(
                await self._config_store.get("ascendant_cusp_degrees")
            ),
        )
        boundary_review_mode = str(await self._config_store.get("boundary_review_mode"))
        if caution_reasons and boundary_review_mode == "strict":
            raise BoundaryReviewError(
                "Planetary position is near a sign cusp or stationary "
                "under strict mode",
                code="boundary_cusp_strict",
                details={"reasons": caution_reasons},
            )

        return await self._persist_snapshot(
            birth_input=birth_input,
            fingerprint=fingerprint,
            raw_snapshot=raw_snapshot,
            caution_reasons=caution_reasons,
            today_ist=today_ist,
        )
