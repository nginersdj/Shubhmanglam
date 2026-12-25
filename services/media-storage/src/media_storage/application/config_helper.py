"""Typed runtime configuration loader for media-storage use cases."""

from __future__ import annotations

from dataclasses import dataclass

from shared.config_store import RuntimeConfigStore

from media_storage.domain.entities import CategoryRule
from media_storage.domain.rules import parse_category_rules


@dataclass(frozen=True)
class MediaRuntimeConfig:
    """Typed view of media-storage service_config keys."""

    maintenance_mode: bool
    writes_paused: bool
    temp_link_base_sec: int
    temp_link_extend_sec: int
    source_fetch_timeout_sec: float
    source_fetch_max_retries: int
    cleanup_schedule_ist: str
    capacity_warn_threshold_pct: float
    capacity_critical_threshold_pct: float
    categories: dict[str, CategoryRule]


async def load_runtime_config(
    config_store: RuntimeConfigStore,
) -> MediaRuntimeConfig:
    """Load and parse all media-storage runtime config keys."""
    raw = await config_store.get_all()
    raw_categories = raw.get("categories") or {}
    return MediaRuntimeConfig(
        maintenance_mode=bool(raw.get("maintenance_mode", False)),
        writes_paused=bool(raw.get("writes_paused", False)),
        temp_link_base_sec=int(raw.get("temp_link_base_sec", 300)),
        temp_link_extend_sec=int(raw.get("temp_link_extend_sec", 180)),
        source_fetch_timeout_sec=float(raw.get("source_fetch_timeout_sec", 30)),
        source_fetch_max_retries=int(raw.get("source_fetch_max_retries", 2)),
        cleanup_schedule_ist=str(raw.get("cleanup_schedule_ist", "02:00")),
        capacity_warn_threshold_pct=float(raw.get("capacity_warn_threshold_pct", 80)),
        capacity_critical_threshold_pct=float(
            raw.get("capacity_critical_threshold_pct", 90)
        ),
        categories=parse_category_rules(raw_categories),
    )
