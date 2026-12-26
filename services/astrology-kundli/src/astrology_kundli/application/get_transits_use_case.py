"""GetTransitsUseCase — cached daily transits, 30m windows, and 48m marriage windows."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from shared.config_store import RuntimeConfigStore

from astrology_kundli.application.refresh_daily_transits_use_case import (
    RefreshDailyTransitsUseCase,
    serialize_transit_positions,
)
from astrology_kundli.application.saturn_transit import ist_to_utc
from astrology_kundli.domain.chart_assembly import (
    assemble_chart_data,
    deserialize_raw_positions,
)
from astrology_kundli.domain.entities import TransitsResult
from astrology_kundli.domain.errors import (
    AllProvidersFailedError,
    InvalidInputError,
    KundliNotFoundError,
    ProviderCalculationError,
    ServiceDisabledError,
)
from astrology_kundli.domain.transits import (
    add_months,
    build_current_transits,
    scan_marriage_windows_48m,
    windows_from_daily_signs,
)
from astrology_kundli.domain.validation import IST
from astrology_kundli.domain.vedic_rules import sign_number
from astrology_kundli.ports.calculation_engine import AstrologyCalculationEngine
from astrology_kundli.ports.repositories import UnitOfWork


class GetTransitsUseCase:
    """Serve current transits, 30m Jupiter/Saturn windows, and 48m marriage windows."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], UnitOfWork],
        local_engine: AstrologyCalculationEngine,
        refresh_daily_transits_use_case: RefreshDailyTransitsUseCase,
        config_store: RuntimeConfigStore,
    ) -> None:
        self._uow_factory = uow_factory
        self._local_engine = local_engine
        self._refresh_daily_transits = refresh_daily_transits_use_case
        self._config_store = config_store

    async def _resolve_current_positions(
        self,
        ref_date: date,
        today_ist: date,
        ayanamsa: str,
    ) -> dict[str, Any]:
        if ref_date == today_ist:
            async with self._uow_factory() as uow:
                cached = await uow.daily_transits.get_by_date(today_ist)
            if cached is not None:
                return cached
            return await self._refresh_daily_transits.execute(
                today_ist, ayanamsa=ayanamsa
            )

        target_utc = ist_to_utc(ref_date, 0, 0, 0)
        try:
            snap = await self._local_engine.calculate_transit_positions(
                target_utc, ayanamsa
            )
        except ProviderCalculationError as exc:
            raise AllProvidersFailedError() from exc
        return serialize_transit_positions(snap)

    async def _build_sign_cache(
        self,
        start_date: date,
        end_date: date,
        ayanamsa: str,
    ) -> dict[date, tuple[int, int]]:
        """Precompute (jupiter_sign, saturn_sign) for every day in [start, end].

        Uses local SwissEphEngine (fast in-process C library, zero external calls).
        """
        cache: dict[date, tuple[int, int]] = {}
        span_days = (end_date - start_date).days
        # Sample on a dense enough grid (every 7 days + exact end) in parallel batches
        sample_dates = [
            start_date + timedelta(days=d) for d in range(0, span_days + 1, 7)
        ]
        if sample_dates[-1] != end_date:
            sample_dates.append(end_date)

        # Evaluate via synchronous helper executed off the event loop in one shot
        async def _compute_for_date(d: date) -> tuple[date, tuple[int, int]]:
            snap = await self._local_engine.calculate_transit_positions(
                ist_to_utc(d, 0, 0, 0), ayanamsa
            )
            return (
                d,
                (
                    sign_number(snap.planets["Jupiter"].longitude),
                    sign_number(snap.planets["Saturn"].longitude),
                ),
            )

        results = await asyncio.gather(*(_compute_for_date(d) for d in sample_dates))
        for d, signs in results:
            cache[d] = signs

        # For any date between two samples where a sign changed, binary-search exact day
        async def _refine_day(d: date) -> tuple[int, int]:
            if d in cache:
                return cache[d]
            _, pair = await _compute_for_date(d)
            cache[d] = pair
            return pair

        for i in range(len(sample_dates) - 1):
            d_lo = sample_dates[i]
            d_hi = sample_dates[i + 1]
            if cache[d_lo] == cache[d_hi]:
                continue
            lo = d_lo
            hi = d_hi
            lo_val = cache[lo]
            while (hi - lo).days > 1:
                mid = lo + timedelta(days=(hi - lo).days // 2)
                mid_val = await _refine_day(mid)
                if mid_val == lo_val:
                    lo = mid
                    lo_val = mid_val
                else:
                    hi = mid

        # Forward-fill remaining intermediate dates cleanly
        sorted_known = sorted(cache.keys())
        for i in range(len(sorted_known) - 1):
            d_a = sorted_known[i]
            d_b = sorted_known[i + 1]
            val_a = cache[d_a]
            cur = d_a + timedelta(days=1)
            while cur < d_b:
                cache[cur] = val_a
                cur += timedelta(days=1)

        return cache

    async def execute(
        self,
        *,
        kundli_id: str,
        reference_date: date | None = None,
        include_marriage_windows: bool = True,
    ) -> TransitsResult:
        if not bool(await self._config_store.get("service_enabled")):
            raise ServiceDisabledError()
        if not bool(await self._config_store.get("transits_module_enabled")):
            raise ServiceDisabledError("Transits module is currently disabled")

        async with self._uow_factory() as uow:
            record = await uow.kundlis.get_by_id(kundli_id)
        if record is None:
            raise KundliNotFoundError(f"Kundli '{kundli_id}' not found")

        today_ist = datetime.now(IST).date()
        ref_date = reference_date if reference_date is not None else today_ist
        if ref_date < record.birth_date:
            raise InvalidInputError(
                "reference_date cannot be earlier than birth_date",
                code="invalid_reference_date",
            )

        positions = await self._resolve_current_positions(
            ref_date, today_ist, record.ayanamsa
        )

        raw_snap = deserialize_raw_positions(record.raw_positions_json)
        saturn_sign = int(
            positions.get("saturn", positions.get("Saturn", {})).get(
                "sign_number",
                sign_number(
                    float(
                        positions.get("saturn", positions.get("Saturn", {}))[
                            "longitude"
                        ]
                    )
                ),
            )
        )
        chart_data = assemble_chart_data(
            raw_snap,
            record.birth_date,
            ref_date,
            saturn_transit_sign_number=saturn_sign,
        )
        d1 = chart_data["d1"]
        d9 = chart_data["d9"]
        lagna_sign_num = int(d1["lagna_sign_number"])
        moon_lon = float(raw_snap.planets["Moon"].longitude)
        moon_sign_num = sign_number(moon_lon)

        current_transits = build_current_transits(
            positions, lagna_sign_num, moon_sign_num
        )

        marriage_module_enabled = bool(
            await self._config_store.get("marriage_windows_module_enabled")
        )
        compute_marriage = include_marriage_windows and marriage_module_enabled
        partial_result = include_marriage_windows and not marriage_module_enabled

        horizon_end = add_months(ref_date, 48 if compute_marriage else 30)
        try:
            sign_cache = await self._build_sign_cache(
                ref_date, horizon_end, record.ayanamsa
            )
        except ProviderCalculationError as exc:
            raise AllProvidersFailedError() from exc

        thirty_month_windows = windows_from_daily_signs(
            ref_date,
            add_months(ref_date, 30),
            lagna_sign_num,
            moon_sign_num,
            sign_cache,
        )

        marriage_windows: list[Any] | None = None
        if compute_marriage:
            marriage_windows = scan_marriage_windows_48m(
                ref_date,
                d1,
                d9,
                record.birth_date,
                moon_lon,
                lambda d: sign_cache[d],
            )

        return TransitsResult(
            kundli_id=record.kundli_id,
            reference_date=ref_date,
            current_transits=current_transits,
            thirty_month_windows=thirty_month_windows,
            marriage_windows_48m=marriage_windows,
            partial_result=partial_result,
        )
