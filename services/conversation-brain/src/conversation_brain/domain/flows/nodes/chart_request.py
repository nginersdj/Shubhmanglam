"""Chart image request FlowNode."""

from __future__ import annotations

from conversation_brain.domain.flows.engine import HandlerFlowNode


class ChartRequestNode(HandlerFlowNode):
    """Handles Kundli chart image reuse and regeneration requests."""

    def __init__(self) -> None:
        super().__init__(
            name="chart_request",
            label="Chart Image Request / Reuse",
        )
