"""Application service for context compaction (60% threshold) & long-term memory."""

from __future__ import annotations

from shared.alerts import AlertPayload, AlertSink
from shared.ids import generate_id
from shared.logging import get_logger

from conversation_brain.domain.compaction_rules import (
    estimate_message_tokens,
    merge_long_term_memory,
    select_messages_for_compaction,
)
from conversation_brain.domain.entities import CompactedSummary, UserLongTermMemory
from conversation_brain.ports.clients import LlmClient
from conversation_brain.ports.repositories import BrainUnitOfWork

DEFAULT_CONTEXT_WINDOW_TOKENS = 16_000

logger = get_logger("conversation_brain.application.compaction")


class CompactionService:
    """Compacts oldest chat history at >= threshold% and maintains 14-fact memory."""

    def __init__(
        self,
        *,
        llm_client: LlmClient | None,
        alert_sink: AlertSink,
        context_window_tokens: int = DEFAULT_CONTEXT_WINDOW_TOKENS,
    ) -> None:
        self._llm_client = llm_client
        self._alert_sink = alert_sink
        self._context_window_tokens = context_window_tokens

    async def maybe_compact(
        self,
        uow: BrainUnitOfWork,
        *,
        user_id: str,
        trace_id: str,
        turn_id: str,
        threshold_pct: int = 60,
    ) -> CompactedSummary | None:
        uncompacted = await uow.chat_messages.list_uncompacted_for_user(user_id)
        selection = select_messages_for_compaction(
            uncompacted,
            context_window_tokens=self._context_window_tokens,
            threshold_pct=threshold_pct,
        )
        if not selection.should_compact or self._llm_client is None:
            return None

        transcript_lines = [
            f"{m.direction}: {m.content_text}" for m in selection.messages_to_compact
        ]
        try:
            response = await self._llm_client.generate(
                task_type="context_empathy",
                instructions=(
                    "Summarize the older conversation turns concisely while "
                    "preserving key facts, emotional context, and open worries."
                ),
                inputs={"history": "\n".join(transcript_lines)},
                expected_output_format="plain_text",
            )
        except Exception as exc:
            logger.warning(
                "context_compaction_llm_failed",
                trace_id=trace_id,
                turn_id=turn_id,
                user_id=user_id,
                error_type=type(exc).__name__,
            )
            await self._alert_sink.emit(
                AlertPayload(
                    service="conversation-brain",
                    severity="warning",
                    category="context_compaction_failed",
                    message=f"Context compaction LLM failed: {type(exc).__name__}",
                    context={
                        "trace_id": trace_id,
                        "turn_id": turn_id,
                        "user_id": user_id,
                    },
                )
            )
            return None

        summary_text = (
            str(response.get("text") or "").strip() or "Conversation summary."
        )
        through_id = selection.messages_to_compact[-1].id
        summary = CompactedSummary(
            id=generate_id("csum_"),
            user_id=user_id,
            summary_text=summary_text,
            compacted_through_message_id=through_id,
            token_estimate=estimate_message_tokens(summary_text),
        )
        await uow.compacted_summaries.create(summary)
        await uow.chat_messages.mark_compacted(
            [m.id for m in selection.messages_to_compact]
        )

        logger.info(
            "context_compacted",
            trace_id=trace_id,
            turn_id=turn_id,
            user_id=user_id,
            compacted_count=len(selection.messages_to_compact),
            kept_count=len(selection.messages_to_keep),
        )
        return summary

    async def update_long_term_memory(
        self,
        uow: BrainUnitOfWork,
        *,
        user_id: str,
        new_facts: list[str],
        core_worry: str | None = None,
        current_mood: str | None = None,
    ) -> UserLongTermMemory:
        existing = await uow.memories.get(user_id)
        if existing is None:
            existing = UserLongTermMemory(user_id=user_id)
        merged = merge_long_term_memory(
            existing,
            new_facts=new_facts,
            core_worry=core_worry,
            current_mood=current_mood,
        )
        return await uow.memories.save(merged)
