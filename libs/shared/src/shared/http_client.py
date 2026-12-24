"""Shared async httpx client propagating correlation and internal auth headers."""

from __future__ import annotations

from typing import Any

import httpx

from shared.logging import get_trace_id, get_turn_id


class SharedHttpClient:
    """Async HTTP client propagating X-Trace-Id, X-Turn-Id, auth & idempotency."""

    def __init__(
        self,
        *,
        caller_service: str,
        internal_api_key: str,
        base_url: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self._caller_service = caller_service
        self._internal_api_key = internal_api_key
        self._base_url = base_url
        self._transport = transport
        self._timeout_seconds = timeout_seconds
        self._client: httpx.AsyncClient | None = None

    def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                transport=self._transport,
                timeout=self._timeout_seconds,
            )
        return self._client

    def _build_headers(
        self,
        *,
        idempotency_key: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Headers:
        merged = httpx.Headers(headers)
        merged["X-Caller-Service"] = self._caller_service
        merged["X-Internal-Api-Key"] = self._internal_api_key

        trace_id = get_trace_id()
        if trace_id is not None and "x-trace-id" not in merged:
            merged["X-Trace-Id"] = trace_id

        turn_id = get_turn_id()
        if turn_id is not None and "x-turn-id" not in merged:
            merged["X-Turn-Id"] = turn_id

        if idempotency_key is not None:
            merged["X-Idempotency-Key"] = idempotency_key

        return merged

    async def request(
        self,
        method: str,
        url: str,
        *,
        idempotency_key: str | None = None,
        headers: dict[str, str] | None = None,
        json: Any = None,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        client = self._ensure_client()
        req_headers = self._build_headers(
            idempotency_key=idempotency_key,
            headers=headers,
        )
        return await client.request(
            method,
            url,
            headers=req_headers,
            json=json,
            params=params,
        )

    async def get(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        return await self.request("GET", url, headers=headers, params=params)

    async def post(
        self,
        url: str,
        *,
        idempotency_key: str | None = None,
        headers: dict[str, str] | None = None,
        json: Any = None,
    ) -> httpx.Response:
        return await self.request(
            "POST",
            url,
            idempotency_key=idempotency_key,
            headers=headers,
            json=json,
        )

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> SharedHttpClient:
        self._ensure_client()
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()
