"""Internal API key, Admin API key, and HMAC-SHA256 webhook verification."""

from __future__ import annotations

import hashlib
import hmac
import os

from fastapi import Header

from shared.errors import DomainError


def _hmac_sha256_hex(payload: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def _constant_time_equals(provided: str, expected: str) -> bool:
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def verify_whatsapp_signature(payload: bytes, signature: str, secret: str) -> bool:
    """Verify WhatsApp X-Hub-Signature-256 ('sha256=<hex>') HMAC-SHA256 signature."""
    if not signature or not secret or not signature.startswith("sha256="):
        return False
    provided = signature[7:].lower()
    if not provided:
        return False
    expected = _hmac_sha256_hex(payload, secret)
    return _constant_time_equals(provided, expected)


def verify_razorpay_signature(payload: bytes, signature: str, secret: str) -> bool:
    """Verify Razorpay X-Razorpay-Signature ('<hex>') HMAC-SHA256 signature."""
    if not signature or not secret:
        return False
    expected = _hmac_sha256_hex(payload, secret)
    return _constant_time_equals(signature.lower(), expected)


def _verify_api_key_and_header(
    env_var: str,
    provided_key: str | None,
    identity_value: str | None,
    *,
    key_label: str,
    identity_header_name: str,
) -> str:
    expected_key = os.environ.get(env_var, "")
    if (
        not expected_key
        or not provided_key
        or not _constant_time_equals(provided_key, expected_key)
    ):
        raise DomainError(
            http_status=401,
            domain_status="Unauthorized",
            message=f"Invalid or missing {key_label}",
            code="UNAUTHORIZED",
        )
    if not identity_value or not identity_value.strip():
        raise DomainError(
            http_status=403,
            domain_status="Forbidden",
            message=f"Missing {identity_header_name} header",
            code="FORBIDDEN",
        )
    return identity_value.strip()


async def verify_internal_api_key(
    x_internal_api_key: str | None = Header(default=None, alias="X-Internal-Api-Key"),
    x_caller_service: str | None = Header(default=None, alias="X-Caller-Service"),
) -> str:
    """Validate internal service-to-service headers and return caller service name."""
    return _verify_api_key_and_header(
        "INTERNAL_API_KEY",
        x_internal_api_key,
        x_caller_service,
        key_label="internal API key",
        identity_header_name="X-Caller-Service",
    )


async def verify_admin_api_key(
    x_admin_api_key: str | None = Header(default=None, alias="X-Admin-Api-Key"),
    x_operator_id: str | None = Header(default=None, alias="X-Operator-Id"),
) -> str:
    """Validate admin endpoint headers and return operator ID."""
    return _verify_api_key_and_header(
        "ADMIN_API_KEY",
        x_admin_api_key,
        x_operator_id,
        key_label="admin API key",
        identity_header_name="X-Operator-Id",
    )
