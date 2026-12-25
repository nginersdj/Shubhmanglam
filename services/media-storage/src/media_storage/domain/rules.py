"""Pure domain rules for storage keys, TTLs, MIME/magic-bytes, size, and SSRF."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from media_storage.domain.entities import CategoryRule, TempAccessLink
from media_storage.domain.errors import InvalidFileError

IST_ZONE = ZoneInfo("Asia/Kolkata")
CLEANUP_BATCH_SIZE = 100
CLEANUP_LEASE_MINUTES = 15
CLEANUP_MAX_ATTEMPTS = 3
STALE_TEMP_LINK_RETENTION_HOURS = 24
IDEMPOTENCY_RETENTION_DAYS = 7

DEFAULT_CATEGORIES: dict[str, CategoryRule] = {
    "user_voice_notes": CategoryRule(
        enabled=True,
        ttl_seconds=2592000,
        max_size_bytes=None,
        allowed_mime_types=(),
    ),
    "generated_voice_replies": CategoryRule(
        enabled=True,
        ttl_seconds=2592000,
        max_size_bytes=None,
        allowed_mime_types=(),
    ),
    "chart_images": CategoryRule(
        enabled=True,
        ttl_seconds=None,
        max_size_bytes=None,
        allowed_mime_types=(),
    ),
}

_CATEGORY_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_MEDIA_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,48}$")
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

_ALLOWED_CONFIG_KEYS = frozenset(
    {
        "maintenance_mode",
        "writes_paused",
        "temp_link_base_sec",
        "temp_link_extend_sec",
        "source_fetch_timeout_sec",
        "source_fetch_max_retries",
        "cleanup_schedule_ist",
        "capacity_warn_threshold_pct",
        "capacity_critical_threshold_pct",
        "categories",
    }
)
_ALLOWED_CATEGORY_KEYS = frozenset(
    {"enabled", "ttl_seconds", "max_size_bytes", "allowed_mime_types"}
)


def default_runtime_config() -> dict[str, Any]:
    """Return seeded safe default runtime config per media-storage.md §12.2."""
    return {
        "maintenance_mode": False,
        "writes_paused": False,
        "temp_link_base_sec": 300,
        "temp_link_extend_sec": 180,
        "source_fetch_timeout_sec": 30,
        "source_fetch_max_retries": 2,
        "cleanup_schedule_ist": "02:00",
        "capacity_warn_threshold_pct": 80,
        "capacity_critical_threshold_pct": 90,
        "categories": {
            name: {
                "enabled": rule.enabled,
                "ttl_seconds": rule.ttl_seconds,
                "max_size_bytes": rule.max_size_bytes,
                "allowed_mime_types": list(rule.allowed_mime_types),
            }
            for name, rule in DEFAULT_CATEGORIES.items()
        },
    }


def parse_category_rules(raw: Mapping[str, Any]) -> dict[str, CategoryRule]:
    """Convert raw service_config categories map into typed CategoryRule objects."""
    parsed: dict[str, CategoryRule] = {}
    for name, cfg in raw.items():
        if not isinstance(cfg, Mapping):
            continue
        allowed = cfg.get("allowed_mime_types") or ()
        parsed[str(name)] = CategoryRule(
            enabled=bool(cfg.get("enabled", True)),
            ttl_seconds=(
                int(cfg["ttl_seconds"]) if cfg.get("ttl_seconds") is not None else None
            ),
            max_size_bytes=(
                int(cfg["max_size_bytes"])
                if cfg.get("max_size_bytes") is not None
                else None
            ),
            allowed_mime_types=tuple(str(m).strip().lower() for m in allowed),
        )
    return parsed


def build_storage_key(category: str, now_utc: datetime, media_id: str) -> str:
    """Build deterministic key <category>/<YYYY>/<MM>/<DD>/<media_id>.bin."""
    if not _CATEGORY_SLUG_RE.fullmatch(category):
        raise InvalidFileError(f"Invalid category slug: {category!r}")
    if not _MEDIA_ID_RE.fullmatch(media_id):
        raise InvalidFileError(f"Invalid media_id for storage key: {media_id!r}")
    date_part = now_utc.strftime("%Y/%m/%d")
    return f"{category}/{date_part}/{media_id}.bin"


def resolve_ttl_seconds(
    category: str,
    categories: Mapping[str, CategoryRule],
    ttl_override: int | None = None,
) -> int | None:
    """Validate category & resolve effective TTL seconds (None = No Expiry)."""
    rule = categories.get(category)
    if rule is None:
        raise InvalidFileError(f"Unknown media category: {category!r}")
    if not rule.enabled:
        raise InvalidFileError(f"Media category is disabled: {category!r}")
    if ttl_override is not None:
        if ttl_override <= 0:
            raise InvalidFileError("ttl_seconds must be a positive integer")
        return ttl_override
    return rule.ttl_seconds


def resolve_file_type(
    explicit_file_type: str | None,
    content_type: str | None,
) -> str:
    """Resolve MIME type with fallback to application/octet-stream."""
    for candidate in (explicit_file_type, content_type):
        if candidate is not None:
            normalized = candidate.split(";", 1)[0].strip().lower()
            if normalized:
                return normalized
    return "application/octet-stream"


def validate_mime_type(file_type: str, rule: CategoryRule) -> None:
    """Validate file_type against rule.allowed_mime_types when non-empty."""
    if not rule.allowed_mime_types:
        return
    normalized = file_type.split(";", 1)[0].strip().lower()
    allowed = {m.strip().lower() for m in rule.allowed_mime_types}
    if normalized not in allowed:
        raise InvalidFileError(
            f"MIME type {normalized!r} is not allowed for this category"
        )


def validate_magic_bytes(file_type: str, first_chunk: bytes) -> None:
    """Validate leading magic-byte header for known MIME types."""
    mime = file_type.split(";", 1)[0].strip().lower()
    if mime == "image/png":
        if not first_chunk.startswith(b"\x89PNG\r\n\x1a\n"):
            raise InvalidFileError("File header does not match image/png")
    elif mime == "image/jpeg":
        if not first_chunk.startswith(b"\xff\xd8\xff"):
            raise InvalidFileError("File header does not match image/jpeg")
    elif mime == "audio/ogg":
        if not first_chunk.startswith(b"OggS"):
            raise InvalidFileError("File header does not match audio/ogg")
    elif mime == "audio/mpeg":
        valid_mp3 = first_chunk.startswith(b"ID3") or first_chunk.startswith(
            (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")
        )
        if not valid_mp3:
            raise InvalidFileError("File header does not match audio/mpeg")
    elif mime == "audio/wav":
        valid_wav = (
            len(first_chunk) >= 12
            and first_chunk[:4] == b"RIFF"
            and first_chunk[8:12] == b"WAVE"
        )
        if not valid_wav:
            raise InvalidFileError("File header does not match audio/wav")
    elif mime == "application/pdf" and not first_chunk.startswith(b"%PDF-"):
        raise InvalidFileError("File header does not match application/pdf")


def validate_size_limit(total_bytes: int, rule: CategoryRule) -> None:
    """Validate total_bytes against rule.max_size_bytes when configured."""
    if rule.max_size_bytes is not None and total_bytes > rule.max_size_bytes:
        raise InvalidFileError(
            f"File size {total_bytes} exceeds limit of {rule.max_size_bytes} bytes"
        )


def is_blocked_ip(ip_str: str) -> bool:
    """Return True if IP address is private, loopback, link-local, ULA, or reserved."""
    ip = ipaddress.ip_address(ip_str)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_source_url(
    url: str,
    *,
    allow_private_urls: bool = False,
    resolved_ips: Sequence[str] | None = None,
) -> None:
    """Validate external source_url scheme and block private/loopback/link-local IPs."""
    parsed = urlsplit(url)
    scheme = parsed.scheme.lower()
    hostname = parsed.hostname
    if not hostname:
        raise InvalidFileError("source_url must include a valid host")

    if allow_private_urls:
        if scheme not in ("http", "https"):
            raise InvalidFileError("source_url must use http:// or https://")
        return

    if scheme != "https":
        raise InvalidFileError("source_url must use https://")

    host_lower = hostname.lower()
    if host_lower in ("localhost", "localhost.localdomain") or host_lower.endswith(
        ".localhost"
    ):
        raise InvalidFileError("source_url host is not permitted")

    try:
        if is_blocked_ip(hostname):
            raise InvalidFileError("source_url targets a blocked IP range")
    except ValueError:
        pass

    if resolved_ips is not None:
        for ip_str in resolved_ips:
            try:
                if is_blocked_ip(ip_str):
                    raise InvalidFileError("source_url resolves to a blocked IP range")
            except ValueError as exc:
                raise InvalidFileError(
                    f"Invalid resolved IP address: {ip_str!r}"
                ) from exc


def compute_request_hash(operation: str, payload: Mapping[str, Any]) -> str:
    """Compute canonical SHA-256 hash of non-secret request parameters."""
    canonical = json.dumps(
        {"operation": operation, "payload": payload},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class TempLinkDecision:
    """Result of sliding temp-link expiry evaluation."""

    token: str
    issued_at: datetime
    expires_at: datetime
    last_extended_at: datetime
    reused: bool


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_strict_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def compute_temp_link_decision(
    existing: TempAccessLink | None,
    *,
    now_utc: datetime,
    base_sec: int,
    extend_sec: int,
    token_factory: Callable[[], str],
) -> TempLinkDecision:
    """Compute sliding temp-link decision (REQ-MEDIA-007 / REQ-MEDIA-008)."""
    if existing is not None and existing.expires_at > now_utc:
        candidate = now_utc + timedelta(seconds=extend_sec)
        return TempLinkDecision(
            token=existing.token,
            issued_at=existing.issued_at,
            expires_at=max(existing.expires_at, candidate),
            last_extended_at=now_utc,
            reused=True,
        )
    return TempLinkDecision(
        token=token_factory(),
        issued_at=now_utc,
        expires_at=now_utc + timedelta(seconds=base_sec),
        last_extended_at=now_utc,
        reused=False,
    )


def _validate_categories_map(raw_categories: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(raw_categories, Mapping) or not raw_categories:
        raise InvalidFileError("categories must be a non-empty object")

    normalized: dict[str, dict[str, Any]] = {}
    for slug, cfg in raw_categories.items():
        if not isinstance(slug, str) or not _CATEGORY_SLUG_RE.fullmatch(slug):
            raise InvalidFileError(f"Invalid category slug: {slug!r}")
        if not isinstance(cfg, Mapping):
            raise InvalidFileError(f"Category config for {slug!r} must be an object")

        unknown = set(cfg.keys()) - _ALLOWED_CATEGORY_KEYS
        if unknown:
            raise InvalidFileError(
                f"Unknown category config keys for {slug!r}: {sorted(unknown)}"
            )

        enabled = cfg.get("enabled", True)
        if not isinstance(enabled, bool):
            raise InvalidFileError(f"categories.{slug}.enabled must be a boolean")

        ttl_seconds = cfg.get("ttl_seconds")
        if ttl_seconds is not None and (
            not _is_strict_int(ttl_seconds) or ttl_seconds <= 0
        ):
            raise InvalidFileError(
                f"categories.{slug}.ttl_seconds must be null or a positive integer"
            )

        max_size_bytes = cfg.get("max_size_bytes")
        if max_size_bytes is not None and (
            not _is_strict_int(max_size_bytes) or max_size_bytes <= 0
        ):
            raise InvalidFileError(
                f"categories.{slug}.max_size_bytes must be null or a positive integer"
            )

        raw_mimes = cfg.get("allowed_mime_types", [])
        if isinstance(raw_mimes, (str, bytes)) or not isinstance(raw_mimes, Sequence):
            raise InvalidFileError(
                f"categories.{slug}.allowed_mime_types must be a list of MIME strings"
            )
        mimes: list[str] = []
        for item in raw_mimes:
            if not isinstance(item, str) or not item.strip():
                raise InvalidFileError(
                    f"categories.{slug}.allowed_mime_types entries must be non-empty"
                )
            mimes.append(item.strip().lower())

        normalized[slug] = {
            "enabled": enabled,
            "ttl_seconds": ttl_seconds,
            "max_size_bytes": max_size_bytes,
            "allowed_mime_types": mimes,
        }
    return normalized


def validate_admin_config_patch(
    patch: Mapping[str, Any],
    current_config: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate and normalize partial runtime config patch (REQ-MEDIA-023)."""
    if not isinstance(patch, Mapping):
        raise InvalidFileError("Config patch payload must be a JSON object")

    unknown_keys = set(patch.keys()) - _ALLOWED_CONFIG_KEYS
    if unknown_keys:
        raise InvalidFileError(
            f"Unknown config key(s): {', '.join(sorted(str(k) for k in unknown_keys))}"
        )

    validated: dict[str, Any] = {}
    for key, value in patch.items():
        if key in ("maintenance_mode", "writes_paused"):
            if not isinstance(value, bool):
                raise InvalidFileError(f"{key} must be a boolean")
            validated[key] = value
        elif key in ("temp_link_base_sec", "temp_link_extend_sec"):
            if not _is_strict_int(value) or value <= 0:
                raise InvalidFileError(f"{key} must be a positive integer")
            validated[key] = value
        elif key == "source_fetch_timeout_sec":
            if not _is_strict_number(value) or value <= 0:
                raise InvalidFileError(f"{key} must be a positive number")
            validated[key] = value
        elif key == "source_fetch_max_retries":
            if not _is_strict_int(value) or value < 0:
                raise InvalidFileError(f"{key} must be a non-negative integer")
            validated[key] = value
        elif key == "cleanup_schedule_ist":
            if not isinstance(value, str) or not _HHMM_RE.fullmatch(value):
                raise InvalidFileError("cleanup_schedule_ist must be HH:MM (24-hour)")
            validated[key] = value
        elif key in (
            "capacity_warn_threshold_pct",
            "capacity_critical_threshold_pct",
        ):
            if not _is_strict_number(value) or value <= 0 or value > 100:
                raise InvalidFileError(f"{key} must be in (0, 100]")
            validated[key] = value
        elif key == "categories":
            validated[key] = _validate_categories_map(value)

    warn_pct = float(
        validated.get(
            "capacity_warn_threshold_pct",
            current_config.get("capacity_warn_threshold_pct", 80),
        )
    )
    critical_pct = float(
        validated.get(
            "capacity_critical_threshold_pct",
            current_config.get("capacity_critical_threshold_pct", 90),
        )
    )
    if warn_pct > critical_pct:
        raise InvalidFileError(
            "capacity_warn_threshold_pct must be <= capacity_critical_threshold_pct"
        )

    return validated


class CapacityAlertEvaluator:
    """Evaluate disk usage thresholds with 1/hour per-level rate limiting."""

    def __init__(self, *, cooldown_seconds: int = 3600) -> None:
        self._cooldown_seconds = cooldown_seconds
        self._last_emitted_at: dict[str, datetime] = {}

    def evaluate(
        self,
        *,
        used_pct: float,
        warn_threshold_pct: float,
        critical_threshold_pct: float,
        now_utc: datetime,
    ) -> str | None:
        """Return capacity alert category or None if below threshold / rate-limited."""
        if used_pct >= critical_threshold_pct:
            category = "storage_capacity_critical"
        elif used_pct >= warn_threshold_pct:
            category = "storage_capacity_warning"
        else:
            return None

        last_at = self._last_emitted_at.get(category)
        if last_at is not None and (now_utc - last_at) < timedelta(
            seconds=self._cooldown_seconds
        ):
            return None

        self._last_emitted_at[category] = now_utc
        return category


class RollingErrorCounter:
    """Process-local in-memory rolling 24h storage error counter."""

    def __init__(self, *, window_seconds: int = 86400) -> None:
        self._window_seconds = window_seconds
        self._timestamps: list[datetime] = []

    def _prune(self, now: datetime) -> None:
        cutoff = now - timedelta(seconds=self._window_seconds)
        self._timestamps = [ts for ts in self._timestamps if ts >= cutoff]

    def record(self, now: datetime) -> None:
        """Record a storage error timestamp."""
        self._timestamps.append(now)
        self._prune(now)

    def count_24h(self, now: datetime) -> int:
        """Return count of errors in the rolling 24h window."""
        self._prune(now)
        return len(self._timestamps)


@dataclass(frozen=True)
class CleanupScheduleSlot:
    """Resolved daily cleanup schedule slot in UTC."""

    scheduled_for_utc: datetime
    is_due: bool


def parse_cleanup_schedule_ist(schedule_ist: str) -> tuple[int, int]:
    """Parse and validate HH:MM 24-hour IST schedule string."""
    if not isinstance(schedule_ist, str) or not _HHMM_RE.fullmatch(schedule_ist):
        raise InvalidFileError(
            f"cleanup_schedule_ist must be HH:MM (24-hour), got {schedule_ist!r}"
        )
    hour_str, minute_str = schedule_ist.split(":", 1)
    return int(hour_str), int(minute_str)


def compute_cleanup_schedule_slot(
    now_utc: datetime,
    schedule_ist: str = "02:00",
) -> CleanupScheduleSlot:
    """Compute today's IST cleanup slot in UTC and whether it is due."""
    hour, minute = parse_cleanup_schedule_ist(schedule_ist)
    aware_utc = now_utc if now_utc.tzinfo is not None else now_utc.replace(tzinfo=UTC)
    now_ist = aware_utc.astimezone(IST_ZONE)
    slot_ist = now_ist.replace(hour=hour, minute=minute, second=0, microsecond=0)
    slot_utc = slot_ist.astimezone(UTC)
    return CleanupScheduleSlot(
        scheduled_for_utc=slot_utc,
        is_due=aware_utc >= slot_utc,
    )
