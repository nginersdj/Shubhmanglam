"""ChartImageRenderer Protocol (D-005)."""

from __future__ import annotations

from typing import Protocol

from astrology_kundli.domain.entities import KundliSnapshotRecord


class ChartImageRenderer(Protocol):
    """Renders a 1080x1350 North Indian parchment Kundli PNG."""

    def render_north_indian_png(
        self,
        kundli: KundliSnapshotRecord,
        display_birth_label: str | None = None,
    ) -> bytes: ...
