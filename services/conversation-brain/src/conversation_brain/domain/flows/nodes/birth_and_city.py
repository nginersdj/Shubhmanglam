"""Birth collection & city disambiguation FlowNode."""

from __future__ import annotations

from conversation_brain.domain.flows.engine import HandlerFlowNode


class BirthAndCityNode(HandlerFlowNode):
    """Handles birth collection, city disambiguation, edits & family profiles."""

    def __init__(self) -> None:
        super().__init__(
            name="birth_and_city",
            label="Birth Collection & City Disambiguation",
        )
