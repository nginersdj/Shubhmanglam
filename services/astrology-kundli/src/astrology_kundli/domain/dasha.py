"""Pure domain 120-year Vimshottari Dasha calculator (Task 2.1b)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from astrology_kundli.domain.vedic_rules import NAKSHATRA_SPAN_DEG, nakshatra_position

DAYS_PER_YEAR: float = 365.2425

VIMSHOTTARI_SEQUENCE: tuple[tuple[str, int], ...] = (
    ("Ketu", 7),
    ("Venus", 20),
    ("Sun", 6),
    ("Moon", 10),
    ("Mars", 7),
    ("Rahu", 18),
    ("Jupiter", 16),
    ("Saturn", 19),
    ("Mercury", 17),
)


@dataclass(frozen=True)
class _MahadashaSpan:
    lord: str
    start_date: date
    end_date: date


@dataclass(frozen=True)
class _AntardashaSpan:
    mahadasha_lord: str
    antardasha_lord: str
    start_date: date
    end_date: date


def _offset_to_date(birth_date: date, offset_days: float) -> date:
    return birth_date + timedelta(days=round(offset_days))


def compute_vimshottari_dasha(
    moon_longitude: float,
    birth_date: date,
    reference_date: date,
) -> dict[str, Any]:
    """Compute Vimshottari Dasha matching astrology-kundli.yaml DashaData schema."""
    nak_idx, pos_in_nak = nakshatra_position(moon_longitude)
    elapsed_fraction = pos_in_nak / NAKSHATRA_SPAN_DEG
    rem_fraction = 1.0 - elapsed_fraction

    birth_lord_idx = nak_idx % 9
    birth_lord, birth_lord_years = VIMSHOTTARI_SEQUENCE[birth_lord_idx]
    balance_years = birth_lord_years * rem_fraction

    # Full theoretical start of birth Mahadasha relative to birth_date (negative days)
    md_cursor_days = -(birth_lord_years * elapsed_fraction * DAYS_PER_YEAR)
    seq_idx = birth_lord_idx

    active_md: _MahadashaSpan | None = None
    antardashas: list[_AntardashaSpan] = []
    active_ad_idx: int | None = None

    target_date = reference_date if reference_date >= birth_date else birth_date

    # Walk forward through Mahadashas until we have active MD/AD and 8 upcoming ADs
    while True:
        md_lord, md_years = VIMSHOTTARI_SEQUENCE[seq_idx % 9]
        md_duration_days = md_years * DAYS_PER_YEAR
        md_start_raw = md_cursor_days
        md_end_raw = md_cursor_days + md_duration_days

        # Display start of the birth Mahadasha is clipped to birth_date
        md_start_date = _offset_to_date(birth_date, max(0.0, md_start_raw))
        md_end_date = _offset_to_date(birth_date, md_end_raw)

        if active_md is None and md_start_date <= target_date < md_end_date:
            active_md = _MahadashaSpan(
                lord=md_lord,
                start_date=md_start_date,
                end_date=md_end_date,
            )

        ad_cursor_days = md_start_raw
        for sub_offset in range(9):
            ad_lord, ad_lord_years = VIMSHOTTARI_SEQUENCE[(seq_idx + sub_offset) % 9]
            ad_duration_days = md_years * (ad_lord_years / 120.0) * DAYS_PER_YEAR
            ad_start_raw = ad_cursor_days
            ad_end_raw = ad_cursor_days + ad_duration_days
            ad_cursor_days = ad_end_raw

            if ad_end_raw <= 0.0:
                continue

            ad_start_date = _offset_to_date(birth_date, max(0.0, ad_start_raw))
            ad_end_date = _offset_to_date(birth_date, ad_end_raw)
            if ad_end_date <= ad_start_date:
                continue

            span = _AntardashaSpan(
                mahadasha_lord=md_lord,
                antardasha_lord=ad_lord,
                start_date=ad_start_date,
                end_date=ad_end_date,
            )
            antardashas.append(span)
            if active_ad_idx is None and span.start_date <= target_date < span.end_date:
                active_ad_idx = len(antardashas) - 1

        md_cursor_days = md_end_raw
        seq_idx += 1

        if (
            active_md is not None
            and active_ad_idx is not None
            and (len(antardashas) - 1 - active_ad_idx) >= 8
        ):
            break

    active_ad = antardashas[active_ad_idx]
    next_8 = antardashas[active_ad_idx + 1 : active_ad_idx + 9]

    return {
        "birth_balance_lord": birth_lord,
        "birth_balance_years": round(balance_years, 4),
        "active_mahadasha": {
            "lord": active_md.lord,
            "start_date": active_md.start_date.isoformat(),
            "end_date": active_md.end_date.isoformat(),
        },
        "active_antardasha": {
            "mahadasha_lord": active_ad.mahadasha_lord,
            "antardasha_lord": active_ad.antardasha_lord,
            "start_date": active_ad.start_date.isoformat(),
            "end_date": active_ad.end_date.isoformat(),
        },
        "next_antardashas": [
            {
                "mahadasha_lord": p.mahadasha_lord,
                "antardasha_lord": p.antardasha_lord,
                "start_date": p.start_date.isoformat(),
                "end_date": p.end_date.isoformat(),
            }
            for p in next_8
        ],
    }
