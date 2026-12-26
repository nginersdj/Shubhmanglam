"""Unit tests for Vimshottari Dasha and SwissEphEngine parity fixture.

Covers approved cases: 2.1b#9, 2.1b#16.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from astrology_kundli.adapters.providers.swisseph_engine import SwissEphEngine
from astrology_kundli.domain.dasha import DAYS_PER_YEAR, compute_vimshottari_dasha
from astrology_kundli.domain.vedic_rules import build_d1_chart, build_d9_chart

SERVICE_ROOT = Path(__file__).resolve().parents[2]
EPHE_DIR = SERVICE_ROOT / "data" / "ephe"

# Pinned Lahiri (Chitrapaksha, Mean Node) reference fixture for
# 1995-08-15 14:30:00 IST (09:00:00 UTC), Jaipur (26.9124, 75.7873)
JAIPUR_1995_REFERENCE_LON: dict[str, float] = {
    "Lagna": 229.611026,
    "Sun": 118.280013,
    "Moon": 357.055361,
    "Mars": 171.426352,
    "Mercury": 135.544834,
    "Jupiter": 221.976790,
    "Venus": 116.731089,
    "Saturn": 329.689934,
    "Rahu": 185.981270,
    "Ketu": 5.981270,
}


def _angular_diff_deg(a: float, b: float) -> float:
    return abs(((a - b + 180.0) % 360.0) - 180.0)


def test_2_1b_09_vimshottari_dasha_balance_active_and_next_8_antardashas() -> None:
    """Case 2.1b#9: Ashwini/Rohini/Revati birth balances & 8 contiguous transitions."""
    # Ashwini start (0.0°): full 7 years of Ketu
    d_ashwini = compute_vimshottari_dasha(0.0, date(2000, 1, 1), date(2001, 6, 1))
    assert d_ashwini["birth_balance_lord"] == "Ketu"
    assert d_ashwini["birth_balance_years"] == pytest.approx(7.0, abs=1e-4)

    # Rohini midpoint (40° + 40/6 = 46.666667°): half of 10-year Moon = 5.0 years
    d_rohini = compute_vimshottari_dasha(
        40.0 + (40.0 / 6.0), date(2000, 1, 1), date(2002, 1, 1)
    )
    assert d_rohini["birth_balance_lord"] == "Moon"
    assert d_rohini["birth_balance_years"] == pytest.approx(5.0, abs=1e-4)

    # Revati (357.055361°): remaining fraction * 17 years Mercury
    expected_rem_frac = (360.0 - 357.055361) / (40.0 / 3.0)
    expected_years = expected_rem_frac * 17.0
    ref = date(2026, 5, 1)  # Near Venus -> Sun Mahadasha boundary
    d_revati = compute_vimshottari_dasha(357.055361, date(1995, 8, 15), ref)
    assert d_revati["birth_balance_lord"] == "Mercury"
    assert d_revati["birth_balance_years"] == pytest.approx(expected_years, abs=1e-4)

    active_md = d_revati["active_mahadasha"]
    md_start = date.fromisoformat(active_md["start_date"])
    md_end = date.fromisoformat(active_md["end_date"])
    assert md_start <= ref <= md_end
    assert active_md["lord"] == "Venus"

    active_ad = d_revati["active_antardasha"]
    ad_start = date.fromisoformat(active_ad["start_date"])
    ad_end = date.fromisoformat(active_ad["end_date"])
    assert ad_start <= ref <= ad_end
    assert active_ad["mahadasha_lord"] == "Venus"

    next_8 = d_revati["next_antardashas"]
    assert len(next_8) == 8
    # Contiguous transition dates, crossing Mahadasha boundary from Venus -> Sun
    prev_end = ad_end
    for period in next_8:
        p_start = date.fromisoformat(period["start_date"])
        p_end = date.fromisoformat(period["end_date"])
        assert abs((p_start - prev_end).days) <= 1
        assert p_end > p_start
        prev_end = p_end
    assert any(p["mahadasha_lord"] == "Sun" for p in next_8), (
        "next_antardashas must seamlessly cross Venus -> Sun Mahadasha boundary"
    )
    assert pytest.approx(365.2425, abs=1e-6) == DAYS_PER_YEAR


async def test_2_1b_16_swisseph_parity_within_0_01_deg_and_1_day() -> None:
    """Case 2.1b#16 (AT-ASTRO-05, D-042): <= 0.01° lon & <= 1 day Dasha parity."""
    engine = SwissEphEngine(ephe_path=EPHE_DIR)
    snap = await engine.calculate_planetary_positions(
        datetime(1995, 8, 15, 9, 0, 0, tzinfo=UTC),
        26.9124,
        75.7873,
        "lahiri",
    )

    assert (
        _angular_diff_deg(snap.lagna_longitude, JAIPUR_1995_REFERENCE_LON["Lagna"])
        <= 0.01
    )
    for name, ref_lon in JAIPUR_1995_REFERENCE_LON.items():
        if name == "Lagna":
            continue
        actual_lon = snap.planets[name].longitude
        assert _angular_diff_deg(actual_lon, ref_lon) <= 0.01, (
            f"{name} drifted > 0.01° from reference fixture"
        )

    # Full D1/D9/Dasha assembly
    d1 = build_d1_chart(snap)
    d9 = build_d9_chart(d1)
    assert d1["lagna_sign"] == "Scorpio"
    assert d1["moon_sign"] == "Pisces"
    assert d1["moon_nakshatra"] == "Revati"
    assert len(d9["planets"]) == 9

    dasha = compute_vimshottari_dasha(
        snap.planets["Moon"].longitude,
        date(1995, 8, 15),
        date(2026, 6, 1),
    )
    # Sun Mahadasha begins ~2026-05-16
    sun_md_start = date.fromisoformat(dasha["active_mahadasha"]["start_date"])
    assert dasha["active_mahadasha"]["lord"] == "Sun"
    assert abs((sun_md_start - date(2026, 5, 16)).days) <= 1
