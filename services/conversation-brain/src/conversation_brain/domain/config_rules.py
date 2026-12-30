"""Pure domain validation rules for runtime config patches."""

from __future__ import annotations

from typing import Any

from conversation_brain.domain.errors import InvalidConfigError

VALID_FLOWS = frozenset({"legacy", "conv_v2", "agent_trial", "goal_guided"})
VALID_TRIAL_MODES = frozenset({"off", "shadow", "live", "lead"})
VALID_REPLY_MODES = frozenset({"voice", "text", "both"})
ZERO_ALLOWED_INT_KEYS = frozenset({"max_free_followups_per_reading"})


def validate_admin_config_patch(
    updates: dict[str, Any],
    defaults: dict[str, Any],
) -> None:
    """Validate a partial runtime config patch against known keys, types, and enums."""
    if not updates:
        raise InvalidConfigError("Config patch payload must not be empty")

    for key, value in updates.items():
        if key not in defaults:
            raise InvalidConfigError(
                f"Unknown config key: {key!r}",
                details={"key": key},
            )
        default_val = defaults[key]
        if isinstance(default_val, bool):
            if not isinstance(value, bool):
                raise InvalidConfigError(
                    f"Config key {key!r} must be a boolean",
                    details={"key": key},
                )
        elif isinstance(default_val, int):
            min_val = 0 if key in ZERO_ALLOWED_INT_KEYS else 1
            if isinstance(value, bool) or not isinstance(value, int) or value < min_val:
                raise InvalidConfigError(
                    f"Config key {key!r} must be an integer >= {min_val}",
                    details={"key": key},
                )
        elif isinstance(default_val, str):
            if not isinstance(value, str) or not value.strip():
                raise InvalidConfigError(
                    f"Config key {key!r} must be a non-empty string",
                    details={"key": key},
                )
            if key == "default_flow" and value not in VALID_FLOWS:
                raise InvalidConfigError(
                    f"Invalid default_flow: {value!r}",
                    details={"key": key, "allowed": sorted(VALID_FLOWS)},
                )
            if key == "agent_trial_mode" and value not in VALID_TRIAL_MODES:
                raise InvalidConfigError(
                    f"Invalid agent_trial_mode: {value!r}",
                    details={"key": key, "allowed": sorted(VALID_TRIAL_MODES)},
                )
            if key == "default_reply_mode" and value not in VALID_REPLY_MODES:
                raise InvalidConfigError(
                    f"Invalid default_reply_mode: {value!r}",
                    details={"key": key, "allowed": sorted(VALID_REPLY_MODES)},
                )
        elif isinstance(default_val, dict):
            if not isinstance(value, dict):
                raise InvalidConfigError(
                    f"Config key {key!r} must be a JSON object",
                    details={"key": key},
                )
            if key == "tester_flow_overrides":
                for grp, flow in value.items():
                    if (
                        not isinstance(grp, str)
                        or not grp.strip()
                        or flow not in VALID_FLOWS
                    ):
                        raise InvalidConfigError(
                            f"Invalid tester_flow_overrides entry for {grp!r}",
                            details={"key": key, "group": grp},
                        )
