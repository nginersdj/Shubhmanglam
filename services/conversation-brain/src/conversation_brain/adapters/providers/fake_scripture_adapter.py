"""Deterministic fake ScriptureKnowledgePort for unit/integration tests."""

from __future__ import annotations

from typing import Any

from conversation_brain.ports.providers import ScriptureEnrichment


class FakeScriptureAdapter:
    """Records enrich_remedies calls and returns configured enrichment or error."""

    def __init__(
        self,
        *,
        default_result: ScriptureEnrichment | None = None,
        fail_with: Exception | None = None,
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self.default_result = (
            default_result
            if default_result is not None
            else ScriptureEnrichment(
                remedies=("Light a diya on Thursday morning",),
                scripture_notes=("Brihat Parashara Hora Shastra",),
                raw_json={
                    "remedies": ["Light a diya on Thursday morning"],
                    "scripture_notes": ["Brihat Parashara Hora Shastra"],
                },
            )
        )
        self.fail_with = fail_with

    async def enrich_remedies(
        self,
        *,
        topic: str,
        chart_summary: str,
        language: str,
        constraints: list[str] | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> ScriptureEnrichment | None:
        self.calls.append(
            {
                "topic": topic,
                "chart_summary": chart_summary,
                "language": language,
                "constraints": list(constraints) if constraints else [],
                "trace_id": trace_id,
                "turn_id": turn_id,
            }
        )
        if self.fail_with is not None:
            raise self.fail_with
        return self.default_result
