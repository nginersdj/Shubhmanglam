"""Use case for delayed_flow_jobs worker execution."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol

from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id
from shared.logging import get_logger

from conversation_brain.domain.copy import MessageKey, render_reply
from conversation_brain.domain.entities import DelayedFlowJob
from conversation_brain.domain.flows.transitions import StageTransitionGuard
from conversation_brain.domain.state_machine import DelayedJobStatus, FlowStage
from conversation_brain.ports.clients import MessagingGatewayClient
from conversation_brain.ports.repositories import BrainUnitOfWork

logger = get_logger("conversation_brain.application.delayed_flow")

_JOB_LEASE_SECONDS = 120
_MAX_JOB_ATTEMPTS = 3


class PostPaymentReadingStarter(Protocol):
    async def start_post_payment_reading(
        self,
        *,
        user_id: str,
        question: str,
        job_id: str,
        pre_payment_confirmed: bool = False,
    ) -> None: ...


class DelayedFlowUseCase:
    """Executes due post_payment_settle and paid_probe_timeout jobs."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], BrainUnitOfWork],
        gateway_client: MessagingGatewayClient,
        reading_orchestrator: PostPaymentReadingStarter,
        config_store: RuntimeConfigStore,
        stage_guard: StageTransitionGuard | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._gateway_client = gateway_client
        self._reading_orchestrator = reading_orchestrator
        self._config_store = config_store
        self._stage_guard = stage_guard or StageTransitionGuard(strict=False)
        self._clock = clock

    async def run_due_jobs(self, *, limit: int = 20) -> int:
        now = self._clock()
        async with self._uow_factory() as uow:
            jobs = await uow.delayed_jobs.claim_due_jobs(
                now=now,
                lease_seconds=_JOB_LEASE_SECONDS,
                limit=limit,
            )
            await uow.commit()

        paid_probe_enabled = bool(await self._config_store.get("paid_probe_enabled"))
        paid_probe_timeout_sec = int(
            await self._config_store.get("paid_probe_timeout_sec")
        )

        processed = 0
        for job in jobs:
            processed += 1
            try:
                await self._execute_job(
                    job=job,
                    now=now,
                    paid_probe_enabled=paid_probe_enabled,
                    paid_probe_timeout_sec=paid_probe_timeout_sec,
                )
            except Exception as exc:
                terminal = job.attempts >= _MAX_JOB_ATTEMPTS
                logger.warning(
                    "delayed_flow_job_failed",
                    job_id=job.job_id,
                    user_id=job.user_id,
                    job_type=job.job_type,
                    attempts=job.attempts,
                    terminal=terminal,
                    error_type=type(exc).__name__,
                )
                async with self._uow_factory() as uow:
                    job.status = (
                        DelayedJobStatus.CANCELLED
                        if terminal
                        else DelayedJobStatus.PENDING
                    )
                    job.locked_until = None
                    await uow.delayed_jobs.save(job)
                    await uow.commit()

        return processed

    async def _execute_job(
        self,
        *,
        job: DelayedFlowJob,
        now: datetime,
        paid_probe_enabled: bool,
        paid_probe_timeout_sec: int,
    ) -> None:
        async with self._uow_factory() as uow:
            user = await uow.users.get_by_id(job.user_id)
            state = await uow.states.get(job.user_id)

        if user is None or user.is_opted_out:
            await self._mark_job(job, DelayedJobStatus.SKIPPED_UNREACHABLE)
            return

        if job.job_type == "post_payment_settle":
            try:
                reach = await self._gateway_client.check_reachability(
                    channel=user.channel,
                    channel_user_id=user.channel_user_id,
                )
            except Exception:
                await self._mark_job(job, DelayedJobStatus.SKIPPED_UNREACHABLE)
                return

            if not reach.reachable:
                await self._mark_job(job, DelayedJobStatus.SKIPPED_UNREACHABLE)
                return

            question = (
                state.pending_payment_question
                if state is not None and state.pending_payment_question
                else render_reply(MessageKey.PROBING_POST_PAYMENT_DEFAULT_QUESTION).text
            )
            pre_payment_confirmed = bool(
                job.payload_json.get("pre_payment_confirmed", False)
            )

            if paid_probe_enabled:
                await self._gateway_client.send_message(
                    channel=user.channel,
                    channel_user_id=user.channel_user_id,
                    message_type="text",
                    idempotency_key=f"msg:paidprobe:{job.job_id}:a1",
                    text=render_reply(MessageKey.PROBING_PAID_PROBE).text,
                )
                async with self._uow_factory() as uow:
                    locked_state = await uow.states.get_for_update(job.user_id)
                    if locked_state is not None:
                        self._stage_guard.transition(
                            locked_state,
                            FlowStage.PAID_PROBING,
                            reason="post_payment_paid_probe",
                        )
                        await uow.states.save(locked_state)
                    await uow.delayed_jobs.create(
                        DelayedFlowJob(
                            job_id=generate_id("djob_"),
                            user_id=job.user_id,
                            job_type="paid_probe_timeout",
                            payload_json={
                                "question": question,
                                "pre_payment_confirmed": pre_payment_confirmed,
                            },
                            run_at=now + timedelta(seconds=paid_probe_timeout_sec),
                            status=DelayedJobStatus.PENDING,
                            created_at=now,
                        )
                    )
                    job.status = DelayedJobStatus.COMPLETED
                    job.locked_until = None
                    await uow.delayed_jobs.save(job)
                    await uow.commit()
                return

            await self._reading_orchestrator.start_post_payment_reading(
                user_id=job.user_id,
                question=question,
                job_id=job.job_id,
                pre_payment_confirmed=pre_payment_confirmed,
            )
            await self._mark_job(job, DelayedJobStatus.COMPLETED)
            return

        if job.job_type == "paid_probe_timeout":
            question = str(
                job.payload_json.get("question")
                or (
                    state.pending_payment_question
                    if state is not None and state.pending_payment_question
                    else render_reply(
                        MessageKey.PROBING_POST_PAYMENT_DEFAULT_QUESTION
                    ).text
                )
            )
            pre_payment_confirmed = bool(
                job.payload_json.get("pre_payment_confirmed", False)
            )
            await self._reading_orchestrator.start_post_payment_reading(
                user_id=job.user_id,
                question=question,
                job_id=job.job_id,
                pre_payment_confirmed=pre_payment_confirmed,
            )
            await self._mark_job(job, DelayedJobStatus.COMPLETED)
            return

        await self._mark_job(job, DelayedJobStatus.COMPLETED)

    async def _mark_job(
        self,
        job: DelayedFlowJob,
        status: DelayedJobStatus,
    ) -> None:
        async with self._uow_factory() as uow:
            job.status = status
            job.locked_until = None
            await uow.delayed_jobs.save(job)
            await uow.commit()
