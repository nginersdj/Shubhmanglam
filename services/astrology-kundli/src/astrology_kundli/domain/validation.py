"""Birth-input validation and boundary-caution detection."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import cast

from astrology_kundli.domain.entities import (
    BirthInput,
    RawPlanetarySnapshot,
    TimeAccuracy,
)
from astrology_kundli.domain.errors import BoundaryReviewError, InvalidInputError
from astrology_kundli.domain.fingerprint import normalize_birth_time, parse_hms

IST = timezone(timedelta(hours=5, minutes=30))
MIN_BIRTH_DATE = date(1900, 1, 1)
INDIA_LAT_MIN = 6.0
INDIA_LAT_MAX = 38.0
INDIA_LON_MIN = 68.0
INDIA_LON_MAX = 98.0
STATIONARY_PLANETS = frozenset({"Mars", "Mercury", "Jupiter", "Venus", "Saturn"})
STATIONARY_SPEED_THRESHOLD = 0.001


def _parse_birth_date(value: date | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value.strip())
    except (ValueError, AttributeError) as exc:
        raise InvalidInputError(
            "birth_date must be a valid YYYY-MM-DD date",
            code="invalid_birth_date",
        ) from exc


def validate_birth_input(
    *,
    birth_date: date | str,
    birth_time: str,
    time_accuracy: str,
    latitude: float,
    longitude: float,
    timezone: str,
    ayanamsa: str = "lahiri",
    now_ist: datetime | None = None,
) -> BirthInput:
    """Validate and normalize raw birth input per REQ-ASTRO-025 and REQ-ASTRO-026."""
    parsed_date = _parse_birth_date(birth_date)
    if parsed_date < MIN_BIRTH_DATE:
        raise InvalidInputError(
            "birth_date must be on or after 1900-01-01",
            code="birth_date_out_of_range",
        )

    normalized_time = normalize_birth_time(birth_time)
    if time_accuracy not in ("Exact", "Approximate"):
        raise InvalidInputError(
            "time_accuracy must be 'Exact' or 'Approximate'",
            code="invalid_time_accuracy",
        )

    if ayanamsa != "lahiri":
        raise InvalidInputError(
            f"Unsupported ayanamsa: {ayanamsa!r}; only 'lahiri' is supported in v1",
            code="unsupported_ayanamsa",
        )

    hh, mm, ss = parse_hms(normalized_time)
    birth_dt_ist = datetime(
        parsed_date.year,
        parsed_date.month,
        parsed_date.day,
        hh,
        mm,
        ss,
        tzinfo=IST,
    )
    current_ist = now_ist.astimezone(IST) if now_ist is not None else datetime.now(IST)
    if birth_dt_ist > current_ist:
        raise InvalidInputError(
            "birth_date and birth_time cannot be in the future (IST)",
            code="future_birth_datetime",
        )

    if timezone != "Asia/Kolkata":
        raise BoundaryReviewError(
            f"Unsupported timezone {timezone!r}; only 'Asia/Kolkata' is supported",
            code="unsupported_timezone",
        )

    if not (
        INDIA_LAT_MIN <= latitude <= INDIA_LAT_MAX
        and INDIA_LON_MIN <= longitude <= INDIA_LON_MAX
    ):
        raise BoundaryReviewError(
            "Coordinates must lie within India bounds (lat 6..38, lon 68..98)",
            code="out_of_india_bounds",
        )

    return BirthInput(
        birth_date=parsed_date,
        birth_time=normalized_time,
        time_accuracy=cast(TimeAccuracy, time_accuracy),
        latitude=float(latitude),
        longitude=float(longitude),
        timezone=timezone,
        ayanamsa=ayanamsa,
    )


def validate_reference_date(reference_date: date, birth_date: date) -> date:
    """Validate that reference_date is not earlier than birth_date."""
    if reference_date < birth_date:
        raise InvalidInputError(
            "reference_date cannot be earlier than birth_date",
            code="invalid_reference_date",
        )
    return reference_date


def detect_boundary_cautions(
    snapshot: RawPlanetarySnapshot,
    *,
    planet_cusp_degrees: float = 0.025,
    ascendant_cusp_degrees: float = 0.1,
) -> list[str]:
    """Detect sign-cusp and stationary-planet boundary cautions per REQ-ASTRO-027."""
    reasons: list[str] = []

    lagna_deg = snapshot.lagna_longitude % 30.0
    if (
        lagna_deg <= ascendant_cusp_degrees
        or (30.0 - lagna_deg) <= ascendant_cusp_degrees
    ):
        reasons.append("ascendant_cusp")

    for name in sorted(snapshot.planets.keys()):
        pos = snapshot.planets[name]
        deg_in_sign = pos.longitude % 30.0
        if (
            deg_in_sign <= planet_cusp_degrees
            or (30.0 - deg_in_sign) <= planet_cusp_degrees
        ):
            reasons.append(f"planet_sign_cusp:{name}")
        if name in STATIONARY_PLANETS and abs(pos.speed) < STATIONARY_SPEED_THRESHOLD:
            reasons.append(f"stationary_planet:{name}")

    return reasons
