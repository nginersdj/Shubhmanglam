"""Thin worker task wrappers delegating to CleanupExpiredUseCase."""

from __future__ import annotations

from shared.logging import get_logger

from media_storage.application.cleanup_expired_use_case import CleanupExpiredUseCase
from media_storage.domain.entities import CleanupRun

_logger = get_logger("media_storage.worker")


async def run_scheduled_cleanup_task(
    use_case: CleanupExpiredUseCase,
) -> CleanupRun | None:
    """Invoke scheduled daily TTL cleanup via application use case."""
    try:
        run = await use_case.run_daily_cleanup()
        if run is not None:
            _logger.info(
                "worker_cleanup_tick_finished",
                run_id=run.run_id,
                status=run.status,
                files_deleted=run.files_deleted,
                bytes_reclaimed=run.bytes_reclaimed,
                error_count=run.error_count,
            )
        return run
    except Exception as exc:
        _logger.error(
            "worker_cleanup_tick_error",
            error=f"{type(exc).__name__}: {str(exc)[:500]}",
        )
        return None


async def run_temp_link_hygiene_task(
    use_case: CleanupExpiredUseCase,
) -> int:
    """Invoke periodic expired temp-link pruning via application use case."""
    try:
        pruned = await use_case.prune_stale_temp_links()
        if pruned > 0:
            _logger.info("worker_temp_link_hygiene_pruned", pruned_count=pruned)
        return pruned
    except Exception as exc:
        _logger.error(
            "worker_temp_link_hygiene_error",
            error=f"{type(exc).__name__}: {str(exc)[:500]}",
        )
        return 0
