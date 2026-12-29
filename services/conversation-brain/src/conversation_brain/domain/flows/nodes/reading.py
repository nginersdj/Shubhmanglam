"""Reading, follow-up & entitlement FlowNode."""

from __future__ import annotations

from conversation_brain.domain.flows.engine import HandlerFlowNode


class ReadingNode(HandlerFlowNode):
    """Handles post-overview follow-ups, entitlement, paywall & reading trigger."""

    def __init__(self) -> None:
        super().__init__(
            name="reading",
            label="Follow-Up, Entitlement & Reading",
        )
