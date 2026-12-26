"""V1 ScriptureKnowledgePort adapter backed by LlmClient."""

from __future__ import annotations

from typing import Any

from shared.logging import get_logger

from conversation_brain.ports.clients import LlmClient
from conversation_brain.ports.providers import ScriptureEnrichment

logger = get_logger("conversation_brain.adapters.providers.llm_scripture")

_SCRIPTURE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "remedies": {"type": "array", "items": {"type": "string"}},
        "scripture_notes": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["remedies", "scripture_notes"],
}


class LlmScriptureAdapter:
    """Calls LlmClient(task_type='scripture_remedy_enrichment') for remedies."""

    def __init__(self, llm_client: LlmClient) -> None:
        self._llm_client = llm_client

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
        constraint_text = ", ".join(constraints) if constraints else "none"
        instructions = (
            f"Provide gentle, traditional Vedic remedies and scripture notes in "
            f"{language} grounded in classical Jyotish texts. Constraints: "
            f"{constraint_text}. Return JSON with remedies and scripture_notes."
        )
        inputs = [
            {
                "role": "user",
                "content": f"Topic: {topic}\nChart summary: {chart_summary}",
            }
        ]
        try:
            response = await self._llm_client.generate(
                task_type="scripture_remedy_enrichment",
                instructions=instructions,
                inputs=inputs,
                expected_output_format="structured_json",
                output_schema=_SCRIPTURE_SCHEMA,
                trace_id=trace_id,
                turn_id=turn_id,
            )
        except Exception as exc:
            logger.warning(
                "scripture_enrichment_failed",
                trace_id=trace_id,
                turn_id=turn_id,
                error_type=type(exc).__name__,
            )
            return None

        raw_json = response.get("result_json")
        if not isinstance(raw_json, dict):
            raw_json = response.get("structured_output")
        if not isinstance(raw_json, dict):
            return None

        remedies_raw = raw_json.get("remedies")
        notes_raw = raw_json.get("scripture_notes")
        remedies = (
            tuple(str(r) for r in remedies_raw if r)
            if isinstance(remedies_raw, list)
            else ()
        )
        notes = (
            tuple(str(n) for n in notes_raw if n) if isinstance(notes_raw, list) else ()
        )
        return ScriptureEnrichment(
            remedies=remedies,
            scripture_notes=notes,
            raw_json=raw_json,
        )
