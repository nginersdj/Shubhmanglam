"""External / pluggable provider protocols for conversation-brain."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class ScriptureEnrichment:
    """Structured scripture & remedy enrichment returned by ScriptureKnowledgePort."""

    remedies: tuple[str, ...] = ()
    scripture_notes: tuple[str, ...] = ()
    raw_json: dict[str, Any] | None = None


class ScriptureKnowledgePort(Protocol):
    """Port for scripture & remedy enrichment (v1: LlmScriptureAdapter)."""

    async def enrich_remedies(
        self,
        *,
        topic: str,
        chart_summary: str,
        language: str,
        constraints: list[str] | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> ScriptureEnrichment | None: ...
