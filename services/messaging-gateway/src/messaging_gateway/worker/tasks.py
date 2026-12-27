"""Thin async worker task handlers delegating to application use cases."""

from __future__ import annotations

from messaging_gateway.application.dispatch_outbox_use_case import (
    DispatchOutboxUseCase,
)
from messaging_gateway.application.fetch_voice_media_use_case import (
    FetchVoiceMediaUseCase,
)
from messaging_gateway.application.flush_burst_use_case import (
    FlushBurstUseCase,
)
from messaging_gateway.application.prune_records_use_case import (
    PruneRecordsUseCase,
)


async def run_fetch_pending_voice(use_case: FetchVoiceMediaUseCase) -> int:
    return await use_case.execute_once()


async def run_flush_due_bursts(use_case: FlushBurstUseCase) -> int:
    return await use_case.execute_once()


async def run_sweep_stuck_voice(use_case: FlushBurstUseCase) -> int:
    return await use_case.sweep_stuck_voice()


async def run_dispatch_outbox(use_case: DispatchOutboxUseCase) -> int:
    return await use_case.execute_once()


async def run_daily_prune(use_case: PruneRecordsUseCase) -> int:
    counts = await use_case.execute()
    return sum(counts.values())
