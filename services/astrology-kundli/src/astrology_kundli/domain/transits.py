"""Pure domain logic for slow-planet transits, 30m/48m windows, and footer labels."""

from __future__ import annotations

import calendar
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any, Literal

from astrology_kundli.domain.dasha import compute_vimshottari_dasha
from astrology_kundli.domain.entities import (
    MarriageWindowInfo,
    TransitPlanetInfo,
    TransitWindowInfo,
)
from astrology_kundli.domain.fingerprint import parse_hms
from astrology_kundli.domain.vedic_rules import (
    ASPECT_OFFSETS,
    SIGN_LORDS,
    SIGNS,
    degree_in_sign,
    sign_number,
    whole_sign_house,
)

SLOW_PLANETS: tuple[str, ...] = ("jupiter", "saturn", "rahu", "ketu")


def add_months(base_date: date, months: int) -> date:
    """Add calendar months to a date, clamping day to the target month's end."""
    month_idx = (base_date.month - 1) + months
    year = base_date.year + month_idx // 12
    month = (month_idx % 12) + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(base_date.day, last_day))


def build_current_transits(
    positions: dict[str, dict[str, Any]],
    lagna_sign_number: int,
    moon_sign_number: int,
) -> dict[str, TransitPlanetInfo]:
    """Build current_transits dict with house impacts from Lagna and Moon."""
    result: dict[str, TransitPlanetInfo] = {}
    for key in SLOW_PLANETS:
        raw = positions.get(key) or positions.get(key.capitalize())
        if raw is None:
            raise KeyError(f"Missing transit planet position for '{key}'")
        if "longitude" in raw:
            lon = float(raw["longitude"]) % 360.0
            s_num = int(raw.get("sign_number", sign_number(lon)))
            deg = float(raw.get("degree_in_sign", round(degree_in_sign(lon), 4)))
        else:
            s_num = int(raw["sign_number"])
            deg = float(raw.get("degree_in_sign", 0.0))
        sign_name = str(raw.get("sign", SIGNS[s_num - 1]))
        is_retro = bool(raw.get("is_retrograde", key in ("rahu", "ketu")))
        result[key] = TransitPlanetInfo(
            sign=sign_name,
            sign_number=s_num,
            degree_in_sign=min(29.9999, round(deg, 4)),
            is_retrograde=is_retro,
            house_from_lagna=whole_sign_house(s_num, lagna_sign_number),
            house_from_moon=whole_sign_house(s_num, moon_sign_number),
        )
    return result


def _refine_ingress(
    planet: str,
    low_date: date,
    high_date: date,
    low_sign: int,
    get_sign_fn: Callable[[str, date], int],
) -> date:
    """Binary search for first date in (low_date, high_date] with sign != low_sign."""
    lo = low_date
    hi = high_date
    while (hi - lo).days > 1:
        mid = lo + timedelta(days=(hi - lo).days // 2)
        if get_sign_fn(planet, mid) == low_sign:
            lo = mid
        else:
            hi = mid
    return hi


def windows_from_daily_signs(
    reference_date: date,
    end_horizon: date,
    lagna_sign_number: int,
    moon_sign_number: int,
    daily_signs: dict[date, tuple[int, int]],
) -> list[TransitWindowInfo]:
    """Extract contiguous Jupiter & Saturn sign windows directly from a daily cache."""
    windows: list[TransitWindowInfo] = []
    planets: tuple[tuple[Literal["Jupiter", "Saturn"], int], ...] = (
        ("Jupiter", 0),
        ("Saturn", 1),
    )
    for planet, idx in planets:
        cur_start = reference_date
        cur_sign = daily_signs[cur_start][idx]
        cursor = cur_start + timedelta(days=1)
        while cursor <= end_horizon:
            sample_sign = daily_signs[cursor][idx]
            if sample_sign != cur_sign:
                windows.append(
                    TransitWindowInfo(
                        planet=planet,
                        sign=SIGNS[cur_sign - 1],
                        sign_number=cur_sign,
                        start_date=cur_start,
                        end_date=cursor - timedelta(days=1),
                        house_from_lagna=whole_sign_house(cur_sign, lagna_sign_number),
                        house_from_moon=whole_sign_house(cur_sign, moon_sign_number),
                    )
                )
                cur_start = cursor
                cur_sign = sample_sign
            cursor += timedelta(days=1)

        windows.append(
            TransitWindowInfo(
                planet=planet,
                sign=SIGNS[cur_sign - 1],
                sign_number=cur_sign,
                start_date=cur_start,
                end_date=end_horizon,
                house_from_lagna=whole_sign_house(cur_sign, lagna_sign_number),
                house_from_moon=whole_sign_house(cur_sign, moon_sign_number),
            )
        )

    windows.sort(key=lambda w: (w.planet, w.start_date))
    return windows


def scan_thirty_month_windows(
    reference_date: date,
    lagna_sign_number: int,
    moon_sign_number: int,
    get_sign_fn: Callable[[str, date], int],
) -> list[TransitWindowInfo]:
    """Scan [reference_date, reference_date + 30 months] for Jupiter & Saturn signs.

    Uses a 7-day coarse step with 1-day binary-search ingress refinement.
    """
    end_horizon = add_months(reference_date, 30)
    windows: list[TransitWindowInfo] = []

    planets: tuple[Literal["Jupiter", "Saturn"], ...] = ("Jupiter", "Saturn")
    for planet in planets:
        cur_start = reference_date
        cur_sign = get_sign_fn(planet, cur_start)
        prev_date = cur_start
        cursor = cur_start + timedelta(days=7)

        while prev_date < end_horizon:
            sample_date = min(cursor, end_horizon)
            sample_sign = get_sign_fn(planet, sample_date)
            if sample_sign != cur_sign:
                ingress_date = _refine_ingress(
                    planet, prev_date, sample_date, cur_sign, get_sign_fn
                )
                windows.append(
                    TransitWindowInfo(
                        planet=planet,
                        sign=SIGNS[cur_sign - 1],
                        sign_number=cur_sign,
                        start_date=cur_start,
                        end_date=ingress_date - timedelta(days=1),
                        house_from_lagna=whole_sign_house(cur_sign, lagna_sign_number),
                        house_from_moon=whole_sign_house(cur_sign, moon_sign_number),
                    )
                )
                cur_start = ingress_date
                cur_sign = get_sign_fn(planet, ingress_date)
                prev_date = ingress_date
                cursor = ingress_date + timedelta(days=7)
            else:
                prev_date = sample_date
                cursor = sample_date + timedelta(days=7)

        windows.append(
            TransitWindowInfo(
                planet=planet,
                sign=SIGNS[cur_sign - 1],
                sign_number=cur_sign,
                start_date=cur_start,
                end_date=end_horizon,
                house_from_lagna=whole_sign_house(cur_sign, lagna_sign_number),
                house_from_moon=whole_sign_house(cur_sign, moon_sign_number),
            )
        )

    windows.sort(key=lambda w: (w.planet, w.start_date))
    return windows


def _influences_sign(planet_name: str, planet_sign: int, target_sign: int) -> bool:
    """Return True if planet occupies or classically aspects target_sign."""
    if planet_sign == target_sign:
        return True
    offsets = ASPECT_OFFSETS.get(planet_name, (7,))
    for offset in offsets:
        aspected = ((planet_sign - 1 + offset - 1) % 12) + 1
        if aspected == target_sign:
            return True
    return False


def build_marriage_windows_from_ticks(
    ticks: list[dict[str, Any]],
) -> list[MarriageWindowInfo]:
    """Merge qualifying ticks (gap<=30d), drop <180d, slice >270d, return top 2."""
    qualifying = [
        t
        for t in ticks
        if bool(t.get("double_transit")) and int(t.get("score", 0)) >= 5
    ]
    if not qualifying:
        return []

    qualifying.sort(key=lambda t: t["date"])

    # Merge contiguous qualifying ticks bridging gaps <= 30 days
    groups: list[list[dict[str, Any]]] = [[qualifying[0]]]
    for tick in qualifying[1:]:
        prev_date: date = groups[-1][-1]["date"]
        cur_date: date = tick["date"]
        if (cur_date - prev_date).days <= 30:
            groups[-1].append(tick)
        else:
            groups.append([tick])

    candidates: list[MarriageWindowInfo] = []
    for group in groups:
        start_d: date = group[0]["date"]
        end_d: date = group[-1]["date"]
        span_days = (end_d - start_d).days
        if span_days < 180:
            continue

        chosen_ticks = group
        if span_days > 270:
            best_score = -1
            best_slice: list[dict[str, Any]] = group
            for i in range(len(group)):
                win_start: date = group[i]["date"]
                win_end_cap = win_start + timedelta(days=270)
                sub = [t for t in group[i:] if t["date"] <= win_end_cap]
                if not sub:
                    continue
                sub_span = (sub[-1]["date"] - sub[0]["date"]).days
                if sub_span < 180:
                    continue
                sub_score = sum(int(t["score"]) for t in sub)
                if sub_score > best_score:
                    best_score = sub_score
                    best_slice = sub
            chosen_ticks = best_slice

        total_score = sum(int(t["score"]) for t in chosen_ticks)
        # Pick representative dasha_support and unique sorted factors
        dasha_counts: dict[str, int] = {}
        factors_seen: set[str] = set()
        for t in chosen_ticks:
            ds = str(t.get("dasha_support", "")).strip()
            if ds:
                dasha_counts[ds] = dasha_counts.get(ds, 0) + 1
            for f in t.get("double_transit_factors", []):
                if f:
                    factors_seen.add(str(f))

        dasha_support = (
            max(dasha_counts.items(), key=lambda kv: kv[1])[0] if dasha_counts else ""
        )
        candidates.append(
            MarriageWindowInfo(
                start_date=chosen_ticks[0]["date"],
                end_date=chosen_ticks[-1]["date"],
                score=total_score,
                dasha_support=dasha_support,
                double_transit_factors=sorted(factors_seen),
            )
        )

    candidates.sort(key=lambda w: (-w.score, w.start_date))
    return candidates[:2]


def scan_marriage_windows_48m(
    reference_date: date,
    d1_chart: dict[str, Any],
    d9_chart: dict[str, Any],
    birth_date: date,
    moon_longitude: float,
    get_signs_fn: Callable[[date], tuple[int, int]],
) -> list[MarriageWindowInfo]:
    """Scan [reference_date, reference_date + 48 months] in 15-day ticks.

    ``get_signs_fn(target_date)`` returns ``(jupiter_sign_number, saturn_sign_number)``.
    """
    lagna_sign_num = int(d1_chart["lagna_sign_number"])
    seventh_sign_num = ((lagna_sign_num - 1 + 6) % 12) + 1
    seventh_lord = SIGN_LORDS[SIGNS[seventh_sign_num - 1]]

    planet_by_name = {str(p["name"]): p for p in d1_chart["planets"]}
    venus_sign_num = int(planet_by_name["Venus"]["sign_number"])
    seventh_lord_sign_num = int(planet_by_name[seventh_lord]["sign_number"])
    seventh_occupants = {
        str(p["name"]) for p in d1_chart["planets"] if int(p["house"]) == 7
    }

    significators: set[str] = {
        seventh_lord,
        "Venus",
        str(d9_chart["lagna_lord"]),
        str(d9_chart["seventh_lord"]),
        str(d1_chart["darakaraka"]),
        *seventh_occupants,
    }

    targets: list[tuple[str, int]] = [
        ("7th", seventh_sign_num),
        ("7th_lord", seventh_lord_sign_num),
        ("Venus", venus_sign_num),
    ]

    end_horizon = add_months(reference_date, 48)
    ticks: list[dict[str, Any]] = []
    cursor = reference_date

    while cursor <= end_horizon:
        jup_sign, sat_sign = get_signs_fn(cursor)
        jup_factors = [
            f"Jupiter->{label}"
            for label, t_sign in targets
            if _influences_sign("Jupiter", jup_sign, t_sign)
        ]
        sat_factors = [
            f"Saturn->{label}"
            for label, t_sign in targets
            if _influences_sign("Saturn", sat_sign, t_sign)
        ]
        double_transit = bool(jup_factors and sat_factors)

        score = 0
        dasha_support = ""
        if double_transit:
            score += 3
            dasha = compute_vimshottari_dasha(moon_longitude, birth_date, cursor)
            md_lord = str(dasha["active_mahadasha"]["lord"])
            ad_lord = str(dasha["active_antardasha"]["antardasha_lord"])
            if md_lord in significators:
                score += 2
            if ad_lord in significators:
                score += 2
            if score >= 5:
                dasha_support = f"{md_lord}/{ad_lord}"

        ticks.append(
            {
                "date": cursor,
                "double_transit": double_transit,
                "score": score,
                "dasha_support": dasha_support,
                "double_transit_factors": [*jup_factors, *sat_factors],
            }
        )
        cursor += timedelta(days=15)

    return build_marriage_windows_from_ticks(ticks)


def format_birth_footer_label(birth_date: date, birth_time: str) -> str:
    """Format birth date and 12h time with natural time-of-day label."""
    hh, mm, _ = parse_hms(birth_time)
    if 4 <= hh <= 11:
        period = "Morning"
    elif 12 <= hh <= 15:
        period = "Afternoon"
    elif 16 <= hh <= 19:
        period = "Evening"
    else:
        period = "Night"

    ampm = "AM" if hh < 12 else "PM"
    hour_12 = hh % 12
    if hour_12 == 0:
        hour_12 = 12

    return f"{birth_date.strftime('%d %b %Y')} • {hour_12}:{mm:02d} {ampm} ({period})"
