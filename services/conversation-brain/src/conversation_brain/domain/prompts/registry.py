"""Pure domain prompt registry loading versioned Markdown templates."""

from __future__ import annotations

import copy
import string
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from importlib.resources import files
from typing import Any

from conversation_brain.domain.prompts.schemas import (
    CONV_V2_OUTPUT_SCHEMA,
    FOLLOWUP_CLASSIFIER_SCHEMA,
    GOAL_GUIDED_OUTPUT_SCHEMA,
    LIVE_AGENT_OUTPUT_SCHEMA,
    QUALITY_JUDGE_OUTPUT_SCHEMA,
    SCRIPTURE_ENRICHMENT_SCHEMA,
)

_SCHEMA_MAP: dict[str, dict[str, Any]] = {
    "CONV_V2_OUTPUT_SCHEMA": CONV_V2_OUTPUT_SCHEMA,
    "LIVE_AGENT_OUTPUT_SCHEMA": LIVE_AGENT_OUTPUT_SCHEMA,
    "QUALITY_JUDGE_OUTPUT_SCHEMA": QUALITY_JUDGE_OUTPUT_SCHEMA,
    "FOLLOWUP_CLASSIFIER_SCHEMA": FOLLOWUP_CLASSIFIER_SCHEMA,
    "SCRIPTURE_ENRICHMENT_SCHEMA": SCRIPTURE_ENRICHMENT_SCHEMA,
    "GOAL_GUIDED_OUTPUT_SCHEMA": GOAL_GUIDED_OUTPUT_SCHEMA,
}

_TEMPLATES_PACKAGE = "conversation_brain.domain.prompts"
_FORMATTER = string.Formatter()


class PromptKey(StrEnum):
    """Canonical identifiers for every versioned LLM prompt template."""

    CONV_V2_AGENT = "conv_v2_agent"
    FREE_READING = "free_reading"
    PAID_READING = "paid_reading"
    READING_SAAR = "reading_saar"
    FOLLOWUP_CLASSIFIER = "followup_classifier"
    FOLLOWUP_CHAT = "followup_chat"
    PROBING_COMPANION = "probing_companion"
    COMPACTION = "compaction"
    SHADOW_LIVE_AGENT = "shadow_live_agent"
    SHADOW_QUALITY_JUDGE = "shadow_quality_judge"
    SCRIPTURE_REMEDY = "scripture_remedy"
    GOAL_GUIDED_RESPONDER = "goal_guided_responder"


@dataclass(frozen=True)
class PromptSpec:
    """Rendered prompt metadata and instructions ready for LlmClient.generate."""

    prompt_id: str
    version: str
    task_type: str
    instructions: str
    expected_output_format: str
    output_schema: dict[str, Any] | None

    def log_fields(self) -> dict[str, str]:
        """Return safe structured-log fields (no instructions or PII)."""
        return {
            "prompt_id": self.prompt_id,
            "prompt_version": self.version,
            "task_type": self.task_type,
        }


@dataclass(frozen=True)
class _ParsedTemplate:
    prompt_id: str
    version: str
    task_type: str
    body: str
    schema_name: str | None


def _parse_frontmatter(raw: str, *, template_name: str) -> tuple[dict[str, str], str]:
    if not raw.startswith("---\n"):
        raise ValueError(f"Prompt template {template_name!r} missing frontmatter")
    end = raw.find("\n---", 4)
    if end == -1:
        raise ValueError(f"Prompt template {template_name!r} has unclosed frontmatter")
    header_block = raw[4:end]
    body = raw[end + 4 :].lstrip("\n").strip()
    meta: dict[str, str] = {}
    for line in header_block.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            raise ValueError(
                f"Malformed frontmatter line in {template_name!r}: {stripped!r}"
            )
        k, v = stripped.split(":", 1)
        meta[k.strip()] = v.strip().strip('"').strip("'")
    return meta, body


@cache
def _load_template(key: PromptKey) -> _ParsedTemplate:
    filename = f"{key.value}.md"
    resource = files(_TEMPLATES_PACKAGE).joinpath("templates", filename)
    raw = resource.read_text(encoding="utf-8")
    meta, body = _parse_frontmatter(raw, template_name=filename)

    task_type = meta.get("task_type", "").strip()
    version = meta.get("version", "").strip()
    schema_name = meta.get("schema", "").strip() or None
    if not task_type:
        raise ValueError(f"Prompt template {filename!r} missing task_type")
    if not version:
        raise ValueError(f"Prompt template {filename!r} missing version")
    if not body:
        raise ValueError(f"Prompt template {filename!r} has empty body")
    if schema_name is not None and schema_name not in _SCHEMA_MAP:
        raise ValueError(
            f"Prompt template {filename!r} references unknown schema {schema_name!r}"
        )

    return _ParsedTemplate(
        prompt_id=key.value,
        version=version,
        task_type=task_type,
        body=body,
        schema_name=schema_name,
    )


def render_prompt(key: PromptKey, **variables: str) -> PromptSpec:
    """Resolve and render a versioned prompt template with strict var checking."""
    if not isinstance(key, PromptKey):
        try:
            key = PromptKey(key)
        except ValueError as exc:
            raise KeyError(f"Unknown PromptKey: {key!r}") from exc

    template = _load_template(key)
    required_vars = [
        field_name
        for _, field_name, _, _ in _FORMATTER.parse(template.body)
        if field_name is not None
    ]
    for var_name in required_vars:
        if var_name not in variables:
            raise KeyError(
                f"Missing required variable {var_name!r} for prompt {key.value!r}"
            )

    instructions = (
        template.body.format(**variables).strip() if required_vars else template.body
    )
    output_schema = (
        copy.deepcopy(_SCHEMA_MAP[template.schema_name])
        if template.schema_name is not None
        else None
    )
    expected_output_format = (
        "structured_json" if output_schema is not None else "plain_text"
    )
    return PromptSpec(
        prompt_id=template.prompt_id,
        version=template.version,
        task_type=template.task_type,
        instructions=instructions,
        expected_output_format=expected_output_format,
        output_schema=output_schema,
    )
