"""Dedicated worker process entrypoint for conversation-brain (D-082, D-083)."""

from __future__ import annotations

import asyncio
import contextlib
import signal

from shared.logging import configure_logging, get_logger

from conversation_brain.bootstrap import build_container
from conversation_brain.settings import BrainSettings

logger = get_logger("conversation_brain.worker_main")


async def run_worker(
    *,
    settings: BrainSettings | None = None,
    stop_event: asyncio.Event | None = None,
) -> None:
    """Start the background worker pools and drain cleanly on SIGTERM/SIGINT."""
    resolved_settings = settings or BrainSettings()
    configure_logging("conversation-brain-worker")
    container = build_container(settings=resolved_settings)
    if container.seed_config_on_startup:
        await container.config_store.startup_seed()

    shutdown_event = stop_event or asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, shutdown_event.set)

    container.worker_runner.start()
    logger.info("conversation_brain_worker_started")
    try:
        await shutdown_event.wait()
    finally:
        logger.info("conversation_brain_worker_stopping")
        await container.worker_runner.stop()
        await container.shutdown()
        logger.info("conversation_brain_worker_stopped")


def main() -> None:
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
