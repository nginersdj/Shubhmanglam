"""Public Razorpay webhook endpoint (/v1/webhooks/razorpay)."""

from __future__ import annotations

import time
from typing import Annotated

from fastapi import APIRouter, Header, Request
from shared.errors import DomainError
from shared.logging import bind_log_context, get_logger

from orders_payments.api._deps import ContainerDep, TraceIdHeader, resolve_trace_id
from orders_payments.api.schemas import WebhookAcceptedResponse
from orders_payments.application.dto import IngestRazorpayWebhookCommand
from orders_payments.domain.entities import OrdersStatus

webhook_router = APIRouter(prefix="/v1/webhooks", tags=["orders-webhooks"])

RazorpaySignatureHeader = Annotated[str | None, Header(alias="X-Razorpay-Signature")]
RazorpayEventIdHeader = Annotated[str | None, Header(alias="X-Razorpay-Event-Id")]


@webhook_router.post(
    "/razorpay",
    response_model=WebhookAcceptedResponse,
)
async def ingest_razorpay_webhook(
    request: Request,
    container: ContainerDep,
    x_razorpay_signature: RazorpaySignatureHeader = None,
    x_razorpay_event_id: RazorpayEventIdHeader = None,
    x_trace_id: TraceIdHeader = None,
) -> WebhookAcceptedResponse:
    trace_id = resolve_trace_id(x_trace_id)
    start = time.perf_counter()
    status = OrdersStatus.SUCCESS.value

    with bind_log_context(trace_id=trace_id):
        try:
            raw_body = await request.body()
            result = await container.ingest_razorpay_webhook.execute(
                IngestRazorpayWebhookCommand(
                    raw_body=raw_body,
                    signature=x_razorpay_signature,
                    provider_event_id=x_razorpay_event_id,
                    trace_id=trace_id,
                )
            )
            return WebhookAcceptedResponse(accepted=result.accepted)
        except DomainError as exc:
            status = exc.domain_status
            raise
        finally:
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            get_logger("orders_payments.api").info(
                "orders_webhook_completed",
                service="orders-payments",
                endpoint="/v1/webhooks/razorpay",
                trace_id=trace_id,
                provider_event_id=x_razorpay_event_id,
                latency_ms=latency_ms,
                status=status,
            )
