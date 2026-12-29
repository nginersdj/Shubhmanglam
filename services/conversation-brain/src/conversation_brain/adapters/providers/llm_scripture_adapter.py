"""V1 ScriptureKnowledgePort adapter backed by LlmClient."""

from __future__ import annotations

from shared.logging import get_logger

from conversation_brain.domain.prompts import PromptKey, render_prompt
from conversation_brain.ports.clients import LlmClient
from conversation_brain.ports.providers import ScriptureEnrichment

logger = get_logger("conversation_brain.adapters.providers.llm_scripture")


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
        prompt = render_prompt(
            PromptKey.SCRIPTURE_REMEDY,
            language=language,
            constraints=constraint_text,
        )
        logger.info(
            "llm_prompt_invoked",
            **prompt.log_fields(),
            trace_id=trace_id,
            turn_id=turn_id,
        )
        inputs = [
            {
                "role": "user",
                "content": f"Topic: {topic}\nChart summary: {chart_summary}",
            }
        ]
        try:
            response = await self._llm_client.generate(
                task_type=prompt.task_type,
                instructions=prompt.instructions,
                inputs=inputs,
                expected_output_format=prompt.expected_output_format,
                output_schema=prompt.output_schema,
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
