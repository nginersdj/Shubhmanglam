"""Precautionary confirmation FlowNode."""

from __future__ import annotations

from conversation_brain.domain.flows.engine import HandlerFlowNode


class PrecautionaryNode(HandlerFlowNode):
    """Handles confirm/cancel replies for paid readings and post-confirm edits."""

    def __init__(self) -> None:
        super().__init__(
            name="precautionary",
            label="Precautionary Confirmation",
        )
