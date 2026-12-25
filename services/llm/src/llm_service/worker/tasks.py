"""Background worker task entrypoints for llm_service."""

from __future__ import annotations

from shared.logging import get_logger

from llm_service.application.cache_cleanup_use_case import CacheCleanupUseCase


async def run_cache_cleanup_once(use_case: CacheCleanupUseCase) -> int | None:
    """Run one cache cleanup cycle, catching and logging sanitized errors."""
    logger = get_logger("llm_service.worker")
    try:
        deleted = await use_case.execute()
        logger.info(
            "cache_cleanup_completed",
            service="llm",
            deleted_count=deleted,
        )
        return deleted
    except Exception as exc:
        logger.error(
            "cache_cleanup_failed",
            service="llm",
            error_type=type(exc).__name__,
        )
        return None
