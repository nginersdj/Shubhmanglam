"""Async SQLAlchemy repository implementations for orders-payments."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, case, delete, func, nullslast, or_, select, update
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
    ManualPaymentClaimModel,
    PaymentOrderModel,
    ServiceConfigModel,
    ServiceOrderModel,
    UnlockedProfileModel,
    UserWalletModel,
    WebhookJobModel,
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
    ManualClaimStatus,
    ManualPaymentClaim,
    OutboxStatus,
    PaymentMode,
    PaymentOrder,
    PaymentOrderStatus,
    ServiceOrder,
    ServiceOrderStatus,
    UnlockedProfile,
    UserWallet,
    WebhookJob,
    WebhookJobStatus,
)
from orders_payments.domain.errors import (
    DuplicateClaimOrUtrError,
    HoldAlreadyActiveError,
    InvalidInputError,
    ResourceNotFoundError,
)
from orders_payments.ports.repositories import OperationalMetricsSnapshot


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


def _to_payment_order(row: PaymentOrderModel) -> PaymentOrder:
    return PaymentOrder(
        id=row.id,
        reference_code=row.reference_code,
        user_id=row.user_id,
        channel=row.channel,
        pack_id=row.pack_id,
        credits_to_grant=row.credits_to_grant,
        original_amount_minor=row.original_amount_minor,
        discount_amount_minor=row.discount_amount_minor,
        final_amount_minor=row.final_amount_minor,
        currency=row.currency.strip(),
        applied_discounts_json=list(row.applied_discounts_json or []),
        payment_mode=row.payment_mode,
        status=PaymentOrderStatus(row.status),
        provider_link_id=row.provider_link_id,
        provider_payment_id=row.provider_payment_id,
        payment_url=row.payment_url,
        link_expires_at=row.link_expires_at,
        verification_source=row.verification_source,
        verified_by=row.verified_by,
        refund_note=row.refund_note,
        created_at=row.created_at,
        updated_at=row.updated_at,
        paid_at=row.paid_at,
    )


def _to_webhook_job(row: WebhookJobModel) -> WebhookJob:
    return WebhookJob(
        id=row.id,
        provider=row.provider,
        provider_event_id=row.provider_event_id,
        event_type=row.event_type,
        payload_json=dict(row.payload_json or {}),
        status=WebhookJobStatus(row.status),
        attempts=row.attempts,
        run_at=row.run_at,
        locked_until=row.locked_until,
        last_error=row.last_error,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_manual_claim(row: ManualPaymentClaimModel) -> ManualPaymentClaim:
    return ManualPaymentClaim(
        id=row.id,
        order_id=row.order_id,
        user_id=row.user_id,
        utr_normalized=row.utr_normalized,
        status=ManualClaimStatus(row.status),
        operator_id=row.operator_id,
        operator_note=row.operator_note,
        expires_at=row.expires_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
        decided_at=row.decided_at,
    )


class ServiceConfigCache:
    """In-process 30s TTL cache for service_config with version-guarded invalidation."""

    def __init__(self, ttl_seconds: float = 30.0) -> None:
        self._ttl_seconds = ttl_seconds
        self._data: dict[str, Any] | None = None
        self._expires_monotonic: float = 0.0
        self._version: int = 0

    def version(self) -> int:
        return self._version

    def get(self) -> dict[str, Any] | None:
        if self._data is None or time.monotonic() >= self._expires_monotonic:
            return None
        return dict(self._data)

    def set(self, values: dict[str, Any], *, expected_version: int) -> None:
        if expected_version != self._version:
            return
        self._data = dict(values)
        self._expires_monotonic = time.monotonic() + self._ttl_seconds

    def invalidate(self) -> None:
        self._version += 1
        self._data = None
        self._expires_monotonic = 0.0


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

    async def get_purchase_lot_for_update(
        self,
        user_id: str,
        order_id: str,
    ) -> CreditLot | None:
        stmt = (
            select(CreditGrantModel)
            .where(
                CreditGrantModel.user_id == user_id,
                CreditGrantModel.source_type == GrantSourceType.PURCHASE.value,
                CreditGrantModel.source_ref_id == order_id,
            )
            .limit(1)
            .with_for_update()
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_lot(row) if row is not None else None

    async def list_expired_lots_for_update(
        self,
        *,
        now: datetime,
        limit: int = 200,
    ) -> list[CreditLot]:
        stmt = (
            select(CreditGrantModel)
            .where(
                CreditGrantModel.remaining_credits > 0,
                CreditGrantModel.expires_at.is_not(None),
                CreditGrantModel.expires_at <= now,
            )
            .order_by(
                CreditGrantModel.expires_at.asc(),
                CreditGrantModel.created_at.asc(),
                CreditGrantModel.id.asc(),
            )
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_lot(row) for row in rows]

    async def anonymize_user_records(
        self,
        user_id: str,
        anon_id: str,
        *,
        now: datetime,
    ) -> dict[str, int]:
        wallet_stmt = (
            select(UserWalletModel)
            .where(UserWalletModel.user_id == user_id)
            .with_for_update()
        )
        wallet_row = (await self._session.execute(wallet_stmt)).scalar_one_or_none()
        if wallet_row is None:
            raise ResourceNotFoundError(f"User wallet not found for user_id={user_id}")

        await self._session.execute(
            insert(UserWalletModel)
            .values(
                user_id=anon_id,
                available_credits=wallet_row.available_credits,
                held_credits=wallet_row.held_credits,
                welcome_granted=wallet_row.welcome_granted,
                free_edits_used=wallet_row.free_edits_used,
                paid_orders_count=wallet_row.paid_orders_count,
                locked_first_time_discount_id=wallet_row.locked_first_time_discount_id,
                is_anonymized=True,
                created_at=wallet_row.created_at,
                updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=["user_id"])
        )

        rows_updated: dict[str, int] = {"user_wallets": 1}
        child_models: tuple[tuple[str, Any], ...] = (
            ("unlocked_profiles", UnlockedProfileModel),
            ("credit_grants", CreditGrantModel),
            ("credit_holds", CreditHoldModel),
            ("service_orders", ServiceOrderModel),
            ("payment_orders", PaymentOrderModel),
            ("manual_payment_claims", ManualPaymentClaimModel),
            ("credit_ledger_entries", CreditLedgerEntryModel),
        )
        for table_name, model in child_models:
            res = await self._session.execute(
                update(model).where(model.user_id == user_id).values(user_id=anon_id)
            )
            rows_updated[table_name] = int(getattr(res, "rowcount", 0) or 0)

        await self._session.execute(
            delete(UserWalletModel).where(UserWalletModel.user_id == user_id)
        )
        return rows_updated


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
        *,
        now: datetime | None = None,
    ) -> IdempotencyRecord | None:
        stmt = select(IdempotencyRecordModel).where(
            IdempotencyRecordModel.operation == operation,
            IdempotencyRecordModel.idempotency_key == idempotency_key,
        )
        if now is not None:
            stmt = stmt.where(IdempotencyRecordModel.expires_at > now)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_idempotency(row) if row is not None else None

    async def save(self, record: IdempotencyRecord) -> bool:
        insert_stmt = insert(IdempotencyRecordModel).values(
            operation=record.operation,
            idempotency_key=record.idempotency_key,
            request_hash=record.request_hash,
            http_status=record.http_status,
            response_json=dict(record.response_json),
            created_at=record.created_at,
            expires_at=record.expires_at,
        )
        upsert_stmt = insert_stmt.on_conflict_do_update(
            index_elements=["operation", "idempotency_key"],
            set_={
                "request_hash": insert_stmt.excluded.request_hash,
                "http_status": insert_stmt.excluded.http_status,
                "response_json": insert_stmt.excluded.response_json,
                "created_at": insert_stmt.excluded.created_at,
                "expires_at": insert_stmt.excluded.expires_at,
            },
            where=(IdempotencyRecordModel.expires_at <= record.created_at),
        ).returning(IdempotencyRecordModel.operation)
        inserted = (await self._session.execute(upsert_stmt)).scalar_one_or_none()
        return inserted is not None


class SqlAlchemyConfigRepository:
    def __init__(
        self,
        session: AsyncSession,
        cache: ServiceConfigCache | None = None,
    ) -> None:
        self._session = session
        self._cache = cache

    async def get_all(self) -> dict[str, Any]:
        version = 0
        if self._cache is not None:
            cached = self._cache.get()
            if cached is not None:
                return cached
            version = self._cache.version()
        stmt = select(ServiceConfigModel)
        rows = (await self._session.execute(stmt)).scalars().all()
        result = {row.key: row.value_json for row in rows}
        if self._cache is not None:
            self._cache.set(result, expected_version=version)
        return result

    async def get_value(self, key: str, default: Any = None) -> Any:
        if self._cache is not None:
            values = await self.get_all()
            return values.get(key, default)
        stmt = select(ServiceConfigModel.value_json).where(
            ServiceConfigModel.key == key
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return default if row is None else row

    async def upsert_many(
        self,
        updates: dict[str, Any],
        *,
        updated_by: str,
        now: datetime,
    ) -> None:
        if not updates:
            return
        rows = [
            {
                "key": key,
                "value_json": value,
                "updated_at": now,
                "updated_by": updated_by,
            }
            for key, value in updates.items()
        ]
        stmt = insert(ServiceConfigModel).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=["key"],
            set_={
                "value_json": stmt.excluded.value_json,
                "updated_at": stmt.excluded.updated_at,
                "updated_by": stmt.excluded.updated_by,
            },
        )
        await self._session.execute(stmt)
        self.invalidate_cache()

    def invalidate_cache(self) -> None:
        if self._cache is not None:
            self._cache.invalidate()


class SqlAlchemyPaymentOrderRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, order: PaymentOrder) -> None:
        self._session.add(
            PaymentOrderModel(
                id=order.id,
                reference_code=order.reference_code,
                user_id=order.user_id,
                channel=order.channel,
                pack_id=order.pack_id,
                credits_to_grant=order.credits_to_grant,
                original_amount_minor=order.original_amount_minor,
                discount_amount_minor=order.discount_amount_minor,
                final_amount_minor=order.final_amount_minor,
                currency=order.currency,
                applied_discounts_json=list(order.applied_discounts_json),
                payment_mode=order.payment_mode,
                status=order.status.value,
                provider_link_id=order.provider_link_id,
                provider_payment_id=order.provider_payment_id,
                payment_url=order.payment_url,
                link_expires_at=order.link_expires_at,
                verification_source=order.verification_source,
                verified_by=order.verified_by,
                refund_note=order.refund_note,
                created_at=order.created_at,
                updated_at=order.updated_at,
                paid_at=order.paid_at,
            )
        )
        await self._session.flush()

    async def get(self, order_id: str) -> PaymentOrder | None:
        stmt = select(PaymentOrderModel).where(PaymentOrderModel.id == order_id)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_payment_order(row) if row is not None else None

    async def get_for_update(self, order_id: str) -> PaymentOrder | None:
        stmt = (
            select(PaymentOrderModel)
            .where(PaymentOrderModel.id == order_id)
            .with_for_update()
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_payment_order(row) if row is not None else None

    async def find_reusable_awaiting_payment(
        self,
        *,
        user_id: str,
        pack_id: str,
        payment_mode: str,
        now: datetime,
    ) -> PaymentOrder | None:
        stmt = (
            select(PaymentOrderModel)
            .where(
                PaymentOrderModel.user_id == user_id,
                PaymentOrderModel.pack_id == pack_id,
                PaymentOrderModel.payment_mode == payment_mode,
                PaymentOrderModel.status == PaymentOrderStatus.AWAITING_PAYMENT.value,
                PaymentOrderModel.link_expires_at.is_not(None),
                PaymentOrderModel.link_expires_at > now,
            )
            .order_by(
                PaymentOrderModel.link_expires_at.desc(),
                PaymentOrderModel.id.desc(),
            )
            .limit(1)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_payment_order(row) if row is not None else None

    async def find_latest_awaiting_manual_upi_for_update(
        self,
        user_id: str,
        *,
        created_after: datetime | None = None,
    ) -> PaymentOrder | None:
        stmt = select(PaymentOrderModel).where(
            PaymentOrderModel.user_id == user_id,
            PaymentOrderModel.payment_mode == PaymentMode.MANUAL_UPI.value,
            PaymentOrderModel.status == PaymentOrderStatus.AWAITING_PAYMENT.value,
        )
        if created_after is not None:
            stmt = stmt.where(PaymentOrderModel.created_at >= created_after)
        stmt = (
            stmt.order_by(
                PaymentOrderModel.created_at.desc(),
                PaymentOrderModel.id.desc(),
            )
            .limit(1)
            .with_for_update()
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_payment_order(row) if row is not None else None

    async def list_expired_awaiting_payment_for_update(
        self,
        *,
        now: datetime,
        manual_upi_cutoff: datetime,
        limit: int = 100,
    ) -> list[PaymentOrder]:
        stmt = (
            select(PaymentOrderModel)
            .where(
                PaymentOrderModel.status == PaymentOrderStatus.AWAITING_PAYMENT.value,
                or_(
                    and_(
                        PaymentOrderModel.payment_mode == PaymentMode.RAZORPAY.value,
                        PaymentOrderModel.link_expires_at.is_not(None),
                        PaymentOrderModel.link_expires_at <= now,
                    ),
                    and_(
                        PaymentOrderModel.payment_mode == PaymentMode.MANUAL_UPI.value,
                        PaymentOrderModel.created_at <= manual_upi_cutoff,
                    ),
                ),
            )
            .order_by(
                PaymentOrderModel.created_at.asc(),
                PaymentOrderModel.id.asc(),
            )
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_payment_order(row) for row in rows]

    async def find_by_provider_link_id_for_update(
        self,
        provider_link_id: str,
    ) -> PaymentOrder | None:
        stmt = (
            select(PaymentOrderModel)
            .where(PaymentOrderModel.provider_link_id == provider_link_id)
            .order_by(PaymentOrderModel.created_at.desc(), PaymentOrderModel.id.desc())
            .limit(1)
            .with_for_update()
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_payment_order(row) if row is not None else None

    async def find_by_reference_code_for_update(
        self,
        reference_code: str,
    ) -> PaymentOrder | None:
        stmt = (
            select(PaymentOrderModel)
            .where(PaymentOrderModel.reference_code == reference_code)
            .with_for_update()
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_payment_order(row) if row is not None else None

    async def save(self, order: PaymentOrder) -> None:
        stmt = (
            update(PaymentOrderModel)
            .where(PaymentOrderModel.id == order.id)
            .values(
                payment_mode=order.payment_mode,
                status=order.status.value,
                provider_link_id=order.provider_link_id,
                provider_payment_id=order.provider_payment_id,
                payment_url=order.payment_url,
                link_expires_at=order.link_expires_at,
                verification_source=order.verification_source,
                verified_by=order.verified_by,
                refund_note=order.refund_note,
                paid_at=order.paid_at,
                updated_at=order.updated_at,
            )
        )
        await self._session.execute(stmt)


class SqlAlchemyWebhookJobRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_if_absent(self, job: WebhookJob) -> bool:
        stmt = (
            insert(WebhookJobModel)
            .values(
                id=job.id,
                provider=job.provider,
                provider_event_id=job.provider_event_id,
                event_type=job.event_type,
                payload_json=dict(job.payload_json),
                status=job.status.value,
                attempts=job.attempts,
                run_at=job.run_at,
                locked_until=job.locked_until,
                last_error=job.last_error,
                created_at=job.created_at,
                updated_at=job.updated_at,
            )
            .on_conflict_do_nothing(index_elements=["provider_event_id"])
            .returning(WebhookJobModel.id)
        )
        inserted_id = (await self._session.execute(stmt)).scalar_one_or_none()
        return inserted_id is not None

    async def get_by_provider_event_id(
        self,
        provider_event_id: str,
    ) -> WebhookJob | None:
        stmt = select(WebhookJobModel).where(
            WebhookJobModel.provider_event_id == provider_event_id
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_webhook_job(row) if row is not None else None

    async def claim_due_batch(
        self,
        *,
        now: datetime,
        lock_until: datetime,
        limit: int = 50,
    ) -> list[WebhookJob]:
        stmt = (
            select(WebhookJobModel)
            .where(
                WebhookJobModel.status.in_(
                    [
                        WebhookJobStatus.PENDING.value,
                        WebhookJobStatus.FAILED_RETRY.value,
                        WebhookJobStatus.PROCESSING.value,
                    ]
                ),
                WebhookJobModel.run_at <= now,
                or_(
                    WebhookJobModel.locked_until.is_(None),
                    WebhookJobModel.locked_until <= now,
                ),
            )
            .order_by(WebhookJobModel.run_at.asc(), WebhookJobModel.id.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        claimed: list[WebhookJob] = []
        for row in rows:
            row.status = WebhookJobStatus.PROCESSING.value
            row.locked_until = lock_until
            row.updated_at = now
            claimed.append(_to_webhook_job(row))
        if rows:
            await self._session.flush()
        return claimed

    async def save(self, job: WebhookJob) -> None:
        stmt = (
            update(WebhookJobModel)
            .where(WebhookJobModel.id == job.id)
            .values(
                status=job.status.value,
                attempts=job.attempts,
                run_at=job.run_at,
                locked_until=job.locked_until,
                last_error=job.last_error,
                updated_at=job.updated_at,
            )
        )
        await self._session.execute(stmt)


class SqlAlchemyManualClaimRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, claim: ManualPaymentClaim) -> None:
        self._session.add(
            ManualPaymentClaimModel(
                id=claim.id,
                order_id=claim.order_id,
                user_id=claim.user_id,
                utr_normalized=claim.utr_normalized,
                status=claim.status.value,
                operator_id=claim.operator_id,
                operator_note=claim.operator_note,
                expires_at=claim.expires_at,
                created_at=claim.created_at,
                updated_at=claim.updated_at,
                decided_at=claim.decided_at,
            )
        )
        try:
            await self._session.flush()
        except IntegrityError as exc:
            msg = str(exc)
            if "uq_manual_claims_active_utr" in msg:
                raise DuplicateClaimOrUtrError(
                    "UTR is already associated with an active manual claim"
                ) from exc
            if "uq_manual_claims_active_order" in msg:
                raise InvalidInputError(
                    "An active manual claim already exists for this payment order"
                ) from exc
            raise

    async def get(self, claim_id: str) -> ManualPaymentClaim | None:
        stmt = select(ManualPaymentClaimModel).where(
            ManualPaymentClaimModel.id == claim_id
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_manual_claim(row) if row is not None else None

    async def get_for_update(self, claim_id: str) -> ManualPaymentClaim | None:
        stmt = (
            select(ManualPaymentClaimModel)
            .where(ManualPaymentClaimModel.id == claim_id)
            .with_for_update()
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_manual_claim(row) if row is not None else None

    async def find_active_by_utr(
        self,
        utr_normalized: str,
    ) -> ManualPaymentClaim | None:
        stmt = (
            select(ManualPaymentClaimModel)
            .where(
                ManualPaymentClaimModel.utr_normalized == utr_normalized,
                ManualPaymentClaimModel.status.in_(
                    [
                        ManualClaimStatus.PENDING_VERIFICATION.value,
                        ManualClaimStatus.APPROVED.value,
                    ]
                ),
            )
            .limit(1)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_manual_claim(row) if row is not None else None

    async def find_active_by_order(
        self,
        order_id: str,
    ) -> ManualPaymentClaim | None:
        stmt = (
            select(ManualPaymentClaimModel)
            .where(
                ManualPaymentClaimModel.order_id == order_id,
                ManualPaymentClaimModel.status.in_(
                    [
                        ManualClaimStatus.PENDING_VERIFICATION.value,
                        ManualClaimStatus.APPROVED.value,
                    ]
                ),
            )
            .limit(1)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_manual_claim(row) if row is not None else None

    async def find_pending_for_user(
        self,
        user_id: str,
    ) -> ManualPaymentClaim | None:
        stmt = (
            select(ManualPaymentClaimModel)
            .where(
                ManualPaymentClaimModel.user_id == user_id,
                ManualPaymentClaimModel.status
                == ManualClaimStatus.PENDING_VERIFICATION.value,
            )
            .limit(1)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_manual_claim(row) if row is not None else None

    async def list_expired_pending_for_update(
        self,
        *,
        now: datetime,
        limit: int = 100,
    ) -> list[ManualPaymentClaim]:
        stmt = (
            select(ManualPaymentClaimModel)
            .where(
                ManualPaymentClaimModel.status
                == ManualClaimStatus.PENDING_VERIFICATION.value,
                ManualPaymentClaimModel.expires_at <= now,
            )
            .order_by(
                ManualPaymentClaimModel.expires_at.asc(),
                ManualPaymentClaimModel.id.asc(),
            )
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_manual_claim(row) for row in rows]

    async def save(self, claim: ManualPaymentClaim) -> None:
        stmt = (
            update(ManualPaymentClaimModel)
            .where(ManualPaymentClaimModel.id == claim.id)
            .values(
                status=claim.status.value,
                operator_id=claim.operator_id,
                operator_note=claim.operator_note,
                decided_at=claim.decided_at,
                updated_at=claim.updated_at,
            )
        )
        await self._session.execute(stmt)


class SqlAlchemyMetricsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_operational_metrics(self) -> OperationalMetricsSnapshot:
        rev_stmt = select(
            func.coalesce(func.sum(PaymentOrderModel.final_amount_minor), 0)
        ).where(PaymentOrderModel.status == PaymentOrderStatus.PAID.value)
        total_revenue_minor = int((await self._session.execute(rev_stmt)).scalar_one())

        claims_stmt = select(func.count(ManualPaymentClaimModel.id)).where(
            ManualPaymentClaimModel.status
            == ManualClaimStatus.PENDING_VERIFICATION.value
        )
        pending_claims_count = int(
            (await self._session.execute(claims_stmt)).scalar_one()
        )

        holds_stmt = select(func.count(CreditHoldModel.id)).where(
            CreditHoldModel.status == CreditHoldStatus.ACTIVE.value
        )
        active_holds_count = int((await self._session.execute(holds_stmt)).scalar_one())

        ledger_stmt = select(
            func.coalesce(
                func.sum(
                    case(
                        (
                            or_(
                                CreditLedgerEntryModel.entry_type.in_(
                                    [
                                        LedgerEntryType.WELCOME_GRANT.value,
                                        LedgerEntryType.PURCHASE_GRANT.value,
                                    ]
                                ),
                                and_(
                                    CreditLedgerEntryModel.entry_type
                                    == LedgerEntryType.ADMIN_ADJUSTMENT.value,
                                    CreditLedgerEntryModel.credits_delta > 0,
                                ),
                            ),
                            CreditLedgerEntryModel.credits_delta,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            CreditLedgerEntryModel.entry_type
                            == LedgerEntryType.DIRECT_SPEND.value,
                            func.abs(CreditLedgerEntryModel.credits_delta),
                        ),
                        (
                            CreditLedgerEntryModel.entry_type
                            == LedgerEntryType.COMMIT.value,
                            func.abs(CreditLedgerEntryModel.held_delta),
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            CreditLedgerEntryModel.entry_type
                            == LedgerEntryType.RELEASE.value,
                            CreditLedgerEntryModel.credits_delta,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            CreditLedgerEntryModel.entry_type
                            == LedgerEntryType.REFUND_REVERSAL.value,
                            func.abs(CreditLedgerEntryModel.credits_delta),
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
        )
        granted, spent, released, refunded = (
            await self._session.execute(ledger_stmt)
        ).one()

        return OperationalMetricsSnapshot(
            total_revenue_minor=total_revenue_minor,
            currency="INR",
            pending_claims_count=pending_claims_count,
            active_holds_count=active_holds_count,
            credits_granted=int(granted),
            credits_spent=int(spent),
            credits_released=int(released),
            credits_refunded=int(refunded),
        )


class SqlAlchemyHousekeepingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def prune_expired_idempotency(self, *, now: datetime) -> int:
        res = await self._session.execute(
            delete(IdempotencyRecordModel).where(
                IdempotencyRecordModel.expires_at <= now
            )
        )
        return int(getattr(res, "rowcount", 0) or 0)

    async def prune_completed_jobs(self, *, cutoff: datetime) -> tuple[int, int]:
        wh_res = await self._session.execute(
            delete(WebhookJobModel).where(
                WebhookJobModel.status == WebhookJobStatus.COMPLETED.value,
                WebhookJobModel.updated_at <= cutoff,
            )
        )
        obx_res = await self._session.execute(
            delete(CallbackOutboxModel).where(
                CallbackOutboxModel.status == OutboxStatus.DELIVERED.value,
                CallbackOutboxModel.updated_at <= cutoff,
            )
        )
        return (
            int(getattr(wh_res, "rowcount", 0) or 0),
            int(getattr(obx_res, "rowcount", 0) or 0),
        )
