"""Pure domain evaluator for all 24 classical Vedic Yogas & Doshas (Task 2.1b)."""

from __future__ import annotations

from typing import Any

from astrology_kundli.domain.vedic_rules import (
    CLASSICAL_PLANETS,
    SIGN_LORDS,
    SIGNS,
    whole_sign_house,
)

_KENDRA_HOUSES: frozenset[int] = frozenset({1, 4, 7, 10})
_RAJA_KENDRA_HOUSES: frozenset[int] = frozenset({4, 7, 10})
_RAJA_TRIKONA_HOUSES: frozenset[int] = frozenset({5, 9})
_DUSTHANA_HOUSES: frozenset[int] = frozenset({6, 8, 12})
_MANGLIK_HOUSES: frozenset[int] = frozenset({1, 2, 4, 7, 8, 12})

_MANGLIK_EXCEPTIONS: dict[int, frozenset[str]] = {
    2: frozenset({"Gemini", "Virgo"}),
    4: frozenset({"Aries", "Scorpio"}),
    7: frozenset({"Capricorn", "Cancer"}),
    8: frozenset({"Sagittarius", "Pisces"}),
    12: frozenset({"Taurus", "Libra"}),
}


def _item(
    name: str,
    category: str,
    present: bool,
    *,
    severity: str | None = None,
    phase: str | None = None,
    cancellation_reasons: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "category": category,
        "present": present,
        "severity": severity,
        "phase": phase,
        "cancellation_reasons": (
            list(cancellation_reasons) if cancellation_reasons is not None else []
        ),
    }


def _house_lord(lagna_sign_num: int, house: int) -> str:
    sign_num = ((lagna_sign_num - 1 + house - 1) % 12) + 1
    return SIGN_LORDS[SIGNS[sign_num - 1]]


def _houses_owned_by(lagna_sign_num: int, planet_name: str) -> list[int]:
    return [h for h in range(1, 13) if _house_lord(lagna_sign_num, h) == planet_name]


def _all_in_forward_arc(
    start_lon: float,
    end_lon: float,
    planet_lons: list[float],
) -> bool:
    arc_span = (end_lon - start_lon) % 360.0
    if arc_span <= 0.0:
        return False
    for lon in planet_lons:
        rel = (lon - start_lon) % 360.0
        if not (0.0 <= rel <= arc_span):
            return False
    return True


def evaluate_static_yogas(
    d1_chart: dict[str, Any],
    d9_chart: dict[str, Any],
) -> list[dict[str, Any]]:
    """Evaluate the 22 static natal Yogas & Doshas."""
    lagna_sign_num = int(d1_chart["lagna_sign_number"])
    lagna_sign = str(d1_chart["lagna_sign"])
    by_name: dict[str, dict[str, Any]] = {
        str(p["name"]): p for p in d1_chart["planets"]
    }

    sun = by_name["Sun"]
    moon = by_name["Moon"]
    mars = by_name["Mars"]
    mercury = by_name["Mercury"]
    jupiter = by_name["Jupiter"]
    venus = by_name["Venus"]
    saturn = by_name["Saturn"]
    rahu = by_name["Rahu"]
    ketu = by_name["Ketu"]

    moon_house = int(moon["house"])
    mars_house = int(mars["house"])
    mars_sign = str(mars["sign"])

    # 1. Gajakesari Yoga
    jup_from_moon = whole_sign_house(
        int(jupiter["sign_number"]), int(moon["sign_number"])
    )
    gajakesari = (
        jup_from_moon in _KENDRA_HOUSES
        and str(jupiter["dignity"]) != "Debilitated"
        and str(moon["dignity"]) != "Debilitated"
    )

    # 2. Budhaditya Yoga
    budhaditya = int(sun["house"]) == int(mercury["house"]) and not bool(
        mercury["is_combust"]
    )

    # 3-7. Pancha Mahapurusha Yogas
    ruchaka = int(mars["house"]) in _KENDRA_HOUSES and str(mars["dignity"]) in (
        "Own",
        "Exalted",
    )
    bhadra = (
        int(mercury["house"]) in _KENDRA_HOUSES
        and str(mercury["dignity"]) in ("Own", "Exalted")
        and not bool(mercury["is_combust"])
    )
    hamsa = int(jupiter["house"]) in _KENDRA_HOUSES and str(jupiter["dignity"]) in (
        "Own",
        "Exalted",
    )
    malavya = (
        int(venus["house"]) in _KENDRA_HOUSES
        and str(venus["dignity"]) in ("Own", "Exalted")
        and not bool(venus["is_combust"])
    )
    shasha = int(saturn["house"]) in _KENDRA_HOUSES and str(saturn["dignity"]) in (
        "Own",
        "Exalted",
    )

    # 8. Raja Yoga (Kendra 4/7/10 lord + Trikona 5/9 lord conjunct; 1st excluded)
    kendra_lords = {_house_lord(lagna_sign_num, h) for h in _RAJA_KENDRA_HOUSES}
    trikona_lords = {_house_lord(lagna_sign_num, h) for h in _RAJA_TRIKONA_HOUSES}
    raja_yoga = any(
        k != t and int(by_name[k]["house"]) == int(by_name[t]["house"])
        for k in kendra_lords
        for t in trikona_lords
    )

    # 9. Dhana Yoga (2nd & 11th distinct lords conjunct or exchanging houses)
    lord_2 = _house_lord(lagna_sign_num, 2)
    lord_11 = _house_lord(lagna_sign_num, 11)
    h2_pos = int(by_name[lord_2]["house"])
    h11_pos = int(by_name[lord_11]["house"])
    dhana_yoga = lord_2 != lord_11 and (
        h2_pos == h11_pos or (h2_pos == 11 and h11_pos == 2)
    )

    # 10. Viparita Raja Yoga (6/8/12 lord in 6/8/12 AND every house owned is in 6/8/12)
    viparita_raja = False
    for h in _DUSTHANA_HOUSES:
        lord = _house_lord(lagna_sign_num, h)
        if int(by_name[lord]["house"]) in _DUSTHANA_HOUSES:
            owned = _houses_owned_by(lagna_sign_num, lord)
            if all(oh in _DUSTHANA_HOUSES for oh in owned):
                viparita_raja = True
                break

    # 11. Kemadruma Yoga (isolated Moon; Sun ignored; 3 cancellations)
    other_classical = [p for p in CLASSICAL_PLANETS if p not in ("Sun", "Moon")]
    adj_houses = {((moon_house - 2) % 12) + 1, (moon_house % 12) + 1}
    has_adjacent = any(int(by_name[p]["house"]) in adj_houses for p in other_classical)
    kem_cancellations: list[str] = []
    if moon_house in _KENDRA_HOUSES:
        kem_cancellations.append("moon_in_kendra_from_lagna")
    if any(
        whole_sign_house(int(by_name[p]["sign_number"]), int(moon["sign_number"]))
        in _KENDRA_HOUSES
        for p in other_classical
    ):
        kem_cancellations.append("classical_planet_in_kendra_from_moon")
    if moon_house in jupiter["aspects_houses"] or moon_house in venus["aspects_houses"]:
        kem_cancellations.append("jupiter_or_venus_aspecting_moon")
    kemadruma = (not has_adjacent) and (len(kem_cancellations) == 0)

    # 12. Vish Yoga (Moon + Saturn conjunct)
    vish_yoga = moon_house == int(saturn["house"])

    # 13. Guru Chandal Yoga (Jupiter + Rahu or Ketu conjunct)
    guru_chandal = int(jupiter["house"]) in (int(rahu["house"]), int(ketu["house"]))

    # 14. Chandra-Mangal Yoga (Moon + Mars conjunct)
    chandra_mangal = moon_house == mars_house

    # 15. Kaal Sarp Dosha (all 7 classical planets on same 180° arc between Rahu & Ketu)
    classical_lons = [float(by_name[p]["longitude"]) for p in CLASSICAL_PLANETS]
    rahu_lon = float(rahu["longitude"])
    ketu_lon = float(ketu["longitude"])
    kaal_sarp = _all_in_forward_arc(
        rahu_lon, ketu_lon, classical_lons
    ) or _all_in_forward_arc(ketu_lon, rahu_lon, classical_lons)

    # 16-18. Manglik, Manglik Cancelled, Manglik Strong
    manglik = mars_house in _MANGLIK_HOUSES
    manglik_reasons: list[str] = []
    if manglik:
        if str(mars["dignity"]) in ("Own", "Exalted"):
            manglik_reasons.append("mars_own_or_exalted")
        if lagna_sign in ("Cancer", "Leo"):
            manglik_reasons.append("cancer_or_leo_lagna")
        if (
            int(jupiter["house"]) == mars_house
            or mars_house in jupiter["aspects_houses"]
        ):
            manglik_reasons.append("jupiter_conjunct_or_aspecting")
        if mars_sign in _MANGLIK_EXCEPTIONS.get(mars_house, frozenset()):
            manglik_reasons.append(f"house_sign_exception:{mars_house}_{mars_sign}")

    manglik_cancelled = manglik and len(manglik_reasons) > 0
    manglik_strong = mars_house in (7, 8) and len(manglik_reasons) == 0

    # 21-24. Vargottama, Shukra Combust, Lagna Lord in Dusthana
    chandra_vargottama = bool(d9_chart["chandra_vargottama"])
    lagna_vargottama = bool(d9_chart["lagna_vargottama"])
    shukra_combust = bool(venus["is_combust"])
    lagna_lord = _house_lord(lagna_sign_num, 1)
    lagna_lord_dusthana = int(by_name[lagna_lord]["house"]) in _DUSTHANA_HOUSES

    return [
        _item("Gajakesari Yoga", "yoga", gajakesari),
        _item("Budhaditya Yoga", "yoga", budhaditya),
        _item("Ruchaka Yoga", "yoga", ruchaka),
        _item("Bhadra Yoga", "yoga", bhadra),
        _item("Hamsa Yoga", "yoga", hamsa),
        _item("Malavya Yoga", "yoga", malavya),
        _item("Shasha Yoga", "yoga", shasha),
        _item("Raja Yoga", "yoga", raja_yoga),
        _item("Dhana Yoga", "yoga", dhana_yoga),
        _item("Viparita Raja Yoga", "yoga", viparita_raja),
        _item(
            "Kemadruma Yoga",
            "dosha",
            kemadruma,
            cancellation_reasons=kem_cancellations if not has_adjacent else [],
        ),
        _item("Vish Yoga", "dosha", vish_yoga),
        _item("Guru Chandal Yoga", "dosha", guru_chandal),
        _item("Chandra-Mangal Yoga", "yoga", chandra_mangal),
        _item("Kaal Sarp Dosha", "dosha", kaal_sarp),
        _item("Manglik (Mangal Dosha)", "dosha", manglik),
        _item(
            "Manglik Cancelled",
            "yoga",
            manglik_cancelled,
            cancellation_reasons=manglik_reasons,
        ),
        _item(
            "Manglik Strong",
            "dosha",
            manglik_strong,
            severity="high" if manglik_strong else None,
        ),
        _item("Chandra Vargottama", "yoga", chandra_vargottama),
        _item("Lagna Vargottama", "yoga", lagna_vargottama),
        _item("Shukra Combust", "dosha", shukra_combust),
        _item("Lagna Lord in Dusthana", "dosha", lagna_lord_dusthana),
    ]


def evaluate_dynamic_doshas(
    moon_sign_number: int,
    saturn_transit_sign_number: int,
) -> list[dict[str, Any]]:
    """Evaluate Sade Sati and Shani Dhaiya from transiting Saturn."""
    rel_house = whole_sign_house(saturn_transit_sign_number, moon_sign_number)
    phase: str | None = None
    if rel_house == 12:
        phase = "rising"
    elif rel_house == 1:
        phase = "peak"
    elif rel_house == 2:
        phase = "setting"

    sade_sati = phase is not None
    shani_dhaiya = rel_house in (4, 8)

    return [
        _item("Sade Sati", "dosha", sade_sati, phase=phase),
        _item("Shani Dhaiya", "dosha", shani_dhaiya),
    ]


def evaluate_all_yogas_and_doshas(
    d1_chart: dict[str, Any],
    d9_chart: dict[str, Any],
    saturn_transit_sign_number: int,
) -> list[dict[str, Any]]:
    """Evaluate all 24 classical Yogas & Doshas (22 static + 2 dynamic)."""
    moon = next(p for p in d1_chart["planets"] if p["name"] == "Moon")
    moon_sign_number = int(moon["sign_number"])
    static_items = evaluate_static_yogas(d1_chart, d9_chart)
    dynamic_items = evaluate_dynamic_doshas(
        moon_sign_number, saturn_transit_sign_number
    )
    return [*static_items, *dynamic_items]
