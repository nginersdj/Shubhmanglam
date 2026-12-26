"""AdminUserUseCase for operator resume, routing, PII deletion, config & metrics."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.config_store import RuntimeConfigStore
from shared.logging import get_logger

from conversation_brain.application.dto import (
    DeleteUserResult,
    ResumeUserResult,
    UpdateRoutingResult,
)
from conversation_brain.domain.config_rules import validate_admin_config_patch
from conversation_brain.domain.errors import UserNotFoundError
from conversation_brain.ports.clients import MediaClient
from conversation_brain.ports.repositories import BrainUnitOfWork
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG

logger = get_logger("conversation_brain.application.admin_user")


class AdminUserUseCase:
    """Operator user controls (resume, routing override, PII deletion, config)."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], BrainUnitOfWork],
        media_client: MediaClient,
        alert_sink: AlertSink,
        config_store: RuntimeConfigStore | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._media_client = media_client
        self._alert_sink = alert_sink
        self._config_store = config_store

    async def resume(
        self,
        *,
        user_id: str,
        operator_id: str,
        trace_id: str,
    ) -> ResumeUserResult:
        async with self._uow_factory() as uow:
            user = await uow.users.get_by_id(user_id)
            if user is None:
                raise UserNotFoundError(user_id)
            user.abuse_paused = False
            user.abuse_strike_count = 0
            user.is_underage_blocked = False
            await uow.users.save(user)
            await uow.commit()

        logger.info(
            "admin_user_resumed",
            trace_id=trace_id,
            user_id=user_id,
            operator_id=operator_id,
            status="resumed",
        )
        return ResumeUserResult(
            user_id=user_id,
            abuse_paused=False,
            is_underage_blocked=False,
        )

    async def update_routing(
        self,
        *,
        user_id: str,
        tester_group: str | None,
        flow_override: str | None,
        operator_id: str,
        trace_id: str,
        update_tester_group: bool = True,
        update_flow_override: bool = True,
    ) -> UpdateRoutingResult:
        async with self._uow_factory() as uow:
            user = await uow.users.get_by_id(user_id)
            if user is None:
                raise UserNotFoundError(user_id)
            if update_tester_group:
                user.tester_group = tester_group
            if update_flow_override:
                user.flow_override = flow_override
            await uow.users.save(user)
            await uow.commit()
            saved_group = user.tester_group
            saved_override = user.flow_override

        logger.info(
            "admin_user_routing_updated",
            trace_id=trace_id,
            user_id=user_id,
            operator_id=operator_id,
            status="routing_updated",
        )
        return UpdateRoutingResult(
            user_id=user_id,
            tester_group=saved_group,
            flow_override=saved_override,
        )

    async def delete(
        self,
        *,
        user_id: str,
        operator_id: str,
        trace_id: str,
    ) -> DeleteUserResult:
        async with self._uow_factory() as uow:
            user = await uow.users.get_by_id(user_id)
            if user is None:
                raise UserNotFoundError(user_id)
            audio_media_ids = await uow.chat_messages.list_private_audio_media_ids(
                user_id
            )
            await uow.users.delete(user_id)
            await uow.commit()

        media_deleted_count = 0
        if audio_media_ids:
            try:
                batch_res = await self._media_client.batch_delete(
                    audio_media_ids,
                    idempotency_key=f"del-user:{user_id}",
                    trace_id=trace_id,
                )
                media_deleted_count = batch_res.deleted_count
            except Exception as exc:
                await self._alert_sink.emit(
                    AlertPayload(
                        service="conversation-brain",
                        severity="warning",
                        category="media_batch_delete_failed",
                        message=(
                            "Best-effort media batch_delete failed during user "
                            f"deletion: {type(exc).__name__}"
                        ),
                        context={
                            "user_id": user_id,
                            "operator_id": operator_id,
                            "trace_id": trace_id,
                            "media_count": len(audio_media_ids),
                        },
                    )
                )

        logger.info(
            "admin_user_deleted",
            trace_id=trace_id,
            user_id=user_id,
            operator_id=operator_id,
            status="deleted",
            media_deleted_count=media_deleted_count,
        )
        return DeleteUserResult(
            user_id=user_id,
            media_deleted_count=media_deleted_count,
        )

    async def get_config(self) -> dict[str, Any]:
        if self._config_store is None:
            return dict(DEFAULT_RUNTIME_CONFIG)
        return await self._config_store.get_all()

    async def patch_config(
        self,
        *,
        updates: dict[str, Any],
        operator_id: str,
        trace_id: str,
    ) -> dict[str, Any]:
        validate_admin_config_patch(updates, DEFAULT_RUNTIME_CONFIG)
        if self._config_store is None:
            raise RuntimeError("config_store is required for patch_config")
        await self._config_store.patch(updates, updated_by=operator_id)
        updated = await self._config_store.get_all()
        logger.info(
            "admin_config_patched",
            trace_id=trace_id,
            operator_id=operator_id,
            status="updated",
            keys=sorted(updates.keys()),
        )
        return updated

    async def get_metrics(self) -> dict[str, Any]:
        async with self._uow_factory() as uow:
            turn_counts = await uow.turn_queue.count_by_status()
            crisis_job_counts = await uow.crisis_jobs.count_by_status()
            shadow_trial_counts = await uow.shadow_trial_logs.count_by_mode()
        return {
            "turn_queue": turn_counts,
            "crisis_checkin_jobs": crisis_job_counts,
            "shadow_trial_logs": shadow_trial_counts,
        }
