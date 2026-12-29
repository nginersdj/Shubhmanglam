"""Credit balance check FlowNode."""

from __future__ import annotations

from conversation_brain.domain.flows.engine import HandlerFlowNode


class BalanceCheckNode(HandlerFlowNode):
    """Handles credit balance and history queries."""

    def __init__(self) -> None:
        super().__init__(
            name="balance_check",
            label="Credit Balance Check",
        )
