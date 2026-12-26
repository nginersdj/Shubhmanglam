"""Unit tests for Task 1.6-fix1: callback client, anonymize CLI, settings & env."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from orders_payments.adapters.clients.brain_callback_client import (
    HttpConversationBrainCallbackClient,
)
from orders_payments.application.dto import AnonymizeUserCommand, AnonymizeUserResult
from orders_payments.domain.entities import OrdersStatus
from orders_payments.ports.clients import CallbackDeliveryError
from orders_payments.settings import OrdersSettings
from orders_payments.worker import anonymize as anonymize_cli
from shared.envelope import SignalEnvelope
from shared.errors import DomainError

REPO_ROOT = Path(__file__).resolve().parents[4]


def _make_envelope(
    *,
    event_type: str,
    payload: dict[str, Any],
    trace_id: str = "trc_fix1_cb_001",
    turn_id: str | None = "trn_fix1_cb_001",
) -> SignalEnvelope[dict[str, Any]]:
    return SignalEnvelope[dict[str, Any]](
        event_id="evt_01960000-0000-7000-8000-000000000001",
        event_type=event_type,
        occurred_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
        trace_id=trace_id,
        turn_id=turn_id,
        payload=payload,
    )


async def test_1_6_fix1_06_http_callback_client_headers_and_errors() -> None:
    """1.6-fix1#6: HttpConversationBrainCallbackClient paths, headers & errors."""
    captured: list[httpx.Request] = []
    mode = "ok"

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if mode == "ok":
            return httpx.Response(200, json={"status": "ok"})
        if mode == "400":
            return httpx.Response(400, json={"detail": "bad request"})
        if mode == "422":
            return httpx.Response(422, json={"detail": "validation error"})
        if mode == "429":
            return httpx.Response(429, json={"detail": "rate limited"})
        if mode == "500":
            return httpx.Response(500, json={"detail": "server error"})
        if mode == "timeout":
            raise httpx.ConnectTimeout("timed out connecting to conversation-brain")
        raise AssertionError(f"Unexpected mode: {mode}")

    client = HttpConversationBrainCallbackClient(
        base_url="http://conversation-brain:8004/",
        internal_api_key="int-secret-key-fix1",
        transport=httpx.MockTransport(handler),
    )

    try:
        # 1. payment.confirmed -> 200 OK
        pay_env = _make_envelope(
            event_type="payment.confirmed",
            payload={
                "order_id": "ord_1",
                "user_id": "usr_1",
                "credits_granted": 3,
                "available_credits": 5,
                "verification_source": "manual_admin",
            },
            trace_id="trc_pay_1",
            turn_id="trn_pay_1",
        )
        await client.send_payment_confirmed(pay_env)

        assert len(captured) == 1
        req_pay = captured[0]
        assert req_pay.method == "POST"
        assert req_pay.url.path == "/v1/callbacks/payment-confirmed"
        assert req_pay.headers["x-internal-api-key"] == "int-secret-key-fix1"
        assert req_pay.headers["x-caller-service"] == "orders-payments"
        assert req_pay.headers["x-trace-id"] == "trc_pay_1"
        assert req_pay.headers["x-turn-id"] == "trn_pay_1"
        assert json.loads(req_pay.content.decode("utf-8")) == pay_env.model_dump(
            mode="json"
        )

        # 2. credits.released (with turn_id=None) -> 200 OK
        rel_env = _make_envelope(
            event_type="credits.released",
            payload={
                "user_id": "usr_1",
                "hold_id": None,
                "credits_released": 1,
                "available_credits": 6,
                "release_reason": "admin_refund",
                "note": "Manual refund",
            },
            trace_id="trc_rel_1",
            turn_id=None,
        )
        await client.send_credits_released(rel_env)

        assert len(captured) == 2
        req_rel = captured[1]
        assert req_rel.method == "POST"
        assert req_rel.url.path == "/v1/callbacks/credits-released"
        assert req_rel.headers["x-internal-api-key"] == "int-secret-key-fix1"
        assert req_rel.headers["x-caller-service"] == "orders-payments"
        assert req_rel.headers["x-trace-id"] == "trc_rel_1"
        assert "x-turn-id" not in req_rel.headers
        assert json.loads(req_rel.content.decode("utf-8")) == rel_env.model_dump(
            mode="json"
        )

        # 3. 400 and 422 -> non-transient CallbackDeliveryError
        for status_mode, expected_code in (("400", 400), ("422", 422)):
            mode = status_mode
            with pytest.raises(CallbackDeliveryError) as exc_info:
                await client.send_payment_confirmed(pay_env)
            assert exc_info.value.status_code == expected_code
            assert exc_info.value.is_transient is False

        # 4. 429 and 500 -> transient CallbackDeliveryError
        for status_mode, expected_code in (("429", 429), ("500", 500)):
            mode = status_mode
            with pytest.raises(CallbackDeliveryError) as exc_info:
                await client.send_credits_released(rel_env)
            assert exc_info.value.status_code == expected_code
            assert exc_info.value.is_transient is True

        # 5. ConnectTimeout -> transient CallbackDeliveryError with status_code=None
        mode = "timeout"
        with pytest.raises(CallbackDeliveryError) as exc_info:
            await client.send_payment_confirmed(pay_env)
        assert exc_info.value.status_code is None
        assert exc_info.value.is_transient is True
    finally:
        await client.aclose()


@dataclass
class _StubAnonymizeUseCase:
    calls: list[AnonymizeUserCommand]
    error: Exception | None = None

    async def execute(self, cmd: AnonymizeUserCommand) -> AnonymizeUserResult:
        self.calls.append(cmd)
        if self.error is not None:
            raise self.error
        return AnonymizeUserResult(
            original_user_id=cmd.user_id,
            anonymized_user_id="anon_0123456789abcdef",
            rows_updated={"user_wallets": 1, "payment_orders": 2},
        )


class _StubContainer:
    def __init__(self, use_case: _StubAnonymizeUseCase) -> None:
        self.anonymize_user = use_case
        self.closed = False

    async def close(self) -> None:
        self.closed = True


def test_1_6_fix1_07_anonymize_cli_main_success_force_and_failure(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """1.6-fix1#7: anonymize CLI passes args, prints anon_id JSON, handles errors."""
    secret_sentinel = "SUPER_SECRET_ANON_SALT_FIX1_999"
    monkeypatch.setenv("ANONYMIZATION_SALT", secret_sentinel)
    monkeypatch.setenv("INTERNAL_API_KEY", secret_sentinel)

    # 1. Default force=False -> exit code 0, JSON with anon_id
    uc_ok = _StubAnonymizeUseCase(calls=[])
    container_ok = _StubContainer(uc_ok)
    monkeypatch.setattr(
        anonymize_cli,
        "build_container",
        lambda _settings, *, enable_background_workers=False: container_ok,
    )

    rc_default = anonymize_cli.main(["usr_test_1"])
    captured_default = capsys.readouterr()
    assert rc_default == 0
    assert container_ok.closed is True
    assert uc_ok.calls == [AnonymizeUserCommand(user_id="usr_test_1", force=False)]
    parsed_default = json.loads(captured_default.out)
    assert parsed_default["anonymized_user_id"] == "anon_0123456789abcdef"
    assert "anon_" in captured_default.out

    # 2. --force -> force=True, exit code 0
    uc_force = _StubAnonymizeUseCase(calls=[])
    container_force = _StubContainer(uc_force)
    monkeypatch.setattr(
        anonymize_cli,
        "build_container",
        lambda _settings, *, enable_background_workers=False: container_force,
    )

    rc_force = anonymize_cli.main(["usr_test_1", "--force"])
    captured_force = capsys.readouterr()
    assert rc_force == 0
    assert container_force.closed is True
    assert uc_force.calls == [AnonymizeUserCommand(user_id="usr_test_1", force=True)]
    assert json.loads(captured_force.out)["anonymized_user_id"].startswith("anon_")

    # 3. Active hold blocks anonymization -> non-zero exit code, no secret leak
    uc_fail = _StubAnonymizeUseCase(
        calls=[],
        error=DomainError(
            409,
            OrdersStatus.HOLD_ALREADY_ACTIVE,
            "User has an active credit hold; pass --force to override",
        ),
    )
    container_fail = _StubContainer(uc_fail)
    monkeypatch.setattr(
        anonymize_cli,
        "build_container",
        lambda _settings, *, enable_background_workers=False: container_fail,
    )

    rc_fail = anonymize_cli.main(["usr_test_1"])
    captured_fail = capsys.readouterr()
    assert rc_fail != 0
    assert container_fail.closed is True
    assert secret_sentinel not in captured_fail.out
    assert secret_sentinel not in captured_fail.err


def test_1_6_fix1_08_orders_settings_defaults_and_env_example(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.6-fix1#8: OrdersSettings defaults to real/empty secrets & .env.example."""
    for var in (
        "RAZORPAY_MODE",
        "INTERNAL_API_KEY",
        "ADMIN_API_KEY",
        "APPROVAL_TOKEN_SECRET",
        "ANONYMIZATION_SALT",
    ):
        monkeypatch.delenv(var, raising=False)

    settings = OrdersSettings(_env_file=None)  # type: ignore[call-arg]
    assert settings.razorpay_mode == "real"
    assert settings.internal_api_key == ""
    assert settings.admin_api_key == ""
    assert settings.approval_token_secret == ""
    assert settings.anonymization_salt == ""

    env_example_path = REPO_ROOT / ".env.example"
    env_text = env_example_path.read_text(encoding="utf-8")
    documented_keys = {
        line.split("=", 1)[0].strip()
        for line in env_text.splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    }
    required_keys = {
        "ORDERS_PAYMENTS_PORT",
        "CONVERSATION_BRAIN_BASE_URL",
        "RAZORPAY_KEY_ID",
        "RAZORPAY_KEY_SECRET",
        "RAZORPAY_WEBHOOK_SECRET",
        "APPROVAL_TOKEN_SECRET",
        "ANONYMIZATION_SALT",
        "PUBLIC_ADMIN_BASE_URL",
    }
    missing = required_keys - documented_keys
    assert not missing, f"Missing keys in .env.example: {sorted(missing)}"
