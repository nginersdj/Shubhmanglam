"""Structured JSON logging via structlog with trace_id/turn_id contextvars."""

from __future__ import annotations

import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Any, TextIO, cast

import structlog

_trace_id_var: ContextVar[str | None] = ContextVar("shared_trace_id", default=None)
_turn_id_var: ContextVar[str | None] = ContextVar("shared_turn_id", default=None)
_extra_context_var: ContextVar[dict[str, Any] | None] = ContextVar(
    "shared_extra_log_context",
    default=None,
)
_service_name: str = "unknown"


def _inject_context(
    _logger: Any,
    _method_name: str,
    event_dict: structlog.typing.EventDict,
) -> structlog.typing.EventDict:
    event_dict.setdefault("service", _service_name)
    trace_id = _trace_id_var.get()
    if trace_id is not None:
        event_dict.setdefault("trace_id", trace_id)
    turn_id = _turn_id_var.get()
    if turn_id is not None:
        event_dict.setdefault("turn_id", turn_id)
    extra = _extra_context_var.get()
    if extra:
        for key, value in extra.items():
            event_dict.setdefault(key, value)
    return event_dict


def configure_logging(service_name: str, *, stream: TextIO | None = None) -> None:
    """Configure structlog JSON logging to stdout (or injected stream)."""
    global _service_name
    _service_name = service_name
    output_stream = stream if stream is not None else sys.stdout

    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.add_log_level,
            _inject_context,
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
        logger_factory=structlog.PrintLoggerFactory(file=output_stream),
        cache_logger_on_first_use=False,
    )


def get_logger(name: str | None = None) -> structlog.typing.FilteringBoundLogger:
    """Return a bound structlog logger."""
    logger = structlog.get_logger(name) if name is not None else structlog.get_logger()
    return cast(structlog.typing.FilteringBoundLogger, logger)


@contextmanager
def bind_log_context(
    *,
    trace_id: str | None = None,
    turn_id: str | None = None,
    **extra: Any,
) -> Iterator[None]:
    """Bind trace_id, turn_id, and optional fields for the duration of a context."""
    trace_token: Token[str | None] | None = None
    turn_token: Token[str | None] | None = None
    extra_token: Token[dict[str, Any] | None] | None = None

    if trace_id is not None:
        trace_token = _trace_id_var.set(trace_id)
    if turn_id is not None:
        turn_token = _turn_id_var.set(turn_id)
    if extra:
        merged = dict(_extra_context_var.get() or {})
        merged.update(extra)
        extra_token = _extra_context_var.set(merged)

    try:
        yield
    finally:
        if extra_token is not None:
            _extra_context_var.reset(extra_token)
        if turn_token is not None:
            _turn_id_var.reset(turn_token)
        if trace_token is not None:
            _trace_id_var.reset(trace_token)


def get_trace_id() -> str | None:
    """Return currently bound trace_id from contextvars, if any."""
    return _trace_id_var.get()


def get_turn_id() -> str | None:
    """Return currently bound turn_id from contextvars, if any."""
    return _turn_id_var.get()
