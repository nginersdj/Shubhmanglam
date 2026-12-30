"""Opt-in Goal-Guided Responder routing FlowNode."""

from __future__ import annotations

from conversation_brain.domain.flows.engine import HandlerFlowNode


class GoalGuidedNode(HandlerFlowNode):
    """Attempts opt-in goal_guided turn with deterministic FlowNode fallback."""

    def __init__(self) -> None:
        super().__init__(
            name="goal_guided",
            label="Goal-Guided Responder (opt-in)",
        )
