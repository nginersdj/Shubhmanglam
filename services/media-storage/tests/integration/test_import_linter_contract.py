"""Integration test for import-linter contracts on media_storage (1.1a#19)."""

from __future__ import annotations

import subprocess
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_1_1a_19_import_linter_enforces_media_storage_layer_boundaries() -> None:
    """1.1a#19: pyproject.toml defines media_storage import-linter rules & passes."""
    pyproject = tomllib.loads(
        (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    il_cfg = pyproject.get("tool", {}).get("importlinter", {})
    root_packages = il_cfg.get("root_packages", [])
    contracts = il_cfg.get("contracts", [])

    assert "media_storage" in root_packages, (
        "media_storage must be listed in [tool.importlinter].root_packages"
    )
    assert len(contracts) >= 2, (
        "Expected import-linter contracts for media_storage.domain and application"
    )

    source_modules = {
        mod for contract in contracts for mod in contract.get("source_modules", [])
    }
    assert "media_storage.domain" in source_modules
    assert "media_storage.application" in source_modules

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
