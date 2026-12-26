"""Pure HMAC-SHA256 72h action-bound approval token helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import datetime

from orders_payments.domain.errors import InvalidApprovalTokenError, InvalidInputError

_VALID_ACTIONS: frozenset[str] = frozenset({"approve", "reject"})


@dataclass(frozen=True, slots=True)
class ApprovalTokenPayload:
    claim_id: str
    action: str
    exp: int


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def sign_approval_token(
    *,
    claim_id: str,
    action: str,
    expires_at: datetime,
    secret: str,
) -> str:
    """Sign an action-bound HMAC-SHA256 token for manual claim approval/rejection."""
    clean_claim = claim_id.strip()
    clean_action = action.strip().lower()
    if not clean_claim:
        raise InvalidInputError("claim_id must be non-empty")
    if clean_action not in _VALID_ACTIONS:
        raise InvalidInputError("action must be 'approve' or 'reject'")
    if not secret:
        raise InvalidInputError("approval token secret must be configured")

    payload = {
        "action": clean_action,
        "claim_id": clean_claim,
        "exp": int(expires_at.timestamp()),
    }
    payload_bytes = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)
    sig = hmac.new(
        secret.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def verify_approval_token(
    *,
    token: str,
    expected_claim_id: str,
    expected_action: str,
    secret: str,
    now: datetime,
) -> ApprovalTokenPayload:
    """Verify signature, claim_id, action, and expiry of an approval token."""
    if not token or not secret or "." not in token:
        raise InvalidApprovalTokenError()

    parts = token.split(".")
    if len(parts) != 2:
        raise InvalidApprovalTokenError()
    payload_b64, sig_b64 = parts
    if not payload_b64 or not sig_b64:
        raise InvalidApprovalTokenError()

    expected_sig = _b64url_encode(
        hmac.new(
            secret.encode("utf-8"),
            payload_b64.encode("ascii"),
            hashlib.sha256,
        ).digest()
    )
    if not hmac.compare_digest(sig_b64.encode("ascii"), expected_sig.encode("ascii")):
        raise InvalidApprovalTokenError()

    try:
        raw_payload = _b64url_decode(payload_b64)
        parsed = json.loads(raw_payload.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise InvalidApprovalTokenError() from exc

    if not isinstance(parsed, dict):
        raise InvalidApprovalTokenError()

    claim_id = parsed.get("claim_id")
    action = parsed.get("action")
    exp = parsed.get("exp")
    if (
        not isinstance(claim_id, str)
        or not isinstance(action, str)
        or not isinstance(exp, int)
        or isinstance(exp, bool)
    ):
        raise InvalidApprovalTokenError()

    if claim_id != expected_claim_id or action != expected_action:
        raise InvalidApprovalTokenError()
    if int(now.timestamp()) > exp:
        raise InvalidApprovalTokenError("Approval token has expired")

    return ApprovalTokenPayload(claim_id=claim_id, action=action, exp=exp)
