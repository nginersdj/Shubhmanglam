"""Pure domain rules for messaging-gateway (zero I/O)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Literal

from messaging_gateway.domain.entities import (
    AllowlistEntry,
    ChannelSessionState,
)
from messaging_gateway.domain.errors import InvalidGatewayInputError

DEFAULT_SERVICE_CONFIG: dict[str, Any] = {
    "access_mode": "everyone",
    "global_pause_enabled": False,
    "active_session_window_minutes": 15,
    "burst_enabled": True,
    "burst_wait_normal_text_sec": 6,
    "burst_wait_short_text_sec": 12,
    "burst_wait_single_voice_sec": 18,
    "burst_wait_multi_voice_sec": 34,
    "burst_max_wait_sec": 60,
    "burst_max_items": 5,
    "max_inbound_text_chars": 3000,
    "stuck_voice_timeout_sec": 360,
    "notice_cooldown_sec": 300,
    "notice_global_pause": (
        "We are briefly paused for maintenance. Please message again shortly."
    ),
    "notice_unsupported_media": (
        "I can only read text and voice messages right now. "
        "Please type or send a voice note."
    ),
    "notice_text_too_long": (
        "Your message is a bit too long. Please shorten it to under "
        "3,000 characters and send again."
    ),
    "notice_voice_store_error": (
        "I had trouble receiving your voice note. "
        "Please try sending it again or type your message."
    ),
    "notice_voice_stt_error": (
        "I couldn't hear that clearly. "
        "Please try sending your voice note again or type your message."
    ),
}

_NON_DIGITS_RE = re.compile(r"\D+")

_ALLOWED_ACCESS_MODES = frozenset({"everyone", "approved_only"})

_INT_CONFIG_MIN: dict[str, int] = {
    "active_session_window_minutes": 1,
    "burst_wait_normal_text_sec": 0,
    "burst_wait_short_text_sec": 0,
    "burst_wait_single_voice_sec": 0,
    "burst_wait_multi_voice_sec": 0,
    "burst_max_wait_sec": 1,
    "burst_max_items": 1,
    "max_inbound_text_chars": 1,
    "notice_cooldown_sec": 0,
}

_BOOL_CONFIG_KEYS = frozenset({"global_pause_enabled", "burst_enabled"})

_STR_CONFIG_KEYS = frozenset(
    {
        "notice_global_pause",
        "notice_unsupported_media",
        "notice_text_too_long",
        "notice_voice_store_error",
        "notice_voice_stt_error",
    }
)

GateDecision = Literal["allow", "drop_blocked", "drop_disallowed", "pause_notice"]


def normalize_channel_user_id(channel: str, raw_user_id: str) -> str:
    """Normalize channel_user_id (digits-only E.164 without '+' for WhatsApp)."""
    stripped = raw_user_id.strip()
    if not stripped:
        raise InvalidGatewayInputError("channel_user_id must not be empty")
    if channel.strip().lower() == "whatsapp":
        digits = _NON_DIGITS_RE.sub("", stripped)
        if not digits:
            raise InvalidGatewayInputError(
                "WhatsApp channel_user_id must contain digits"
            )
        return digits
    return stripped


def mask_channel_user_id(channel_user_id: str) -> str:
    """Mask channel_user_id for logging (last 4 characters only)."""
    cleaned = channel_user_id.strip()
    if len(cleaned) <= 4:
        return "****"
    return f"***{cleaned[-4:]}"


def evaluate_inbound_gate(
    *,
    is_blocked: bool,
    access_mode: str,
    allowlist_entry: AllowlistEntry | None,
    global_pause_enabled: bool,
    active_session_window_minutes: int,
    session_state: ChannelSessionState | None,
    now: datetime,
) -> GateDecision:
    """Evaluate inbound gating precedence: blocklist > access_mode > global_pause."""
    if is_blocked:
        return "drop_blocked"
    if access_mode == "approved_only" and allowlist_entry is None:
        return "drop_disallowed"
    if global_pause_enabled:
        is_tester = allowlist_entry is not None and allowlist_entry.is_tester
        is_active_session = (
            session_state is not None
            and session_state.last_activity_at is not None
            and session_state.last_activity_at
            >= now - timedelta(minutes=active_session_window_minutes)
        )
        if not is_tester and not is_active_session:
            return "pause_notice"
    return "allow"


def should_send_notice(
    *,
    last_sent_at: datetime | None,
    now: datetime,
    cooldown_sec: int,
) -> bool:
    """Return True when notice cooldown has elapsed or never been sent."""
    if last_sent_at is None:
        return True
    if cooldown_sec <= 0:
        return True
    return now >= last_sent_at + timedelta(seconds=cooldown_sec)


def compute_burst_run_at(
    *,
    burst_enabled: bool,
    item_count: int,
    voice_count: int,
    latest_modality: str,
    latest_text: str | None,
    first_item_at: datetime,
    now: datetime,
    config: dict[str, Any],
) -> datetime:
    """Compute next burst flush deadline honoring quiet waits and caps."""
    max_items = int(config.get("burst_max_items", 5))
    max_wait_sec = int(config.get("burst_max_wait_sec", 60))

    if not burst_enabled or item_count >= max_items:
        return now
    if latest_modality == "interactive" and item_count == 1:
        return now

    if voice_count >= 2:
        quiet_sec = int(config.get("burst_wait_multi_voice_sec", 34))
    elif voice_count == 1:
        quiet_sec = int(config.get("burst_wait_single_voice_sec", 18))
    elif latest_modality == "interactive":
        quiet_sec = int(config.get("burst_wait_normal_text_sec", 6))
    elif latest_text is not None and 1 <= len(latest_text.split()) <= 3:
        quiet_sec = int(config.get("burst_wait_short_text_sec", 12))
    else:
        quiet_sec = int(config.get("burst_wait_normal_text_sec", 6))

    if quiet_sec <= 0:
        return now

    quiet_deadline = now + timedelta(seconds=quiet_sec)
    hard_cap_deadline = first_item_at + timedelta(seconds=max_wait_sec)
    return min(quiet_deadline, hard_cap_deadline)


def validate_config_patch(updates: dict[str, Any]) -> dict[str, Any]:
    """Validate partial PATCH /v1/admin/config map against §12 schema & bounds."""
    if not updates:
        raise InvalidGatewayInputError("Config patch payload must not be empty")

    validated: dict[str, Any] = {}
    for key, value in updates.items():
        if key not in DEFAULT_SERVICE_CONFIG:
            raise InvalidGatewayInputError(
                f"Unknown config key: {key!r}",
                details={"key": key},
            )
        if key == "access_mode":
            if not isinstance(value, str) or value not in _ALLOWED_ACCESS_MODES:
                raise InvalidGatewayInputError(
                    "access_mode must be 'everyone' or 'approved_only'",
                    details={"key": key},
                )
            validated[key] = value
        elif key == "stuck_voice_timeout_sec":
            if isinstance(value, bool) or not isinstance(value, int) or value <= 180:
                raise InvalidGatewayInputError(
                    "stuck_voice_timeout_sec must be an integer > 180",
                    details={"key": key},
                )
            validated[key] = value
        elif key in _BOOL_CONFIG_KEYS:
            if not isinstance(value, bool):
                raise InvalidGatewayInputError(
                    f"{key} must be a boolean",
                    details={"key": key},
                )
            validated[key] = value
        elif key in _INT_CONFIG_MIN:
            minimum = _INT_CONFIG_MIN[key]
            if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
                raise InvalidGatewayInputError(
                    f"{key} must be an integer >= {minimum}",
                    details={"key": key},
                )
            validated[key] = value
        elif key in _STR_CONFIG_KEYS:
            if not isinstance(value, str) or not value.strip():
                raise InvalidGatewayInputError(
                    f"{key} must be a non-empty string",
                    details={"key": key},
                )
            validated[key] = value.strip()
    return validated
