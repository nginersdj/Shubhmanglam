"""Unit tests for centralized LLM prompt registry & version logging (C2.1).

Covers approved cases:
- C2.1#1: PromptKey resolution and render_prompt(key, **vars) -> PromptSpec
- C2.1#2: Template metadata headers and centralized schemas.py validation
- C2.1#3: Fail-fast errors on missing variables or invalid/unknown PromptKey
- C2.1#4: Static AST/source scan for zero inline prompt constants
- C2.1#5: LLM caller modules use render_prompt(...) and log prompt_id/prompt_version
- C2.1#6: Prompt telemetry logs exclude raw instructions and user PII
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
import structlog.testing
from conversation_brain.adapters.providers.llm_scripture_adapter import (
    LlmScriptureAdapter,
)
from conversation_brain.application.shadow_trial_runner import ShadowTrialRunner

_SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "conversation_brain"
_PROMPTS_DIR = _SRC_ROOT / "domain" / "prompts"
_TEMPLATES_DIR = _PROMPTS_DIR / "templates"

_EXPECTED_TEMPLATES = {
    "conv_v2_agent.md",
    "free_reading.md",
    "paid_reading.md",
    "reading_saar.md",
    "followup_classifier.md",
    "followup_chat.md",
    "probing_companion.md",
    "compaction.md",
    "shadow_live_agent.md",
    "shadow_quality_judge.md",
    "scripture_remedy.md",
}

_EXPECTED_SCHEMAS = (
    "CONV_V2",
    "LIVE_AGENT",
    "QUALITY_JUDGE",
    "FOLLOWUP_CLASSIFIER",
    "SCRIPTURE",
)

_FORBIDDEN_INLINE_CONSTANTS = {
    "_COMPACTION_INSTRUCTIONS",
    "_SCRIPTURE_SCHEMA",
    "_CONV_V2_OUTPUT_SCHEMA",
    "_SHADOW_LIVE_AGENT_SCHEMA",
    "_SHADOW_QUALITY_JUDGE_SCHEMA",
    "_FOLLOWUP_CLASSIFIER_SCHEMA",
    "_FREE_READING_INSTRUCTIONS",
    "_PAID_READING_INSTRUCTIONS",
    "_SAAR_INSTRUCTIONS",
    "_SIDE_TALK_INSTRUCTIONS",
}

_LLM_CALLER_FILES = [
    _SRC_ROOT / "adapters" / "providers" / "llm_scripture_adapter.py",
    _SRC_ROOT / "application" / "compaction_service.py",
    _SRC_ROOT / "application" / "process_turn_use_case.py",
    _SRC_ROOT / "application" / "reading_orchestrator.py",
    _SRC_ROOT / "application" / "shadow_trial_runner.py",
    _SRC_ROOT / "domain" / "reading_rules.py",
]

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


class _FakeLlmClient:
    """Minimal fake LlmClient capturing every generate(...) call."""

    def __init__(self, responses: list[dict[str, Any]] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self._responses = list(responses or [])

    async def generate(
        self,
        *,
        task_type: str,
        instructions: str,
        inputs: list[dict[str, str]] | dict[str, Any],
        expected_output_format: str = "plain_text",
        output_schema: dict[str, Any] | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "task_type": task_type,
                "instructions": instructions,
                "inputs": inputs,
                "expected_output_format": expected_output_format,
                "output_schema": output_schema,
                "trace_id": trace_id,
                "turn_id": turn_id,
            }
        )
        if self._responses:
            return self._responses.pop(0)
        return {
            "status": "Success",
            "data": {
                "result": {
                    "remedies": ["Deep daan karein"],
                    "draft_reply": "Shubh din ho.",
                    "intent_summary": "General query",
                    "confidence": 0.9,
                    "proposed_actions": [],
                    "pass": True,
                    "score": 0.9,
                    "violations": [],
                    "reason": "ok",
                },
                "text": "Summary text",
            },
        }


def _parse_template_header(text: str) -> tuple[dict[str, str], str]:
    """Parse lightweight YAML-like frontmatter (--- ... ---) from Markdown."""
    assert text.startswith("---\n"), "Template must start with frontmatter header '---'"
    end = text.find("\n---", 4)
    assert end != -1, "Template frontmatter header must be closed with '---'"
    header_block = text[4:end]
    body = text[end + 4 :].lstrip("\n")
    meta: dict[str, str] = {}
    for line in header_block.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        assert ":" in line, f"Malformed header line: {line!r}"
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip().strip('"').strip("'")
    return meta, body


def _sample_vars_for_template(body: str) -> dict[str, str]:
    """Build deterministic non-empty sample values for any {placeholder} markers."""
    return {
        name: f"sample_{name}" for name in dict.fromkeys(_PLACEHOLDER_RE.findall(body))
    }


def test_c2_1_1_prompt_key_resolves_to_valid_prompt_spec() -> None:
    """Case C2.1#1: Every PromptKey resolves to a complete PromptSpec."""
    from conversation_brain.domain.prompts.registry import PromptKey, render_prompt

    keys = list(PromptKey)
    assert len(keys) >= 10, f"Expected at least 10 PromptKey members, got {len(keys)}"

    for key in keys:
        md_path = _TEMPLATES_DIR / f"{key.value}.md"
        if md_path.exists():
            _, body = _parse_template_header(md_path.read_text(encoding="utf-8"))
            sample_vars = _sample_vars_for_template(body)
        else:
            sample_vars = {}

        spec = render_prompt(key, **sample_vars)
        assert isinstance(spec.prompt_id, str) and spec.prompt_id.strip()
        assert isinstance(spec.version, str) and spec.version.strip()
        assert isinstance(spec.task_type, str) and spec.task_type.strip()
        assert isinstance(spec.instructions, str) and spec.instructions.strip()
        assert not _PLACEHOLDER_RE.search(spec.instructions), (
            f"Unresolved placeholder found in rendered prompt for {key}: "
            f"{spec.instructions!r}"
        )
        if spec.expected_output_format == "structured_json":
            assert isinstance(spec.output_schema, dict)
            assert spec.output_schema.get("type") == "object"
        else:
            assert spec.output_schema is None


def test_c2_1_2_templates_and_schemas_are_centralized_and_valid() -> None:
    """Case C2.1#2: All 11 .md templates and schemas.py entries are valid."""
    from conversation_brain.domain.prompts import schemas
    from conversation_brain.domain.prompts.registry import PromptKey

    assert _TEMPLATES_DIR.is_dir(), f"Missing templates directory: {_TEMPLATES_DIR}"
    actual_files = {p.name for p in _TEMPLATES_DIR.glob("*.md")}
    missing = _EXPECTED_TEMPLATES - actual_files
    assert not missing, f"Missing expected Markdown templates: {sorted(missing)}"

    key_values = {k.value for k in PromptKey}
    for filename in sorted(_EXPECTED_TEMPLATES):
        path = _TEMPLATES_DIR / filename
        stem = path.stem
        assert stem in key_values, (
            f"Template {filename!r} has no matching PromptKey member value {stem!r}"
        )
        meta, body = _parse_template_header(path.read_text(encoding="utf-8"))
        assert meta.get("task_type"), f"Template {filename} missing task_type metadata"
        assert meta.get("version"), f"Template {filename} missing version metadata"
        assert body.strip(), f"Template {filename} has empty instructions body"

    for schema_name in _EXPECTED_SCHEMAS:
        schema_obj = getattr(schemas, schema_name, None)
        if schema_obj is None:
            schema_obj = getattr(schemas, f"{schema_name}_SCHEMA", None)
        assert isinstance(schema_obj, dict), (
            f"schemas.py must define dict schema for {schema_name}"
        )
        assert schema_obj.get("type") == "object"
        props = schema_obj.get("properties")
        assert isinstance(props, dict) and len(props) > 0, (
            f"Schema {schema_name} must define non-empty 'properties'"
        )


def test_c2_1_3_render_prompt_fails_fast_on_invalid_key_or_missing_var() -> None:
    """Case C2.1#3: render_prompt fails fast on unknown key or missing variable."""
    from conversation_brain.domain.prompts.registry import PromptKey, render_prompt
    from shared.errors import DomainError

    with pytest.raises((KeyError, ValueError, DomainError)):
        render_prompt("non_existent_prompt_key")  # type: ignore[arg-type]

    # Find at least one template that declares a required {placeholder}.
    templated_key: PromptKey | None = None
    first_var: str | None = None
    for key in PromptKey:
        md_path = _TEMPLATES_DIR / f"{key.value}.md"
        if not md_path.exists():
            continue
        _, body = _parse_template_header(md_path.read_text(encoding="utf-8"))
        vars_found = _PLACEHOLDER_RE.findall(body)
        if vars_found:
            templated_key = key
            first_var = vars_found[0]
            break

    if templated_key is not None and first_var is not None:
        with pytest.raises((KeyError, ValueError, DomainError)) as exc_info:
            render_prompt(templated_key)
        assert first_var in str(exc_info.value), (
            f"Error message should name missing variable {first_var!r}, "
            f"got: {exc_info.value!r}"
        )


def test_c2_1_4_no_inline_prompt_constants_outside_domain_prompts() -> None:
    """Case C2.1#4: Zero inline prompt constants remain outside domain/prompts/."""
    violations: list[str] = []

    for py_file in _LLM_CALLER_FILES:
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        rel = py_file.relative_to(_SRC_ROOT)

        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if (
                        isinstance(target, ast.Name)
                        and target.id in _FORBIDDEN_INLINE_CONSTANTS
                    ):
                        violations.append(
                            f"{rel}:{node.lineno} still defines {target.id}"
                        )
            elif (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.target.id in _FORBIDDEN_INLINE_CONSTANTS
            ):
                violations.append(f"{rel}:{node.lineno} still defines {node.target.id}")

            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "generate"
            ):
                for kw in node.keywords:
                    if kw.arg == "instructions" and isinstance(kw.value, ast.Constant):
                        violations.append(
                            f"{rel}:{node.lineno} passes inline literal instructions "
                            "to generate(...)"
                        )
                    if kw.arg == "output_schema" and isinstance(kw.value, ast.Dict):
                        violations.append(
                            f"{rel}:{node.lineno} passes inline dict output_schema "
                            "to generate(...)"
                        )

    assert not violations, (
        "Inline prompt constants/literals found outside domain/prompts/:\n"
        + "\n".join(violations)
    )


@pytest.mark.asyncio
async def test_c2_1_5_callers_use_prompt_registry_and_log_version() -> None:
    """Case C2.1#5: Callers use registry task_type/instructions/schema and log ver."""
    from conversation_brain.domain.prompts.registry import PromptKey, render_prompt

    fake_llm = _FakeLlmClient()
    adapter = LlmScriptureAdapter(fake_llm)

    with structlog.testing.capture_logs() as captured:
        await adapter.enrich_remedies(
            topic="career",
            chart_summary="Lagna: Mesha, Moon: Vrishabha",
            language="hinglish",
        )

    assert len(fake_llm.calls) == 1
    call = fake_llm.calls[0]
    scripture_md = _TEMPLATES_DIR / "scripture_remedy.md"
    scripture_vars: dict[str, str] = {}
    if scripture_md.exists():
        _, body = _parse_template_header(scripture_md.read_text(encoding="utf-8"))
        for var in _PLACEHOLDER_RE.findall(body):
            if var == "language":
                scripture_vars[var] = "hinglish"
            elif "constraint" in var:
                scripture_vars[var] = "none"
            else:
                scripture_vars[var] = f"sample_{var}"

    expected = render_prompt(PromptKey("scripture_remedy"), **scripture_vars)
    assert call["task_type"] == expected.task_type
    assert call["instructions"] == expected.instructions
    assert call["output_schema"] == expected.output_schema

    version_logs = [
        e for e in captured if e.get("prompt_id") and e.get("prompt_version")
    ]
    assert version_logs, (
        "Expected structlog event containing prompt_id and prompt_version; "
        f"got: {captured}"
    )
    assert version_logs[0]["prompt_id"] == expected.prompt_id
    assert version_logs[0]["prompt_version"] == expected.version

    # Also verify ShadowTrialRunner emits prompt_id & prompt_version for both calls.
    shadow_llm = _FakeLlmClient(
        responses=[
            {
                "result_json": {
                    "reply_text": "Namaste beta, bataiye kya prashn hai.",
                    "actions": [],
                    "reasoning_summary": "Greeting",
                }
            },
            {
                "result_json": {
                    "passed": True,
                    "flags": [],
                }
            },
        ]
    )
    runner = ShadowTrialRunner(llm_client=shadow_llm, alert_sink=AsyncMock())
    with structlog.testing.capture_logs() as shadow_logs:
        await runner.run(
            trial_mode="shadow",
            user_id="usr_shadow_c2_1",
            turn_id="trn_shadow_c2_1",
            user_text="Namaste Pandit ji",
            live_reply_text="Namaste beta, bataiye.",
        )

    assert len(shadow_llm.calls) == 2
    shadow_prompt_logs = [
        e for e in shadow_logs if e.get("prompt_id") and e.get("prompt_version")
    ]
    assert len(shadow_prompt_logs) >= 2, (
        "Expected prompt_id & prompt_version logs for both shadow live_agent and "
        f"quality_judge calls; got: {shadow_logs}"
    )


@pytest.mark.asyncio
async def test_c2_1_6_prompt_telemetry_logs_exclude_instructions_and_pii() -> None:
    """Case C2.1#6: Telemetry logs omit raw instructions and user PII."""
    from conversation_brain.domain.prompts.registry import PromptKey, render_prompt

    fake_llm = _FakeLlmClient()
    adapter = LlmScriptureAdapter(fake_llm)
    secret_birth = "1995-08-15 14:32 Jaipur"
    scripture_md = _TEMPLATES_DIR / "scripture_remedy.md"
    scripture_vars: dict[str, str] = {}
    if scripture_md.exists():
        _, body = _parse_template_header(scripture_md.read_text(encoding="utf-8"))
        for var in _PLACEHOLDER_RE.findall(body):
            if var == "language":
                scripture_vars[var] = "hinglish"
            elif "constraint" in var:
                scripture_vars[var] = "none"
            else:
                scripture_vars[var] = f"sample_{var}"
    expected = render_prompt(PromptKey("scripture_remedy"), **scripture_vars)

    with structlog.testing.capture_logs() as captured:
        await adapter.enrich_remedies(
            topic="marriage",
            chart_summary=f"DOB {secret_birth}",
            language="hinglish",
        )

    prompt_events = [e for e in captured if "prompt_id" in e]
    assert prompt_events, f"Expected prompt telemetry log event; got: {captured}"
    for event in prompt_events:
        assert event.get("prompt_id") == expected.prompt_id
        assert event.get("prompt_version") == expected.version
        assert event.get("task_type") == expected.task_type
        serialized = str(event)
        assert expected.instructions[:40] not in serialized, (
            "Raw prompt instructions must never be logged"
        )
        assert secret_birth not in serialized, (
            "User birth details/PII must never be logged in prompt telemetry"
        )
