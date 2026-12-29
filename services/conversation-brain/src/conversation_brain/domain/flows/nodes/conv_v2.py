"""Conversational v2 routing FlowNode."""

from __future__ import annotations

from conversation_brain.domain.flows.engine import HandlerFlowNode


class ConvV2Node(HandlerFlowNode):
    """Attempts pre-overview conv_v2 turn with automatic legacy fallback."""

    def __init__(self) -> None:
        super().__init__(
            name="conv_v2",
            label="Conv v2 Flow (with Legacy Fallback)",
        )
