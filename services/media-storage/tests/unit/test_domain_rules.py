"""Unit tests for media-storage pure domain rules and state machine (1.1a#1-1.1a#4)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from media_storage.domain.entities import CategoryRule
from media_storage.domain.errors import InvalidFileError
from media_storage.domain.rules import (
    DEFAULT_CATEGORIES,
    build_storage_key,
    resolve_file_type,
    resolve_ttl_seconds,
    validate_magic_bytes,
    validate_mime_type,
    validate_size_limit,
    validate_source_url,
)
from media_storage.domain.state_machine import (
    MediaLifecycleStatus,
    can_transition,
    is_effectively_expired,
)


def test_1_1a_1_storage_key_and_ttl_resolution() -> None:
    """1.1a#1: Deterministic storage key format and category/override TTL resolution."""
    now_utc = datetime(2026, 12, 24, 10, 0, 0, tzinfo=UTC)
    key = build_storage_key("chart_images", now_utc, "med_019abc123")
    assert key == "chart_images/2026/12/24/med_019abc123.bin"

    # Default v1 categories
    assert resolve_ttl_seconds("user_voice_notes", DEFAULT_CATEGORIES) == 2592000
    assert resolve_ttl_seconds("generated_voice_replies", DEFAULT_CATEGORIES) == 2592000
    assert resolve_ttl_seconds("chart_images", DEFAULT_CATEGORIES) is None

    # Explicit positive TTL override
    assert (
        resolve_ttl_seconds("chart_images", DEFAULT_CATEGORIES, ttl_override=600) == 600
    )

    # ttl_seconds <= 0 rejected
    for bad_ttl in (0, -1):
        with pytest.raises(InvalidFileError) as exc_info:
            resolve_ttl_seconds(
                "user_voice_notes", DEFAULT_CATEGORIES, ttl_override=bad_ttl
            )
        assert exc_info.value.domain_status == "Invalid File / Limit Exceeded"

    # Unknown category rejected
    with pytest.raises(InvalidFileError) as exc_unknown:
        resolve_ttl_seconds("unknown_cat", DEFAULT_CATEGORIES)
    assert exc_unknown.value.domain_status == "Invalid File / Limit Exceeded"

    # Disabled category rejected
    disabled_cats = {
        **DEFAULT_CATEGORIES,
        "disabled_cat": CategoryRule(enabled=False, ttl_seconds=3600),
    }
    with pytest.raises(InvalidFileError) as exc_disabled:
        resolve_ttl_seconds("disabled_cat", disabled_cats)
    assert exc_disabled.value.domain_status == "Invalid File / Limit Exceeded"


def test_1_1a_2_magic_bytes_mime_and_size_validation() -> None:
    """1.1a#2: Magic-byte headers for 6 MIME types, fallback MIME, allowlist, size."""
    valid_samples: list[tuple[str, bytes]] = [
        ("image/png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 16),
        ("image/jpeg", b"\xff\xd8\xff\xe0" + b"\x00" * 16),
        ("audio/ogg", b"OggS\x00\x02" + b"\x00" * 16),
        ("audio/mpeg", b"ID3\x03\x00" + b"\x00" * 16),
        ("audio/mpeg", b"\xff\xfb\x90\x00" + b"\x00" * 16),
        ("audio/mpeg", b"\xff\xf3\x90\x00" + b"\x00" * 16),
        ("audio/mpeg", b"\xff\xf2\x90\x00" + b"\x00" * 16),
        ("audio/wav", b"RIFF\x24\x00\x00\x00WAVEfmt "),
        ("application/pdf", b"%PDF-1.7\n" + b"\x00" * 8),
    ]
    for mime, payload in valid_samples:
        validate_magic_bytes(mime, payload)

    # Mismatched headers raise InvalidFileError
    mismatched_samples: list[tuple[str, bytes]] = [
        ("image/png", b"NOT_A_PNG_HEADER"),
        ("image/jpeg", b"\x89PNG\r\n\x1a\n"),
        ("audio/ogg", b"ID3\x03\x00"),
        ("audio/mpeg", b"OggS\x00\x02"),
        ("audio/wav", b"RIFF\x24\x00\x00\x00AVI "),
        ("application/pdf", b"<html>not pdf</html>"),
    ]
    for mime, payload in mismatched_samples:
        with pytest.raises(InvalidFileError) as exc_info:
            validate_magic_bytes(mime, payload)
        assert exc_info.value.domain_status == "Invalid File / Limit Exceeded"

    # Absent file_type falls back to application/octet-stream (skips magic check)
    assert resolve_file_type(None, None) == "application/octet-stream"
    assert resolve_file_type(None, "audio/ogg; codecs=opus") == "audio/ogg"
    assert resolve_file_type("image/png", "application/octet-stream") == "image/png"
    validate_magic_bytes("application/octet-stream", b"arbitrary binary content")

    # Disallowed MIME when allowed_mime_types is non-empty
    restricted = CategoryRule(
        enabled=True,
        ttl_seconds=None,
        max_size_bytes=16,
        allowed_mime_types=("image/png",),
    )
    validate_mime_type("image/png", restricted)
    with pytest.raises(InvalidFileError):
        validate_mime_type("audio/ogg", restricted)

    # Size limit check
    validate_size_limit(16, restricted)
    with pytest.raises(InvalidFileError):
        validate_size_limit(17, restricted)


def test_1_1a_3_ssrf_source_url_validation() -> None:
    """1.1a#3: SSRF guard blocks non-HTTPS and private/loopback/link-local/ULA URLs."""
    blocked_urls = [
        "http://example.com/a.ogg",
        "https://127.0.0.1/a.ogg",
        "https://10.0.0.5/a.ogg",
        "https://169.254.169.254/latest",
        "https://[::1]/a.ogg",
        "https://[fc00::1]/a.ogg",
    ]
    for url in blocked_urls:
        with pytest.raises(InvalidFileError) as exc_info:
            validate_source_url(url, allow_private_urls=False)
        assert exc_info.value.http_status == 400
        assert exc_info.value.domain_status == "Invalid File / Limit Exceeded"

    # Public HTTPS URL passes when resolved to a public IP
    validate_source_url(
        "https://cdn.example.com/a.ogg",
        allow_private_urls=False,
        resolved_ips=["93.184.216.34"],
    )

    # Hostname resolving to a private IP is also blocked when allow_private_urls=False
    with pytest.raises(InvalidFileError):
        validate_source_url(
            "https://internal.example.com/a.ogg",
            allow_private_urls=False,
            resolved_ips=["10.0.0.5"],
        )

    # With allow_private_urls=True, private/local URLs are permitted
    validate_source_url("https://127.0.0.1/a.ogg", allow_private_urls=True)
    validate_source_url("https://10.0.0.5/a.ogg", allow_private_urls=True)
    validate_source_url("http://127.0.0.1:9000/a.ogg", allow_private_urls=True)


def test_1_1a_4_media_lifecycle_state_machine() -> None:
    """1.1a#4: MediaLifecycleStatus transitions and lazy expiry evaluation."""
    assert can_transition(MediaLifecycleStatus.ACTIVE, MediaLifecycleStatus.DELETED)
    assert can_transition(MediaLifecycleStatus.ACTIVE, MediaLifecycleStatus.EXPIRED)

    assert not can_transition(MediaLifecycleStatus.DELETED, MediaLifecycleStatus.ACTIVE)
    assert not can_transition(MediaLifecycleStatus.EXPIRED, MediaLifecycleStatus.ACTIVE)
    assert not can_transition(
        MediaLifecycleStatus.DELETED, MediaLifecycleStatus.EXPIRED
    )
    assert not can_transition(
        MediaLifecycleStatus.EXPIRED, MediaLifecycleStatus.DELETED
    )

    now_utc = datetime(2026, 12, 24, 12, 0, 0, tzinfo=UTC)
    assert not is_effectively_expired(MediaLifecycleStatus.ACTIVE, None, now_utc)
    assert not is_effectively_expired(
        MediaLifecycleStatus.ACTIVE, now_utc + timedelta(seconds=1), now_utc
    )
    assert is_effectively_expired(MediaLifecycleStatus.ACTIVE, now_utc, now_utc)
    assert is_effectively_expired(
        MediaLifecycleStatus.ACTIVE, now_utc - timedelta(seconds=1), now_utc
    )
    assert is_effectively_expired(MediaLifecycleStatus.DELETED, None, now_utc)
    assert is_effectively_expired(MediaLifecycleStatus.EXPIRED, None, now_utc)
