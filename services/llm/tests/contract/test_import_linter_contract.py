"""Contract test for import-linter layer boundaries on llm_service (1.3a#17)."""

from __future__ import annotations

import subprocess
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_1_3a_17_import_linter_enforces_llm_service_layer_boundaries() -> None:
    """1.3a#17: pyproject.toml defines llm_service import-linter rules & passes."""
    pyproject = tomllib.loads(
        (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    il_cfg = pyproject.get("tool", {}).get("importlinter", {})
    root_packages = il_cfg.get("root_packages", [])
    contracts = il_cfg.get("contracts", [])

    assert "llm_service" in root_packages, (
        "llm_service must be listed in [tool.importlinter].root_packages"
    )

    source_modules = {
        mod for contract in contracts for mod in contract.get("source_modules", [])
    }
    assert "llm_service.domain" in source_modules
    assert "llm_service.application" in source_modules

    result = subprocess.run(
        ["uv", "run", "lint-imports"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, (
        f"uv run lint-imports failed (rc={result.returncode}):\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
