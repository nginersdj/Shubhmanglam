"""Pure domain rules for messaging-gateway (zero I/O)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Literal

from messaging_gateway.domain.entities import (
    AllowlistEntry,
    BurstBuffer,
    BurstItem,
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


def _validate_access_mode(key: str, value: Any) -> str:
    if not isinstance(value, str) or value not in _ALLOWED_ACCESS_MODES:
        raise InvalidGatewayInputError(
            "access_mode must be 'everyone' or 'approved_only'",
            details={"key": key},
        )
    return value


def _validate_bool_config(key: str, value: Any) -> bool:
    if not isinstance(value, bool):
        raise InvalidGatewayInputError(
            f"{key} must be a boolean",
            details={"key": key},
        )
    return value


def _validate_int_config(
    key: str, value: Any, *, minimum: int, strict: bool = False
) -> int:
    op = ">" if strict else ">="
    msg = f"{key} must be an integer {op} {minimum}"
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidGatewayInputError(msg, details={"key": key})
    out_of_range = value <= minimum if strict else value < minimum
    if out_of_range:
        raise InvalidGatewayInputError(msg, details={"key": key})
    return value


def _validate_str_config(key: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidGatewayInputError(
            f"{key} must be a non-empty string",
            details={"key": key},
        )
    return value.strip()


def _validate_config_entry(validated: dict[str, Any], key: str, value: Any) -> None:
    if key not in DEFAULT_SERVICE_CONFIG:
        raise InvalidGatewayInputError(
            f"Unknown config key: {key!r}",
            details={"key": key},
        )
    if key == "access_mode":
        validated[key] = _validate_access_mode(key, value)
    elif key == "stuck_voice_timeout_sec":
        validated[key] = _validate_int_config(key, value, minimum=180, strict=True)
    elif key in _BOOL_CONFIG_KEYS:
        validated[key] = _validate_bool_config(key, value)
    elif key in _INT_CONFIG_MIN:
        validated[key] = _validate_int_config(key, value, minimum=_INT_CONFIG_MIN[key])
    elif key in _STR_CONFIG_KEYS:
        validated[key] = _validate_str_config(key, value)


def validate_config_patch(updates: dict[str, Any]) -> dict[str, Any]:
    """Validate partial PATCH /v1/admin/config map against §12 schema & bounds."""
    if not updates:
        raise InvalidGatewayInputError("Config patch payload must not be empty")

    validated: dict[str, Any] = {}
    for key, value in updates.items():
        _validate_config_entry(validated, key, value)
    return validated


ModalityClass = Literal["supported_burst", "unsupported_media", "silent_ignore"]

_SUPPORTED_BURST_MODALITIES = frozenset({"text", "voice", "interactive"})
_UNSUPPORTED_MEDIA_MODALITIES = frozenset({"image", "document", "video", "location"})
_SILENT_IGNORE_MODALITIES = frozenset({"sticker", "reaction"})


def classify_inbound_modality(modality: str) -> ModalityClass:
    """Classify normalized inbound modality for routing."""
    mod = modality.strip().lower()
    if mod in _SUPPORTED_BURST_MODALITIES:
        return "supported_burst"
    if mod in _UNSUPPORTED_MEDIA_MODALITIES:
        return "unsupported_media"
    if mod in _SILENT_IGNORE_MODALITIES:
        return "silent_ignore"
    return "unsupported_media"


def compute_outbox_backoff_sec(attempts: int) -> int:
    """Compute exponential backoff seconds (2, 4, 8, ..., max 60)."""
    return min(2 ** max(attempts, 1), 60)


def format_utc_iso(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


def build_user_turn_received_envelope(
    *,
    event_id: str,
    burst: BurstBuffer,
    items: list[BurstItem],
    occurred_at: datetime,
) -> dict[str, Any]:
    """Build exact user.turn.received SignalEnvelope matching events.md §1."""
    ordered = sorted(items, key=lambda it: it.item_index)
    occurred_iso = format_utc_iso(occurred_at)
    signal_items = [
        {
            "item_index": item.item_index,
            "original_modality": item.original_modality,
            "text": item.text or "",
            "detected_language": item.detected_language,
            "audio_media_id": item.audio_media_id,
            "audio_duration_sec": item.audio_duration_sec,
            "interactive_reply": (
                dict(item.interactive_reply_json)
                if item.interactive_reply_json is not None
                else None
            ),
            "arrived_at": format_utc_iso(item.arrived_at),
        }
        for item in ordered
    ]
    return {
        "schema_version": "1.0",
        "event_id": event_id,
        "event_type": "user.turn.received",
        "occurred_at": occurred_iso,
        "trace_id": burst.trace_id,
        "turn_id": burst.turn_id,
        "payload": {
            "turn_id": burst.turn_id,
            "channel": burst.channel,
            "channel_user_id": burst.channel_user_id,
            "is_burst_combined": len(ordered) > 1,
            "received_at": occurred_iso,
            "items": signal_items,
        },
    }


def evaluate_reachability(
    *,
    is_blocked: bool,
    access_mode: str,
    is_allowlisted: bool,
    last_inbound_at: datetime | None,
    now: datetime,
    session_window_hours: int | None,
) -> tuple[bool, str, datetime | None]:
    """Evaluate reachability in strict D-024 priority order.

    Returns (reachable, reason, window_expires_at).
    """
    window_expires_at = (
        last_inbound_at + timedelta(hours=session_window_hours)
        if last_inbound_at is not None and session_window_hours is not None
        else None
    )
    if is_blocked:
        return False, "Blocked", window_expires_at
    if access_mode == "approved_only" and not is_allowlisted:
        return False, "Disallowed", window_expires_at
    if session_window_hours is not None and (
        window_expires_at is None or now >= window_expires_at
    ):
        return False, "Window Closed", window_expires_at
    return True, "Window Open", window_expires_at


def build_delivery_updated_envelope(
    *,
    event_id: str,
    message_id: str,
    turn_id: str | None,
    trace_id: str,
    channel: str,
    channel_user_id: str,
    status: str,
    failure_reason: str | None,
    updated_at: datetime,
) -> dict[str, Any]:
    """Build exact message.delivery.updated SignalEnvelope matching events.md §2."""
    updated_iso = format_utc_iso(updated_at)
    return {
        "schema_version": "1.0",
        "event_id": event_id,
        "event_type": "message.delivery.updated",
        "occurred_at": updated_iso,
        "trace_id": trace_id,
        "turn_id": turn_id,
        "payload": {
            "message_id": message_id,
            "turn_id": turn_id,
            "channel": channel,
            "channel_user_id": channel_user_id,
            "status": status,
            "failure_reason": failure_reason,
            "updated_at": updated_iso,
        },
    }
