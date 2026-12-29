"""Priority gates FlowNode (abuse, opt-out, reply-mode, consent)."""

from __future__ import annotations

from conversation_brain.domain.flows.engine import HandlerFlowNode


class PriorityGatesNode(HandlerFlowNode):
    """Evaluates crisis, abuse, opt-out, reply-mode, and consent gates."""

    def __init__(self) -> None:
        super().__init__(
            name="priority_gates",
            label="Priority Gates (Safety, Opt-Out, Consent)",
        )
