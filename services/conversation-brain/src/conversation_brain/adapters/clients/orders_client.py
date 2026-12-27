"""HTTP client adapter for orders-payments hold settlement & paywall APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx
from shared.http_client import SharedHttpClient

from conversation_brain.adapters.clients._json import (
    build_correlation_headers,
    extract_error_code,
    parse_envelope_error,
)
from conversation_brain.domain.errors import (
    OrdersConflictError,
    OrdersPermanentError,
    OrdersTransientError,
)
from conversation_brain.ports.clients import (
    BalanceHistoryResult,
    EntitlementCheckResult,
    HoldHeartbeatResult,
    HoldSettlementResult,
    ReserveHoldResult,
    SpendCreditsResult,
)


class HttpOrdersClient:
    """Async httpx client calling orders-payments internal APIs."""

    def __init__(self, http_client: SharedHttpClient) -> None:
        self._http_client = http_client

    def _raise_for_status(
        self,
        response: httpx.Response,
        payload: dict[str, Any],
        domain_status: str,
        err_msg: str,
    ) -> None:
        if response.status_code == 409:
            raise OrdersConflictError(
                err_msg,
                domain_status=domain_status,
                code=extract_error_code(payload, "ORDERS_CONFLICT"),
            )
        if response.status_code in (400, 404):
            raise OrdersPermanentError(
                err_msg,
                status_code=response.status_code,
                domain_status=domain_status,
            )
        if response.status_code >= 500 or response.status_code == 429:
            raise OrdersTransientError(
                err_msg,
                status_code=response.status_code,
                domain_status=domain_status,
            )
        if response.is_error:
            raise OrdersPermanentError(
                err_msg,
                status_code=response.status_code,
                domain_status=domain_status,
            )

    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        idempotency_key: str | None = None,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        headers = build_correlation_headers(trace_id=trace_id, turn_id=turn_id)
        try:
            if method == "GET":
                response = await self._http_client.get(
                    path,
                    params=params,
                    headers=headers,
                )
            else:
                response = await self._http_client.post(
                    path,
                    idempotency_key=idempotency_key,
                    headers=headers,
                    json=json_body,
                )
        except httpx.HTTPError as exc:
            raise OrdersTransientError(
                f"orders-payments request failed: {type(exc).__name__}",
                status_code=503,
            ) from exc

        payload, domain_status, err_msg = parse_envelope_error(response)
        self._raise_for_status(response, payload, domain_status, err_msg)
        return domain_status, payload

    async def check_entitlement(
        self,
        *,
        user_id: str,
        action_type: str,
        profile_id: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> EntitlementCheckResult:
        body: dict[str, Any] = {"user_id": user_id, "action_type": action_type}
        if profile_id is not None:
            body["profile_id"] = profile_id

        _, payload = await self._request_json(
            "POST",
            "/v1/entitlements/check",
            json_body=body,
            trace_id=trace_id,
            turn_id=turn_id,
        )
        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        return EntitlementCheckResult(
            eligible=bool(data_dict.get("eligible", False)),
            credits_required=int(data_dict.get("credits_required") or 0),
            available_credits=int(data_dict.get("available_credits") or 0),
            held_credits=int(data_dict.get("held_credits") or 0),
            shortfall_credits=int(data_dict.get("shortfall_credits") or 0),
            resolved_action_type=str(
                data_dict.get("resolved_action_type") or action_type
            ),
            is_free_allowance=bool(data_dict.get("is_free_allowance", False)),
            welcome_just_granted=bool(data_dict.get("welcome_just_granted", False)),
            profile_already_unlocked=bool(
                data_dict.get("profile_already_unlocked", False)
            ),
        )

    async def get_balance_history(
        self,
        *,
        user_id: str,
        limit: int = 1,
        trace_id: str | None = None,
    ) -> BalanceHistoryResult:
        _, payload = await self._request_json(
            "GET",
            f"/v1/users/{user_id}/balance-history",
            params={"limit": str(limit)},
            trace_id=trace_id,
        )
        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        wallet = data_dict.get("wallet")
        wallet_dict = wallet if isinstance(wallet, dict) else {}
        return BalanceHistoryResult(
            available_credits=int(wallet_dict.get("available_credits") or 0),
            held_credits=int(wallet_dict.get("held_credits") or 0),
            welcome_granted=bool(wallet_dict.get("welcome_granted", False)),
        )

    async def spend_credits(
        self,
        *,
        user_id: str,
        action_type: str,
        idempotency_key: str,
        profile_id: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> SpendCreditsResult:
        body: dict[str, Any] = {"user_id": user_id, "action_type": action_type}
        if profile_id is not None:
            body["profile_id"] = profile_id

        domain_status, payload = await self._request_json(
            "POST",
            "/v1/credits/spend",
            idempotency_key=idempotency_key,
            json_body=body,
            trace_id=trace_id,
            turn_id=turn_id,
        )
        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        service_order_id = data_dict.get("service_order_id")
        ledger_id = data_dict.get("ledger_entry_id")
        return SpendCreditsResult(
            status=domain_status,
            credits_spent=int(data_dict.get("credits_spent") or 0),
            available_credits=int(data_dict.get("available_credits") or 0),
            service_order_id=(
                str(service_order_id) if service_order_id is not None else None
            ),
            ledger_entry_id=str(ledger_id) if ledger_id is not None else None,
        )

    async def reserve_hold(
        self,
        *,
        user_id: str,
        action_type: str,
        idempotency_key: str,
        profile_id: str | None = None,
        turn_id: str | None = None,
        trace_id: str | None = None,
    ) -> ReserveHoldResult:
        body: dict[str, Any] = {"user_id": user_id, "action_type": action_type}
        if profile_id is not None:
            body["profile_id"] = profile_id
        if turn_id is not None:
            body["turn_id"] = turn_id

        domain_status, payload = await self._request_json(
            "POST",
            "/v1/holds",
            idempotency_key=idempotency_key,
            json_body=body,
            trace_id=trace_id,
            turn_id=turn_id,
        )
        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        return ReserveHoldResult(
            status=domain_status,
            hold_id=str(data_dict.get("hold_id") or ""),
            credits_held=int(data_dict.get("credits_held") or 0),
        )

    async def release_hold(
        self,
        *,
        hold_id: str,
        idempotency_key: str,
        reason: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> HoldSettlementResult:
        body: dict[str, Any] = {}
        if reason is not None:
            body["reason"] = reason
        return await self._post_settlement(
            path=f"/v1/holds/{hold_id}/release",
            hold_id=hold_id,
            idempotency_key=idempotency_key,
            json_body=body,
            trace_id=trace_id,
            turn_id=turn_id,
            credits_key="credits_released",
        )

    async def commit_hold(
        self,
        *,
        hold_id: str,
        idempotency_key: str,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> HoldSettlementResult:
        return await self._post_settlement(
            path=f"/v1/holds/{hold_id}/commit",
            hold_id=hold_id,
            idempotency_key=idempotency_key,
            json_body={},
            trace_id=trace_id,
            turn_id=turn_id,
            credits_key="credits_committed",
        )

    async def heartbeat_hold(
        self,
        *,
        hold_id: str,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> HoldHeartbeatResult:
        domain_status, payload = await self._request_json(
            "POST",
            f"/v1/holds/{hold_id}/heartbeat",
            json_body={},
            trace_id=trace_id,
            turn_id=turn_id,
        )
        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        expires_at: datetime | None = None
        raw_exp = data_dict.get("expires_at")
        if isinstance(raw_exp, str) and raw_exp.strip():
            try:
                expires_at = datetime.fromisoformat(raw_exp.replace("Z", "+00:00"))
            except ValueError:
                expires_at = None
        return HoldHeartbeatResult(
            status=domain_status,
            hold_id=str(data_dict.get("hold_id") or hold_id),
            expires_at=expires_at,
        )

    async def _post_settlement(
        self,
        *,
        path: str,
        hold_id: str,
        idempotency_key: str,
        json_body: dict[str, Any],
        trace_id: str | None,
        turn_id: str | None,
        credits_key: str,
    ) -> HoldSettlementResult:
        domain_status, payload = await self._request_json(
            "POST",
            path,
            idempotency_key=idempotency_key,
            json_body=json_body,
            trace_id=trace_id,
            turn_id=turn_id,
        )
        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        return HoldSettlementResult(
            status=domain_status,
            hold_id=str(data_dict.get("hold_id") or hold_id),
            credits_affected=int(data_dict.get(credits_key) or 0),
        )

    async def get_catalog_offers(
        self,
        *,
        user_id: str | None = None,
        trace_id: str | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, str] = {}
        if user_id is not None:
            params["user_id"] = user_id
        _, payload = await self._request_json(
            "GET",
            "/v1/catalog/offers",
            params=params or None,
            trace_id=trace_id,
        )
        data = payload.get("data")
        if isinstance(data, dict):
            # orders-payments returns {"packs": [...], "actions": [...]};
            # also accept "offers" for contract flexibility.
            packs = data.get("packs")
            if isinstance(packs, list):
                return [item for item in packs if isinstance(item, dict)]
            offers = data.get("offers")
            if isinstance(offers, list):
                return [item for item in offers if isinstance(item, dict)]
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        return []

    async def start_payment(
        self,
        *,
        user_id: str,
        pack_id: str,
        idempotency_key: str,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        domain_status, payload = await self._request_json(
            "POST",
            "/v1/payments/start",
            idempotency_key=idempotency_key,
            json_body={"user_id": user_id, "pack_id": pack_id},
            trace_id=trace_id,
        )
        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        return {"status": domain_status, **data_dict}

    async def submit_manual_claim(
        self,
        *,
        order_id: str,
        user_id: str,
        utr: str,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        domain_status, payload = await self._request_json(
            "POST",
            "/v1/manual-claims",
            json_body={"order_id": order_id, "user_id": user_id, "utr": utr},
            trace_id=trace_id,
        )
        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        return {"status": domain_status, **data_dict}
