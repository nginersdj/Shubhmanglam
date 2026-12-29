"""Application service for context compaction (60% threshold) & long-term memory."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.ids import generate_id
from shared.logging import get_logger

from conversation_brain.domain.compaction_rules import (
    estimate_message_tokens,
    merge_long_term_memory,
    select_messages_for_compaction,
)
from conversation_brain.domain.entities import (
    ChatMessage,
    CompactedSummary,
    UserLongTermMemory,
)
from conversation_brain.domain.prompts import PromptKey, render_prompt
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

        history = "\n".join(
            f"{m.direction}: {m.content_text}" for m in selection.messages_to_compact
        )
        return await self._summarize_and_persist(
            uow,
            user_id=user_id,
            to_compact=selection.messages_to_compact,
            llm_inputs={"history": history},
            trace_id=trace_id,
            turn_id=turn_id,
            pass_correlation=True,
            emit_alert=True,
            fail_event="context_compaction_llm_failed",
            ok_event="context_compacted",
            extra_log={"kept_count": len(selection.messages_to_keep)},
        )

    async def force_compact(
        self,
        uow: BrainUnitOfWork,
        *,
        user_id: str,
        trace_id: str,
        turn_id: str,
    ) -> CompactedSummary | None:
        """Force-compact oldest uncompacted messages (LLM 422 Limit Exceeded)."""
        uncompacted = await uow.chat_messages.list_uncompacted_for_user(user_id)
        if len(uncompacted) <= 1 or self._llm_client is None:
            return None

        to_compact = uncompacted[:-1]
        history = "\n".join(f"{m.direction}: {m.content_text}" for m in to_compact)
        return await self._summarize_and_persist(
            uow,
            user_id=user_id,
            to_compact=to_compact,
            llm_inputs=[{"role": "user", "content": history}],
            trace_id=trace_id,
            turn_id=turn_id,
            pass_correlation=True,
            emit_alert=False,
            fail_event="force_compaction_llm_failed",
            ok_event="context_force_compacted",
        )

    async def _summarize_and_persist(
        self,
        uow: BrainUnitOfWork,
        *,
        user_id: str,
        to_compact: Sequence[ChatMessage],
        llm_inputs: list[dict[str, str]] | dict[str, Any],
        trace_id: str,
        turn_id: str,
        pass_correlation: bool,
        emit_alert: bool,
        fail_event: str,
        ok_event: str,
        extra_log: dict[str, Any] | None = None,
    ) -> CompactedSummary | None:
        assert self._llm_client is not None
        prompt = render_prompt(PromptKey.COMPACTION)
        logger.info(
            "llm_prompt_invoked",
            **prompt.log_fields(),
            trace_id=trace_id,
            turn_id=turn_id,
        )
        kwargs: dict[str, Any] = {
            "task_type": prompt.task_type,
            "instructions": prompt.instructions,
            "inputs": llm_inputs,
            "expected_output_format": prompt.expected_output_format,
        }
        if pass_correlation:
            kwargs["trace_id"] = trace_id
            kwargs["turn_id"] = turn_id
        try:
            response = await self._llm_client.generate(**kwargs)
        except Exception as exc:
            logger.warning(
                fail_event,
                trace_id=trace_id,
                turn_id=turn_id,
                user_id=user_id,
                error_type=type(exc).__name__,
            )
            if emit_alert:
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
            str(response.get("result_text") or response.get("text") or "").strip()
            or "Conversation summary."
        )
        summary = CompactedSummary(
            id=generate_id("csum_"),
            user_id=user_id,
            summary_text=summary_text,
            compacted_through_message_id=to_compact[-1].id,
            token_estimate=estimate_message_tokens(summary_text),
        )
        await uow.compacted_summaries.create(summary)
        await uow.chat_messages.mark_compacted([m.id for m in to_compact])
        log_fields: dict[str, Any] = {
            "trace_id": trace_id,
            "turn_id": turn_id,
            "user_id": user_id,
            "compacted_count": len(to_compact),
        }
        if extra_log:
            log_fields.update(extra_log)
        logger.info(ok_event, **log_fields)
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
