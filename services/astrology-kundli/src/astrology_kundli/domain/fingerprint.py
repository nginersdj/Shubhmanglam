"""Canonical SHA-256 birth-input fingerprint builder."""

from __future__ import annotations

import hashlib
import re

from astrology_kundli.domain.entities import BirthInput
from astrology_kundli.domain.errors import InvalidInputError

_TIME_RE = re.compile(r"^(\d{2}):(\d{2})(?::(\d{2}))?$")


def normalize_birth_time(birth_time: str) -> str:
    """Normalize HH:MM or HH:MM:SS into canonical HH:MM:SS."""
    cleaned = birth_time.strip()
    match = _TIME_RE.match(cleaned)
    if not match:
        raise InvalidInputError(
            "birth_time must be in HH:MM or HH:MM:SS format",
            code="invalid_birth_time",
        )
    hour = int(match.group(1))
    minute = int(match.group(2))
    second = int(match.group(3)) if match.group(3) is not None else 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        raise InvalidInputError(
            "birth_time components out of valid 24-hour clock range",
            code="invalid_birth_time",
        )
    return f"{hour:02d}:{minute:02d}:{second:02d}"


def parse_hms(birth_time: str) -> tuple[int, int, int]:
    """Parse canonical HH:MM:SS string into (hour, minute, second)."""
    hh, mm, ss = (int(part) for part in birth_time.split(":"))
    return hh, mm, ss


def build_birth_fingerprint(birth_input: BirthInput) -> str:
    """Compute canonical 64-char hex SHA-256 fingerprint for deduplication."""
    canonical = (
        f"{birth_input.birth_date.isoformat()}|"
        f"{birth_input.birth_time}|"
        f"{birth_input.time_accuracy}|"
        f"{birth_input.latitude:.4f}|"
        f"{birth_input.longitude:.4f}|"
        f"{birth_input.timezone}|"
        f"{birth_input.ayanamsa}"
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
