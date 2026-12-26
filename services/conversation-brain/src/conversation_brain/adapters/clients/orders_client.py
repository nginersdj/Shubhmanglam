"""HTTP client adapter for orders-payments hold settlement APIs."""

from __future__ import annotations

from typing import Any

import httpx
from shared.http_client import SharedHttpClient

from conversation_brain.adapters.clients._json import safe_json
from conversation_brain.domain.errors import OrdersPermanentError, OrdersTransientError
from conversation_brain.ports.clients import HoldSettlementResult


class HttpOrdersClient:
    """Async httpx client calling orders-payments hold settlement APIs."""

    def __init__(self, http_client: SharedHttpClient) -> None:
        self._http_client = http_client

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
        headers: dict[str, str] = {}
        if trace_id is not None:
            headers["X-Trace-Id"] = trace_id
        if turn_id is not None:
            headers["X-Turn-Id"] = turn_id

        try:
            response = await self._http_client.post(
                path,
                idempotency_key=idempotency_key,
                headers=headers or None,
                json=json_body,
            )
        except httpx.HTTPError as exc:
            raise OrdersTransientError(
                f"orders-payments request failed: {type(exc).__name__}",
                status_code=503,
            ) from exc

        payload = safe_json(response)
        domain_status = str(payload.get("status") or f"HTTP {response.status_code}")
        err_obj = payload.get("error")
        err_msg = (
            str(err_obj.get("message"))
            if isinstance(err_obj, dict) and err_obj.get("message")
            else domain_status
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

        data = payload.get("data")
        data_dict = data if isinstance(data, dict) else {}
        return HoldSettlementResult(
            status=domain_status,
            hold_id=str(data_dict.get("hold_id") or hold_id),
            credits_affected=int(data_dict.get(credits_key) or 0),
        )
