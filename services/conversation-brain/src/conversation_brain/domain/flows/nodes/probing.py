"""Pre-reading probing FlowNode (free & paid probing)."""

from __future__ import annotations

from conversation_brain.domain.flows.engine import HandlerFlowNode


class ProbingNode(HandlerFlowNode):
    """Advances durable pre-reading probing (PROBING & PAID_PROBING)."""

    def __init__(self) -> None:
        super().__init__(
            name="probing",
            label="Pre-Reading Probing (Free / Paid)",
        )
