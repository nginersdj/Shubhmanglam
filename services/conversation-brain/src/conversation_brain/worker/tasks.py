"""Thin worker tick entrypoints calling application use cases."""

from __future__ import annotations

from conversation_brain.application.crisis_checkin_use_case import CrisisCheckInUseCase
from conversation_brain.application.delayed_flow_use_case import DelayedFlowUseCase
from conversation_brain.application.dto import (
    CrisisCheckInBatchResult,
    OutboxBatchResult,
    ProcessTurnResult,
)
from conversation_brain.application.hold_settlement_outbox_use_case import (
    HoldSettlementOutboxUseCase,
)
from conversation_brain.application.outbound_notification_use_case import (
    OutboundNotificationUseCase,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase


async def run_turn_queue_tick(
    use_case: ProcessTurnUseCase,
) -> ProcessTurnResult | None:
    return await use_case.claim_and_process_next()


async def run_outbox_tick(
    use_case: HoldSettlementOutboxUseCase,
    *,
    limit: int = 20,
) -> OutboxBatchResult:
    return await use_case.process_due_items(limit=limit)


async def run_crisis_checkin_tick(
    use_case: CrisisCheckInUseCase,
    *,
    limit: int = 20,
) -> CrisisCheckInBatchResult:
    return await use_case.process_due_jobs(limit=limit)


async def run_delayed_flow_tick(
    use_case: DelayedFlowUseCase,
    *,
    limit: int = 20,
) -> int:
    return await use_case.run_due_jobs(limit=limit)


async def run_outbound_notification_tick(
    use_case: OutboundNotificationUseCase,
    *,
    limit: int = 20,
) -> int:
    return await use_case.run_due(limit=limit)
