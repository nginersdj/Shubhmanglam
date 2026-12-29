"""Declarative FlowNode engine, NodeTrace, FlowRunner & Mermaid export."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from shared.logging import get_logger

logger = get_logger("conversation_brain.domain.flows.engine")


class NodeOutcome(StrEnum):
    """Execution outcome of a single FlowNode."""

    CONTINUE = "continue"
    HANDLED = "handled"
    SKIP = "skip"


@dataclass(frozen=True)
class NodeResult:
    """Result returned by a FlowNode run."""

    outcome: NodeOutcome = NodeOutcome.CONTINUE
    detail: str | None = None


@dataclass(frozen=True)
class NodeTraceEntry:
    """Execution record for a single node in a turn's NodeTrace."""

    node: str
    outcome: NodeOutcome
    elapsed_ms: float
    detail: str | None = None


@dataclass(frozen=True)
class NodeTrace:
    """Ordered execution trace across all FlowNodes for one turn."""

    turn_id: str
    user_id: str
    trace_id: str | None
    entries: tuple[NodeTraceEntry, ...]

    def to_log_dict(self) -> dict[str, Any]:
        return {
            "turn_id": self.turn_id,
            "user_id": self.user_id,
            "trace_id": self.trace_id,
            "nodes": [
                {
                    "node": e.node,
                    "outcome": e.outcome.value,
                    "elapsed_ms": round(e.elapsed_ms, 3),
                    **({"detail": e.detail} if e.detail else {}),
                }
                for e in self.entries
            ],
        }


@dataclass
class TurnContext:
    """Mutable per-turn context passed through FlowRunner."""

    turn_id: str
    user_id: str
    trace_id: str | None = None
    data: dict[str, Any] = field(default_factory=dict)
    handlers: dict[str, Callable[[TurnContext], Awaitable[NodeResult]]] = field(
        default_factory=dict
    )


class FlowNode(Protocol):
    """Protocol implemented by every single-responsibility FlowNode."""

    @property
    def name(self) -> str: ...

    async def run(self, ctx: TurnContext) -> NodeResult: ...


@dataclass(frozen=True)
class HandlerFlowNode:
    """Declarative FlowNode that delegates execution to ctx.handlers[name]."""

    name: str
    label: str = ""

    async def run(self, ctx: TurnContext) -> NodeResult:
        handler = ctx.handlers.get(self.name)
        if handler is None:
            return NodeResult(outcome=NodeOutcome.SKIP, detail="no_handler")
        return await handler(ctx)


class FlowRunner:
    """Executes an ordered sequence of FlowNodes, stopping on first HANDLED."""

    def __init__(self, nodes: Sequence[FlowNode]) -> None:
        self._nodes: tuple[FlowNode, ...] = tuple(nodes)

    @property
    def nodes(self) -> tuple[FlowNode, ...]:
        return self._nodes

    async def run(self, ctx: TurnContext) -> NodeTrace:
        entries: list[NodeTraceEntry] = []
        stopped = False

        for node in self._nodes:
            if stopped:
                entries.append(
                    NodeTraceEntry(
                        node=node.name,
                        outcome=NodeOutcome.SKIP,
                        elapsed_ms=0.0,
                    )
                )
                continue

            start = time.perf_counter()
            result = await node.run(ctx)
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            entries.append(
                NodeTraceEntry(
                    node=node.name,
                    outcome=result.outcome,
                    elapsed_ms=elapsed_ms,
                    detail=result.detail,
                )
            )
            if result.outcome == NodeOutcome.HANDLED:
                stopped = True

        trace = NodeTrace(
            turn_id=ctx.turn_id,
            user_id=ctx.user_id,
            trace_id=ctx.trace_id,
            entries=tuple(entries),
        )
        logger.info("turn_node_trace", **trace.to_log_dict())
        return trace


def export_mermaid(nodes: Sequence[FlowNode]) -> str:
    """Render an ordered sequence of FlowNodes as a Mermaid flowchart."""
    lines = ["flowchart TD"]
    for idx, node in enumerate(nodes):
        node_id = f"n{idx}_{node.name}"
        raw_label = getattr(node, "label", "") or node.name
        safe_label = str(raw_label).replace('"', "'")
        lines.append(f'    {node_id}["{safe_label}"]')
    for idx in range(len(nodes) - 1):
        src_id = f"n{idx}_{nodes[idx].name}"
        dst_id = f"n{idx + 1}_{nodes[idx + 1].name}"
        lines.append(f"    {src_id} --> {dst_id}")
    return "\n".join(lines)
