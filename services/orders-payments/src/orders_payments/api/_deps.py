"""Shared FastAPI dependencies, tracing, and auth helpers for orders-payments."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header, Request
from pydantic import StringConstraints
from shared.auth import verify_admin_api_key
from shared.errors import DomainError
from shared.ids import generate_id
from shared.logging import bind_log_context, get_logger

from orders_payments.bootstrap import OrdersContainer
from orders_payments.domain.approval_token import verify_approval_token
from orders_payments.domain.entities import OrdersStatus


def get_container(request: Request) -> OrdersContainer:
    container: OrdersContainer = request.app.state.container
    return container


ContainerDep = Annotated[OrdersContainer, Depends(get_container)]
AdminOperatorDep = Annotated[str, Depends(verify_admin_api_key)]
TraceIdHeader = Annotated[str | None, Header(alias="X-Trace-Id")]
TurnIdHeader = Annotated[str | None, Header(alias="X-Turn-Id")]
IdempotencyKeyHeader = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
    Header(alias="X-Idempotency-Key"),
]


def resolve_trace_id(x_trace_id: str | None) -> str:
    if x_trace_id and x_trace_id.strip():
        return x_trace_id.strip()
    return generate_id("trc_")


@dataclass(slots=True)
class TraceContext:
    trace_id: str
    hold_id: str | None = None
    order_id: str | None = None
    claim_id: str | None = None


@contextmanager
def traced_request(
    *,
    endpoint: str,
    x_trace_id: str | None,
    x_turn_id: str | None = None,
    user_id: str | None = None,
    hold_id: str | None = None,
    order_id: str | None = None,
    claim_id: str | None = None,
) -> Iterator[TraceContext]:
    trace_id = resolve_trace_id(x_trace_id)
    ctx = TraceContext(
        trace_id=trace_id,
        hold_id=hold_id,
        order_id=order_id,
        claim_id=claim_id,
    )
    start = time.perf_counter()
    status = OrdersStatus.SUCCESS.value
    with bind_log_context(
        trace_id=trace_id,
        turn_id=x_turn_id,
        user_id=user_id,
    ):
        try:
            yield ctx
        except DomainError as exc:
            status = exc.domain_status
            raise
        finally:
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            log_fields: dict[str, object] = {
                "service": "orders-payments",
                "endpoint": endpoint,
                "trace_id": trace_id,
                "turn_id": x_turn_id,
                "latency_ms": latency_ms,
                "status": status,
            }
            if user_id is not None:
                log_fields["user_id"] = user_id
            if ctx.hold_id is not None:
                log_fields["hold_id"] = ctx.hold_id
            if ctx.order_id is not None:
                log_fields["order_id"] = ctx.order_id
            if ctx.claim_id is not None:
                log_fields["claim_id"] = ctx.claim_id
            get_logger("orders_payments.api").info(
                "orders_request_completed",
                **log_fields,
            )


async def resolve_claim_decision_operator(
    *,
    claim_id: str,
    action: str,
    token: str | None,
    x_admin_api_key: str | None,
    x_operator_id: str | None,
    container: OrdersContainer,
) -> str:
    """Authenticate claim approve/reject via 72h signed token OR admin headers."""
    if token is not None:
        verify_approval_token(
            token=token,
            expected_claim_id=claim_id,
            expected_action=action,
            secret=container.settings.approval_token_secret,
            now=datetime.now(UTC),
        )
        return "signed_link_operator"
    return await verify_admin_api_key(
        x_admin_api_key=x_admin_api_key,
        x_operator_id=x_operator_id,
    )
