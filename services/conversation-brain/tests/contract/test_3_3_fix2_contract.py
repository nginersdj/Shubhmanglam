"""Contract tests for Task 3.3-fix2 (P8 verification fixes).

Covers cases 3.3-fix2#02 and 3.3-fix2#12.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml
from conversation_brain.application.process_turn_use_case import (
    _apply_verified_conv_v2_fields,
)
from conversation_brain.domain.entities import BirthProfile
from shared.ids import generate_id


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def test_3_3_fix2_02_conv_v2_time_accuracy_matches_astrology_openapi_enum() -> None:
    """Case 3.3-fix2#02: persisted time_accuracy is strictly in Kundli enum."""
    astro_yaml = (
        _repo_root() / "docs" / "tech" / "contracts" / "api" / "astrology-kundli.yaml"
    )
    spec = yaml.safe_load(astro_yaml.read_text(encoding="utf-8"))
    enum_values = spec["paths"]["/v1/kundlis"]["post"]["requestBody"]["content"][
        "application/json"
    ]["schema"]["properties"]["time_accuracy"]["enum"]
    allowed = set(enum_values)
    assert allowed == {"Exact", "Approximate"}

    for raw in ("exact", "EXACT", "approximate", "APPROXIMATE", "maybe", ""):
        profile = BirthProfile(
            profile_id=generate_id("prf_"),
            user_id=generate_id("usr_"),
            relationship="self",
            display_name="Ravi",
            birth_date=date(1992, 5, 10),
            time_accuracy="Approximate",
        )
        _apply_verified_conv_v2_fields(profile, {"time_accuracy": raw})
        assert profile.time_accuracy in allowed


def test_3_3_fix2_12_admin_metrics_requires_operator_id_header() -> None:
    """Case 3.3-fix2#12: /v1/admin/metrics references OperatorIdHeaderRequired."""
    spec = yaml.safe_load(
        (
            _repo_root()
            / "docs"
            / "tech"
            / "contracts"
            / "api"
            / "conversation-brain.yaml"
        ).read_text(encoding="utf-8")
    )
    params = spec["paths"]["/v1/admin/metrics"]["get"]["parameters"]
    refs = [p.get("$ref") for p in params if isinstance(p, dict)]
    assert "#/components/parameters/OperatorIdHeaderRequired" in refs
    assert "#/components/parameters/OperatorIdHeader" not in refs
    op_param = spec["components"]["parameters"]["OperatorIdHeaderRequired"]
    assert op_param["required"] is True
