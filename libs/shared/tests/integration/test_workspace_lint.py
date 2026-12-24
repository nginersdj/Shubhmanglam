"""Integration test for workspace lint & type checking (Case shared#9)."""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_shared_9_make_lint_passes_with_libs_shared() -> None:
    """shared#9: make lint exits 0 across ruff, mypy --strict, and import-linter."""
    assert (REPO_ROOT / "libs" / "shared" / "pyproject.toml").is_file()

    result = subprocess.run(
        ["make", "lint"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert result.returncode == 0, (
        f"make lint failed (rc={result.returncode}):\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
