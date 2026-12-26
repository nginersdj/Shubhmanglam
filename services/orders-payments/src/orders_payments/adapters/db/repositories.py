"""Async SQLAlchemy repository implementations for orders-payments."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import nullslast, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from orders_payments.adapters.db.models import (
    CallbackOutboxModel,
    CatalogItemModel,
    CreditGrantModel,
    CreditHoldModel,
    CreditLedgerEntryModel,
    DiscountRuleModel,
    IdempotencyRecordModel,
    ServiceConfigModel,
    ServiceOrderModel,
    UnlockedProfileModel,
    UserWalletModel,
)
from orders_payments.domain.entities import (
    CallbackOutboxEntry,
    CatalogItem,
    CreditHold,
    CreditHoldStatus,
    CreditLedgerEntry,
    CreditLot,
    DiscountRule,
    GrantSourceType,
    IdempotencyRecord,
    ItemKind,
    LedgerEntryType,
    OutboxStatus,
    ServiceOrder,
    ServiceOrderStatus,
    UnlockedProfile,
    UserWallet,
)
from orders_payments.domain.errors import HoldAlreadyActiveError


def _to_wallet(row: UserWalletModel) -> UserWallet:
    return UserWallet(
        user_id=row.user_id,
        available_credits=row.available_credits,
        held_credits=row.held_credits,
        welcome_granted=row.welcome_granted,
        free_edits_used=row.free_edits_used,
        paid_orders_count=row.paid_orders_count,
        locked_first_time_discount_id=row.locked_first_time_discount_id,
        is_anonymized=row.is_anonymized,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_lot(row: CreditGrantModel) -> CreditLot:
    return CreditLot(
        id=row.id,
        user_id=row.user_id,
        source_type=GrantSourceType(row.source_type),
        source_ref_id=row.source_ref_id,
        initial_credits=row.initial_credits,
        remaining_credits=row.remaining_credits,
        expires_at=row.expires_at,
        created_at=row.created_at,
    )


def _to_ledger(row: CreditLedgerEntryModel) -> CreditLedgerEntry:
    return CreditLedgerEntry(
        id=row.id,
        user_id=row.user_id,
        entry_type=LedgerEntryType(row.entry_type),
        credits_delta=row.credits_delta,
        held_delta=row.held_delta,
        balance_available_after=row.balance_available_after,
        balance_held_after=row.balance_held_after,
        hold_id=row.hold_id,
        payment_order_id=row.payment_order_id,
        service_order_id=row.service_order_id,
        actor=row.actor,
        reason=row.reason,
        metadata_json=dict(row.metadata_json or {}),
        created_at=row.created_at,
    )


def _to_catalog_item(row: CatalogItemModel) -> CatalogItem:
    return CatalogItem(
        id=row.id,
        item_kind=ItemKind(row.item_kind),
        display_name=row.display_name,
        description=row.description,
        badge=row.badge,
        display_order=row.display_order,
        is_active=row.is_active,
        price_minor=row.price_minor,
        mrp_minor=row.mrp_minor,
        currency=row.currency.strip(),
        credits_amount=row.credits_amount,
        default_expiry_days=row.default_expiry_days,
        metadata_json=dict(row.metadata_json or {}),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_discount_rule(row: DiscountRuleModel) -> DiscountRule:
    return DiscountRule(
        id=row.id,
        code=row.code,
        name=row.name,
        rule_type=row.rule_type,
        applies_to_kind=ItemKind(row.applies_to_kind),
        target_item_ids=(
            list(row.target_item_ids) if row.target_item_ids is not None else None
        ),
        discount_mode=row.discount_mode,
        discount_value=row.discount_value,
        is_stackable=row.is_stackable,
        allow_stack_with_exclusive=row.allow_stack_with_exclusive,
        priority=row.priority,
        min_floor_minor=row.min_floor_minor,
        min_floor_credits=row.min_floor_credits,
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        is_active=row.is_active,
    )


def _to_service_order(row: ServiceOrderModel) -> ServiceOrder:
    return ServiceOrder(
        id=row.id,
        user_id=row.user_id,
        hold_id=row.hold_id,
        action_type=row.action_type,
        profile_id=row.profile_id,
        turn_id=row.turn_id,
        status=ServiceOrderStatus(row.status),
        original_credits=row.original_credits,
        discount_credits=row.discount_credits,
        final_credits=row.final_credits,
        applied_discounts_json=list(row.applied_discounts_json or []),
        reversal_reason=row.reversal_reason,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_unlocked_profile(row: UnlockedProfileModel) -> UnlockedProfile:
    return UnlockedProfile(
        user_id=row.user_id,
        profile_id=row.profile_id,
        service_order_id=row.service_order_id,
        unlocked_at=row.unlocked_at,
    )


def _to_idempotency(row: IdempotencyRecordModel) -> IdempotencyRecord:
    return IdempotencyRecord(
        operation=row.operation,
        idempotency_key=row.idempotency_key,
        request_hash=row.request_hash.strip(),
        http_status=row.http_status,
        response_json=dict(row.response_json),
        created_at=row.created_at,
        expires_at=row.expires_at,
    )


def _to_credit_hold(row: CreditHoldModel) -> CreditHold:
    return CreditHold(
        id=row.id,
        user_id=row.user_id,
        service_order_id=row.service_order_id,
        action_type=row.action_type,
        profile_id=row.profile_id,
        turn_id=row.turn_id,
        credits_held=row.credits_held,
        lot_allocations_json=[dict(item) for item in (row.lot_allocations_json or [])],
        status=CreditHoldStatus(row.status),
        release_reason=row.release_reason,
        last_heartbeat_at=row.last_heartbeat_at,
        expires_at=row.expires_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
        closed_at=row.closed_at,
    )


def _to_outbox_entry(row: CallbackOutboxModel) -> CallbackOutboxEntry:
    return CallbackOutboxEntry(
        id=row.id,
        event_id=row.event_id,
        event_type=row.event_type,
        target_endpoint=row.target_endpoint,
        trace_id=row.trace_id,
        turn_id=row.turn_id,
        payload_json=dict(row.payload_json or {}),
        status=OutboxStatus(row.status),
        attempts=row.attempts,
        run_at=row.run_at,
        locked_until=row.locked_until,
        last_error=row.last_error,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SqlAlchemyWalletRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, user_id: str) -> UserWallet | None:
        stmt = select(UserWalletModel).where(UserWalletModel.user_id == user_id)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_wallet(row) if row is not None else None

    async def get_for_update(self, user_id: str) -> UserWallet | None:
        stmt = (
            select(UserWalletModel)
            .where(UserWalletModel.user_id == user_id)
            .with_for_update()
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_wallet(row) if row is not None else None

    async def insert_if_absent(self, wallet: UserWallet) -> bool:
        now = datetime.now(UTC)
        stmt = (
            insert(UserWalletModel)
            .values(
                user_id=wallet.user_id,
                available_credits=wallet.available_credits,
                held_credits=wallet.held_credits,
                welcome_granted=wallet.welcome_granted,
                free_edits_used=wallet.free_edits_used,
                paid_orders_count=wallet.paid_orders_count,
                locked_first_time_discount_id=wallet.locked_first_time_discount_id,
                is_anonymized=wallet.is_anonymized,
                created_at=wallet.created_at or now,
                updated_at=wallet.updated_at or now,
            )
            .on_conflict_do_nothing(index_elements=["user_id"])
            .returning(UserWalletModel.user_id)
        )
        inserted_id = (await self._session.execute(stmt)).scalar_one_or_none()
        return inserted_id is not None

    async def save(self, wallet: UserWallet) -> None:
        now = datetime.now(UTC)
        stmt = (
            update(UserWalletModel)
            .where(UserWalletModel.user_id == wallet.user_id)
            .values(
                available_credits=wallet.available_credits,
                held_credits=wallet.held_credits,
                welcome_granted=wallet.welcome_granted,
                free_edits_used=wallet.free_edits_used,
                paid_orders_count=wallet.paid_orders_count,
                locked_first_time_discount_id=wallet.locked_first_time_discount_id,
                is_anonymized=wallet.is_anonymized,
                updated_at=wallet.updated_at or now,
            )
        )
        await self._session.execute(stmt)

    async def list_active_lots_for_update(
        self,
        user_id: str,
        *,
        now: datetime,
    ) -> list[CreditLot]:
        stmt = (
            select(CreditGrantModel)
            .where(
                CreditGrantModel.user_id == user_id,
                CreditGrantModel.remaining_credits > 0,
                or_(
                    CreditGrantModel.expires_at.is_(None),
                    CreditGrantModel.expires_at > now,
                ),
            )
            .order_by(
                nullslast(CreditGrantModel.expires_at.asc()),
                CreditGrantModel.created_at.asc(),
                CreditGrantModel.id.asc(),
            )
            .with_for_update()
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_lot(row) for row in rows]

    async def add_lot(self, lot: CreditLot) -> None:
        self._session.add(
            CreditGrantModel(
                id=lot.id,
                user_id=lot.user_id,
                source_type=lot.source_type.value,
                source_ref_id=lot.source_ref_id,
                initial_credits=lot.initial_credits,
                remaining_credits=lot.remaining_credits,
                expires_at=lot.expires_at,
                created_at=lot.created_at,
            )
        )

    async def get_lot_for_update(self, lot_id: str) -> CreditLot | None:
        stmt = (
            select(CreditGrantModel)
            .where(CreditGrantModel.id == lot_id)
            .with_for_update()
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_lot(row) if row is not None else None

    async def update_lot(self, lot: CreditLot) -> None:
        stmt = (
            update(CreditGrantModel)
            .where(CreditGrantModel.id == lot.id)
            .values(remaining_credits=lot.remaining_credits)
        )
        await self._session.execute(stmt)

    async def append_ledger(self, entry: CreditLedgerEntry) -> None:
        self._session.add(
            CreditLedgerEntryModel(
                id=entry.id,
                user_id=entry.user_id,
                entry_type=entry.entry_type.value,
                credits_delta=entry.credits_delta,
                held_delta=entry.held_delta,
                balance_available_after=entry.balance_available_after,
                balance_held_after=entry.balance_held_after,
                hold_id=entry.hold_id,
                payment_order_id=entry.payment_order_id,
                service_order_id=entry.service_order_id,
                actor=entry.actor,
                reason=entry.reason,
                metadata_json=dict(entry.metadata_json),
                created_at=entry.created_at,
            )
        )

    async def list_ledger(
        self,
        user_id: str,
        *,
        limit: int,
        cursor: str | None = None,
    ) -> list[CreditLedgerEntry]:
        stmt = select(CreditLedgerEntryModel).where(
            CreditLedgerEntryModel.user_id == user_id
        )
        if cursor is not None:
            stmt = stmt.where(CreditLedgerEntryModel.id < cursor)
        stmt = stmt.order_by(CreditLedgerEntryModel.id.desc()).limit(limit)
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_ledger(row) for row in rows]

    async def get_unlocked_profile(
        self,
        user_id: str,
        profile_id: str,
    ) -> UnlockedProfile | None:
        stmt = select(UnlockedProfileModel).where(
            UnlockedProfileModel.user_id == user_id,
            UnlockedProfileModel.profile_id == profile_id,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_unlocked_profile(row) if row is not None else None

    async def add_unlocked_profile(self, unlock: UnlockedProfile) -> None:
        stmt = (
            insert(UnlockedProfileModel)
            .values(
                user_id=unlock.user_id,
                profile_id=unlock.profile_id,
                service_order_id=unlock.service_order_id,
                unlocked_at=unlock.unlocked_at,
            )
            .on_conflict_do_nothing(index_elements=["user_id", "profile_id"])
        )
        await self._session.execute(stmt)


class SqlAlchemyCatalogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_item(self, item_id: str) -> CatalogItem | None:
        stmt = select(CatalogItemModel).where(CatalogItemModel.id == item_id)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_catalog_item(row) if row is not None else None

    async def list_active_items(
        self,
        kind: ItemKind | None = None,
    ) -> list[CatalogItem]:
        stmt = select(CatalogItemModel).where(CatalogItemModel.is_active.is_(True))
        if kind is not None:
            stmt = stmt.where(CatalogItemModel.item_kind == kind.value)
        stmt = stmt.order_by(
            CatalogItemModel.display_order.asc(),
            CatalogItemModel.id.asc(),
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_catalog_item(row) for row in rows]


class SqlAlchemyDiscountRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_active_rules(self) -> list[DiscountRule]:
        stmt = (
            select(DiscountRuleModel)
            .where(DiscountRuleModel.is_active.is_(True))
            .order_by(DiscountRuleModel.priority.asc(), DiscountRuleModel.id.asc())
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_discount_rule(row) for row in rows]


class SqlAlchemyServiceOrderRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, order: ServiceOrder) -> None:
        now = datetime.now(UTC)
        self._session.add(
            ServiceOrderModel(
                id=order.id,
                user_id=order.user_id,
                hold_id=order.hold_id,
                action_type=order.action_type,
                profile_id=order.profile_id,
                turn_id=order.turn_id,
                status=order.status.value,
                original_credits=order.original_credits,
                discount_credits=order.discount_credits,
                final_credits=order.final_credits,
                applied_discounts_json=list(order.applied_discounts_json),
                reversal_reason=order.reversal_reason,
                created_at=order.created_at or now,
                updated_at=order.updated_at or now,
            )
        )
        await self._session.flush()

    async def get(self, service_order_id: str) -> ServiceOrder | None:
        stmt = select(ServiceOrderModel).where(ServiceOrderModel.id == service_order_id)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_service_order(row) if row is not None else None

    async def get_for_update(self, service_order_id: str) -> ServiceOrder | None:
        stmt = (
            select(ServiceOrderModel)
            .where(ServiceOrderModel.id == service_order_id)
            .with_for_update()
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_service_order(row) if row is not None else None

    async def save(self, order: ServiceOrder) -> None:
        now = datetime.now(UTC)
        stmt = (
            update(ServiceOrderModel)
            .where(ServiceOrderModel.id == order.id)
            .values(
                hold_id=order.hold_id,
                status=order.status.value,
                reversal_reason=order.reversal_reason,
                updated_at=order.updated_at or now,
            )
        )
        await self._session.execute(stmt)


class SqlAlchemyCreditHoldRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, hold: CreditHold) -> None:
        self._session.add(
            CreditHoldModel(
                id=hold.id,
                user_id=hold.user_id,
                service_order_id=hold.service_order_id,
                action_type=hold.action_type,
                profile_id=hold.profile_id,
                turn_id=hold.turn_id,
                credits_held=hold.credits_held,
                lot_allocations_json=[dict(a) for a in hold.lot_allocations_json],
                status=hold.status.value,
                release_reason=hold.release_reason,
                last_heartbeat_at=hold.last_heartbeat_at,
                expires_at=hold.expires_at,
                created_at=hold.created_at,
                updated_at=hold.updated_at,
                closed_at=hold.closed_at,
            )
        )
        try:
            await self._session.flush()
        except IntegrityError as exc:
            if "uq_credit_holds_single_active" in str(exc):
                raise HoldAlreadyActiveError() from exc
            raise

    async def get(self, hold_id: str) -> CreditHold | None:
        stmt = select(CreditHoldModel).where(CreditHoldModel.id == hold_id)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_credit_hold(row) if row is not None else None

    async def get_for_update(self, hold_id: str) -> CreditHold | None:
        stmt = (
            select(CreditHoldModel)
            .where(CreditHoldModel.id == hold_id)
            .with_for_update()
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_credit_hold(row) if row is not None else None

    async def get_active_for_user(self, user_id: str) -> CreditHold | None:
        stmt = select(CreditHoldModel).where(
            CreditHoldModel.user_id == user_id,
            CreditHoldModel.status == CreditHoldStatus.ACTIVE.value,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_credit_hold(row) if row is not None else None

    async def save(self, hold: CreditHold) -> None:
        stmt = (
            update(CreditHoldModel)
            .where(CreditHoldModel.id == hold.id)
            .values(
                status=hold.status.value,
                release_reason=hold.release_reason,
                last_heartbeat_at=hold.last_heartbeat_at,
                expires_at=hold.expires_at,
                updated_at=hold.updated_at,
                closed_at=hold.closed_at,
            )
        )
        await self._session.execute(stmt)

    async def list_expired_active_for_update(
        self,
        *,
        orphan_cutoff: datetime,
        now: datetime,
        limit: int = 100,
    ) -> list[CreditHold]:
        stmt = (
            select(CreditHoldModel)
            .where(
                CreditHoldModel.status == CreditHoldStatus.ACTIVE.value,
                or_(
                    CreditHoldModel.last_heartbeat_at < orphan_cutoff,
                    CreditHoldModel.expires_at <= now,
                ),
            )
            .order_by(CreditHoldModel.created_at.asc(), CreditHoldModel.id.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_credit_hold(row) for row in rows]


class SqlAlchemyCallbackOutboxRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, entry: CallbackOutboxEntry) -> None:
        self._session.add(
            CallbackOutboxModel(
                id=entry.id,
                event_id=entry.event_id,
                event_type=entry.event_type,
                target_endpoint=entry.target_endpoint,
                trace_id=entry.trace_id,
                turn_id=entry.turn_id,
                payload_json=dict(entry.payload_json),
                status=entry.status.value,
                attempts=entry.attempts,
                run_at=entry.run_at,
                locked_until=entry.locked_until,
                last_error=entry.last_error,
                created_at=entry.created_at,
                updated_at=entry.updated_at,
            )
        )

    async def claim_due_batch(
        self,
        *,
        now: datetime,
        lock_until: datetime,
        limit: int = 50,
    ) -> list[CallbackOutboxEntry]:
        stmt = (
            select(CallbackOutboxModel)
            .where(
                CallbackOutboxModel.status.in_(
                    [OutboxStatus.PENDING.value, OutboxStatus.FAILED_RETRY.value]
                ),
                CallbackOutboxModel.run_at <= now,
                or_(
                    CallbackOutboxModel.locked_until.is_(None),
                    CallbackOutboxModel.locked_until <= now,
                ),
            )
            .order_by(CallbackOutboxModel.run_at.asc(), CallbackOutboxModel.id.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        claimed: list[CallbackOutboxEntry] = []
        for row in rows:
            row.locked_until = lock_until
            row.updated_at = now
            claimed.append(_to_outbox_entry(row))
        if rows:
            await self._session.flush()
        return claimed

    async def save(self, entry: CallbackOutboxEntry) -> None:
        stmt = (
            update(CallbackOutboxModel)
            .where(CallbackOutboxModel.id == entry.id)
            .values(
                status=entry.status.value,
                attempts=entry.attempts,
                run_at=entry.run_at,
                locked_until=entry.locked_until,
                last_error=entry.last_error,
                updated_at=entry.updated_at,
            )
        )
        await self._session.execute(stmt)


class SqlAlchemyIdempotencyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(
        self,
        operation: str,
        idempotency_key: str,
    ) -> IdempotencyRecord | None:
        stmt = select(IdempotencyRecordModel).where(
            IdempotencyRecordModel.operation == operation,
            IdempotencyRecordModel.idempotency_key == idempotency_key,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_idempotency(row) if row is not None else None

    async def save(self, record: IdempotencyRecord) -> None:
        stmt = (
            insert(IdempotencyRecordModel)
            .values(
                operation=record.operation,
                idempotency_key=record.idempotency_key,
                request_hash=record.request_hash,
                http_status=record.http_status,
                response_json=dict(record.response_json),
                created_at=record.created_at,
                expires_at=record.expires_at,
            )
            .on_conflict_do_nothing(index_elements=["operation", "idempotency_key"])
        )
        await self._session.execute(stmt)


class SqlAlchemyConfigRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_all(self) -> dict[str, Any]:
        stmt = select(ServiceConfigModel)
        rows = (await self._session.execute(stmt)).scalars().all()
        return {row.key: row.value_json for row in rows}

    async def get_value(self, key: str, default: Any = None) -> Any:
        stmt = select(ServiceConfigModel.value_json).where(
            ServiceConfigModel.key == key
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return default if row is None else row
