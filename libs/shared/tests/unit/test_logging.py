"""Unit tests for shared.logging (Case shared#7)."""

from __future__ import annotations

import io
import json

from shared.logging import (
    bind_log_context,
    configure_logging,
    get_logger,
    get_trace_id,
    get_turn_id,
)


async def test_shared_7_structlog_json_and_contextvar_isolation() -> None:
    """shared#7: Structured JSON log includes service/trace_id/turn_id without leak."""
    buf = io.StringIO()
    configure_logging("conversation-brain", stream=buf)
    logger = get_logger("test")

    with bind_log_context(trace_id="trc_019abc", turn_id="trn_019def"):
        assert get_trace_id() == "trc_019abc"
        assert get_turn_id() == "trn_019def"
        logger.info("turn_processed", status="Success")

    assert get_trace_id() is None
    assert get_turn_id() is None
    logger.info("after_context_exit")

    lines = [line for line in buf.getvalue().splitlines() if line.strip()]
    assert len(lines) == 2

    inside = json.loads(lines[0])
    assert inside["service"] == "conversation-brain"
    assert inside["trace_id"] == "trc_019abc"
    assert inside["turn_id"] == "trn_019def"
    assert inside["event"] == "turn_processed"

    outside = json.loads(lines[1])
    assert outside["service"] == "conversation-brain"
    assert outside["event"] == "after_context_exit"
    assert outside.get("trace_id") is None
    assert outside.get("turn_id") is None
