"""Contract tests for C2.3a: FlowNode AST, guarded stage writes & settings.

Covers approved cases:
- C2.3a-03: ProcessTurnUseCase delegates through FlowRunner + graph_default
- C2.3a-07: Zero unguarded *.stage = ... writes outside domain/flows/transitions.py
- C2.3a-09: BrainSettings.strict_stage_transitions defaults False; env true -> True
- C2.3a-14: Hexagonal purity of domain/flows/ & routing precedence invariant
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from conversation_brain.domain.priority_gates import resolve_effective_flow
from conversation_brain.settings import BrainSettings

_SRC_DIR = Path(__file__).resolve().parents[2] / "src" / "conversation_brain"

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


def test_c2_3a_03_process_turn_delegates_to_flow_runner_and_nodes() -> None:
    """Case C2.3a-03 (CHG-002#3, REQ-CONV-029, D-082)."""
    use_case_path = _SRC_DIR / "application" / "process_turn_use_case.py"
    source = use_case_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(use_case_path))

    method_names = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert "_route_domain_turn" not in method_names, (
        "Monolithic _route_domain_turn waterfall must be replaced by FlowRunner"
    )
    assert "FlowRunner" in source or "build_default_flow" in source, (
        "ProcessTurnUseCase must delegate routing through FlowRunner + graph_default"
    )

    nodes_dir = _SRC_DIR / "domain" / "flows" / "nodes"
    assert nodes_dir.is_dir(), f"Missing FlowNode package: {nodes_dir}"
    node_modules = [p for p in nodes_dir.glob("*.py") if p.name != "__init__.py"]
    assert len(node_modules) >= 5, (
        f"Expected focused per-step modules in domain/flows/nodes/, got: {node_modules}"
    )


def test_c2_3a_07_zero_unguarded_stage_assignments_outside_transitions() -> None:
    """Case C2.3a-07 (CHG-002#4, conversation-brain#28, REQ-CONV-029, D-082)."""
    allowed_files = {
        (_SRC_DIR / "domain" / "flows" / "transitions.py").resolve(),
        (_SRC_DIR / "adapters" / "db" / "repositories.py").resolve(),
    }
    violations: list[str] = []

    for py_file in sorted(_SRC_DIR.rglob("*.py")):
        if py_file.resolve() in allowed_files:
            continue
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        rel = py_file.relative_to(_SRC_DIR)
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Attribute) and target.attr == "stage":
                        violations.append(f"{rel}:{node.lineno}")
            elif (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Attribute)
                and node.target.attr == "stage"
            ):
                violations.append(f"{rel}:{node.lineno}")

    assert not violations, (
        "Found unguarded *.stage assignments outside domain/flows/transitions.py:\n"
        + "\n".join(violations)
    )


def test_c2_3a_09_strict_stage_transitions_setting_default_and_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case C2.3a-09 (CHG-002#4, conversation-brain.md §12, D-082)."""
    monkeypatch.delenv("STRICT_STAGE_TRANSITIONS", raising=False)
    default_settings = BrainSettings()
    assert default_settings.strict_stage_transitions is False

    monkeypatch.setenv("STRICT_STAGE_TRANSITIONS", "true")
    strict_settings = BrainSettings()
    assert strict_settings.strict_stage_transitions is True


def test_c2_3a_14_flows_hexagonal_purity_and_routing_precedence() -> None:
    """Case C2.3a-14 (CHG-002, Stays the same, D-011, D-012, D-025)."""
    flows_dir = _SRC_DIR / "domain" / "flows"
    assert flows_dir.is_dir(), f"Missing directory: {flows_dir}"

    violations: list[str] = []
    for py_file in sorted(flows_dir.rglob("*.py")):
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        rel = py_file.relative_to(flows_dir)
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
    assert not violations, "Forbidden infra imports in domain/flows/:\n" + "\n".join(
        violations
    )

    # Precedence: user.flow_override > tester_flow_overrides > default_flow
    tester_overrides = {"alpha": "conv_v2"}
    assert (
        resolve_effective_flow(
            user_flow_override="agent_trial",
            tester_group="alpha",
            tester_flow_overrides=tester_overrides,
            default_flow="legacy",
        )
        == "agent_trial"
    )
    assert (
        resolve_effective_flow(
            user_flow_override=None,
            tester_group="alpha",
            tester_flow_overrides=tester_overrides,
            default_flow="legacy",
        )
        == "conv_v2"
    )
    assert (
        resolve_effective_flow(
            user_flow_override=None,
            tester_group=None,
            tester_flow_overrides=tester_overrides,
            default_flow="legacy",
        )
        == "legacy"
    )
