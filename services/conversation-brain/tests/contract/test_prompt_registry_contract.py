"""Contract tests for centralized LLM prompt registry (C2.1).

Covers approved cases:
- C2.1#7: domain/prompts/ stays pure (no I/O, DB, FastAPI, SQLAlchemy, os.environ)
- C2.1#8: Every PromptSpec.task_type maps strictly to documented llm task_types (§6.2)
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

_PROMPTS_DIR = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "conversation_brain"
    / "domain"
    / "prompts"
)

_FORBIDDEN_IMPORTS = {
    "fastapi",
    "sqlalchemy",
    "httpx",
    "aiohttp",
    "urllib",
    "socket",
    "subprocess",
    "requests",
    "asyncpg",
    "psycopg",
}

_DOCUMENTED_TASK_TYPES = {
    "chat",
    "short_notice",
    "context_empathy",
    "live_agent",
    "free_reading",
    "paid_reading",
    "quality_judge",
    "scripture_remedy_enrichment",
}

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def test_c2_1_7_domain_prompts_pure_and_uses_importlib_resources() -> None:
    """Case C2.1#7: domain/prompts/ stays pure and uses importlib.resources."""
    assert _PROMPTS_DIR.is_dir(), f"Missing package directory: {_PROMPTS_DIR}"
    py_files = sorted(_PROMPTS_DIR.rglob("*.py"))
    assert py_files, f"No Python modules found under {_PROMPTS_DIR}"

    violations: list[str] = []
    uses_importlib_resources = False

    for py_file in py_files:
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        rel = py_file.relative_to(_PROMPTS_DIR)

        if "importlib.resources" in source:
            uses_importlib_resources = True

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    if top in _FORBIDDEN_IMPORTS:
                        violations.append(f"{rel}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".", 1)[0]
                if top in _FORBIDDEN_IMPORTS:
                    violations.append(f"{rel}:{node.lineno} imports from {node.module}")
            elif (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "os"
                and node.attr in {"environ", "getenv"}
            ):
                violations.append(f"{rel}:{node.lineno} accesses os.{node.attr}")

    assert not violations, (
        "Forbidden imports/env access in domain/prompts/:\n" + "\n".join(violations)
    )
    assert uses_importlib_resources, (
        "domain/prompts/ must load .md templates via importlib.resources (D-083)"
    )


def test_c2_1_8_prompt_spec_task_types_match_llm_contract() -> None:
    """Case C2.1#8: PromptKey task_types match documented llm contract (§6.2)."""
    from conversation_brain.domain.prompts.registry import PromptKey, render_prompt

    templates_dir = _PROMPTS_DIR / "templates"
    for key in PromptKey:
        md_path = templates_dir / f"{key.value}.md"
        sample_vars: dict[str, str] = {}
        if md_path.exists():
            text = md_path.read_text(encoding="utf-8")
            end = text.find("\n---", 4)
            body = text[end + 4 :] if end != -1 else text
            sample_vars = {
                name: f"sample_{name}"
                for name in dict.fromkeys(_PLACEHOLDER_RE.findall(body))
            }

        spec = render_prompt(key, **sample_vars)
        assert spec.task_type in _DOCUMENTED_TASK_TYPES, (
            f"PromptKey {key!r} maps to undocumented task_type {spec.task_type!r}; "
            f"allowed: {sorted(_DOCUMENTED_TASK_TYPES)}"
        )
