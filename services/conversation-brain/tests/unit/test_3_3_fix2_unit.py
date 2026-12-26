"""Unit tests for Task 3.3-fix2 (P8 verification fixes).

Covers case 3.3-fix2#01.
"""

from __future__ import annotations

from datetime import date

import pytest
from conversation_brain.application.process_turn_use_case import (
    _apply_verified_conv_v2_fields,
)
from conversation_brain.domain.entities import BirthProfile
from shared.ids import generate_id


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("exact", "Exact"),
        ("EXACT", "Exact"),
        (" exact ", "Exact"),
        ("approximate", "Approximate"),
        ("APPROXIMATE", "Approximate"),
    ],
)
def test_3_3_fix2_01_apply_verified_conv_v2_fields_canonicalizes_time_accuracy(
    raw: str,
    expected: str,
) -> None:
    """Case 3.3-fix2#01: canonicalizes time_accuracy to Exact / Approximate."""
    initial = "Approximate" if expected == "Exact" else "Exact"
    profile = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id=generate_id("usr_"),
        relationship="self",
        display_name="Kiran",
        birth_date=date(1994, 6, 15),
        time_accuracy=initial,
    )
    _apply_verified_conv_v2_fields(profile, {"time_accuracy": raw})
    assert profile.time_accuracy == expected


@pytest.mark.parametrize("raw", ["maybe", "", "   ", "unknown"])
def test_3_3_fix2_01_apply_verified_conv_v2_fields_ignores_invalid_time_accuracy(
    raw: str,
) -> None:
    """Case 3.3-fix2#01: unrecognized time_accuracy does not mutate profile."""
    profile = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id=generate_id("usr_"),
        relationship="self",
        display_name="Kiran",
        birth_date=date(1994, 6, 15),
        time_accuracy="Approximate",
    )
    _apply_verified_conv_v2_fields(profile, {"time_accuracy": raw})
    assert profile.time_accuracy == "Approximate"
