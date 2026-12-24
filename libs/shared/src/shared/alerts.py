"""Pluggable operational alert sink (stdout JSON + optional webhook)."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from typing import Any, Protocol, TextIO

import httpx
from pydantic import BaseModel, ConfigDict, Field

from shared.logging import get_logger


class AlertPayload(BaseModel):
    """Structured operational alert payload per contracts/events.md §6."""

    model_config = ConfigDict(extra="ignore")

    service: str
    severity: str
    category: str
    message: str
    context: dict[str, Any] = Field(default_factory=dict)


class AlertSink(Protocol):
    """Pluggable operational alert sink protocol."""

    async def emit(self, alert: AlertPayload) -> None: ...


class StdoutJsonAlertSink:
    """Writes structured JSON alerts synchronously to stdout (or injected stream)."""

    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream

    async def emit(self, alert: AlertPayload) -> None:
        target = self._stream if self._stream is not None else sys.stdout
        target.write(json.dumps(alert.model_dump(mode="json")) + "\n")
        target.flush()


class WebhookAlertSink:
    """Best-effort HTTP POST alert sink; swallows network and HTTP errors."""

    def __init__(
        self,
        webhook_url: str,
        *,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 5.0,
    ) -> None:
        self._webhook_url = webhook_url
        self._client = client
        self._timeout_seconds = timeout_seconds

    async def emit(self, alert: AlertPayload) -> None:
        payload = alert.model_dump(mode="json")
        try:
            if self._client is not None:
                response = await self._client.post(
                    self._webhook_url,
                    json=payload,
                    timeout=self._timeout_seconds,
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                    response = await client.post(self._webhook_url, json=payload)
            if response.is_error:
                get_logger("shared.alerts").warning(
                    "alert_webhook_delivery_failed",
                    category=alert.category,
                    status_code=response.status_code,
                )
        except httpx.HTTPError as exc:
            get_logger("shared.alerts").warning(
                "alert_webhook_delivery_failed",
                category=alert.category,
                error_type=type(exc).__name__,
            )


class CompositeAlertSink:
    """Fans out alerts to multiple AlertSink instances."""

    def __init__(self, sinks: Sequence[AlertSink]) -> None:
        self.sinks: tuple[AlertSink, ...] = tuple(sinks)

    async def emit(self, alert: AlertPayload) -> None:
        for sink in self.sinks:
            await sink.emit(alert)


def build_alert_sink(
    webhook_url: str | None = None,
    *,
    stream: TextIO | None = None,
    client: httpx.AsyncClient | None = None,
) -> AlertSink:
    """Create default AlertSink (always stdout; webhook enabled iff URL non-empty)."""
    resolved_url = (
        os.environ.get("ALERT_WEBHOOK_URL", "") if webhook_url is None else webhook_url
    ).strip()
    stdout_sink = StdoutJsonAlertSink(stream=stream)
    if not resolved_url:
        return stdout_sink
    return CompositeAlertSink(
        [stdout_sink, WebhookAlertSink(resolved_url, client=client)]
    )
