"""Unit tests for Task C2.4-fix1: terminal send status skip & language forwarding.

Covers approved cases:
- C2.4-fix1#1: Window Closed / Blocked / Disallowed race -> skipped_unreachable
- C2.4-fix1#2: Uncertain 0-retry + warning alert & opt-out skip (Stays the same)
- C2.4-fix1#3: CreditsReleasedUseCase bidirectional D-056/D-057 dedup (Stays the same)
- C2.4-fix1#4: OutboundNotificationUseCase forwards user.language to render_reply
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeMessagingGatewayClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
)
from conversation_brain.application.credits_released_use_case import (
    CreditsReleasedCommand,
    CreditsReleasedUseCase,
)
from conversation_brain.application.outbound_notification_use_case import (
    OutboundNotificationUseCase,
)
from conversation_brain.domain.copy import render_reply as real_render_reply
from conversation_brain.domain.entities import (
    ConversationState,
    OutboundNotification,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import ConsentStatus, FlowStage
from conversation_brain.ports.clients import ReachabilityResult, SendMessageResult
from shared.ids import generate_id

FIXED_NOW = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)


def _seed_user(
    store: InMemoryBrainStore,
    *,
    is_opted_out: bool = False,
    language: str = "hinglish",
    channel_user_id: str = "919876543210",
) -> str:
    uid = generate_id("usr_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id=channel_user_id,
        consent_status=ConsentStatus.ACCEPTED,
        is_opted_out=is_opted_out,
        language=language,
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid)
    return uid


@pytest.mark.parametrize(
    "terminal_status",
    ["Window Closed", "Blocked", "Disallowed"],
)
async def test_c2_4_fix1_1_terminal_send_status_marks_skipped_unreachable(
    terminal_status: str,
) -> None:
    """Case C2.4-fix1#1: Racing terminal send status marks skipped_unreachable."""
    store = InMemoryBrainStore()
    uid = _seed_user(store, channel_user_id="919876543211")
    idem_key = f"msg:payconfirm:ord_term_{terminal_status.replace(' ', '_').lower()}:a1"

    gw = FakeMessagingGatewayClient()
    gw.reachability_by_user[("whatsapp", "919876543211")] = ReachabilityResult(
        reachable=True,
        reason="",
    )
    gw.send_outcomes = {
        idem_key: SendMessageResult(
            status=terminal_status,
            message_id=None,
            failure_reason=f"race:{terminal_status}",
        )
    }
    alerts = FakeAlertSink()

    row = OutboundNotification(
        id=generate_id("ntf_"),
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543211",
        notification_type="payment_confirmed",
        idempotency_key=idem_key,
        payload_json={"credits_granted": 3, "new_available_balance": 3},
        run_at=FIXED_NOW - timedelta(seconds=1),
    )
    store.outbound_notifications[row.id] = row

    uc = OutboundNotificationUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        alert_sink=alerts,
        clock=lambda: FIXED_NOW,
    )
    await uc.run_due()

    assert row.status == "skipped_unreachable"
    assert row.attempts == 1
    assert row.locked_until is None
    assert row.completed_at is not None
    assert len(alerts.emitted) == 0
    assert len(gw.sent_messages) == 1

    # Second drain must not resend.
    await uc.run_due()
    assert len(gw.sent_messages) == 1


async def test_c2_4_fix1_2_uncertain_0_retry_and_optout_skip_unchanged() -> None:
    """Case C2.4-fix1#2: Uncertain stays delivered w/ alert; opt-out skips."""
    store = InMemoryBrainStore()
    u_uncertain = _seed_user(store, channel_user_id="919876543221")
    u_optout = _seed_user(store, is_opted_out=True, channel_user_id="919876543222")

    gw = FakeMessagingGatewayClient()
    gw.send_outcomes = {
        "msg:payconfirm:ord_fix1_unc:a1": SendMessageResult(
            status="Uncertain",
            message_id="msg_fix1_unc_1",
            failure_reason="timeout",
        )
    }
    alerts = FakeAlertSink()

    row_unc = OutboundNotification(
        id=generate_id("ntf_"),
        user_id=u_uncertain,
        channel="whatsapp",
        channel_user_id="919876543221",
        notification_type="payment_confirmed",
        idempotency_key="msg:payconfirm:ord_fix1_unc:a1",
        payload_json={"credits_granted": 3, "new_available_balance": 3},
        run_at=FIXED_NOW - timedelta(seconds=1),
    )
    row_opt = OutboundNotification(
        id=generate_id("ntf_"),
        user_id=u_optout,
        channel="whatsapp",
        channel_user_id="919876543222",
        notification_type="payment_confirmed",
        idempotency_key="msg:payconfirm:ord_fix1_opt:a1",
        payload_json={"credits_granted": 3, "new_available_balance": 3},
        run_at=FIXED_NOW - timedelta(seconds=1),
    )
    store.outbound_notifications[row_unc.id] = row_unc
    store.outbound_notifications[row_opt.id] = row_opt

    uc = OutboundNotificationUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        alert_sink=alerts,
        clock=lambda: FIXED_NOW,
    )
    await uc.run_due()
    await uc.run_due()

    assert row_unc.status == "delivered"
    assert row_unc.attempts == 0
    assert row_opt.status == "skipped_unreachable"
    assert len(gw.sent_messages) == 1
    assert len(alerts.emitted) == 1


@pytest.mark.parametrize(
    ("first_reason", "second_reason"),
    [
        ("caller_release", "timeout_auto_release"),
        ("timeout_auto_release", "caller_release"),
    ],
)
async def test_c2_4_fix1_3_credits_released_bidirectional_dedup(
    first_reason: str,
    second_reason: str,
) -> None:
    """Case C2.4-fix1#3: Bidirectional D-056/D-057 dedup for same hold_id."""
    store = InMemoryBrainStore()
    uid = _seed_user(store)
    gw = FakeMessagingGatewayClient()
    uc = CreditsReleasedUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
    )
    hold_id = generate_id("hld_")

    await uc.execute(
        CreditsReleasedCommand(
            event_id=generate_id("evt_"),
            user_id=uid,
            hold_id=hold_id,
            credits_released=1,
            new_available_balance=3,
            release_reason=first_reason,
            trace_id="trc_fix1_dedup_1",
        )
    )
    await uc.execute(
        CreditsReleasedCommand(
            event_id=generate_id("evt_"),
            user_id=uid,
            hold_id=hold_id,
            credits_released=1,
            new_available_balance=3,
            release_reason=second_reason,
            trace_id="trc_fix1_dedup_2",
        )
    )

    assert len(store.outbound_notifications) == 1
    assert hold_id in store.notified_released_holds
    assert len(gw.sent_messages) == 0


@pytest.mark.parametrize(
    ("user_language", "expected_language"),
    [
        ("hindi", "hindi"),
        ("english", "english"),
        ("hinglish", "hinglish"),
        (None, "hinglish"),
    ],
)
async def test_c2_4_fix1_4_outbound_notification_passes_user_language(
    user_language: str | None,
    expected_language: str,
) -> None:
    """Case C2.4-fix1#4: render_reply receives stored user.language or hinglish."""
    store = InMemoryBrainStore()
    uid = _seed_user(
        store,
        language=user_language if user_language is not None else "",
        channel_user_id="919876543230",
    )
    gw = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()

    row = OutboundNotification(
        id=generate_id("ntf_"),
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543230",
        notification_type="payment_confirmed",
        idempotency_key="msg:payconfirm:ord_fix1_lang:a1",
        payload_json={"credits_granted": 3, "new_available_balance": 3},
        run_at=FIXED_NOW - timedelta(seconds=1),
    )
    store.outbound_notifications[row.id] = row

    observed_languages: list[Any] = []

    def _spy_render_reply(*args: Any, **kwargs: Any) -> Any:
        lang = args[1] if len(args) > 1 else kwargs.get("lang")
        observed_languages.append(lang)
        return real_render_reply(*args, **kwargs)

    uc = OutboundNotificationUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        alert_sink=alerts,
        clock=lambda: FIXED_NOW,
    )
    with patch(
        "conversation_brain.application.outbound_notification_use_case.render_reply",
        side_effect=_spy_render_reply,
    ):
        await uc.run_due()

    assert row.status == "delivered"
    assert observed_languages == [expected_language]


@pytest.mark.parametrize("error_code", ["Blocked", "Disallowed"])
async def test_c2_4_fix1_1b_failed_with_terminal_error_code_skips_without_retry(
    error_code: str,
) -> None:
    """Live HTTP gateway returns status=Failed with error_code=Blocked/Disallowed."""
    store = InMemoryBrainStore()
    uid = _seed_user(store, channel_user_id="919876543212")
    idem_key = f"msg:payconfirm:ord_errcode_{error_code.lower()}:a1"

    gw = FakeMessagingGatewayClient()
    gw.reachability_by_user[("whatsapp", "919876543212")] = ReachabilityResult(
        reachable=True,
        reason="",
    )
    gw.send_outcomes = {
        idem_key: SendMessageResult(
            status="Failed",
            message_id=None,
            failure_reason=f"Recipient is {error_code.lower()}",
            error_code=error_code,
        )
    }
    alerts = FakeAlertSink()

    row = OutboundNotification(
        id=generate_id("ntf_"),
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543212",
        notification_type="payment_confirmed",
        idempotency_key=idem_key,
        payload_json={"credits_granted": 3, "new_available_balance": 3},
        run_at=FIXED_NOW - timedelta(seconds=1),
    )
    store.outbound_notifications[row.id] = row

    uc = OutboundNotificationUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        alert_sink=alerts,
        clock=lambda: FIXED_NOW,
    )
    await uc.run_due()

    assert row.status == "skipped_unreachable"
    assert row.attempts == 1
    assert row.locked_until is None
    assert row.completed_at is not None
    assert len(alerts.emitted) == 0
    assert len(gw.sent_messages) == 1
