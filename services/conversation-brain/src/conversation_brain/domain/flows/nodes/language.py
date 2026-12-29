"""Language detection & lock FlowNode."""

from __future__ import annotations

from conversation_brain.domain.flows.engine import HandlerFlowNode


class LanguageNode(HandlerFlowNode):
    """Handles explicit language lock and 2-turn non-Hinglish switch button."""

    def __init__(self) -> None:
        super().__init__(
            name="language",
            label="Language Lock & Auto-Switch",
        )
