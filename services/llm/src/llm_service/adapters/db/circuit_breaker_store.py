"""Circuit breaker stores (Postgres JSONB atomic lease + in-memory KV)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from shared.kv_store import KeyValueStore
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from llm_service.domain.entities import ProviderName
from llm_service.domain.state_machine import (
    CircuitBreakerState,
    CircuitState,
    circuit_state_to_dict,
)

CB_KEY_PREFIX = "llm:cb:"


def _cb_key(provider: ProviderName) -> str:
    return f"{CB_KEY_PREFIX}{provider.value}"


def _parse_dt(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC)
    if isinstance(raw, str) and raw:
        parsed = datetime.fromisoformat(raw)
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
    return None


def serialize_cb_state(state: CircuitBreakerState) -> dict[str, Any]:
    return circuit_state_to_dict(state)


def deserialize_cb_state(raw: Any) -> CircuitBreakerState:
    if raw is None:
        return CircuitBreakerState()
    data = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(data, dict):
        return CircuitBreakerState()
    return CircuitBreakerState(
        state=CircuitState(str(data.get("state", CircuitState.CLOSED.value))),
        consecutive_failures=int(data.get("consecutive_failures", 0)),
        open_until=_parse_dt(data.get("open_until")),
        probe_expires_at=_parse_dt(data.get("probe_expires_at")),
    )


class PostgresCircuitBreakerStore:
    """Manages llm:cb:<provider> rows in kv_store with atomic HALF_OPEN leasing."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def get_state(self, provider: ProviderName) -> CircuitBreakerState:
        async with self._engine.connect() as conn:
            result = await conn.execute(
                text("SELECT value_json FROM kv_store WHERE key = :key"),
                {"key": _cb_key(provider)},
            )
            raw = result.scalar_one_or_none()
        return deserialize_cb_state(raw)

    async def save_state(
        self, provider: ProviderName, state: CircuitBreakerState
    ) -> None:
        now = datetime.now(UTC)
        payload = json.dumps(serialize_cb_state(state))
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO kv_store (key, value_json, expires_at, updated_at) "
                    "VALUES (:key, CAST(:val AS jsonb), NULL, :now) "
                    "ON CONFLICT (key) DO UPDATE SET "
                    "value_json = EXCLUDED.value_json, "
                    "expires_at = NULL, "
                    "updated_at = EXCLUDED.updated_at"
                ),
                {"key": _cb_key(provider), "val": payload, "now": now},
            )

    async def try_acquire_half_open_lease(
        self,
        provider: ProviderName,
        *,
        now: datetime,
        lease_seconds: int = 90,
    ) -> bool:
        probe_expires = (now + timedelta(seconds=lease_seconds)).isoformat()
        async with self._engine.begin() as conn:
            result = await conn.execute(
                text(
                    "UPDATE kv_store "
                    "SET value_json = jsonb_set("
                    "    jsonb_set(value_json, '{state}', '\"HALF_OPEN\"'::jsonb), "
                    "    '{probe_expires_at}', "
                    "    to_jsonb(CAST(:probe_expires_at AS text))"
                    "), "
                    "updated_at = :now "
                    "WHERE key = :key "
                    "AND ("
                    "  (value_json->>'state' = 'OPEN' "
                    "   AND (value_json->>'open_until')::timestamptz <= :now) "
                    "  OR "
                    "  (value_json->>'state' = 'HALF_OPEN' "
                    "   AND (value_json->>'probe_expires_at')::timestamptz <= :now)"
                    ") "
                    "RETURNING key"
                ),
                {
                    "key": _cb_key(provider),
                    "now": now,
                    "probe_expires_at": probe_expires,
                },
            )
            return result.scalar_one_or_none() is not None

    async def list_all_states(self) -> dict[ProviderName, CircuitBreakerState]:
        states: dict[ProviderName, CircuitBreakerState] = {
            p: CircuitBreakerState() for p in ProviderName
        }
        async with self._engine.connect() as conn:
            result = await conn.execute(
                text("SELECT key, value_json FROM kv_store WHERE key LIKE :prefix"),
                {"prefix": f"{CB_KEY_PREFIX}%"},
            )
            for row in result.mappings():
                suffix = str(row["key"]).removeprefix(CB_KEY_PREFIX)
                try:
                    provider = ProviderName(suffix)
                except ValueError:
                    continue
                states[provider] = deserialize_cb_state(row["value_json"])
        return states


class KvCircuitBreakerStore:
    """CircuitBreakerStore backed by a KeyValueStore (for unit/contract tests)."""

    def __init__(self, kv_store: KeyValueStore) -> None:
        self._kv_store = kv_store

    async def get_state(self, provider: ProviderName) -> CircuitBreakerState:
        raw = await self._kv_store.get(_cb_key(provider))
        return deserialize_cb_state(raw)

    async def save_state(
        self, provider: ProviderName, state: CircuitBreakerState
    ) -> None:
        await self._kv_store.set(
            _cb_key(provider),
            json.dumps(serialize_cb_state(state)),
            ttl_seconds=None,
        )

    async def try_acquire_half_open_lease(
        self,
        provider: ProviderName,
        *,
        now: datetime,
        lease_seconds: int = 90,
    ) -> bool:
        current = await self.get_state(provider)
        can_open_to_half = (
            current.state == CircuitState.OPEN
            and current.open_until is not None
            and current.open_until <= now
        )
        can_reclaim_half = (
            current.state == CircuitState.HALF_OPEN
            and current.probe_expires_at is not None
            and current.probe_expires_at <= now
        )
        if not (can_open_to_half or can_reclaim_half):
            return False
        leased = CircuitBreakerState(
            state=CircuitState.HALF_OPEN,
            consecutive_failures=current.consecutive_failures,
            open_until=current.open_until,
            probe_expires_at=now + timedelta(seconds=lease_seconds),
        )
        await self.save_state(provider, leased)
        return True

    async def list_all_states(self) -> dict[ProviderName, CircuitBreakerState]:
        states: dict[ProviderName, CircuitBreakerState] = {}
        for provider in ProviderName:
            states[provider] = await self.get_state(provider)
        return states
