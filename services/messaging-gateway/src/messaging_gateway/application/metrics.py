"""Process-local metrics counters for messaging-gateway."""

from __future__ import annotations

from threading import Lock

_COUNTER_NAMES = (
    "inbound_received",
    "inbound_deduped",
    "inbound_blocked",
    "inbound_paused",
    "bursts_flushed",
    "stt_succeeded",
    "stt_failed",
    "outbound_accepted",
    "outbound_window_closed",
    "outbound_failed",
    "outbound_uncertain",
)


class GatewayMetrics:
    """Thread-safe in-process counter store exposed by GET /v1/admin/metrics."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._counters: dict[str, int] = dict.fromkeys(_COUNTER_NAMES, 0)

    def inc(self, name: str, delta: int = 1) -> None:
        if name not in self._counters:
            return
        with self._lock:
            self._counters[name] += delta

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counters)
