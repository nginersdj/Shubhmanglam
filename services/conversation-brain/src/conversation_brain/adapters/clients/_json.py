"""Shared safe JSON response parser for conversation-brain HTTP clients."""

from __future__ import annotations

from typing import Any

import httpx


def safe_json(response: httpx.Response) -> dict[str, Any]:
    """Parse a JSON object body, returning an empty dict on invalid/non-object JSON."""
    try:
        parsed = response.json()
        return parsed if isinstance(parsed, dict) else {}
    except ValueError:
        return {}
