"""Pure domain Vedic rules for D1 (Rashi) and D9 (Navamsa) charts (Task 2.1b)."""

from __future__ import annotations

import math
from typing import Any

from astrology_kundli.domain.entities import RawPlanetarySnapshot
from astrology_kundli.domain.validation import STATIONARY_SPEED_THRESHOLD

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

CLASSICAL_PLANETS: tuple[str, ...] = (
    "Sun",
    "Moon",
    "Mars",
    "Mercury",
    "Jupiter",
    "Venus",
    "Saturn",
)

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

SIGN_LORDS: dict[str, str] = {
    "Aries": "Mars",
    "Taurus": "Venus",
    "Gemini": "Mercury",
    "Cancer": "Moon",
    "Leo": "Sun",
    "Virgo": "Mercury",
    "Libra": "Venus",
    "Scorpio": "Mars",
    "Sagittarius": "Jupiter",
    "Capricorn": "Saturn",
    "Aquarius": "Saturn",
    "Pisces": "Jupiter",
}

EXALTED_SIGNS: dict[str, int] = {
    "Sun": 1,  # Aries
    "Moon": 2,  # Taurus
    "Mars": 10,  # Capricorn
    "Mercury": 6,  # Virgo
    "Jupiter": 4,  # Cancer
    "Venus": 12,  # Pisces
    "Saturn": 7,  # Libra
}

DEBILITATED_SIGNS: dict[str, int] = {
    "Sun": 7,  # Libra
    "Moon": 8,  # Scorpio
    "Mars": 4,  # Cancer
    "Mercury": 12,  # Pisces
    "Jupiter": 10,  # Capricorn
    "Venus": 6,  # Virgo
    "Saturn": 1,  # Aries
}

OWN_SIGNS: dict[str, frozenset[int]] = {
    "Sun": frozenset({5}),
    "Moon": frozenset({4}),
    "Mars": frozenset({1, 8}),
    "Mercury": frozenset({3, 6}),
    "Jupiter": frozenset({9, 12}),
    "Venus": frozenset({2, 7}),
    "Saturn": frozenset({10, 11}),
}

COMBUSTION_ORBS: dict[str, float] = {
    "Moon": 12.0,
    "Mars": 17.0,
    "Mercury": 14.0,
    "Jupiter": 11.0,
    "Venus": 10.0,
    "Saturn": 15.0,
}

ASPECT_OFFSETS: dict[str, tuple[int, ...]] = {
    "Sun": (7,),
    "Moon": (7,),
    "Mercury": (7,),
    "Venus": (7,),
    "Mars": (4, 7, 8),
    "Jupiter": (5, 7, 9),
    "Rahu": (5, 7, 9),
    "Ketu": (5, 7, 9),
    "Saturn": (3, 7, 10),
}

# Fire -> Aries (1), Earth -> Capricorn (10), Air -> Libra (7), Water -> Cancer (4)
NAVAMSA_START_SIGNS: tuple[int, ...] = (1, 10, 7, 4)

NAKSHATRA_SPAN_DEG: float = 360.0 / 27.0


def sign_number(longitude: float) -> int:
    """Return 1-indexed zodiac sign number (1=Aries .. 12=Pisces)."""
    norm = longitude % 360.0
    return min(12, math.floor(norm / 30.0) + 1)


def degree_in_sign(longitude: float) -> float:
    """Return degree within sign in [0, 30)."""
    return (longitude % 360.0) % 30.0


def whole_sign_house(sign_num: int, lagna_sign_num: int) -> int:
    """Return 1-indexed whole-sign house relative to lagna_sign_num."""
    return ((sign_num - lagna_sign_num) % 12) + 1


def nakshatra_position(longitude: float) -> tuple[int, float]:
    """Return (nakshatra_index_0_to_26, offset_degrees_within_nakshatra)."""
    norm = longitude % 360.0
    idx = math.floor(norm / NAKSHATRA_SPAN_DEG) % 27
    offset = norm - (idx * NAKSHATRA_SPAN_DEG)
    return idx, offset


def nakshatra_and_pada(longitude: float) -> tuple[str, int, int]:
    """Return (nakshatra_name, pada_1_to_4, nakshatra_index_0_to_26)."""
    idx, offset = nakshatra_position(longitude)
    pada = min(4, math.floor(offset / (NAKSHATRA_SPAN_DEG / 4.0)) + 1)
    return NAKSHATRAS[idx], pada, idx


def motion_flags(name: str, speed: float) -> tuple[bool, bool]:
    """Return (is_retrograde, is_stationary) flags for a graha."""
    if name in ("Sun", "Moon"):
        return False, False
    if name in ("Rahu", "Ketu"):
        return True, False
    return speed < 0.0, abs(speed) < STATIONARY_SPEED_THRESHOLD


def planet_dignity(name: str, sign_num: int) -> str:
    """Return Exalted / Debilitated / Own / Neutral; nodes always Neutral."""
    if name not in CLASSICAL_PLANETS:
        return "Neutral"
    if EXALTED_SIGNS.get(name) == sign_num:
        return "Exalted"
    if DEBILITATED_SIGNS.get(name) == sign_num:
        return "Debilitated"
    if sign_num in OWN_SIGNS.get(name, frozenset()):
        return "Own"
    return "Neutral"


def vedic_aspects(name: str, house: int) -> list[int]:
    """Return list of houses aspected inclusively forward mod 12."""
    offsets = ASPECT_OFFSETS.get(name, (7,))
    return [((house - 1 + offset - 1) % 12) + 1 for offset in offsets]


def is_combust(name: str, longitude: float, sun_longitude: float) -> bool:
    """Return True if classical planet (other than Sun) is within combustion orb."""
    orb = COMBUSTION_ORBS.get(name)
    if orb is None:
        return False
    diff = abs(((longitude - sun_longitude + 180.0) % 360.0) - 180.0)
    return diff <= orb + 1e-9


def navamsa_sign_number(d1_sign_num: int, deg_in_sign: float) -> int:
    """Return 1-indexed Navamsa (D9) sign number using Parashara element mapping."""
    pada_idx = min(8, math.floor((deg_in_sign % 30.0) / (30.0 / 9.0)))
    element = (d1_sign_num - 1) % 4
    start_sign = NAVAMSA_START_SIGNS[element]
    return ((start_sign - 1 + pada_idx) % 12) + 1


def build_d1_chart(snapshot: RawPlanetarySnapshot) -> dict[str, Any]:
    """Compute D1 chart matching astrology-kundli.yaml D1Chart schema."""
    lagna_lon = snapshot.lagna_longitude % 360.0
    lagna_sign_num = sign_number(lagna_lon)
    lagna_deg = min(29.9999, round(degree_in_sign(lagna_lon), 4))
    sun_lon = snapshot.planets["Sun"].longitude % 360.0

    planets_d1: list[dict[str, Any]] = []
    classical_degrees: list[tuple[float, str]] = []

    for name in PLANET_ORDER:
        pos = snapshot.planets[name]
        lon = pos.longitude % 360.0
        s_num = sign_number(lon)
        deg = min(29.9999, round(degree_in_sign(lon), 4))
        house = whole_sign_house(s_num, lagna_sign_num)
        nakshatra, pada, _ = nakshatra_and_pada(lon)
        retro, stationary = motion_flags(name, pos.speed)
        combust = is_combust(name, lon, sun_lon)
        dignity = planet_dignity(name, s_num)
        aspects = vedic_aspects(name, house)

        if name in CLASSICAL_PLANETS:
            classical_degrees.append((degree_in_sign(lon), name))

        planets_d1.append(
            {
                "name": name,
                "sign": SIGNS[s_num - 1],
                "sign_number": s_num,
                "degree_in_sign": deg,
                "longitude": min(359.9999, round(lon, 4)),
                "house": house,
                "nakshatra": nakshatra,
                "nakshatra_pada": pada,
                "is_retrograde": retro,
                "is_stationary": stationary,
                "is_combust": combust,
                "dignity": dignity,
                "aspects_houses": aspects,
            }
        )

    moon_lon = snapshot.planets["Moon"].longitude % 360.0
    moon_sign_num = sign_number(moon_lon)
    moon_nakshatra, _, _ = nakshatra_and_pada(moon_lon)
    darakaraka = min(classical_degrees, key=lambda item: item[0])[1]

    return {
        "lagna_sign": SIGNS[lagna_sign_num - 1],
        "lagna_sign_number": lagna_sign_num,
        "lagna_degree": lagna_deg,
        "moon_sign": SIGNS[moon_sign_num - 1],
        "moon_nakshatra": moon_nakshatra,
        "darakaraka": darakaraka,
        "planets": planets_d1,
    }


def build_d9_chart(d1_chart: dict[str, Any]) -> dict[str, Any]:
    """Compute Navamsa (D9) chart matching astrology-kundli.yaml D9Chart schema."""
    d1_lagna_sign_num = int(d1_chart["lagna_sign_number"])
    d1_lagna_deg = float(d1_chart["lagna_degree"])
    d9_lagna_sign_num = navamsa_sign_number(d1_lagna_sign_num, d1_lagna_deg)
    d9_seventh_sign_num = ((d9_lagna_sign_num - 1 + 6) % 12) + 1

    d9_lagna_sign = SIGNS[d9_lagna_sign_num - 1]
    d9_seventh_sign = SIGNS[d9_seventh_sign_num - 1]

    d9_planets: list[dict[str, Any]] = []
    d1_moon_sign_num = 1
    d9_moon_sign_num = 1

    for p in d1_chart["planets"]:
        name = str(p["name"])
        s_num = int(p["sign_number"])
        deg = float(p["degree_in_sign"])
        p_d9_sign_num = navamsa_sign_number(s_num, deg)
        if name == "Moon":
            d1_moon_sign_num = s_num
            d9_moon_sign_num = p_d9_sign_num
        d9_planets.append(
            {
                "name": name,
                "sign": SIGNS[p_d9_sign_num - 1],
                "sign_number": p_d9_sign_num,
                "house": whole_sign_house(p_d9_sign_num, d9_lagna_sign_num),
            }
        )

    return {
        "lagna_sign": d9_lagna_sign,
        "lagna_sign_number": d9_lagna_sign_num,
        "seventh_house_sign": d9_seventh_sign,
        "lagna_lord": SIGN_LORDS[d9_lagna_sign],
        "seventh_lord": SIGN_LORDS[d9_seventh_sign],
        "lagna_vargottama": d9_lagna_sign_num == d1_lagna_sign_num,
        "chandra_vargottama": d9_moon_sign_num == d1_moon_sign_num,
        "planets": d9_planets,
    }
