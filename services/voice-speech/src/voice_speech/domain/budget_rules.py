"""Pure budget cap and cost estimation rules for voice-speech."""

from __future__ import annotations

from typing import Any


def free_tts_char_cap(daily_cap: int, paid_reserve_pct: int) -> int:
    """Calculate the maximum TTS characters usable by free-priority traffic."""
    if daily_cap <= 0:
        return 0
    clamped_reserve = max(0, min(100, paid_reserve_pct))
    return (daily_cap * (100 - clamped_reserve)) // 100


def can_reserve_tts(
    *,
    priority: str,
    used_total: int,
    reserved_chars: int,
    daily_cap: int,
    paid_reserve_pct: int,
) -> bool:
    """Return True if reserving ``reserved_chars`` stays within priority cap."""
    if daily_cap <= 0:
        return False
    projected = used_total + max(0, reserved_chars)
    if priority == "paid":
        return projected <= daily_cap
    return projected <= free_tts_char_cap(daily_cap, paid_reserve_pct)


def can_run_stt(*, seconds_used: float, daily_cap_minutes: int) -> bool:
    """Return True if daily STT budget still has remaining seconds."""
    if daily_cap_minutes <= 0:
        return False
    return seconds_used < float(daily_cap_minutes * 60)


def calculate_provider_cost_usd_micros(
    pricing_map: dict[str, Any] | None,
    *,
    provider_id: str,
    operation: str,
    duration_sec: float = 0.0,
    chars: int = 0,
) -> tuple[int, bool]:
    """Estimate vendor cost in micro-USD.

    Returns ``(cost_usd_micros, is_priced)``.
    """
    if not isinstance(pricing_map, dict):
        return 0, False
    if operation == "stt":
        key = f"{provider_id}_per_min"
        if key not in pricing_map:
            return 0, False
        per_min = pricing_map.get(key)
        if isinstance(per_min, (int, float)) and per_min >= 0:
            return round((max(0.0, duration_sec) / 60.0) * per_min), True
        return 0, False
    key = f"{provider_id}_per_1k_chars"
    if key not in pricing_map:
        return 0, False
    per_1k = pricing_map.get(key)
    if isinstance(per_1k, (int, float)) and per_1k >= 0:
        return round((max(0, chars) / 1000.0) * per_1k), True
    return 0, False
