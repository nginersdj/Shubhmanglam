"""Unit tests for shared.envelope (Case shared#2)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError
from shared.envelope import (
    ApiResponse,
    ErrorDetail,
    Money,
    PaginationCursor,
    SignalEnvelope,
)


def test_shared_2_api_response_success_and_error_roundtrip() -> None:
    """shared#2: ApiResponse serializes schema_version, status, data, error, trace."""
    success = ApiResponse[dict[str, str]](
        status="Success",
        data={"hold_id": "hld_01900000-0000-7000-8000-000000000001"},
        trace_id="trc_01900000-0000-7000-8000-000000000002",
    )
    dumped = success.model_dump(mode="json")
    assert dumped == {
        "schema_version": "1.0",
        "status": "Success",
        "data": {"hold_id": "hld_01900000-0000-7000-8000-000000000001"},
        "error": None,
        "trace_id": "trc_01900000-0000-7000-8000-000000000002",
    }

    error_resp = ApiResponse[None](
        status="Insufficient Credits",
        data=None,
        error=ErrorDetail(
            code="INSUFFICIENT_CREDITS",
            message="User balance is below required credits",
            details={"required": 1, "available": 0},
        ),
        trace_id="trc_01900000-0000-7000-8000-000000000003",
    )
    err_json = error_resp.model_dump_json()
    restored = ApiResponse[None].model_validate_json(err_json)
    assert restored.schema_version == "1.0"
    assert restored.status == "Insufficient Credits"
    assert restored.data is None
    assert restored.error is not None
    assert restored.error.code == "INSUFFICIENT_CREDITS"
    assert restored.trace_id == "trc_01900000-0000-7000-8000-000000000003"


def test_shared_2_money_and_pagination_cursor() -> None:
    """shared#2: Money uses integer minor units and rejects non-integer floats."""
    money = Money(amount_minor=9900, currency="INR")
    assert money.model_dump(mode="json") == {"amount_minor": 9900, "currency": "INR"}

    with pytest.raises(ValidationError):
        Money.model_validate({"amount_minor": 99.5, "currency": "INR"})

    cursor = PaginationCursor(
        limit=20,
        cursor="cur_abc",
        next_cursor="cur_def",
        has_more=True,
    )
    assert cursor.model_dump(mode="json") == {
        "limit": 20,
        "cursor": "cur_abc",
        "next_cursor": "cur_def",
        "has_more": True,
    }


def test_shared_2_signal_envelope_and_extra_fields_ignored() -> None:
    """shared#2: SignalEnvelope serializes UTC ISO-8601 and ignores unknown fields."""
    ts = datetime(2026, 12, 24, 10, 0, 0, tzinfo=UTC)
    raw: dict[str, Any] = {
        "event_id": "evt_01900000-0000-7000-8000-000000000010",
        "event_type": "payment.confirmed",
        "occurred_at": ts.isoformat(),
        "trace_id": "trc_01900000-0000-7000-8000-000000000011",
        "turn_id": "trn_01900000-0000-7000-8000-000000000012",
        "payload": {"order_id": "ord_123", "credits_granted": 3},
        "unknown_future_field": "should_be_ignored",
    }
    envelope = SignalEnvelope[dict[str, Any]].model_validate(raw)
    assert envelope.schema_version == "1.0"
    assert envelope.event_id == raw["event_id"]
    assert envelope.event_type == "payment.confirmed"
    assert envelope.occurred_at == ts
    assert envelope.trace_id == raw["trace_id"]
    assert envelope.turn_id == raw["turn_id"]
    assert envelope.payload == {"order_id": "ord_123", "credits_granted": 3}

    dumped = envelope.model_dump(mode="json")
    assert "unknown_future_field" not in dumped
    assert dumped["occurred_at"].endswith("Z") or dumped["occurred_at"].endswith(
        "+00:00"
    )

    resp_with_extra = ApiResponse[dict[str, Any]].model_validate(
        {
            "status": "Success",
            "data": {"ok": True},
            "trace_id": "trc_01900000-0000-7000-8000-000000000099",
            "future_metadata": {"v": 2},
        }
    )
    assert resp_with_extra.status == "Success"
    assert "future_metadata" not in resp_with_extra.model_dump()
