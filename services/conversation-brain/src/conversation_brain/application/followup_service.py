"""FollowUpService: in-context follow-up classification & 0-credit answers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from shared.alerts import AlertSink
from shared.config_store import RuntimeConfigStore
from shared.logging import get_logger

from conversation_brain.domain.copy import MessageKey, render_reply
from conversation_brain.domain.reading_rules import (
    build_followup_chat_prompt,
    build_followup_classifier_prompt,
)
from conversation_brain.ports.clients import LlmClient

logger = get_logger("conversation_brain.application.followup_service")


def _extract_llm_text(response: dict[str, Any]) -> str:
    val = response.get("result_text")
    if val is None:
        val = response.get("text")
    return str(val or "").strip()


def _extract_llm_json(response: dict[str, Any]) -> dict[str, Any] | None:
    val = response.get("result_json")
    if not isinstance(val, dict):
        val = response.get("structured_output")
    return val if isinstance(val, dict) else None


@dataclass(frozen=True)
class FollowUpClassification:
    """Result of classifying whether a turn is an in-context follow-up."""

    is_in_context_followup: bool
    detected_topic: str | None = None


class FollowUpService:
    """Handles in-context follow-up classification and 0-credit answers."""

    def __init__(
        self,
        *,
        llm_client: LlmClient | None,
        alert_sink: AlertSink,
        config_store: RuntimeConfigStore,
    ) -> None:
        self._llm_client = llm_client
        self._alert_sink = alert_sink
        self._config_store = config_store

    @property
    def has_llm(self) -> bool:
        return self._llm_client is not None

    def is_under_cap(
        self,
        chart_context: dict[str, Any],
        *,
        max_free_followups: int,
    ) -> bool:
        used = int(chart_context.get("free_followups_used") or 0)
        return max_free_followups == 0 or used < max_free_followups

    async def classify(
        self,
        *,
        text: str,
        chart_context: dict[str, Any],
        trace_id: str,
        turn_id: str,
    ) -> FollowUpClassification:
        """Classify whether text is a free follow-up on the active reading."""
        if self._llm_client is None:
            return FollowUpClassification(is_in_context_followup=False)
        prompt, inputs = build_followup_classifier_prompt(
            question=text,
            chart_context=chart_context,
        )
        logger.info(
            "llm_prompt_invoked",
            **prompt.log_fields(),
            trace_id=trace_id,
            turn_id=turn_id,
        )
        try:
            resp = await self._llm_client.generate(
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
                "followup_classify_failed",
                error_type=type(exc).__name__,
                trace_id=trace_id,
                turn_id=turn_id,
            )
            return FollowUpClassification(is_in_context_followup=False)
        parsed = _extract_llm_json(resp)
        if not parsed:
            return FollowUpClassification(is_in_context_followup=False)
        topic = parsed.get("detected_topic")
        return FollowUpClassification(
            is_in_context_followup=bool(parsed.get("is_in_context_followup", False)),
            detected_topic=str(topic) if isinstance(topic, str) and topic else None,
        )

    async def answer(
        self,
        *,
        question: str,
        chart_context: dict[str, Any],
        language: str,
        trace_id: str,
        turn_id: str,
    ) -> str:
        """Generate a 0-credit follow-up answer from the active chart context."""
        if self._llm_client is None:
            return render_reply(MessageKey.PROBING_READING_FOLLOWUP_FALLBACK).text
        prompt, inputs = build_followup_chat_prompt(
            question=question,
            chart_context=chart_context,
            language=language,
        )
        logger.info(
            "llm_prompt_invoked",
            **prompt.log_fields(),
            trace_id=trace_id,
            turn_id=turn_id,
        )
        try:
            resp = await self._llm_client.generate(
                task_type=prompt.task_type,
                instructions=prompt.instructions,
                inputs=inputs,
                expected_output_format=prompt.expected_output_format,
                trace_id=trace_id,
                turn_id=turn_id,
            )
            return (
                _extract_llm_text(resp)
                or render_reply(MessageKey.PROBING_READING_FOLLOWUP_FALLBACK).text
            )
        except Exception as exc:
            logger.warning(
                "followup_answer_failed",
                error_type=type(exc).__name__,
                trace_id=trace_id,
                turn_id=turn_id,
            )
            return render_reply(MessageKey.PROBING_READING_FOLLOWUP_ERROR).text
