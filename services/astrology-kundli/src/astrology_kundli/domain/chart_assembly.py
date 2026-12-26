"""Baseline pure-domain chart payload assembly for Task 2.1a.

Task 2.1b will expand this with complete Vedic dignities, aspects, combustion,
Navamsa D9, Vimshottari Dasha, and all 24 Yogas/Doshas.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

from astrology_kundli.domain.entities import RawPlanetarySnapshot, RawPlanetPosition

SIGNS: tuple[str, ...] = (
    "Aries",
    "Taurus",
    "Gemini",
    "Cancer",
    "Leo",
    "Virgo",
    "Libra",
    "Scorpio",
    "Sagittarius",
    "Capricorn",
    "Aquarius",
    "Pisces",
)

SIGN_LORDS: dict[int, str] = {
    1: "Mars",
    2: "Venus",
    3: "Mercury",
    4: "Moon",
    5: "Sun",
    6: "Mercury",
    7: "Venus",
    8: "Mars",
    9: "Jupiter",
    10: "Saturn",
    11: "Saturn",
    12: "Jupiter",
}

NAKSHATRAS: tuple[str, ...] = (
    "Ashwini",
    "Bharani",
    "Krittika",
    "Rohini",
    "Mrigashira",
    "Ardra",
    "Punarvasu",
    "Pushya",
    "Ashlesha",
    "Magha",
    "Purva Phalguni",
    "Uttara Phalguni",
    "Hasta",
    "Chitra",
    "Swati",
    "Vishakha",
    "Anuradha",
    "Jyeshtha",
    "Mula",
    "Purva Ashadha",
    "Uttara Ashadha",
    "Shravana",
    "Dhanishta",
    "Shatabhisha",
    "Purva Bhadrapada",
    "Uttara Bhadrapada",
    "Revati",
)

PLANET_ORDER: tuple[str, ...] = (
    "Sun",
    "Moon",
    "Mars",
    "Mercury",
    "Jupiter",
    "Venus",
    "Saturn",
    "Rahu",
    "Ketu",
)

VIMSHOTTARI_LORDS: tuple[tuple[str, float], ...] = (
    ("Ketu", 7.0),
    ("Venus", 20.0),
    ("Sun", 6.0),
    ("Moon", 10.0),
    ("Mars", 7.0),
    ("Rahu", 18.0),
    ("Jupiter", 16.0),
    ("Saturn", 19.0),
    ("Mercury", 17.0),
)

NAKSHATRA_SPAN_DEG = 360.0 / 27.0


def _sign_number(longitude: float) -> int:
    return (math.floor(longitude % 360.0) // 30) % 12 + 1


def _nakshatra_and_pada(longitude: float) -> tuple[str, int, int]:
    norm = longitude % 360.0
    idx = math.floor(norm / NAKSHATRA_SPAN_DEG) % 27
    offset = norm - (idx * NAKSHATRA_SPAN_DEG)
    pada = min(4, math.floor(offset / (NAKSHATRA_SPAN_DEG / 4.0)) + 1)
    return NAKSHATRAS[idx], pada, idx


def _navamsa_sign_number(longitude: float) -> int:
    norm = longitude % 360.0
    sign_num = _sign_number(norm)
    deg_in_sign = norm % 30.0
    pada_idx = min(8, math.floor(deg_in_sign / (30.0 / 9.0)))
    element = (sign_num - 1) % 4
    # Fire->Aries, Earth->Capricorn, Air->Libra, Water->Cancer
    start_signs = (1, 10, 7, 4)
    return ((start_signs[element] - 1 + pada_idx) % 12) + 1


def serialize_raw_positions(snapshot: RawPlanetarySnapshot) -> dict[str, Any]:
    """Serialize RawPlanetarySnapshot for JSONB persistence."""
    return {
        "provider_name": snapshot.provider_name,
        "lagna_longitude": snapshot.lagna_longitude,
        "planets": {
            name: {"longitude": pos.longitude, "speed": pos.speed}
            for name, pos in snapshot.planets.items()
        },
    }


def deserialize_raw_positions(payload: dict[str, Any]) -> RawPlanetarySnapshot:
    """Deserialize RawPlanetarySnapshot from raw_positions_json."""
    planets_raw = payload.get("planets", {})
    planets = {
        name: RawPlanetPosition(
            name=name,
            longitude=float(data["longitude"]),
            speed=float(data["speed"]),
        )
        for name, data in planets_raw.items()
    }
    return RawPlanetarySnapshot(
        provider_name=str(payload.get("provider_name", "unknown")),
        lagna_longitude=float(payload["lagna_longitude"]),
        planets=planets,
    )


def assemble_baseline_chart_data(
    snapshot: RawPlanetarySnapshot,
    birth_date: date,
    reference_date: date,
) -> dict[str, Any]:
    """Assemble contract-valid D1, D9, Dasha, and Yogas/Doshas payload."""
    lagna_lon = snapshot.lagna_longitude % 360.0
    lagna_sign_num = _sign_number(lagna_lon)
    lagna_deg = round(lagna_lon % 30.0, 4)

    planets_d1: list[dict[str, Any]] = []
    classical_degrees: list[tuple[float, str]] = []

    for name in PLANET_ORDER:
        pos = snapshot.planets[name]
        lon = pos.longitude % 360.0
        sign_num = _sign_number(lon)
        deg = round(lon % 30.0, 4)
        house = ((sign_num - lagna_sign_num) % 12) + 1
        nakshatra, pada, _ = _nakshatra_and_pada(lon)

        if name in ("Rahu", "Ketu"):
            is_retro = True
        elif name in ("Sun", "Moon"):
            is_retro = False
        else:
            is_retro = pos.speed < 0.0

        is_stationary = (
            name in ("Mars", "Mercury", "Jupiter", "Venus", "Saturn")
            and abs(pos.speed) < 0.001
        )

        if name in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"):
            classical_degrees.append((lon % 30.0, name))

        aspects = [((house - 1 + 6) % 12) + 1]
        planets_d1.append(
            {
                "name": name,
                "sign": SIGNS[sign_num - 1],
                "sign_number": sign_num,
                "degree_in_sign": deg,
                "longitude": round(lon, 4),
                "house": house,
                "nakshatra": nakshatra,
                "nakshatra_pada": pada,
                "is_retrograde": is_retro,
                "is_stationary": is_stationary,
                "is_combust": False,
                "dignity": "Neutral",
                "aspects_houses": aspects,
            }
        )

    moon_pos = snapshot.planets["Moon"]
    moon_sign_num = _sign_number(moon_pos.longitude)
    moon_nakshatra, _, moon_nak_idx = _nakshatra_and_pada(moon_pos.longitude)
    darakaraka = min(classical_degrees, key=lambda item: item[0])[1]

    d1 = {
        "lagna_sign": SIGNS[lagna_sign_num - 1],
        "lagna_sign_number": lagna_sign_num,
        "lagna_degree": lagna_deg,
        "moon_sign": SIGNS[moon_sign_num - 1],
        "moon_nakshatra": moon_nakshatra,
        "darakaraka": darakaraka,
        "planets": planets_d1,
    }

    d9_lagna_sign_num = _navamsa_sign_number(lagna_lon)
    d9_seventh_sign_num = ((d9_lagna_sign_num - 1 + 6) % 12) + 1
    d9_moon_sign_num = _navamsa_sign_number(moon_pos.longitude)
    d9_planets = []
    for name in PLANET_ORDER:
        p_d9_sign = _navamsa_sign_number(snapshot.planets[name].longitude)
        d9_planets.append(
            {
                "name": name,
                "sign": SIGNS[p_d9_sign - 1],
                "sign_number": p_d9_sign,
                "house": ((p_d9_sign - d9_lagna_sign_num) % 12) + 1,
            }
        )

    d9 = {
        "lagna_sign": SIGNS[d9_lagna_sign_num - 1],
        "lagna_sign_number": d9_lagna_sign_num,
        "seventh_house_sign": SIGNS[d9_seventh_sign_num - 1],
        "lagna_lord": SIGN_LORDS[d9_lagna_sign_num],
        "seventh_lord": SIGN_LORDS[d9_seventh_sign_num],
        "lagna_vargottama": d9_lagna_sign_num == lagna_sign_num,
        "chandra_vargottama": d9_moon_sign_num == moon_sign_num,
        "planets": d9_planets,
    }

    # Baseline Vimshottari Dasha balance & active period
    lord_idx = moon_nak_idx % 9
    birth_lord, full_years = VIMSHOTTARI_LORDS[lord_idx]
    rem_fraction = 1.0 - (
        (moon_pos.longitude % NAKSHATRA_SPAN_DEG) / NAKSHATRA_SPAN_DEG
    )
    balance_years = round(full_years * rem_fraction, 4)

    end_ref = reference_date + timedelta(days=365)
    dasha = {
        "birth_balance_lord": birth_lord,
        "birth_balance_years": balance_years,
        "active_mahadasha": {
            "lord": birth_lord,
            "start_date": birth_date.isoformat(),
            "end_date": end_ref.isoformat(),
        },
        "active_antardasha": {
            "mahadasha_lord": birth_lord,
            "antardasha_lord": birth_lord,
            "start_date": birth_date.isoformat(),
            "end_date": end_ref.isoformat(),
        },
        "next_antardashas": [],
    }

    return {
        "d1": d1,
        "d9": d9,
        "dasha": dasha,
        "yogas_and_doshas": [],
    }
