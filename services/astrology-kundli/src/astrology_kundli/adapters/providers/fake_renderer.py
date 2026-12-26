"""Lightweight fake ChartImageRenderer for tests."""

from __future__ import annotations

from astrology_kundli.domain.entities import KundliSnapshotRecord

# Minimal valid 1x1 PNG bytes for fake rendering.
_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


class FakeChartImageRenderer:
    """Test double for ChartImageRenderer with call tracking."""

    def __init__(self, *, png_bytes: bytes = _MINIMAL_PNG) -> None:
        self._png_bytes = png_bytes
        self.call_count: int = 0
        self.calls: list[tuple[KundliSnapshotRecord, str | None]] = []

    def reset(self) -> None:
        self.call_count = 0
        self.calls.clear()

    def render_north_indian_png(
        self,
        kundli: KundliSnapshotRecord,
        display_birth_label: str | None = None,
    ) -> bytes:
        self.call_count += 1
        self.calls.append((kundli, display_birth_label))
        return self._png_bytes
