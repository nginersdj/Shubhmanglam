"""Unit tests for JsonGazetteer, birth-input validation, and fingerprinting.

Covers approved cases: 2.1a#03, 2.1a#04.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from astrology_kundli.adapters.providers.json_gazetteer import JsonGazetteer
from astrology_kundli.domain.entities import BirthInput
from astrology_kundli.domain.errors import BoundaryReviewError, InvalidInputError
from astrology_kundli.domain.fingerprint import (
    build_birth_fingerprint,
    normalize_birth_time,
)
from astrology_kundli.domain.validation import validate_birth_input

SERVICE_ROOT = Path(__file__).resolve().parents[2]
GAZETTEER_PATH = SERVICE_ROOT / "data" / "indian_gazetteer.json"
IST = timezone(timedelta(hours=5, minutes=30))


def test_2_1a_03_gazetteer_aliases_normalization_fuzzy_and_blank() -> None:
    """Case 2.1a#03: aliases, whitespace/punctuation norm, fuzzy match, blank."""
    gazetteer = JsonGazetteer(GAZETTEER_PATH)

    # (a) Historical Indian city aliases
    alias_expected = {
        "Bombay": "Mumbai",
        "Banaras": "Varanasi",
        "Benaras": "Varanasi",
        "Bangalore": "Bengaluru",
        "Calcutta": "Kolkata",
        "Poona": "Pune",
    }
    for alias, expected_city in alias_expected.items():
        result = gazetteer.resolve(alias)
        assert result.match_type == "exact", f"Expected exact match for {alias}"
        assert result.resolved is not None
        assert result.resolved.city == expected_city
        assert result.resolved.timezone == "Asia/Kolkata"

    # (b) Mixed case and punctuation
    res_jaipur = gazetteer.resolve("  Jaipur,  ")
    assert res_jaipur.match_type == "exact"
    assert res_jaipur.resolved is not None
    assert res_jaipur.resolved.city == "Jaipur"
    assert res_jaipur.resolved.state == "Rajasthan"
    assert res_jaipur.resolved.timezone == "Asia/Kolkata"

    # (c) Minor typo (token/Levenshtein similarity >= 0.82)
    res_fuzzy = gazetteer.resolve("Jaipr")
    assert res_fuzzy.match_type == "ambiguous"
    assert res_fuzzy.resolved is None
    assert any(c.city == "Jaipur" for c in res_fuzzy.candidates)

    # (d) Whitespace-only query
    with pytest.raises(InvalidInputError) as exc_info:
        gazetteer.resolve("   ")
    assert exc_info.value.http_status == 400
    assert exc_info.value.domain_status == "Invalid Input"


def test_2_1a_04_fingerprint_normalization_and_birth_validation() -> None:
    """Case 2.1a#04: time/lat norm, Exact vs Approximate, invalid & boundary."""
    fixed_now_ist = datetime(2026, 6, 1, 12, 0, 0, tzinfo=IST)

    # (a) HH:MM vs HH:MM:SS and 4dp coordinate equivalence
    assert normalize_birth_time("14:30") == "14:30:00"
    assert normalize_birth_time("14:30:00") == "14:30:00"

    bi_short = validate_birth_input(
        birth_date="1995-08-15",
        birth_time="14:30",
        time_accuracy="Exact",
        latitude=26.91240,
        longitude=75.78730,
        timezone="Asia/Kolkata",
        ayanamsa="lahiri",
        now_ist=fixed_now_ist,
    )
    bi_full = validate_birth_input(
        birth_date=date(1995, 8, 15),
        birth_time="14:30:00",
        time_accuracy="Exact",
        latitude=26.9124,
        longitude=75.7873,
        timezone="Asia/Kolkata",
        ayanamsa="lahiri",
        now_ist=fixed_now_ist,
    )
    assert bi_short.birth_time == "14:30:00"
    assert bi_full.birth_time == "14:30:00"

    fp_short = build_birth_fingerprint(bi_short)
    fp_full = build_birth_fingerprint(bi_full)
    assert len(fp_short) == 64
    assert all(ch in "0123456789abcdef" for ch in fp_short)
    assert fp_short == fp_full

    # (b) Exact vs Approximate yields distinct fingerprints
    bi_approx = BirthInput(
        birth_date=bi_full.birth_date,
        birth_time=bi_full.birth_time,
        time_accuracy="Approximate",
        latitude=bi_full.latitude,
        longitude=bi_full.longitude,
        timezone=bi_full.timezone,
        ayanamsa=bi_full.ayanamsa,
    )
    assert build_birth_fingerprint(bi_approx) != fp_full

    # (c) Invalid date (<1900-01-01), future IST datetime, unsupported ayanamsa
    with pytest.raises(InvalidInputError) as exc_old:
        validate_birth_input(
            birth_date="1899-12-31",
            birth_time="10:00:00",
            time_accuracy="Exact",
            latitude=26.9124,
            longitude=75.7873,
            timezone="Asia/Kolkata",
            now_ist=fixed_now_ist,
        )
    assert exc_old.value.http_status == 400
    assert exc_old.value.domain_status == "Invalid Input"

    with pytest.raises(InvalidInputError) as exc_future:
        validate_birth_input(
            birth_date="2026-06-01",
            birth_time="12:05:00",
            time_accuracy="Exact",
            latitude=26.9124,
            longitude=75.7873,
            timezone="Asia/Kolkata",
            now_ist=fixed_now_ist,
        )
    assert exc_future.value.http_status == 400
    assert exc_future.value.domain_status == "Invalid Input"

    with pytest.raises(InvalidInputError) as exc_ayanamsa:
        validate_birth_input(
            birth_date="1995-08-15",
            birth_time="14:30:00",
            time_accuracy="Exact",
            latitude=26.9124,
            longitude=75.7873,
            timezone="Asia/Kolkata",
            ayanamsa="raman",
            now_ist=fixed_now_ist,
        )
    assert exc_ayanamsa.value.http_status == 400
    assert exc_ayanamsa.value.domain_status == "Invalid Input"

    # (d) Unsupported timezone and out-of-India bounds -> 422 BoundaryReviewError
    with pytest.raises(BoundaryReviewError) as exc_tz:
        validate_birth_input(
            birth_date="1995-08-15",
            birth_time="14:30:00",
            time_accuracy="Exact",
            latitude=26.9124,
            longitude=75.7873,
            timezone="UTC",
            now_ist=fixed_now_ist,
        )
    assert exc_tz.value.http_status == 422
    assert exc_tz.value.domain_status == "Needs Location / Boundary Review"
    assert exc_tz.value.code == "unsupported_timezone"

    with pytest.raises(BoundaryReviewError) as exc_bounds:
        validate_birth_input(
            birth_date="1995-08-15",
            birth_time="14:30:00",
            time_accuracy="Exact",
            latitude=51.5,
            longitude=-0.1,
            timezone="Asia/Kolkata",
            now_ist=fixed_now_ist,
        )
    assert exc_bounds.value.http_status == 422
    assert exc_bounds.value.domain_status == "Needs Location / Boundary Review"
    assert exc_bounds.value.code == "out_of_india_bounds"

    # Sanity check unused import avoided
    assert fixed_now_ist.astimezone(UTC).tzinfo is UTC
