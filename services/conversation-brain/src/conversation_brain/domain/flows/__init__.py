"""Pure flow orchestration helpers for conversation-brain."""

from conversation_brain.domain.flows.engine import (
    FlowNode,
    FlowRunner,
    HandlerFlowNode,
    NodeOutcome,
    NodeResult,
    NodeTrace,
    NodeTraceEntry,
    TurnContext,
    export_mermaid,
)
from conversation_brain.domain.flows.graph_default import build_default_flow
from conversation_brain.domain.flows.transitions import (
    ALLOWED_STAGE_TRANSITIONS,
    InvalidStageTransitionError,
    StageTransitionGuard,
)

__all__ = [
    "ALLOWED_STAGE_TRANSITIONS",
    "FlowNode",
    "FlowRunner",
    "HandlerFlowNode",
    "InvalidStageTransitionError",
    "NodeOutcome",
    "NodeResult",
    "NodeTrace",
    "NodeTraceEntry",
    "StageTransitionGuard",
    "TurnContext",
    "build_default_flow",
    "export_mermaid",
]
