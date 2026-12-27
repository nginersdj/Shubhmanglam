"""Pure domain rules for messaging-gateway (zero I/O)."""

from __future__ import annotations

import re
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


_format_utc_iso = format_utc_iso


def map_interactive_reply_for_signal(
    stored: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Map stored §6.1 interactive_reply_json to canonical conversation-brain schema."""
    if stored is None:
        return None
    reply_type = stored.get("reply_type") or stored.get("subtype") or stored.get("type")
    if reply_type == "button_reply":
        return {
            "reply_type": "button_reply",
            "id": stored.get("id", ""),
            "title": stored.get("title", ""),
        }
    if reply_type == "list_reply":
        return {
            "reply_type": "list_reply",
            "id": stored.get("id", ""),
            "title": stored.get("title", ""),
            "description": stored.get("description"),
        }
    if reply_type in {"flow_reply", "flow_response"}:
        response_json = stored.get("response_json")
        if response_json is None:
            response_json = stored.get("data", {})
        return {
            "reply_type": "flow_response",
            "flow_token": stored.get("flow_token"),
            "response_json": response_json,
        }
    return dict(stored)


def build_user_turn_received_envelope(
    *,
    event_id: str,
    burst: BurstBuffer,
    items: list[BurstItem],
    occurred_at: datetime,
) -> dict[str, Any]:
    """Build exact user.turn.received SignalEnvelope matching events.md §1."""
    ordered = sorted(items, key=lambda it: it.item_index)
    occurred_iso = _format_utc_iso(occurred_at)
    signal_items = [
        {
            "item_index": item.item_index,
            "original_modality": item.original_modality,
            "text": item.text or "",
            "detected_language": item.detected_language,
            "audio_media_id": item.audio_media_id,
            "audio_duration_sec": item.audio_duration_sec,
            "interactive_reply": map_interactive_reply_for_signal(
                item.interactive_reply_json
            ),
            "arrived_at": _format_utc_iso(item.arrived_at),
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


MAX_OUTBOUND_TEXT_CHARS = 4096
MAX_OUTBOUND_IMAGE_CAPTION_CHARS = 1024
MAX_OUTBOUND_BUTTONS = 3
MAX_OUTBOUND_LIST_ITEMS = 10
WHATSAPP_WINDOW_HOURS = 24


def validate_outbound_message_limits(
    *,
    message_type: str,
    text: str | None = None,
    media_id: str | None = None,
    caption: str | None = None,
    fallback_text: str | None = None,
    interactive: dict[str, Any] | None = None,
) -> None:
    """Validate outbound message limits before DB reserve or provider calls."""
    msg_type = message_type.strip().lower()
    if msg_type == "text":
        if text is None or not text.strip():
            raise InvalidGatewayInputError("text must not be empty")
        if len(text) > MAX_OUTBOUND_TEXT_CHARS:
            raise InvalidGatewayInputError(
                f"text must not exceed {MAX_OUTBOUND_TEXT_CHARS} characters"
            )
        return

    if msg_type == "voice":
        if not media_id or not media_id.strip():
            raise InvalidGatewayInputError("voice message requires media_id")
        if fallback_text is not None and len(fallback_text) > MAX_OUTBOUND_TEXT_CHARS:
            raise InvalidGatewayInputError(
                f"fallback_text must not exceed {MAX_OUTBOUND_TEXT_CHARS} characters"
            )
        return

    if msg_type == "image":
        if not media_id or not media_id.strip():
            raise InvalidGatewayInputError("image message requires media_id")
        if caption is not None and len(caption) > MAX_OUTBOUND_IMAGE_CAPTION_CHARS:
            raise InvalidGatewayInputError(
                f"caption must not exceed {MAX_OUTBOUND_IMAGE_CAPTION_CHARS} characters"
            )
        return

    if msg_type == "interactive":
        if not isinstance(interactive, dict):
            raise InvalidGatewayInputError(
                "interactive message requires interactive object"
            )
        subtype = str(interactive.get("subtype") or "").strip().lower()
        body_text = interactive.get("body_text")
        if not isinstance(body_text, str) or not body_text.strip():
            raise InvalidGatewayInputError("interactive body_text must not be empty")

        if subtype == "buttons":
            buttons = interactive.get("buttons")
            if not isinstance(buttons, list) or not (
                1 <= len(buttons) <= MAX_OUTBOUND_BUTTONS
            ):
                raise InvalidGatewayInputError(
                    f"buttons must contain between 1 and {MAX_OUTBOUND_BUTTONS} items"
                )
            for idx, btn in enumerate(buttons):
                if not isinstance(btn, dict):
                    raise InvalidGatewayInputError(f"buttons[{idx}] must be an object")
                btn_id = btn.get("id")
                btn_title = btn.get("title")
                if (
                    not isinstance(btn_id, str)
                    or not btn_id.strip()
                    or len(btn_id) > 256
                ):
                    raise InvalidGatewayInputError(
                        f"buttons[{idx}].id must be 1..256 chars"
                    )
                if (
                    not isinstance(btn_title, str)
                    or not btn_title.strip()
                    or len(btn_title) > 20
                ):
                    raise InvalidGatewayInputError(
                        f"buttons[{idx}].title must be 1..20 chars"
                    )
            return

        if subtype == "list":
            list_button_text = interactive.get("list_button_text")
            if (
                not isinstance(list_button_text, str)
                or not list_button_text.strip()
                or len(list_button_text) > 20
            ):
                raise InvalidGatewayInputError("list_button_text must be 1..20 chars")
            list_items = interactive.get("list_items")
            if not isinstance(list_items, list) or not (
                1 <= len(list_items) <= MAX_OUTBOUND_LIST_ITEMS
            ):
                raise InvalidGatewayInputError(
                    f"list_items must contain between 1 and "
                    f"{MAX_OUTBOUND_LIST_ITEMS} items"
                )
            for idx, item in enumerate(list_items):
                if not isinstance(item, dict):
                    raise InvalidGatewayInputError(
                        f"list_items[{idx}] must be an object"
                    )
                item_id = item.get("id")
                item_title = item.get("title")
                if (
                    not isinstance(item_id, str)
                    or not item_id.strip()
                    or len(item_id) > 200
                ):
                    raise InvalidGatewayInputError(
                        f"list_items[{idx}].id must be 1..200 chars"
                    )
                if (
                    not isinstance(item_title, str)
                    or not item_title.strip()
                    or len(item_title) > 24
                ):
                    raise InvalidGatewayInputError(
                        f"list_items[{idx}].title must be 1..24 chars"
                    )
            return

        if subtype == "cta_url":
            cta_display_text = interactive.get("cta_display_text")
            if (
                not isinstance(cta_display_text, str)
                or not cta_display_text.strip()
                or len(cta_display_text) > 20
            ):
                raise InvalidGatewayInputError("cta_display_text must be 1..20 chars")
            cta_url = interactive.get("cta_url")
            if not isinstance(cta_url, str) or not cta_url.strip().startswith(
                "https://"
            ):
                raise InvalidGatewayInputError("cta_url must be a valid https:// URL")
            return

        if subtype == "flow_form":
            flow_id = interactive.get("flow_id")
            flow_cta = interactive.get("flow_cta")
            if not isinstance(flow_id, str) or not flow_id.strip():
                raise InvalidGatewayInputError("flow_form requires non-empty flow_id")
            if not isinstance(flow_cta, str) or not flow_cta.strip():
                raise InvalidGatewayInputError("flow_form requires non-empty flow_cta")
            return

        raise InvalidGatewayInputError(f"Unsupported interactive subtype: {subtype!r}")

    raise InvalidGatewayInputError(f"Unsupported message_type: {message_type!r}")


def evaluate_reachability(
    *,
    is_blocked: bool,
    access_mode: str,
    is_allowlisted: bool,
    last_inbound_at: datetime | None,
    now: datetime,
) -> tuple[bool, str, datetime | None]:
    """Evaluate reachability in strict D-024 priority order.

    Returns (reachable, reason, window_expires_at).
    """
    window_expires_at = (
        last_inbound_at + timedelta(hours=WHATSAPP_WINDOW_HOURS)
        if last_inbound_at is not None
        else None
    )
    if is_blocked:
        return False, "Blocked", window_expires_at
    if access_mode == "approved_only" and not is_allowlisted:
        return False, "Disallowed", window_expires_at
    if window_expires_at is None or now >= window_expires_at:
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
    updated_iso = _format_utc_iso(updated_at)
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
