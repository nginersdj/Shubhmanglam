"""Repeat cached reading FlowNode."""

from __future__ import annotations

from conversation_brain.domain.flows.engine import HandlerFlowNode


class RepeatReadingNode(HandlerFlowNode):
    """Resends cached last reading text (0 credits)."""

    def __init__(self) -> None:
        super().__init__(
            name="repeat_reading",
            label="Repeat Last Reading (Cached)",
        )
