"""Unit tests for D1 Vedic rules, Navamsa (D9), Vargottama, and boundary cautions.

Covers approved cases: 2.1b#1, 2.1b#2, 2.1b#3, 2.1b#4, 2.1b#5, 2.1b#6, 2.1b#7,
2.1b#8, 2.1b#15.
"""

from __future__ import annotations

import math
from typing import Any

import pytest
from astrology_kundli.domain.entities import RawPlanetarySnapshot, RawPlanetPosition
from astrology_kundli.domain.validation import detect_boundary_cautions
from astrology_kundli.domain.vedic_rules import (
    NAKSHATRAS,
    SIGNS,
    build_d1_chart,
    build_d9_chart,
)
from astrology_kundli.domain.yogas import evaluate_static_yogas


def _snapshot(
    lagna_lon: float,
    planets: dict[str, tuple[float, float]],
    provider: str = "pyswisseph",
) -> RawPlanetarySnapshot:
    return RawPlanetarySnapshot(
        provider_name=provider,
        lagna_longitude=lagna_lon,
        planets={
            name: RawPlanetPosition(name=name, longitude=lon, speed=spd)
            for name, (lon, spd) in planets.items()
        },
    )


def _base_planets() -> dict[str, tuple[float, float]]:
    return {
        "Sun": (118.28, 0.96),  # Cancer 28.28
        "Moon": (357.05, 12.73),  # Pisces 27.05 (Revati)
        "Mars": (171.43, 0.63),  # Virgo 21.43
        "Mercury": (135.54, 1.67),  # Leo 15.54
        "Jupiter": (221.98, 0.04),  # Scorpio 11.98
        "Venus": (116.73, 1.24),  # Cancer 26.73
        "Saturn": (329.69, -0.06),  # Aquarius 29.69 (retro)
        "Rahu": (185.98, -0.05),  # Libra 5.98 (retro)
        "Ketu": (5.98, -0.05),  # Aries 5.98 (retro)
    }


def _by_name(chart: dict[str, Any]) -> dict[str, dict[str, Any]]:
    planets = chart["planets"]
    assert isinstance(planets, list)
    return {str(p["name"]): p for p in planets}


def test_2_1b_01_d1_houses_signs_degrees_nakshatra_and_pada() -> None:
    """Case 2.1b#1: whole-sign houses, sign numbers, degree_in_sign, nakshatra/pada."""
    snap = _snapshot(229.61, _base_planets())  # Scorpio Lagna (sign 8)
    d1 = build_d1_chart(snap)

    assert d1["lagna_sign"] == "Scorpio"
    assert d1["lagna_sign_number"] == 8
    assert d1["lagna_degree"] == pytest.approx(229.61 % 30.0, abs=1e-4)
    assert d1["moon_sign"] == "Pisces"
    assert d1["moon_nakshatra"] == "Revati"

    planets = _by_name(d1)
    assert len(planets) == 9

    for name, (lon, _spd) in _base_planets().items():
        p = planets[name]
        expected_sign_num = int(lon // 30.0) + 1
        expected_house = ((expected_sign_num - 8) % 12) + 1
        expected_nak_idx = math.floor(lon / (40.0 / 3.0))
        pos_in_nak = lon - expected_nak_idx * (40.0 / 3.0)
        expected_pada = math.floor(pos_in_nak / (10.0 / 3.0)) + 1

        assert p["sign_number"] == expected_sign_num
        assert p["sign"] == SIGNS[expected_sign_num - 1]
        assert p["house"] == expected_house
        assert p["degree_in_sign"] == pytest.approx(lon % 30.0, abs=1e-4)
        assert p["nakshatra"] == NAKSHATRAS[expected_nak_idx]
        assert p["nakshatra_pada"] == expected_pada
        assert 1 <= int(p["nakshatra_pada"]) <= 4


def test_2_1b_02_d1_motion_flags_retrograde_and_stationary() -> None:
    """Case 2.1b#2: Sun/Moon never retro; Rahu/Ketu always retro; stationary."""
    raw = {
        "Sun": (10.0, -0.5),  # forced negative speed -> still NOT retro
        "Moon": (40.0, -1.0),  # forced negative speed -> still NOT retro
        "Mars": (70.0, -0.25),  # retro
        "Mercury": (100.0, 1.1),  # direct
        "Jupiter": (130.0, 0.05),  # direct
        "Venus": (160.0, -0.0004),  # retro AND stationary
        "Saturn": (190.0, 0.0008),  # direct AND stationary
        "Rahu": (220.0, 0.05),  # forced positive speed -> STILL retro
        "Ketu": (40.0, 0.05),  # forced positive speed -> STILL retro
    }
    d1 = build_d1_chart(_snapshot(5.0, raw))
    p = _by_name(d1)

    assert p["Sun"]["is_retrograde"] is False
    assert p["Moon"]["is_retrograde"] is False
    assert p["Mars"]["is_retrograde"] is True
    assert p["Mercury"]["is_retrograde"] is False
    assert p["Jupiter"]["is_retrograde"] is False
    assert p["Venus"]["is_retrograde"] is True
    assert p["Venus"]["is_stationary"] is True
    assert p["Saturn"]["is_retrograde"] is False
    assert p["Saturn"]["is_stationary"] is True
    assert p["Rahu"]["is_retrograde"] is True
    assert p["Ketu"]["is_retrograde"] is True


def test_2_1b_03_d1_classical_dignities_and_nodes_neutral() -> None:
    """Case 2.1b#3: Exalted, Debilitated, Own, and Neutral for all 7 + nodes."""
    # Exalted
    exalted_raw = {
        "Sun": (10.0, 1.0),  # Aries
        "Moon": (40.0, 13.0),  # Taurus
        "Mars": (280.0, 0.5),  # Capricorn
        "Mercury": (160.0, 1.2),  # Virgo
        "Jupiter": (100.0, 0.1),  # Cancer
        "Venus": (340.0, 1.1),  # Pisces
        "Saturn": (190.0, 0.05),  # Libra
        "Rahu": (10.0, -0.05),
        "Ketu": (190.0, -0.05),
    }
    ex_p = _by_name(build_d1_chart(_snapshot(10.0, exalted_raw)))
    for name in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"):
        assert ex_p[name]["dignity"] == "Exalted", name
    assert ex_p["Rahu"]["dignity"] == "Neutral"
    assert ex_p["Ketu"]["dignity"] == "Neutral"

    # Debilitated
    deb_raw = {
        "Sun": (190.0, 1.0),  # Libra
        "Moon": (220.0, 13.0),  # Scorpio
        "Mars": (100.0, 0.5),  # Cancer
        "Mercury": (340.0, 1.2),  # Pisces
        "Jupiter": (280.0, 0.1),  # Capricorn
        "Venus": (160.0, 1.1),  # Virgo
        "Saturn": (10.0, 0.05),  # Aries
        "Rahu": (40.0, -0.05),
        "Ketu": (220.0, -0.05),
    }
    deb_p = _by_name(build_d1_chart(_snapshot(10.0, deb_raw)))
    for name in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"):
        assert deb_p[name]["dignity"] == "Debilitated", name
    assert deb_p["Rahu"]["dignity"] == "Neutral"
    assert deb_p["Ketu"]["dignity"] == "Neutral"

    # Own signs (both dual signs for Mars/Mercury/Jupiter/Venus/Saturn)
    own_raw_1 = {
        "Sun": (130.0, 1.0),  # Leo
        "Moon": (100.0, 13.0),  # Cancer
        "Mars": (10.0, 0.5),  # Aries
        "Mercury": (70.0, 1.2),  # Gemini
        "Jupiter": (250.0, 0.1),  # Sagittarius
        "Venus": (40.0, 1.1),  # Taurus
        "Saturn": (280.0, 0.05),  # Capricorn
        "Rahu": (130.0, -0.05),
        "Ketu": (310.0, -0.05),
    }
    own_p1 = _by_name(build_d1_chart(_snapshot(10.0, own_raw_1)))
    for name in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"):
        assert own_p1[name]["dignity"] == "Own", name

    own_raw_2 = {
        "Sun": (70.0, 1.0),  # Gemini -> Neutral
        "Moon": (190.0, 13.0),  # Libra -> Neutral
        "Mars": (220.0, 0.5),  # Scorpio
        "Mercury": (160.0, 1.2),  # Virgo (exalted takes precedence over own)
        "Jupiter": (340.0, 0.1),  # Pisces
        "Venus": (190.0, 1.1),  # Libra
        "Saturn": (310.0, 0.05),  # Aquarius
        "Rahu": (70.0, -0.05),
        "Ketu": (250.0, -0.05),
    }
    own_p2 = _by_name(build_d1_chart(_snapshot(10.0, own_raw_2)))
    assert own_p2["Sun"]["dignity"] == "Neutral"
    assert own_p2["Moon"]["dignity"] == "Neutral"
    assert own_p2["Mars"]["dignity"] == "Own"
    assert own_p2["Jupiter"]["dignity"] == "Own"
    assert own_p2["Venus"]["dignity"] == "Own"
    assert own_p2["Saturn"]["dignity"] == "Own"


def test_2_1b_04_d1_vedic_planetary_aspects() -> None:
    """Case 2.1b#4: exact Vedic aspect houses counted inclusively forward mod 12."""
    raw = {
        "Sun": (10.0, 1.0),  # H1 -> 7
        "Moon": (40.0, 13.0),  # H2 -> 8
        "Mercury": (70.0, 1.2),  # H3 -> 9
        "Venus": (100.0, 1.1),  # H4 -> 10
        "Mars": (130.0, 0.5),  # H5 -> 8, 11, 12
        "Jupiter": (160.0, 0.1),  # H6 -> 10, 12, 2
        "Saturn": (190.0, 0.05),  # H7 -> 9, 1, 4
        "Rahu": (220.0, -0.05),  # H8 -> 12, 2, 4
        "Ketu": (40.0, -0.05),  # H2 -> 6, 8, 10
    }
    p = _by_name(build_d1_chart(_snapshot(5.0, raw)))  # Aries Lagna

    assert sorted(p["Sun"]["aspects_houses"]) == [7]
    assert sorted(p["Moon"]["aspects_houses"]) == [8]
    assert sorted(p["Mercury"]["aspects_houses"]) == [9]
    assert sorted(p["Venus"]["aspects_houses"]) == [10]
    assert sorted(p["Mars"]["aspects_houses"]) == [8, 11, 12]
    assert sorted(p["Jupiter"]["aspects_houses"]) == [2, 10, 12]
    assert sorted(p["Saturn"]["aspects_houses"]) == [1, 4, 9]
    assert sorted(p["Rahu"]["aspects_houses"]) == [2, 4, 12]
    assert sorted(p["Ketu"]["aspects_houses"]) == [6, 8, 10]


def test_2_1b_05_d1_combustion_with_wraparound_and_exact_orbs() -> None:
    """Case 2.1b#5: combustion orbs including 359° vs 2° wrap-around across 0° Aries."""
    # Sun at 359.0°: Moon 11.0° (dist=12 -> combust), Venus 9.1° (dist=10.1 -> not)
    raw_in = {
        "Sun": (359.0, 1.0),
        "Moon": (11.0, 13.0),  # dist 12.0 == orb 12 -> True
        "Mars": (16.0, 0.5),  # dist 17.0 == orb 17 -> True
        "Mercury": (13.0, 1.2),  # dist 14.0 == orb 14 -> True
        "Jupiter": (10.0, 0.1),  # dist 11.0 == orb 11 -> True
        "Venus": (9.0, 1.1),  # dist 10.0 == orb 10 -> True
        "Saturn": (14.0, 0.05),  # dist 15.0 == orb 15 -> True
        "Rahu": (359.0, -0.05),  # never combust
        "Ketu": (179.0, -0.05),  # never combust
    }
    p_in = _by_name(build_d1_chart(_snapshot(5.0, raw_in)))
    assert p_in["Sun"]["is_combust"] is False
    assert p_in["Rahu"]["is_combust"] is False
    assert p_in["Ketu"]["is_combust"] is False
    for name in ("Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"):
        assert p_in[name]["is_combust"] is True, (
            f"{name} should be combust at exact orb"
        )

    raw_out = {
        "Sun": (359.0, 1.0),
        "Moon": (11.1, 13.0),  # dist 12.1 > 12 -> False
        "Mars": (16.1, 0.5),  # dist 17.1 > 17 -> False
        "Mercury": (13.1, 1.2),  # dist 14.1 > 14 -> False
        "Jupiter": (10.1, 0.1),  # dist 11.1 > 11 -> False
        "Venus": (9.1, 1.1),  # dist 10.1 > 10 -> False
        "Saturn": (14.1, 0.05),  # dist 15.1 > 15 -> False
        "Rahu": (0.0, -0.05),
        "Ketu": (180.0, -0.05),
    }
    p_out = _by_name(build_d1_chart(_snapshot(5.0, raw_out)))
    for name in p_out:
        assert p_out[name]["is_combust"] is False, (
            f"{name} should NOT be combust outside orb"
        )


def test_2_1b_06_d1_darakaraka_ignores_nodes() -> None:
    """Case 2.1b#6: Darakaraka picks lowest degree_in_sign among 7 classical."""
    raw = {
        "Sun": (15.0, 1.0),  # 15.0°
        "Moon": (45.0, 13.0),  # 15.0°
        "Mars": (72.5, 0.5),  # 12.5°
        "Mercury": (108.0, 1.2),  # 18.0°
        "Jupiter": (129.0, 0.1),  # 9.0°
        "Venus": (151.2, 1.1),  # 1.2° <- Darakaraka
        "Saturn": (200.0, 0.05),  # 20.0°
        "Rahu": (210.1, -0.05),  # 0.1° (MUST be ignored)
        "Ketu": (30.1, -0.05),  # 0.1° (MUST be ignored)
    }
    d1 = build_d1_chart(_snapshot(5.0, raw))
    assert d1["darakaraka"] == "Venus"


def test_2_1b_07_navamsa_d9_element_mapping_and_boundary_padas() -> None:
    """Case 2.1b#7: D9 Parashara element start signs at 0°, 3°20', and 29°59'."""
    # Fire (Aries 0..30) starts at Aries; 0°->Aries, 3°20'->Taurus, 29°59'->Sagittarius
    # Earth (Taurus 30..60) starts at Capricorn; 0° -> Capricorn, 3°20' -> Aquarius
    # Air (Gemini 60..90) starts at Libra; 0° -> Libra, 29°59' -> Gemini
    # Water (Cancer 90..120) starts at Cancer; 0° -> Cancer, 29°59' -> Pisces
    raw = {
        "Sun": (0.0, 1.0),  # Aries 0° -> D9 Aries
        "Moon": (3.34, 13.0),  # Aries 3°20'24" -> D9 Taurus
        "Mars": (29.99, 0.5),  # Aries 29°59' -> D9 Sagittarius
        "Mercury": (30.0, 1.2),  # Taurus 0° -> D9 Capricorn
        "Jupiter": (33.34, 0.1),  # Taurus 3°20'24" -> D9 Aquarius
        "Venus": (60.0, 1.1),  # Gemini 0° -> D9 Libra
        "Saturn": (89.99, 0.05),  # Gemini 29°59' -> D9 Gemini
        "Rahu": (90.0, -0.05),  # Cancer 0° -> D9 Cancer
        "Ketu": (119.99, -0.05),  # Cancer 29°59' -> D9 Pisces
    }
    d1 = build_d1_chart(_snapshot(0.0, raw))  # D1 Lagna Aries 0° -> D9 Lagna Aries
    d9 = build_d9_chart(d1)

    assert d9["lagna_sign"] == "Aries"
    assert d9["lagna_sign_number"] == 1
    assert d9["seventh_house_sign"] == "Libra"
    assert d9["lagna_lord"] == "Mars"
    assert d9["seventh_lord"] == "Venus"

    p9 = _by_name(d9)
    assert p9["Sun"]["sign"] == "Aries"
    assert p9["Sun"]["house"] == 1
    assert p9["Moon"]["sign"] == "Taurus"
    assert p9["Moon"]["house"] == 2
    assert p9["Mars"]["sign"] == "Sagittarius"
    assert p9["Mars"]["house"] == 9
    assert p9["Mercury"]["sign"] == "Capricorn"
    assert p9["Mercury"]["house"] == 10
    assert p9["Jupiter"]["sign"] == "Aquarius"
    assert p9["Jupiter"]["house"] == 11
    assert p9["Venus"]["sign"] == "Libra"
    assert p9["Venus"]["house"] == 7
    assert p9["Saturn"]["sign"] == "Gemini"
    assert p9["Saturn"]["house"] == 3
    assert p9["Rahu"]["sign"] == "Cancer"
    assert p9["Rahu"]["house"] == 4
    assert p9["Ketu"]["sign"] == "Pisces"
    assert p9["Ketu"]["house"] == 12


def test_2_1b_08_d9_vargottama_flags_and_yoga_agreement() -> None:
    """Case 2.1b#8: lagna_vargottama & chandra_vargottama agree with yogas list."""
    # Both Vargottama: Aries 1° (D9 Aries) and Cancer 1° (D9 Cancer)
    raw_v = _base_planets()
    raw_v["Moon"] = (91.0, 13.0)  # Cancer 1° -> D9 Cancer
    d1_v = build_d1_chart(_snapshot(1.0, raw_v))  # Aries 1° -> D9 Aries
    d9_v = build_d9_chart(d1_v)
    assert d9_v["lagna_vargottama"] is True
    assert d9_v["chandra_vargottama"] is True
    yogas_v = {y["name"]: y for y in evaluate_static_yogas(d1_v, d9_v)}
    assert yogas_v["Lagna Vargottama"]["present"] is True
    assert yogas_v["Chandra Vargottama"]["present"] is True

    # Neither Vargottama: Aries 5° (D9 Taurus) and Cancer 5° (D9 Leo)
    raw_n = _base_planets()
    raw_n["Moon"] = (95.0, 13.0)  # Cancer 5° -> D9 Leo
    d1_n = build_d1_chart(_snapshot(5.0, raw_n))  # Aries 5° -> D9 Taurus
    d9_n = build_d9_chart(d1_n)
    assert d9_n["lagna_vargottama"] is False
    assert d9_n["chandra_vargottama"] is False
    yogas_n = {y["name"]: y for y in evaluate_static_yogas(d1_n, d9_n)}
    assert yogas_n["Lagna Vargottama"]["present"] is False
    assert yogas_n["Chandra Vargottama"]["present"] is False


def test_2_1b_15_boundary_caution_detection() -> None:
    """Case 2.1b#15 (AT-ASTRO-10): cusp planet, cusp lagna, stationary planet, clean."""
    # (a) Mars at 29.99°
    raw_a = _base_planets()
    raw_a["Mars"] = (29.99, 0.5)
    reasons_a = detect_boundary_cautions(_snapshot(229.61, raw_a))
    assert "planet_sign_cusp:Mars" in reasons_a

    # (b) Lagna at 0.05°
    raw_b = _base_planets()
    reasons_b = detect_boundary_cautions(_snapshot(0.05, raw_b))
    assert "ascendant_cusp" in reasons_b

    # (c) Saturn stationary (0.0005°/day)
    raw_c = _base_planets()
    raw_c["Saturn"] = (320.0, 0.0005)
    reasons_c = detect_boundary_cautions(_snapshot(229.61, raw_c))
    assert "stationary_planet:Saturn" in reasons_c

    # (d) Clean chart
    raw_clean = {
        "Sun": (115.0, 0.96),
        "Moon": (345.0, 12.73),
        "Mars": (165.0, 0.63),
        "Mercury": (135.0, 1.67),
        "Jupiter": (221.0, 0.04),
        "Venus": (116.0, 1.24),
        "Saturn": (320.0, -0.06),
        "Rahu": (185.0, -0.05),
        "Ketu": (5.0, -0.05),
    }
    assert detect_boundary_cautions(_snapshot(225.0, raw_clean)) == []
