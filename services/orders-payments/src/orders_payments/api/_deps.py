"""Shared FastAPI dependencies and trace-ID helpers for orders-payments routers."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, Request
from shared.ids import generate_id

from orders_payments.bootstrap import OrdersContainer


def get_container(request: Request) -> OrdersContainer:
    container: OrdersContainer = request.app.state.container
    return container


ContainerDep = Annotated[OrdersContainer, Depends(get_container)]
TraceIdHeader = Annotated[str | None, Header(alias="X-Trace-Id")]
TurnIdHeader = Annotated[str | None, Header(alias="X-Turn-Id")]


def resolve_trace_id(x_trace_id: str | None) -> str:
    if x_trace_id and x_trace_id.strip():
        return x_trace_id.strip()
    return generate_id("trc_")
