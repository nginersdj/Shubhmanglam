"""Hold lifecycle use cases: Reserve, Heartbeat, Commit, Release, Orphan Sweep."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.ids import generate_id

from orders_payments.application._helpers import (
    allocate_and_debit_fifo_lots,
    ensure_service_enabled,
    lock_or_create_wallet,
    normalize_optional_profile_id,
    replay_idempotency,
    require_non_empty,
    save_idempotency_200,
    utc_now,
)
from orders_payments.application.dto import (
    CommitHoldCommand,
    CommitHoldResult,
    HeartbeatHoldCommand,
    HeartbeatHoldResult,
    ReleaseHoldCommand,
    ReleaseHoldResult,
    ReleaseOrphanHoldsResult,
    ReserveHoldCommand,
    ReserveHoldResult,
)
from orders_payments.domain.entities import (
    ActionType,
    CallbackOutboxEntry,
    CreditHold,
    CreditHoldStatus,
    CreditLedgerEntry,
    LedgerEntryType,
    OutboxStatus,
    ServiceOrder,
    ServiceOrderStatus,
    UnlockedProfile,
)
from orders_payments.domain.errors import (
    HoldAlreadyActiveError,
    HoldExpiredOrNotFoundError,
    InvalidInputError,
)
from orders_payments.domain.ledger_rules import (
    compute_request_hash,
    is_hold_ceiling_exceeded,
    parse_lot_allocations,
)
from orders_payments.domain.state_machine import (
    assert_credit_hold_transition,
    assert_service_order_transition,
)
from orders_payments.ports.repositories import OrdersUnitOfWork

_HOLD_ACTIONS: frozenset[ActionType] = frozenset(
    {
        ActionType.INITIAL_OVERVIEW,
        ActionType.DEEP_QUESTION,
        ActionType.PROFILE_UNLOCK_AND_READING,
    }
)
_OP_RESERVE = "reserve_hold"
_OP_COMMIT = "commit_hold"
_OP_RELEASE = "release_hold"
_CREDITS_RELEASED_ENDPOINT = "/v1/callbacks/credits-released"


def _serialize_reserve(res: ReserveHoldResult) -> dict[str, Any]:
    return {
        "hold_id": res.hold_id,
        "service_order_id": res.service_order_id,
        "credits_held": res.credits_held,
        "available_credits": res.available_credits,
        "held_credits": res.held_credits,
        "expires_at": res.expires_at.isoformat(),
        "orphan_timeout_sec": res.orphan_timeout_sec,
    }


def _deserialize_reserve(payload: dict[str, Any]) -> ReserveHoldResult:
    return ReserveHoldResult(
        hold_id=str(payload["hold_id"]),
        service_order_id=str(payload["service_order_id"]),
        credits_held=int(payload["credits_held"]),
        available_credits=int(payload["available_credits"]),
        held_credits=int(payload["held_credits"]),
        expires_at=datetime.fromisoformat(str(payload["expires_at"])),
        orphan_timeout_sec=int(payload["orphan_timeout_sec"]),
    )


def _serialize_commit(res: CommitHoldResult) -> dict[str, Any]:
    return {
        "hold_id": res.hold_id,
        "service_order_id": res.service_order_id,
        "status": res.status,
        "credits_committed": res.credits_committed,
        "available_credits": res.available_credits,
        "held_credits": res.held_credits,
    }


def _deserialize_commit(payload: dict[str, Any]) -> CommitHoldResult:
    return CommitHoldResult(
        hold_id=str(payload["hold_id"]),
        service_order_id=str(payload["service_order_id"]),
        status=str(payload["status"]),
        credits_committed=int(payload["credits_committed"]),
        available_credits=int(payload["available_credits"]),
        held_credits=int(payload["held_credits"]),
    )


def _serialize_release(res: ReleaseHoldResult) -> dict[str, Any]:
    return {
        "hold_id": res.hold_id,
        "service_order_id": res.service_order_id,
        "status": res.status,
        "credits_released": res.credits_released,
        "available_credits": res.available_credits,
        "held_credits": res.held_credits,
    }


def _deserialize_release(payload: dict[str, Any]) -> ReleaseHoldResult:
    return ReleaseHoldResult(
        hold_id=str(payload["hold_id"]),
        service_order_id=str(payload["service_order_id"]),
        status=str(payload["status"]),
        credits_released=int(payload["credits_released"]),
        available_credits=int(payload["available_credits"]),
        held_credits=int(payload["held_credits"]),
    )


async def _release_active_hold_in_uow(
    uow: OrdersUnitOfWork,
    hold: CreditHold,
    *,
    now: datetime,
    target_status: CreditHoldStatus,
    release_reason: str,
    note: str | None,
    actor: str,
    ledger_reason: str,
    trace_id: str,
    turn_id: str | None,
) -> tuple[int, int]:
    """Restore FIFO lots & wallet, close hold/order, append ledger & outbox."""
    wallet = await uow.wallets.get_for_update(hold.user_id)
    if wallet is None:
        raise RuntimeError(f"Missing wallet for hold user_id={hold.user_id}")

    allocations = parse_lot_allocations(hold.lot_allocations_json)
    for alloc in allocations:
        lot = await uow.wallets.get_lot_for_update(alloc.lot_id)
        if lot is None:
            raise RuntimeError(f"Missing credit lot {alloc.lot_id} for hold {hold.id}")
        lot.remaining_credits += alloc.credits_taken
        await uow.wallets.update_lot(lot)

    wallet.available_credits += hold.credits_held
    wallet.held_credits -= hold.credits_held
    wallet.updated_at = now
    await uow.wallets.save(wallet)

    assert_credit_hold_transition(hold.status, target_status)
    hold.status = target_status
    hold.release_reason = release_reason
    hold.closed_at = now
    hold.updated_at = now
    await uow.holds.save(hold)

    service_order = await uow.service_orders.get_for_update(hold.service_order_id)
    if service_order is not None:
        assert_service_order_transition(
            service_order.status, ServiceOrderStatus.RELEASED
        )
        service_order.status = ServiceOrderStatus.RELEASED
        service_order.updated_at = now
        await uow.service_orders.save(service_order)

    await uow.wallets.append_ledger(
        CreditLedgerEntry(
            id=generate_id("ldg_"),
            user_id=hold.user_id,
            entry_type=LedgerEntryType.RELEASE,
            credits_delta=hold.credits_held,
            held_delta=-hold.credits_held,
            balance_available_after=wallet.available_credits,
            balance_held_after=wallet.held_credits,
            hold_id=hold.id,
            service_order_id=hold.service_order_id,
            actor=actor,
            reason=ledger_reason,
            created_at=now,
        )
    )

    resolved_trace_id = trace_id.strip() if trace_id and trace_id.strip() else ""
    await uow.outbox.add(
        CallbackOutboxEntry(
            id=generate_id("obx_"),
            event_id=generate_id("evt_"),
            event_type="credits.released",
            target_endpoint=_CREDITS_RELEASED_ENDPOINT,
            trace_id=resolved_trace_id or generate_id("trc_"),
            turn_id=turn_id or hold.turn_id,
            payload_json={
                "hold_id": hold.id,
                "user_id": hold.user_id,
                "credits_released": hold.credits_held,
                "new_available_balance": wallet.available_credits,
                "release_reason": release_reason,
                "note": note,
            },
            status=OutboxStatus.PENDING,
            attempts=0,
            run_at=now,
            created_at=now,
            updated_at=now,
        )
    )
    return wallet.available_credits, wallet.held_credits


class ReserveHoldUseCase:
    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def execute(self, cmd: ReserveHoldCommand) -> ReserveHoldResult:
        user_id = require_non_empty(cmd.user_id, "user_id")
        idempotency_key = require_non_empty(cmd.idempotency_key, "X-Idempotency-Key")
        if cmd.action_type not in _HOLD_ACTIONS:
            raise InvalidInputError(
                f"action_type={cmd.action_type.value} is not valid for credit holds"
            )
        profile_id = normalize_optional_profile_id(
            cmd.profile_id,
            required=cmd.action_type == ActionType.PROFILE_UNLOCK_AND_READING,
            reason="profile_id is required for profile_unlock_and_reading",
        )
        request_hash = compute_request_hash(
            {
                "user_id": user_id,
                "action_type": cmd.action_type.value,
                "profile_id": profile_id,
            }
        )

        async with self._uow_factory() as uow:
            await ensure_service_enabled(uow)
            now = self._clock()

            replayed = await replay_idempotency(
                uow,
                operation=_OP_RESERVE,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                deserializer=_deserialize_reserve,
                now=now,
            )
            if replayed is not None:
                return replayed

            wallet = await lock_or_create_wallet(uow, user_id, now)

            replayed = await replay_idempotency(
                uow,
                operation=_OP_RESERVE,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                deserializer=_deserialize_reserve,
                now=now,
            )
            if replayed is not None:
                return replayed

            if cmd.action_type == ActionType.PROFILE_UNLOCK_AND_READING:
                assert profile_id is not None
                existing_unlock = await uow.wallets.get_unlocked_profile(
                    user_id, profile_id
                )
                if existing_unlock is not None:
                    raise InvalidInputError(
                        f"Profile {profile_id} is already unlocked; "
                        "use deep_question instead"
                    )

            existing_active = await uow.holds.get_active_for_user(user_id)
            if existing_active is not None:
                raise HoldAlreadyActiveError()

            catalog_item = await uow.catalog.get_item(cmd.action_type.value)
            if (
                catalog_item is None
                or not catalog_item.is_active
                or catalog_item.credits_amount <= 0
            ):
                raise InvalidInputError(
                    f"Unknown or inactive billable action: {cmd.action_type.value}"
                )

            credits_needed = catalog_item.credits_amount
            allocations = await allocate_and_debit_fifo_lots(
                uow,
                wallet,
                credits_needed,
                now=now,
                insufficient_message="Insufficient available credits to reserve hold",
            )
            wallet.held_credits += credits_needed
            wallet.updated_at = now
            await uow.wallets.save(wallet)

            orphan_timeout_minutes = int(
                await uow.config.get_value("hold_orphan_timeout_minutes", 10)
            )
            max_ceiling_minutes = int(
                await uow.config.get_value("hold_max_ceiling_minutes", 15)
            )
            expires_at = now + timedelta(minutes=max_ceiling_minutes)
            orphan_timeout_sec = orphan_timeout_minutes * 60

            service_order_id = generate_id("srv_")
            hold_id = generate_id("hld_")
            lot_allocations_json = [
                {"lot_id": alloc.lot_id, "credits": alloc.credits_taken}
                for alloc in allocations
            ]

            await uow.service_orders.add(
                ServiceOrder(
                    id=service_order_id,
                    user_id=user_id,
                    hold_id=hold_id,
                    action_type=cmd.action_type.value,
                    profile_id=profile_id,
                    turn_id=cmd.turn_id,
                    status=ServiceOrderStatus.HELD,
                    original_credits=credits_needed,
                    discount_credits=0,
                    final_credits=credits_needed,
                    applied_discounts_json=[],
                    created_at=now,
                    updated_at=now,
                )
            )
            await uow.holds.add(
                CreditHold(
                    id=hold_id,
                    user_id=user_id,
                    service_order_id=service_order_id,
                    action_type=cmd.action_type.value,
                    profile_id=profile_id,
                    turn_id=cmd.turn_id,
                    credits_held=credits_needed,
                    lot_allocations_json=lot_allocations_json,
                    status=CreditHoldStatus.ACTIVE,
                    last_heartbeat_at=now,
                    expires_at=expires_at,
                    created_at=now,
                    updated_at=now,
                )
            )
            await uow.wallets.append_ledger(
                CreditLedgerEntry(
                    id=generate_id("ldg_"),
                    user_id=user_id,
                    entry_type=LedgerEntryType.HOLD,
                    credits_delta=-credits_needed,
                    held_delta=credits_needed,
                    balance_available_after=wallet.available_credits,
                    balance_held_after=wallet.held_credits,
                    hold_id=hold_id,
                    service_order_id=service_order_id,
                    actor=cmd.caller_service,
                    reason=f"Reserve hold for {cmd.action_type.value}",
                    created_at=now,
                )
            )

            result = ReserveHoldResult(
                hold_id=hold_id,
                service_order_id=service_order_id,
                credits_held=credits_needed,
                available_credits=wallet.available_credits,
                held_credits=wallet.held_credits,
                expires_at=expires_at,
                orphan_timeout_sec=orphan_timeout_sec,
            )
            await save_idempotency_200(
                uow,
                operation=_OP_RESERVE,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                response_json=_serialize_reserve(result),
                now=now,
            )
            await uow.commit()
            return result


class HeartbeatHoldUseCase:
    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def execute(self, cmd: HeartbeatHoldCommand) -> HeartbeatHoldResult:
        hold_id = require_non_empty(cmd.hold_id, "hold_id")

        async with self._uow_factory() as uow:
            await ensure_service_enabled(uow)
            now = self._clock()

            hold = await uow.holds.get_for_update(hold_id)
            if (
                hold is None
                or hold.status != CreditHoldStatus.ACTIVE
                or is_hold_ceiling_exceeded(hold.expires_at, now=now)
            ):
                raise HoldExpiredOrNotFoundError()

            assert_credit_hold_transition(hold.status, CreditHoldStatus.ACTIVE)
            hold.last_heartbeat_at = now
            hold.updated_at = now
            await uow.holds.save(hold)

            service_order = await uow.service_orders.get_for_update(
                hold.service_order_id
            )
            if (
                service_order is not None
                and service_order.status == ServiceOrderStatus.HELD
            ):
                assert_service_order_transition(
                    service_order.status, ServiceOrderStatus.PREPARING
                )
                service_order.status = ServiceOrderStatus.PREPARING
                service_order.updated_at = now
                await uow.service_orders.save(service_order)

            remaining_ceiling_sec = max(0, int((hold.expires_at - now).total_seconds()))
            await uow.commit()
            return HeartbeatHoldResult(
                hold_id=hold.id,
                status=hold.status.value,
                last_heartbeat_at=hold.last_heartbeat_at,
                expires_at=hold.expires_at,
                remaining_ceiling_sec=remaining_ceiling_sec,
            )


class CommitHoldUseCase:
    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def execute(self, cmd: CommitHoldCommand) -> CommitHoldResult:
        hold_id = require_non_empty(cmd.hold_id, "hold_id")
        idempotency_key = require_non_empty(cmd.idempotency_key, "X-Idempotency-Key")
        request_hash = compute_request_hash({"hold_id": hold_id})

        async with self._uow_factory() as uow:
            now = self._clock()
            replayed = await replay_idempotency(
                uow,
                operation=_OP_COMMIT,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                deserializer=_deserialize_commit,
                now=now,
            )
            if replayed is not None:
                return replayed

            hold = await uow.holds.get_for_update(hold_id)

            replayed = await replay_idempotency(
                uow,
                operation=_OP_COMMIT,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                deserializer=_deserialize_commit,
                now=now,
            )
            if replayed is not None:
                return replayed

            if hold is None or hold.status != CreditHoldStatus.ACTIVE:
                raise HoldExpiredOrNotFoundError()

            wallet = await uow.wallets.get_for_update(hold.user_id)
            if wallet is None:
                raise RuntimeError(f"Missing wallet for hold user_id={hold.user_id}")

            assert_credit_hold_transition(hold.status, CreditHoldStatus.COMMITTED)
            hold.status = CreditHoldStatus.COMMITTED
            hold.closed_at = now
            hold.updated_at = now
            await uow.holds.save(hold)

            wallet.held_credits -= hold.credits_held
            wallet.updated_at = now
            await uow.wallets.save(wallet)

            service_order = await uow.service_orders.get_for_update(
                hold.service_order_id
            )
            if service_order is not None:
                assert_service_order_transition(
                    service_order.status, ServiceOrderStatus.DELIVERED
                )
                service_order.status = ServiceOrderStatus.DELIVERED
                service_order.updated_at = now
                await uow.service_orders.save(service_order)

            if (
                hold.action_type == ActionType.PROFILE_UNLOCK_AND_READING.value
                and hold.profile_id
            ):
                await uow.wallets.add_unlocked_profile(
                    UnlockedProfile(
                        user_id=hold.user_id,
                        profile_id=hold.profile_id,
                        service_order_id=hold.service_order_id,
                        unlocked_at=now,
                    )
                )

            await uow.wallets.append_ledger(
                CreditLedgerEntry(
                    id=generate_id("ldg_"),
                    user_id=hold.user_id,
                    entry_type=LedgerEntryType.COMMIT,
                    credits_delta=0,
                    held_delta=-hold.credits_held,
                    balance_available_after=wallet.available_credits,
                    balance_held_after=wallet.held_credits,
                    hold_id=hold.id,
                    service_order_id=hold.service_order_id,
                    actor=cmd.caller_service,
                    reason=f"Commit hold for {hold.action_type}",
                    created_at=now,
                )
            )

            result = CommitHoldResult(
                hold_id=hold.id,
                service_order_id=hold.service_order_id,
                status=hold.status.value,
                credits_committed=hold.credits_held,
                available_credits=wallet.available_credits,
                held_credits=wallet.held_credits,
            )
            await save_idempotency_200(
                uow,
                operation=_OP_COMMIT,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                response_json=_serialize_commit(result),
                now=now,
            )
            await uow.commit()
            return result


class ReleaseHoldUseCase:
    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def execute(self, cmd: ReleaseHoldCommand) -> ReleaseHoldResult:
        hold_id = require_non_empty(cmd.hold_id, "hold_id")
        idempotency_key = require_non_empty(cmd.idempotency_key, "X-Idempotency-Key")
        note = cmd.reason.strip() if cmd.reason and cmd.reason.strip() else None
        request_hash = compute_request_hash({"hold_id": hold_id, "reason": note})

        async with self._uow_factory() as uow:
            now = self._clock()
            replayed = await replay_idempotency(
                uow,
                operation=_OP_RELEASE,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                deserializer=_deserialize_release,
                now=now,
            )
            if replayed is not None:
                return replayed

            hold = await uow.holds.get_for_update(hold_id)

            replayed = await replay_idempotency(
                uow,
                operation=_OP_RELEASE,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                deserializer=_deserialize_release,
                now=now,
            )
            if replayed is not None:
                return replayed

            if hold is None or hold.status != CreditHoldStatus.ACTIVE:
                raise HoldExpiredOrNotFoundError()

            available_after, held_after = await _release_active_hold_in_uow(
                uow,
                hold,
                now=now,
                target_status=CreditHoldStatus.RELEASED,
                release_reason="caller_release",
                note=note,
                actor=cmd.caller_service,
                ledger_reason=(
                    f"Caller release for {hold.action_type}: {note}"
                    if note
                    else f"Caller release for {hold.action_type}"
                ),
                trace_id=cmd.trace_id,
                turn_id=cmd.turn_id,
            )

            result = ReleaseHoldResult(
                hold_id=hold.id,
                service_order_id=hold.service_order_id,
                status=hold.status.value,
                credits_released=hold.credits_held,
                available_credits=available_after,
                held_credits=held_after,
            )
            await save_idempotency_200(
                uow,
                operation=_OP_RELEASE,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                response_json=_serialize_release(result),
                now=now,
            )
            await uow.commit()
            return result


class ReleaseOrphanHoldsUseCase:
    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        alert_sink: AlertSink | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._uow_factory = uow_factory
        self._alert_sink = alert_sink
        self._clock = clock

    async def execute(self, *, limit: int = 100) -> ReleaseOrphanHoldsResult:
        now = self._clock()
        released_hold_ids: list[str] = []
        alerts_to_emit: list[AlertPayload] = []

        async with self._uow_factory() as uow:
            orphan_timeout_minutes = int(
                await uow.config.get_value("hold_orphan_timeout_minutes", 10)
            )
            orphan_cutoff = now - timedelta(minutes=orphan_timeout_minutes)
            expired_holds = await uow.holds.list_expired_active_for_update(
                orphan_cutoff=orphan_cutoff,
                now=now,
                limit=limit,
            )
            for hold in expired_holds:
                await _release_active_hold_in_uow(
                    uow,
                    hold,
                    now=now,
                    target_status=CreditHoldStatus.EXPIRED_RELEASED,
                    release_reason="timeout_auto_release",
                    note=None,
                    actor="orphan_hold_worker",
                    ledger_reason=f"Auto-release orphaned or expired hold {hold.id}",
                    trace_id=generate_id("trc_"),
                    turn_id=hold.turn_id,
                )
                released_hold_ids.append(hold.id)
                alerts_to_emit.append(
                    AlertPayload(
                        service="orders-payments",
                        severity="warning",
                        category="orphan_hold_auto_released",
                        message=(
                            f"Auto-released orphaned or ceiling-expired hold {hold.id}"
                        ),
                        context={
                            "hold_id": hold.id,
                            "user_id": hold.user_id,
                            "service_order_id": hold.service_order_id,
                            "credits_released": hold.credits_held,
                        },
                    )
                )
            await uow.commit()

        if self._alert_sink is not None:
            for alert in alerts_to_emit:
                await self._alert_sink.emit(alert)

        return ReleaseOrphanHoldsResult(
            released_count=len(released_hold_ids),
            released_hold_ids=released_hold_ids,
        )
