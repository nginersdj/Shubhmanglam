"""Centralized versioned LLM prompt registry and structured output schemas."""

from conversation_brain.domain.prompts.registry import (
    PromptKey,
    PromptSpec,
    render_prompt,
)
from conversation_brain.domain.prompts.schemas import (
    CONV_V2,
    CONV_V2_OUTPUT_SCHEMA,
    FOLLOWUP_CLASSIFIER,
    FOLLOWUP_CLASSIFIER_SCHEMA,
    LIVE_AGENT,
    LIVE_AGENT_OUTPUT_SCHEMA,
    QUALITY_JUDGE,
    QUALITY_JUDGE_OUTPUT_SCHEMA,
    SCRIPTURE,
    SCRIPTURE_ENRICHMENT_SCHEMA,
)

__all__ = [
    "CONV_V2",
    "CONV_V2_OUTPUT_SCHEMA",
    "FOLLOWUP_CLASSIFIER",
    "FOLLOWUP_CLASSIFIER_SCHEMA",
    "LIVE_AGENT",
    "LIVE_AGENT_OUTPUT_SCHEMA",
    "QUALITY_JUDGE",
    "QUALITY_JUDGE_OUTPUT_SCHEMA",
    "SCRIPTURE",
    "SCRIPTURE_ENRICHMENT_SCHEMA",
    "PromptKey",
    "PromptSpec",
    "render_prompt",
]
