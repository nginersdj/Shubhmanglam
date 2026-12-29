"""Manual UPI UTR side-flow FlowNode."""

from __future__ import annotations

from conversation_brain.domain.flows.engine import HandlerFlowNode


class UtrSideFlowNode(HandlerFlowNode):
    """Handles Manual UPI UTR submission and cancellation."""

    def __init__(self) -> None:
        super().__init__(
            name="utr_side_flow",
            label="Manual UPI UTR Side-Flow",
        )
