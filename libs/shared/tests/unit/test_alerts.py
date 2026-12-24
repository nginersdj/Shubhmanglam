"""Unit tests for shared.alerts (Case shared#6)."""

from __future__ import annotations

import io
import json
from typing import Any

import httpx
from shared.alerts import (
    AlertPayload,
    StdoutJsonAlertSink,
    WebhookAlertSink,
    build_alert_sink,
)


def _sample_alert() -> AlertPayload:
    return AlertPayload(
        service="orders-payments",
        severity="critical",
        category="duplicate_utr_cross_user",
        message="UTR submitted by another user",
        context={"user_id": "usr_019", "order_id": "ord_019"},
    )


async def test_shared_6_stdout_json_alert_sink() -> None:
    """shared#6: StdoutJsonAlertSink writes valid JSON with required alert fields."""
    buf = io.StringIO()
    sink = StdoutJsonAlertSink(stream=buf)
    alert = _sample_alert()

    await sink.emit(alert)

    lines = [line for line in buf.getvalue().splitlines() if line.strip()]
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["service"] == "orders-payments"
    assert parsed["severity"] == "critical"
    assert parsed["category"] == "duplicate_utr_cross_user"
    assert parsed["message"] == "UTR submitted by another user"
    assert parsed["context"] == {"user_id": "usr_019", "order_id": "ord_019"}


async def test_shared_6_webhook_alert_sink_posts_and_swallows_errors() -> None:
    """shared#6: WebhookAlertSink POSTs JSON payload and swallows network errors."""
    captured: list[dict[str, Any]] = []

    def ok_handler(request: httpx.Request) -> httpx.Response:
        captured.append(
            {
                "method": request.method,
                "url": str(request.url),
                "body": json.loads(request.content.decode("utf-8")),
            }
        )
        return httpx.Response(200, json={"ok": True})

    alert = _sample_alert()
    async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as client:
        sink = WebhookAlertSink("https://alerts.example.test/hook", client=client)
        await sink.emit(alert)

    assert len(captured) == 1
    assert captured[0]["method"] == "POST"
    assert captured[0]["url"] == "https://alerts.example.test/hook"
    assert captured[0]["body"] == {
        "service": "orders-payments",
        "severity": "critical",
        "category": "duplicate_utr_cross_user",
        "message": "UTR submitted by another user",
        "context": {"user_id": "usr_019", "order_id": "ord_019"},
    }

    def fail_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail_handler)) as client:
        failing_sink = WebhookAlertSink(
            "https://alerts.example.test/hook",
            client=client,
        )
        # Must not raise on network error
        await failing_sink.emit(alert)


async def test_shared_6_empty_webhook_url_disables_webhook_keeps_stdout() -> None:
    """shared#6: Empty ALERT_WEBHOOK_URL disables webhook and keeps stdout active."""
    called = False

    def unexpected_handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200)

    buf = io.StringIO()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(unexpected_handler)
    ) as client:
        sink = build_alert_sink(webhook_url="", stream=buf, client=client)
        await sink.emit(_sample_alert())

    assert called is False
    lines = [line for line in buf.getvalue().splitlines() if line.strip()]
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["service"] == "orders-payments"
    assert parsed["category"] == "duplicate_utr_cross_user"
