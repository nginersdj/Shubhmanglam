"""Transport-neutral HTTP and signal envelopes and shared value objects."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, StrictInt


class ErrorDetail(BaseModel):
    """Structured error payload inside ApiResponse."""

    model_config = ConfigDict(extra="ignore")

    code: str
    message: str
    details: dict[str, Any] | None = None


class ApiResponse[T](BaseModel):
    """Uniform JSON response envelope across all v1 services."""

    model_config = ConfigDict(extra="ignore")

    schema_version: str = "1.0"
    status: str = "Success"
    data: T | None = None
    error: ErrorDetail | None = None
    trace_id: str


class Money(BaseModel):
    """Structured integer minor-unit money value object."""

    model_config = ConfigDict(extra="ignore")

    amount_minor: StrictInt
    currency: str = "INR"


class PaginationCursor(BaseModel):
    """Cursor-based pagination metadata."""

    model_config = ConfigDict(extra="ignore")

    limit: int
    cursor: str | None = None
    next_cursor: str | None = None
    has_more: bool = False


class SignalEnvelope[T](BaseModel):
    """Transport-neutral cross-service event/signal envelope."""

    model_config = ConfigDict(extra="ignore")

    schema_version: str = "1.0"
    event_id: str
    event_type: str
    occurred_at: datetime
    trace_id: str
    turn_id: str | None = None
    payload: T
