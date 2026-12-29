"""Context compaction FlowNode."""

from __future__ import annotations

from conversation_brain.domain.flows.engine import HandlerFlowNode


class CompactionNode(HandlerFlowNode):
    """Triggers rolling context compaction at threshold."""

    def __init__(self) -> None:
        super().__init__(
            name="compaction",
            label="Context Compaction (60%)",
        )
