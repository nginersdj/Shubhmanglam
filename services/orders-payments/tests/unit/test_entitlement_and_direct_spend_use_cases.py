"""Unit tests for CheckEntitlementUseCase and DirectSpendCreditsUseCase."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from orders_payments.adapters.db.fake_uow import (
    FakeOrdersUnitOfWork,
    build_test_harness,
)
from orders_payments.application.dto import CheckEntitlementCommand, DirectSpendCommand
from orders_payments.application.spend_use_case import DirectSpendCreditsUseCase
from orders_payments.domain.entities import (
    ActionType,
    CreditLot,
    GrantSourceType,
    OrdersStatus,
    UnlockedProfile,
    UserWallet,
)
from orders_payments.domain.errors import InsufficientCreditsError, InvalidInputError


async def test_1_5a_04_check_entitlement_free_post_confirm_edit_allowance() -> None:
    """1.5a#04: 1st post_confirm_edit is free (0 credits); 2nd requires 1 credit."""
    harness = build_test_harness()
    user_id = "usr_01960000-0000-7000-8000-000000000004"
    harness.db.wallets[user_id] = UserWallet(
        user_id=user_id,
        available_credits=0,
        held_credits=0,
        welcome_granted=True,
        free_edits_used=0,
    )

    first = await harness.container.check_entitlement.execute(
        CheckEntitlementCommand(
            user_id=user_id,
            action_type=ActionType.POST_CONFIRM_EDIT,
        )
    )
    assert first.eligible is True
    assert first.credits_required == 0
    assert first.shortfall_credits == 0
    assert first.is_free_allowance is True
    assert first.resolved_action_type == ActionType.POST_CONFIRM_EDIT

    harness.db.wallets[user_id].free_edits_used = 1
    second = await harness.container.check_entitlement.execute(
        CheckEntitlementCommand(
            user_id=user_id,
            action_type=ActionType.POST_CONFIRM_EDIT,
        )
    )
    assert second.eligible is False
    assert second.credits_required == 1
    assert second.shortfall_credits == 1
    assert second.is_free_allowance is False
    assert second.resolved_action_type == ActionType.POST_CONFIRM_EDIT


async def test_1_5a_05_check_entitlement_profile_unlock_resolution() -> None:
    """1.5a#05: Missing/blank profile_id -> 400; locked vs unlocked resolution."""
    harness = build_test_harness()
    user_id = "usr_01960000-0000-7000-8000-000000000005"
    harness.db.wallets[user_id] = UserWallet(
        user_id=user_id,
        available_credits=1,
        held_credits=0,
        welcome_granted=True,
    )

    # (a) Missing or blank profile_id rejected with 400 Invalid Input
    for action in (ActionType.PROFILE_UNLOCK, ActionType.PROFILE_UNLOCK_AND_READING):
        for bad_profile_id in (None, "", "   "):
            with pytest.raises(InvalidInputError) as exc_info:
                await harness.container.check_entitlement.execute(
                    CheckEntitlementCommand(
                        user_id=user_id,
                        action_type=action,
                        profile_id=bad_profile_id,
                    )
                )
            assert exc_info.value.http_status == 400
            assert exc_info.value.domain_status == OrdersStatus.INVALID_INPUT

    # (b) prof_mom NOT unlocked -> requires 2 credits, shortfall 1
    locked = await harness.container.check_entitlement.execute(
        CheckEntitlementCommand(
            user_id=user_id,
            action_type=ActionType.PROFILE_UNLOCK_AND_READING,
            profile_id="prof_mom",
        )
    )
    assert locked.eligible is False
    assert locked.credits_required == 2
    assert locked.shortfall_credits == 1
    assert locked.profile_already_unlocked is False
    assert locked.resolved_action_type == ActionType.PROFILE_UNLOCK_AND_READING

    # (c) prof_mom IN unlocked_profiles -> resolves to deep_question / 0-credit unlock
    harness.db.unlocked_profiles[(user_id, "prof_mom")] = UnlockedProfile(
        user_id=user_id,
        profile_id="prof_mom",
        service_order_id="srv_existing",
        unlocked_at=datetime.now(UTC),
    )

    unlocked_reading = await harness.container.check_entitlement.execute(
        CheckEntitlementCommand(
            user_id=user_id,
            action_type=ActionType.PROFILE_UNLOCK_AND_READING,
            profile_id="prof_mom",
        )
    )
    assert unlocked_reading.resolved_action_type == ActionType.DEEP_QUESTION
    assert unlocked_reading.credits_required == 1
    assert unlocked_reading.eligible is True
    assert unlocked_reading.shortfall_credits == 0
    assert unlocked_reading.profile_already_unlocked is True

    unlocked_only = await harness.container.check_entitlement.execute(
        CheckEntitlementCommand(
            user_id=user_id,
            action_type=ActionType.PROFILE_UNLOCK,
            profile_id="prof_mom",
        )
    )
    assert unlocked_only.credits_required == 0
    assert unlocked_only.eligible is True
    assert unlocked_only.shortfall_credits == 0
    assert unlocked_only.profile_already_unlocked is True


async def test_1_5a_08_direct_spend_consumes_credit_lots_in_fifo_order() -> None:
    """1.5a#08: DirectSpendCreditsUseCase deducts 2 credits across FIFO lots."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    harness = build_test_harness()
    user_id = "usr_01960000-0000-7000-8000-000000000008"
    harness.db.wallets[user_id] = UserWallet(
        user_id=user_id,
        available_credits=5,
        held_credits=0,
        welcome_granted=True,
        free_edits_used=1,
    )
    # Set post_confirm_edit cost to 2 so a single direct spend consumes 2 credits
    harness.db.catalog["post_confirm_edit"].credits_amount = 2

    harness.db.lots["grt_x_expired"] = CreditLot(
        id="grt_x_expired",
        user_id=user_id,
        source_type=GrantSourceType.PURCHASE,
        initial_credits=5,
        remaining_credits=5,
        expires_at=now - timedelta(days=1),
        created_at=now - timedelta(days=10),
    )
    harness.db.lots["grt_a"] = CreditLot(
        id="grt_a",
        user_id=user_id,
        source_type=GrantSourceType.PURCHASE,
        initial_credits=1,
        remaining_credits=1,
        expires_at=now + timedelta(days=1),
        created_at=now - timedelta(days=3),
    )
    harness.db.lots["grt_b"] = CreditLot(
        id="grt_b",
        user_id=user_id,
        source_type=GrantSourceType.PURCHASE,
        initial_credits=2,
        remaining_credits=2,
        expires_at=now + timedelta(days=10),
        created_at=now - timedelta(days=2),
    )
    harness.db.lots["grt_c"] = CreditLot(
        id="grt_c",
        user_id=user_id,
        source_type=GrantSourceType.WELCOME,
        initial_credits=2,
        remaining_credits=2,
        expires_at=None,
        created_at=now - timedelta(days=5),
    )

    use_case = DirectSpendCreditsUseCase(
        lambda: FakeOrdersUnitOfWork(harness.db),
        clock=lambda: now,
    )
    res = await use_case.execute(
        DirectSpendCommand(
            user_id=user_id,
            action_type=ActionType.POST_CONFIRM_EDIT,
            idempotency_key="idem-fifo-spend-1",
        )
    )

    assert res.credits_spent == 2
    assert res.available_credits == 3
    assert harness.db.lots["grt_x_expired"].remaining_credits == 5
    assert harness.db.lots["grt_a"].remaining_credits == 0
    assert harness.db.lots["grt_b"].remaining_credits == 1
    assert harness.db.lots["grt_c"].remaining_credits == 2


async def test_1_5a_09_direct_spend_insufficient_credits_clean_state() -> None:
    """1.5a#09: InsufficientCreditsError (409) mutates nothing and is not cached."""
    harness = build_test_harness()
    user_id = "usr_01960000-0000-7000-8000-000000000009"
    harness.db.wallets[user_id] = UserWallet(
        user_id=user_id,
        available_credits=0,
        held_credits=0,
        welcome_granted=True,
        free_edits_used=1,
    )

    with pytest.raises(InsufficientCreditsError) as exc_info:
        await harness.container.direct_spend.execute(
            DirectSpendCommand(
                user_id=user_id,
                action_type=ActionType.POST_CONFIRM_EDIT,
                idempotency_key="idem-409-key",
            )
        )

    assert exc_info.value.http_status == 409
    assert exc_info.value.domain_status == OrdersStatus.INSUFFICIENT_CREDITS
    assert harness.db.wallets[user_id].available_credits == 0
    assert harness.db.service_orders == {}
    assert harness.db.ledger == []
    assert harness.db.idempotency == {}
