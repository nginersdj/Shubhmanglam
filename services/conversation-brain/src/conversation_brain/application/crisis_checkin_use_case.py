"""CrisisCheckInUseCase: 30-minute self-harm care check-in worker use case."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from shared.alerts import AlertSink
from shared.config_store import RuntimeConfigStore
from shared.logging import get_logger

from conversation_brain.application.dto import CrisisCheckInBatchResult
from conversation_brain.domain.crisis_gate import build_crisis_checkin_message
from conversation_brain.domain.entities import CrisisCheckInJob
from conversation_brain.domain.state_machine import CrisisJobStatus
from conversation_brain.ports.clients import MessagingGatewayClient
from conversation_brain.ports.repositories import BrainUnitOfWork

_JOB_LEASE_SECONDS = 60

logger = get_logger("conversation_brain.application.crisis_checkin")


class CrisisCheckInUseCase:
    """Processes due 30-minute self-harm care check-in jobs."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], BrainUnitOfWork],
        gateway_client: MessagingGatewayClient,
        alert_sink: AlertSink,
        config_store: RuntimeConfigStore,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._gateway_client = gateway_client
        self._alert_sink = alert_sink
        self._config_store = config_store
        self._clock = clock

    async def process_due_jobs(self, *, limit: int = 20) -> CrisisCheckInBatchResult:
        now = self._clock()
        async with self._uow_factory() as uow:
            jobs = await uow.crisis_jobs.claim_due_jobs(
                now=now,
                lease_seconds=_JOB_LEASE_SECONDS,
                limit=limit,
            )
            await uow.commit()

        if not jobs:
            return CrisisCheckInBatchResult(
                processed=0,
                sent=0,
                skipped_unreachable=0,
                failed=0,
            )

        raw_helplines = await self._config_store.get("crisis_helplines")
        helplines = raw_helplines if isinstance(raw_helplines, dict) else None
        checkin_text = build_crisis_checkin_message(helplines)

        sent = 0
        skipped_unreachable = 0
        failed = 0

        for job in jobs:
            async with self._uow_factory() as uow:
                user = await uow.users.get_by_id(job.user_id)
            if user is None or user.is_opted_out:
                await self._finish_job(job, CrisisJobStatus.SKIPPED_UNREACHABLE, now)
                skipped_unreachable += 1
                continue

            try:
                reachability = await self._gateway_client.check_reachability(
                    channel=job.channel,
                    channel_user_id=job.channel_user_id,
                )
            except Exception as exc:
                logger.warning(
                    "crisis_checkin_reachability_error",
                    job_id=job.job_id,
                    user_id=job.user_id,
                    error_type=type(exc).__name__,
                )
                await self._finish_job(job, CrisisJobStatus.SKIPPED_UNREACHABLE, now)
                skipped_unreachable += 1
                continue

            if not reachability.reachable:
                await self._finish_job(job, CrisisJobStatus.SKIPPED_UNREACHABLE, now)
                skipped_unreachable += 1
                continue

            try:
                await self._gateway_client.send_message(
                    channel=job.channel,
                    channel_user_id=job.channel_user_id,
                    message_type="text",
                    idempotency_key=f"msg:{job.job_id}:checkin:a1",
                    text=checkin_text,
                    turn_id=job.turn_id,
                )
            except Exception as exc:
                logger.warning(
                    "crisis_checkin_send_error",
                    job_id=job.job_id,
                    user_id=job.user_id,
                    error_type=type(exc).__name__,
                )
                await self._finish_job(job, CrisisJobStatus.FAILED, now)
                failed += 1
                continue

            await self._finish_job(job, CrisisJobStatus.SENT, now)
            sent += 1

        return CrisisCheckInBatchResult(
            processed=len(jobs),
            sent=sent,
            skipped_unreachable=skipped_unreachable,
            failed=failed,
        )

    async def _finish_job(
        self,
        job: CrisisCheckInJob,
        status: CrisisJobStatus,
        completed_at: datetime,
    ) -> None:
        job.status = status
        job.locked_until = None
        job.completed_at = completed_at
        async with self._uow_factory() as uow:
            await uow.crisis_jobs.save(job)
            await uow.commit()
