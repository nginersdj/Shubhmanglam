"""Declarative default turn routing graph for conversation-brain."""

from __future__ import annotations

from conversation_brain.domain.flows.engine import FlowNode
from conversation_brain.domain.flows.nodes import (
    BalanceCheckNode,
    BirthAndCityNode,
    ChartRequestNode,
    CompactionNode,
    ConvV2Node,
    GoalGuidedNode,
    LanguageNode,
    PrecautionaryNode,
    PriorityGatesNode,
    ProbingNode,
    ReadingNode,
    RepeatReadingNode,
    SideTalkNode,
    UtrSideFlowNode,
)


def build_default_flow() -> list[FlowNode]:
    """Return the ordered FlowNode sequence for default turn routing.

    Single source of truth for both runtime execution (`FlowRunner`) and
    Mermaid diagram export (`export_mermaid`).
    """
    return [
        PriorityGatesNode(),
        LanguageNode(),
        CompactionNode(),
        UtrSideFlowNode(),
        BalanceCheckNode(),
        ConvV2Node(),
        GoalGuidedNode(),
        SideTalkNode(),
        ChartRequestNode(),
        PrecautionaryNode(),
        BirthAndCityNode(),
        RepeatReadingNode(),
        ProbingNode(),
        ReadingNode(),
    ]
