"""Centralized JSON output schemas for structured LLM calls."""

from __future__ import annotations

from typing import Any

CONV_V2_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "reply_text": {"type": "string"},
        "extracted": {"type": "object"},
        "live_sheet": {"type": "object"},
    },
    "required": ["reply_text"],
}

LIVE_AGENT_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "reply_text": {"type": "string"},
        "actions": {
            "type": "array",
            "items": {"type": "object"},
        },
        "reasoning_summary": {"type": "string"},
    },
    "required": ["reply_text"],
}

QUALITY_JUDGE_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "passed": {"type": "boolean"},
        "flags": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
    "required": ["passed"],
}

FOLLOWUP_CLASSIFIER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "is_in_context_followup": {"type": "boolean"},
        "detected_topic": {"type": "string"},
    },
    "required": ["is_in_context_followup", "detected_topic"],
}

SCRIPTURE_ENRICHMENT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "remedies": {"type": "array", "items": {"type": "string"}},
        "scripture_notes": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["remedies", "scripture_notes"],
}

# Short registry aliases matching template metadata keys
CONV_V2 = CONV_V2_OUTPUT_SCHEMA
LIVE_AGENT = LIVE_AGENT_OUTPUT_SCHEMA
QUALITY_JUDGE = QUALITY_JUDGE_OUTPUT_SCHEMA
FOLLOWUP_CLASSIFIER = FOLLOWUP_CLASSIFIER_SCHEMA
SCRIPTURE = SCRIPTURE_ENRICHMENT_SCHEMA
