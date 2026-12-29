"""Contract tests for centralized copy & interactive buttons (C2.2).

Covers approved case:
- C2.2-08: JSON template packaging via importlib.resources & hexagonal purity
"""

from __future__ import annotations

import ast
import importlib.resources
import json
from pathlib import Path

_COPY_DIR = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "conversation_brain"
    / "domain"
    / "copy"
)

_EXPECTED_TEMPLATE_FILES = (
    "gates.json",
    "birth.json",
    "payments.json",
    "probing.json",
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


def test_c2_2_08_copy_templates_packaged_and_hexagonal_pure() -> None:
    """Case C2.2-08 (CHG-002#2, D-011, D-012, D-083): Packaging & purity."""
    assert _COPY_DIR.is_dir(), f"Missing package directory: {_COPY_DIR}"
    py_files = sorted(_COPY_DIR.rglob("*.py"))
    assert py_files, f"No Python modules found under {_COPY_DIR}"

    violations: list[str] = []
    for py_file in py_files:
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        rel = py_file.relative_to(_COPY_DIR)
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
        "Forbidden imports/env access in domain/copy/:\n" + "\n".join(violations)
    )

    templates_pkg = importlib.resources.files(
        "conversation_brain.domain.copy.templates"
    )
    for filename in _EXPECTED_TEMPLATE_FILES:
        resource = templates_pkg.joinpath(filename)
        assert resource.is_file(), f"Template missing from package data: {filename}"
        raw = resource.read_text(encoding="utf-8")
        parsed = json.loads(raw)
        assert isinstance(parsed, dict) and len(parsed) > 0, (
            f"Template {filename} must be a non-empty JSON object"
        )
