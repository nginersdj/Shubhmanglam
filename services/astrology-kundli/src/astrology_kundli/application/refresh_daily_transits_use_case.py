"""RefreshDailyTransitsUseCase — daily 00:05 IST slow-planet transit cache warm."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.config_store import RuntimeConfigStore

from astrology_kundli.application.quota_and_fallback import (
    collect_quota_threshold_alerts,
    increment_both_periods,
)
from astrology_kundli.application.saturn_transit import ist_to_utc
from astrology_kundli.domain.entities import RawTransitSnapshot
from astrology_kundli.domain.errors import (
    AllProvidersFailedError,
    ProviderCalculationError,
)
from astrology_kundli.domain.validation import IST
from astrology_kundli.domain.vedic_rules import (
    SIGNS,
    degree_in_sign,
    motion_flags,
    sign_number,
)
from astrology_kundli.ports.calculation_engine import AstrologyCalculationEngine
from astrology_kundli.ports.repositories import ExtendedUnitOfWork

TRANSIT_PLANETS: tuple[str, ...] = ("Jupiter", "Saturn", "Rahu", "Ketu")
RETENTION_DAYS = 365


def serialize_transit_positions(snapshot: RawTransitSnapshot) -> dict[str, Any]:
    """Serialize RawTransitSnapshot into daily_transit_cache.positions_json shape."""
    out: dict[str, Any] = {}
    for name in TRANSIT_PLANETS:
        pos = snapshot.planets[name]
        lon = pos.longitude % 360.0
        s_num = sign_number(lon)
        deg = min(29.9999, round(degree_in_sign(lon), 4))
        is_retro, _ = motion_flags(name, pos.speed)
        out[name.lower()] = {
            "longitude": min(359.9999, round(lon, 4)),
            "sign": SIGNS[s_num - 1],
            "sign_number": s_num,
            "degree_in_sign": deg,
            "is_retrograde": is_retro,
        }
    return out


class RefreshDailyTransitsUseCase:
    """Fetch and cache global slow-planet positions for an IST calendar date."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], ExtendedUnitOfWork],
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

    async def _run_backup(
        self,
        *,
        target_utc: datetime,
        daily_key: str,
        monthly_key: str,
        reason: str,
        ayanamsa: str = "lahiri",
    ) -> RawTransitSnapshot:
        try:
            snap = await self._backup_engine.calculate_transit_positions(
                target_utc, ayanamsa
            )
        except Exception as exc:
            async with self._uow_factory() as uow:
                await increment_both_periods(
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
                        f"Daily transit refresh failed on both "
                        f"{self._primary_engine.provider_name} and "
                        f"{self._backup_engine.provider_name}"
                    ),
                    context={"reason": reason},
                )
            )
            raise AllProvidersFailedError() from exc

        async with self._uow_factory() as uow:
            await increment_both_periods(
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
                    f"Daily transit refresh fell back from "
                    f"{self._primary_engine.provider_name} to "
                    f"{self._backup_engine.provider_name}: {reason}"
                ),
                context={
                    "primary_provider": self._primary_engine.provider_name,
                    "backup_provider": self._backup_engine.provider_name,
                    "reason": reason,
                },
            )
        )
        return snap

    async def execute(
        self,
        target_date_ist: date | None = None,
        *,
        prune_old: bool = False,
        ayanamsa: str = "lahiri",
    ) -> dict[str, Any]:
        """Refresh daily_transit_cache for target_date_ist and return positions_json."""
        transit_date = (
            target_date_ist if target_date_ist is not None else datetime.now(IST).date()
        )
        daily_key = transit_date.isoformat()
        monthly_key = transit_date.strftime("%Y-%m")
        target_utc = ist_to_utc(transit_date, 0, 0, 0)

        primary_name = self._primary_engine.provider_name
        backup_enabled = bool(await self._config_store.get("backup_engine_enabled"))
        daily_limit = int(await self._config_store.get("prokerala_daily_limit"))
        monthly_limit = int(await self._config_store.get("prokerala_monthly_limit"))
        quota_fallback_on_cap = bool(
            await self._config_store.get("quota_fallback_on_cap")
        )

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

        snapshot: RawTransitSnapshot | None = None
        if quota_exceeded:
            if not (quota_fallback_on_cap and backup_enabled):
                raise AllProvidersFailedError(
                    "Primary quota exceeded for daily transit refresh"
                )
            snapshot = await self._run_backup(
                target_utc=target_utc,
                daily_key=daily_key,
                monthly_key=monthly_key,
                reason="primary_quota_exceeded",
                ayanamsa=ayanamsa,
            )
        else:
            try:
                snapshot = await self._primary_engine.calculate_transit_positions(
                    target_utc, ayanamsa
                )
            except ProviderCalculationError as exc:
                async with self._uow_factory() as uow:
                    await increment_both_periods(
                        uow,
                        daily_key=daily_key,
                        monthly_key=monthly_key,
                        provider_name=primary_name,
                        error_delta=1,
                    )
                    await uow.commit()
                if not backup_enabled:
                    raise AllProvidersFailedError() from exc
                snapshot = await self._run_backup(
                    target_utc=target_utc,
                    daily_key=daily_key,
                    monthly_key=monthly_key,
                    reason=str(exc),
                    ayanamsa=ayanamsa,
                )
            else:
                pending_alerts: list[AlertPayload] = []
                async with self._uow_factory() as uow:
                    new_daily, new_monthly = await increment_both_periods(
                        uow,
                        daily_key=daily_key,
                        monthly_key=monthly_key,
                        provider_name=primary_name,
                        call_delta=1,
                    )
                    pending_alerts.extend(
                        await collect_quota_threshold_alerts(
                            uow,
                            period_type="daily",
                            period_key=daily_key,
                            provider_name=primary_name,
                            call_count=new_daily.call_count,
                            limit=daily_limit,
                        )
                    )
                    pending_alerts.extend(
                        await collect_quota_threshold_alerts(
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

        positions_json = serialize_transit_positions(snapshot)
        async with self._uow_factory() as uow:
            await uow.daily_transits.upsert(
                transit_date_ist=transit_date,
                source_provider=snapshot.provider_name,
                positions_json=positions_json,
                ayanamsa=ayanamsa,
            )
            if prune_old:
                cutoff = transit_date - timedelta(days=RETENTION_DAYS)
                await uow.daily_transits.prune_older_than(cutoff)
            await uow.commit()

        return positions_json

    async def prune_older_than(self, cutoff_date: date) -> int:
        """Delete daily_transit_cache rows strictly older than cutoff_date."""
        async with self._uow_factory() as uow:
            deleted = await uow.daily_transits.prune_older_than(cutoff_date)
            await uow.commit()
        return deleted
