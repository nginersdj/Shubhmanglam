"""Shared fixtures and helpers for full-stack Docker Compose E2E tests."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import asyncpg  # type: ignore[import-untyped]
import httpx
import pytest


@dataclass(frozen=True, slots=True)
class E2EConfig:
    messaging_gateway_url: str
    voice_speech_url: str
    llm_url: str
    conversation_brain_url: str
    astrology_kundli_url: str
    orders_payments_url: str
    media_storage_url: str
    postgres_host: str
    postgres_port: int
    postgres_user: str
    postgres_password: str
    internal_api_key: str
    admin_api_key: str
    whatsapp_app_secret: str
    razorpay_webhook_secret: str

    @property
    def service_urls(self) -> dict[str, str]:
        return {
            "messaging-gateway": self.messaging_gateway_url,
            "voice-speech": self.voice_speech_url,
            "llm": self.llm_url,
            "conversation-brain": self.conversation_brain_url,
            "astrology-kundli": self.astrology_kundli_url,
            "orders-payments": self.orders_payments_url,
            "media-storage": self.media_storage_url,
        }


def load_e2e_config() -> E2EConfig:
    return E2EConfig(
        messaging_gateway_url=os.getenv(
            "E2E_MESSAGING_GATEWAY_URL", "http://127.0.0.1:8001"
        ),
        voice_speech_url=os.getenv("E2E_VOICE_SPEECH_URL", "http://127.0.0.1:8002"),
        llm_url=os.getenv("E2E_LLM_URL", "http://127.0.0.1:8003"),
        conversation_brain_url=os.getenv(
            "E2E_CONVERSATION_BRAIN_URL", "http://127.0.0.1:8004"
        ),
        astrology_kundli_url=os.getenv(
            "E2E_ASTROLOGY_KUNDLI_URL", "http://127.0.0.1:8005"
        ),
        orders_payments_url=os.getenv(
            "E2E_ORDERS_PAYMENTS_URL", "http://127.0.0.1:8006"
        ),
        media_storage_url=os.getenv("E2E_MEDIA_STORAGE_URL", "http://127.0.0.1:8007"),
        postgres_host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        postgres_port=int(os.getenv("POSTGRES_PORT", "5433")),
        postgres_user=os.getenv("POSTGRES_USER", "postgres"),
        postgres_password=os.getenv("POSTGRES_PASSWORD", "postgres"),
        internal_api_key=os.getenv("INTERNAL_API_KEY", "change-me-internal-api-key"),
        admin_api_key=os.getenv("ADMIN_API_KEY", "change-me-admin-api-key"),
        whatsapp_app_secret=os.getenv(
            "GATEWAY_WHATSAPP__APP_SECRET", "change-me-whatsapp-app-secret"
        ),
        razorpay_webhook_secret=os.getenv(
            "RAZORPAY_WEBHOOK_SECRET", "change-me-razorpay-webhook-secret"
        ),
    )


def unique_wa_id(prefix: str = "9198") -> str:
    """Return a unique digits-only WhatsApp user ID (12 digits)."""
    suffix = str(uuid.uuid4().int % 100_000_000).zfill(8)
    return f"{prefix}{suffix}"


def unique_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def sign_whatsapp_webhook(raw_body: bytes, secret: str) -> str:
    mac = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={mac}"


def sign_razorpay_webhook(raw_body: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def internal_headers(
    cfg: E2EConfig,
    *,
    caller: str = "e2e-harness",
    idempotency_key: str | None = None,
    trace_id: str | None = None,
    turn_id: str | None = None,
) -> dict[str, str]:
    headers: dict[str, str] = {
        "X-Internal-Api-Key": cfg.internal_api_key,
        "X-Caller-Service": caller,
        "X-Trace-Id": trace_id or unique_id("trc"),
    }
    if idempotency_key is not None:
        headers["X-Idempotency-Key"] = idempotency_key
    if turn_id is not None:
        headers["X-Turn-Id"] = turn_id
    return headers


def admin_headers(
    cfg: E2EConfig,
    *,
    operator_id: str = "e2e-operator",
    trace_id: str | None = None,
) -> dict[str, str]:
    return {
        "X-Admin-Api-Key": cfg.admin_api_key,
        "X-Operator-Id": operator_id,
        "X-Trace-Id": trace_id or unique_id("trc"),
    }


def build_whatsapp_webhook_payload(
    wa_id: str,
    messages: list[dict[str, Any]],
    *,
    profile_name: str = "E2E Tester",
) -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba_e2e",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "910000000000",
                                "phone_number_id": "phone_e2e",
                            },
                            "contacts": [
                                {
                                    "profile": {"name": profile_name},
                                    "wa_id": wa_id,
                                }
                            ],
                            "messages": messages,
                        },
                    }
                ],
            }
        ],
    }


def build_whatsapp_text_message(wa_id: str, msg_id: str, text: str) -> dict[str, Any]:
    return {
        "from": wa_id,
        "id": msg_id,
        "timestamp": str(int(time.time())),
        "type": "text",
        "text": {"body": text},
    }


def build_whatsapp_voice_message(
    wa_id: str,
    msg_id: str,
    media_id: str,
    *,
    mime_type: str = "audio/ogg; codecs=opus",
) -> dict[str, Any]:
    return {
        "from": wa_id,
        "id": msg_id,
        "timestamp": str(int(time.time())),
        "type": "audio",
        "audio": {"id": media_id, "mime_type": mime_type, "voice": True},
    }


def build_whatsapp_button_reply(
    wa_id: str,
    msg_id: str,
    button_id: str,
    button_title: str,
) -> dict[str, Any]:
    return {
        "from": wa_id,
        "id": msg_id,
        "timestamp": str(int(time.time())),
        "type": "interactive",
        "interactive": {
            "type": "button_reply",
            "button_reply": {"id": button_id, "title": button_title},
        },
    }


def build_razorpay_payment_link_paid_payload(
    *,
    event_id: str,
    payment_id: str,
    provider_link_id: str,
    reference_code: str,
    amount_minor: int,
) -> dict[str, Any]:
    return {
        "event": "payment_link.paid",
        "account_id": "acc_e2e",
        "created_at": int(time.time()),
        "id": event_id,
        "payload": {
            "payment_link": {
                "entity": {
                    "id": provider_link_id,
                    "reference_id": reference_code,
                    "amount": amount_minor,
                    "currency": "INR",
                    "status": "paid",
                }
            },
            "payment": {
                "entity": {
                    "id": payment_id,
                    "amount": amount_minor,
                    "currency": "INR",
                    "status": "captured",
                }
            },
        },
    }


async def post_whatsapp_webhook(
    client: httpx.AsyncClient,
    cfg: E2EConfig,
    payload: dict[str, Any],
) -> httpx.Response:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    sig = sign_whatsapp_webhook(raw, cfg.whatsapp_app_secret)
    return await client.post(
        f"{cfg.messaging_gateway_url}/v1/webhooks/whatsapp",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": sig,
        },
    )


async def wait_for(
    predicate: Callable[[], Awaitable[bool]],
    *,
    timeout_s: float = 30.0,
    interval_s: float = 0.5,
    description: str = "condition",
) -> None:
    deadline = time.monotonic() + timeout_s
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            if await predicate():
                return
        except Exception as exc:  # pragma: no cover - diagnostic capture
            last_error = exc
        await asyncio.sleep(interval_s)
    detail = f" (last error: {last_error})" if last_error is not None else ""
    raise AssertionError(
        f"Timed out after {timeout_s:.1f}s waiting for {description}{detail}"
    )


async def connect_db(cfg: E2EConfig, db_name: str) -> asyncpg.Connection:
    return await asyncpg.connect(
        host=cfg.postgres_host,
        port=cfg.postgres_port,
        user=cfg.postgres_user,
        password=cfg.postgres_password,
        database=db_name,
    )


def restart_compose_services(services: list[str]) -> None:
    cmd = ["docker", "compose", "restart", *services]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise AssertionError(
            f"Failed to restart compose services {services}: {result.stderr.strip()}"
        )


_REQUIRED_FAKE_ENV: dict[str, dict[str, str]] = {
    "llm": {"LLM_PROVIDER_MODE": "fake"},
    "orders-payments": {"RAZORPAY_MODE": "fake"},
    "astrology-kundli": {"PROKERALA_MODE": "fake"},
    "voice-speech": {
        "NAVANA_MODE": "fake",
        "BOLNA_MODE": "fake",
        "LOCAL_VOICE_MODE": "fake",
    },
    "messaging-gateway": {"GATEWAY_WHATSAPP__MODE": "fake"},
}


@pytest.fixture(scope="session", autouse=True)
def assert_fake_provider_modes() -> None:
    """Fail fast if any running Compose container is not in fake provider mode."""
    violations: list[str] = []
    for service, expected_env in _REQUIRED_FAKE_ENV.items():
        ps = subprocess.run(
            [
                "docker",
                "compose",
                "-f",
                "docker-compose.yml",
                "-f",
                "tests/e2e/docker-compose.e2e.yml",
                "ps",
                "-q",
                service,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        container_id = ps.stdout.strip()
        if ps.returncode != 0 or not container_id:
            return
        inspect = subprocess.run(
            [
                "docker",
                "inspect",
                "--format",
                "{{range .Config.Env}}{{println .}}{{end}}",
                container_id,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if inspect.returncode != 0:
            continue
        env_map: dict[str, str] = {}
        for line in inspect.stdout.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                env_map[k] = v
        for key, wanted in expected_env.items():
            actual = env_map.get(key)
            if actual != wanted:
                violations.append(f"{service}: {key}={actual!r} (expected {wanted!r})")
    if violations:
        raise pytest.UsageError(
            "Refusing to run E2E suite against non-fake providers:\n  - "
            + "\n  - ".join(violations)
            + "\nStart stack with: docker compose -f docker-compose.yml "
            "-f tests/e2e/docker-compose.e2e.yml up -d"
        )


@pytest.fixture(scope="session")
def e2e_config() -> E2EConfig:
    return load_e2e_config()


@pytest.fixture
async def http_client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=30.0) as client:
        yield client
