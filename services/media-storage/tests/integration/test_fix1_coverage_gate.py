"""Integration test for Task 1.2-fix1 coverage gate (1.2-fix1#5)."""

from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_1_2_fix1_5_domain_and_application_coverage_at_least_80_percent(
    tmp_path: Path,
) -> None:
    """1.2-fix1#5: pytest-cov in dev deps and >=80% domain & application coverage."""
    pyproject = tomllib.loads(
        (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    dev_deps: list[str] = pyproject.get("dependency-groups", {}).get("dev", [])
    prefixes = ("pytest-cov>", "pytest-cov=", "pytest-cov<", "pytest-cov~")
    assert any(dep == "pytest-cov" or dep.startswith(prefixes) for dep in dev_deps), (
        f"Expected pytest-cov in root [dependency-groups] dev, got {dev_deps!r}"
    )

    cov_json_path = tmp_path / "coverage.json"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--cov=media_storage.domain",
            "--cov=media_storage.application",
            "--cov-fail-under=80",
            f"--cov-report=json:{cov_json_path}",
            "services/media-storage/tests/unit",
            "services/media-storage/tests/contract",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert result.returncode == 0, (
        f"pytest-cov gate failed (rc={result.returncode}):\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )

    assert cov_json_path.is_file(), "Expected coverage JSON report to be generated"
    report = json.loads(cov_json_path.read_text(encoding="utf-8"))
    files: dict[str, dict[str, dict[str, int]]] = report.get("files", {})

    def _pkg_pct(fragment: str) -> float:
        covered = 0
        statements = 0
        for path_str, info in files.items():
            normalized = path_str.replace("\\", "/")
            if fragment in normalized:
                summary = info["summary"]
                covered += int(summary["covered_lines"])
                statements += int(summary["num_statements"])
        assert statements > 0, f"No statements measured for {fragment}"
        return (covered / statements) * 100.0

    domain_pct = _pkg_pct("media_storage/domain/")
    application_pct = _pkg_pct("media_storage/application/")
    assert domain_pct >= 80.0, f"media_storage.domain coverage {domain_pct:.2f}% < 80%"
    assert application_pct >= 80.0, (
        f"media_storage.application coverage {application_pct:.2f}% < 80%"
    )
