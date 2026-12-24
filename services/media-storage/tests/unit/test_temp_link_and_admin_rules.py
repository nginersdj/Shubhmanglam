"""Unit tests for temp-link, admin config, capacity & 24h error rules (1.1b#1-3)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from media_storage.domain.entities import TempAccessLink
from media_storage.domain.errors import InvalidFileError
from media_storage.domain.rules import (
    CapacityAlertEvaluator,
    RollingErrorCounter,
    compute_temp_link_decision,
    default_runtime_config,
    validate_admin_config_patch,
)


def test_1_1b_1_sliding_temp_link_expiry_rules() -> None:
    """1.1b#1: Sliding temp-link create, extend, no-shorten, boundary, custom TTL."""
    t0 = datetime(2026, 12, 25, 10, 0, 0, tzinfo=UTC)
    counter = 0

    def _next_token() -> str:
        nonlocal counter
        counter += 1
        return f"tok_{counter}"

    # (a) No existing link at T=0:00 -> mints new token expiring T=5:00
    d_new = compute_temp_link_decision(
        None,
        now_utc=t0,
        base_sec=300,
        extend_sec=180,
        token_factory=_next_token,
    )
    assert d_new.reused is False
    assert d_new.token == "tok_1"
    assert d_new.issued_at == t0
    assert d_new.expires_at == t0 + timedelta(minutes=5)
    assert d_new.last_extended_at == t0

    active_link = TempAccessLink(
        media_id="med_1",
        token=d_new.token,
        issued_at=d_new.issued_at,
        expires_at=d_new.expires_at,
        last_extended_at=d_new.last_extended_at,
    )

    # (b) Active link (exp T=5:00) at T=4:00 -> reuses token, extends to T=7:00
    t_4m = t0 + timedelta(minutes=4)
    d_ext = compute_temp_link_decision(
        active_link,
        now_utc=t_4m,
        base_sec=300,
        extend_sec=180,
        token_factory=_next_token,
    )
    assert d_ext.reused is True
    assert d_ext.token == "tok_1"
    assert d_ext.issued_at == t0
    assert d_ext.expires_at == t0 + timedelta(minutes=7)
    assert d_ext.last_extended_at == t_4m

    # (c) Active link (exp T=5:00) at T=0:10 -> reuses token, preserves T=5:00
    t_10s = t0 + timedelta(seconds=10)
    d_keep = compute_temp_link_decision(
        active_link,
        now_utc=t_10s,
        base_sec=300,
        extend_sec=180,
        token_factory=_next_token,
    )
    assert d_keep.reused is True
    assert d_keep.token == "tok_1"
    assert d_keep.expires_at == t0 + timedelta(minutes=5)
    assert d_keep.last_extended_at == t_10s

    # (d) Boundary T=5:00 and T=5:01 -> expired, mints fresh token for now + 300s
    t_5m = t0 + timedelta(minutes=5)
    d_boundary = compute_temp_link_decision(
        active_link,
        now_utc=t_5m,
        base_sec=300,
        extend_sec=180,
        token_factory=_next_token,
    )
    assert d_boundary.reused is False
    assert d_boundary.token == "tok_2"
    assert d_boundary.issued_at == t_5m
    assert d_boundary.expires_at == t_5m + timedelta(minutes=5)

    t_5m1s = t0 + timedelta(minutes=5, seconds=1)
    d_after = compute_temp_link_decision(
        active_link,
        now_utc=t_5m1s,
        base_sec=300,
        extend_sec=180,
        token_factory=_next_token,
    )
    assert d_after.reused is False
    assert d_after.token == "tok_3"
    assert d_after.expires_at == t_5m1s + timedelta(minutes=5)

    # (e) Custom base_sec=600, extend_sec=240
    d_custom_new = compute_temp_link_decision(
        None,
        now_utc=t0,
        base_sec=600,
        extend_sec=240,
        token_factory=_next_token,
    )
    assert d_custom_new.reused is False
    assert d_custom_new.expires_at == t0 + timedelta(seconds=600)

    custom_link = TempAccessLink(
        media_id="med_1",
        token=d_custom_new.token,
        issued_at=d_custom_new.issued_at,
        expires_at=d_custom_new.expires_at,
        last_extended_at=d_custom_new.last_extended_at,
    )
    t_8m = t0 + timedelta(minutes=8)
    d_custom_ext = compute_temp_link_decision(
        custom_link,
        now_utc=t_8m,
        base_sec=600,
        extend_sec=240,
        token_factory=_next_token,
    )
    assert d_custom_ext.reused is True
    assert d_custom_ext.token == custom_link.token
    assert d_custom_ext.expires_at == t_8m + timedelta(seconds=240)


def test_1_1b_2_admin_config_validation_and_capacity_thresholds() -> None:
    """1.1b#2: Valid/invalid admin patches and 79/80/90% capacity alert rate limit."""
    defaults = default_runtime_config()

    # Valid patches pass
    valid_patch = {
        "maintenance_mode": False,
        "writes_paused": True,
        "temp_link_base_sec": 600,
        "temp_link_extend_sec": 240,
        "capacity_warn_threshold_pct": 75,
        "capacity_critical_threshold_pct": 92,
        "categories": {
            **defaults["categories"],
            "paid_reports": {
                "enabled": True,
                "ttl_seconds": None,
                "max_size_bytes": None,
                "allowed_mime_types": ["application/pdf"],
            },
        },
    }
    validated = validate_admin_config_patch(valid_patch, defaults)
    assert validated["writes_paused"] is True
    assert validated["temp_link_base_sec"] == 600
    assert "paid_reports" in validated["categories"]

    # Invalid patches raise InvalidFileError ("Invalid File / Limit Exceeded")
    invalid_patches: list[dict[str, object]] = [
        {"temp_link_base_sec": 0},
        {"temp_link_base_sec": -10},
        {"temp_link_extend_sec": 0},
        {"temp_link_extend_sec": -5},
        {"capacity_warn_threshold_pct": 95, "capacity_critical_threshold_pct": 90},
        {"capacity_warn_threshold_pct": 95},  # > default critical 90
        {"unknown_config_key": 123},
        {
            "categories": {
                "bad_ttl": {
                    "enabled": True,
                    "ttl_seconds": 0,
                    "max_size_bytes": None,
                    "allowed_mime_types": [],
                }
            }
        },
        {
            "categories": {
                "bad_size": {
                    "enabled": True,
                    "ttl_seconds": None,
                    "max_size_bytes": 0,
                    "allowed_mime_types": [],
                }
            }
        },
    ]
    for bad_patch in invalid_patches:
        with pytest.raises(InvalidFileError) as exc_info:
            validate_admin_config_patch(bad_patch, defaults)
        assert exc_info.value.domain_status == "Invalid File / Limit Exceeded"

    # Capacity threshold evaluation with 1/hour rate limit per level
    t0 = datetime(2026, 12, 25, 12, 0, 0, tzinfo=UTC)
    evaluator = CapacityAlertEvaluator(cooldown_seconds=3600)

    assert (
        evaluator.evaluate(
            used_pct=79.0,
            warn_threshold_pct=80,
            critical_threshold_pct=90,
            now_utc=t0,
        )
        is None
    )
    assert (
        evaluator.evaluate(
            used_pct=80.0,
            warn_threshold_pct=80,
            critical_threshold_pct=90,
            now_utc=t0,
        )
        == "storage_capacity_warning"
    )
    # Repeat warning within 1 hour is suppressed
    assert (
        evaluator.evaluate(
            used_pct=85.0,
            warn_threshold_pct=80,
            critical_threshold_pct=90,
            now_utc=t0 + timedelta(minutes=30),
        )
        is None
    )
    # Escalation to critical emits immediately
    assert (
        evaluator.evaluate(
            used_pct=90.0,
            warn_threshold_pct=80,
            critical_threshold_pct=90,
            now_utc=t0 + timedelta(minutes=31),
        )
        == "storage_capacity_critical"
    )
    # Repeat critical within 1 hour is suppressed
    assert (
        evaluator.evaluate(
            used_pct=95.0,
            warn_threshold_pct=80,
            critical_threshold_pct=90,
            now_utc=t0 + timedelta(minutes=45),
        )
        is None
    )
    # After 1 hour cooldown, warning can emit again
    assert (
        evaluator.evaluate(
            used_pct=82.0,
            warn_threshold_pct=80,
            critical_threshold_pct=90,
            now_utc=t0 + timedelta(hours=1, seconds=1),
        )
        == "storage_capacity_warning"
    )


def test_1_1b_3_rolling_24h_storage_error_counter() -> None:
    """1.1b#3: Rolling 24h storage error counter prunes entries older than 24 hours."""
    t_now = datetime(2026, 12, 25, 12, 0, 0, tzinfo=UTC)
    counter = RollingErrorCounter()
    counter.record(t_now - timedelta(hours=25))
    counter.record(t_now - timedelta(hours=23))
    counter.record(t_now)

    assert counter.count_24h(now=t_now) == 2
