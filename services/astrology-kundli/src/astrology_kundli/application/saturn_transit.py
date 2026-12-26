"""Shared IST->UTC and Saturn transit-sign helpers reused across use cases."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime

from astrology_kundli.domain.errors import (
    AllProvidersFailedError,
    ProviderCalculationError,
)
from astrology_kundli.domain.validation import IST
from astrology_kundli.domain.vedic_rules import sign_number
from astrology_kundli.ports.calculation_engine import AstrologyCalculationEngine
from astrology_kundli.ports.repositories import UnitOfWork


def ist_to_utc(
    target_date: date,
    hour: int = 0,
    minute: int = 0,
    second: int = 0,
) -> datetime:
    """Convert an IST wall-clock date/time to a UTC datetime."""
    return datetime(
        target_date.year,
        target_date.month,
        target_date.day,
        hour,
        minute,
        second,
        tzinfo=IST,
    ).astimezone(UTC)


async def resolve_saturn_transit_sign(
    *,
    target_date: date,
    uow_factory: Callable[[], UnitOfWork],
    local_engine: AstrologyCalculationEngine,
    ayanamsa: str = "lahiri",
    check_daily_cache: bool = True,
) -> int:
    """Resolve Saturn's 1-indexed sidereal sign for target_date (no external calls)."""
    if check_daily_cache:
        async with uow_factory() as uow:
            cached = await uow.daily_transits.get_by_date(target_date)
        if cached is not None:
            planets = cached.get("planets", cached)
            sat = planets.get("Saturn") or planets.get("saturn")
            if isinstance(sat, dict):
                if "sign_number" in sat:
                    return int(sat["sign_number"])
                if "longitude" in sat:
                    return sign_number(float(sat["longitude"]))

    target_utc = ist_to_utc(target_date)
    try:
        transit_snap = await local_engine.calculate_transit_positions(
            target_utc, ayanamsa
        )
    except ProviderCalculationError as exc:
        raise AllProvidersFailedError() from exc
    return sign_number(transit_snap.planets["Saturn"].longitude)
