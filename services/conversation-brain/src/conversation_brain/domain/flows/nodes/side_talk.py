"""Legacy side-talk & Mind Pass FlowNode."""

from __future__ import annotations

from conversation_brain.domain.flows.engine import HandlerFlowNode


class SideTalkNode(HandlerFlowNode):
    """Handles legacy side-talk, small-talk companion chat, and Mind Pass."""

    def __init__(self) -> None:
        super().__init__(
            name="side_talk",
            label="Side-Talk & Mind Pass",
        )
