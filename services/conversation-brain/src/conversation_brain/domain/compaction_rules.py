"""Pure domain context compaction (60% threshold) & 14-fact memory (REQ-CONV-014)."""

from __future__ import annotations

from dataclasses import dataclass

from conversation_brain.domain.entities import ChatMessage, UserLongTermMemory

MAX_LONG_TERM_MEMORY_FACTS = 14


@dataclass(frozen=True)
class CompactionSelection:
    """Result of evaluating whether uncompacted chat history should be compacted."""

    should_compact: bool
    messages_to_compact: tuple[ChatMessage, ...] = ()
    messages_to_keep: tuple[ChatMessage, ...] = ()
    total_tokens: int = 0
    threshold_tokens: int = 0


def estimate_message_tokens(text: str) -> int:
    """Estimate token count for a chat message."""
    stripped = text.strip()
    if not stripped:
        return 1
    return max(1, (len(stripped) + 3) // 4)


def select_messages_for_compaction(
    messages: list[ChatMessage],
    *,
    context_window_tokens: int,
    threshold_pct: int = 60,
    min_recent_messages: int = 4,
) -> CompactionSelection:
    """Select oldest messages when uncompacted tokens >= threshold_pct."""
    uncompacted = [m for m in messages if not m.is_compacted]
    total_tokens = sum(
        m.token_estimate
        if m.token_estimate > 0
        else estimate_message_tokens(m.content_text)
        for m in uncompacted
    )
    threshold_tokens = (context_window_tokens * threshold_pct) // 100

    if total_tokens < threshold_tokens or len(uncompacted) <= min_recent_messages:
        return CompactionSelection(
            should_compact=False,
            messages_to_compact=(),
            messages_to_keep=tuple(uncompacted),
            total_tokens=total_tokens,
            threshold_tokens=threshold_tokens,
        )

    keep_count = max(1, min_recent_messages)
    to_compact = tuple(uncompacted[:-keep_count])
    to_keep = tuple(uncompacted[-keep_count:])
    return CompactionSelection(
        should_compact=True,
        messages_to_compact=to_compact,
        messages_to_keep=to_keep,
        total_tokens=total_tokens,
        threshold_tokens=threshold_tokens,
    )


def merge_long_term_memory(
    memory: UserLongTermMemory,
    *,
    new_facts: list[str],
    core_worry: str | None = None,
    current_mood: str | None = None,
    max_facts: int = MAX_LONG_TERM_MEMORY_FACTS,
) -> UserLongTermMemory:
    """Deduplicate and cap long-term memory facts at <= 14 while updating worry/mood."""
    ordered: list[str] = []
    seen_lower: dict[str, int] = {}

    for raw in (*memory.facts_json, *new_facts):
        cleaned = raw.strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen_lower:
            # Refresh recency by moving to end
            ordered.pop(seen_lower[key])
            seen_lower = {item.lower(): idx for idx, item in enumerate(ordered)}
        seen_lower[key] = len(ordered)
        ordered.append(cleaned)

    capped = ordered[-max_facts:] if max_facts > 0 else []
    return UserLongTermMemory(
        user_id=memory.user_id,
        facts_json=capped,
        core_worry=core_worry if core_worry is not None else memory.core_worry,
        current_mood=current_mood if current_mood is not None else memory.current_mood,
        updated_at=memory.updated_at,
    )
