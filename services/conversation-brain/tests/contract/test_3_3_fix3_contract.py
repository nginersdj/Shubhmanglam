"""Contract tests for Task 3.3-fix3 (P8 paid_probe 422 fix & balance-history).

Covers cases 3.3-fix3#01 and 3.3-fix3#02.
"""

from __future__ import annotations

import ast
from pathlib import Path

import httpx
import yaml
from conversation_brain.adapters.clients.orders_client import HttpOrdersClient
from conversation_brain.ports.clients import BalanceHistoryResult
from shared.http_client import SharedHttpClient


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _load_orders_openapi_enums() -> dict[str, set[str]]:
    orders_yaml = (
        _repo_root() / "docs" / "tech" / "contracts" / "api" / "orders-payments.yaml"
    )
    spec = yaml.safe_load(orders_yaml.read_text(encoding="utf-8"))
    mapping = {
        "check_entitlement": "/v1/entitlements/check",
        "reserve_hold": "/v1/holds",
        "spend_credits": "/v1/credits/spend",
    }
    enums: dict[str, set[str]] = {}
    for method_name, path in mapping.items():
        schema = spec["paths"][path]["post"]["requestBody"]["content"][
            "application/json"
        ]["schema"]
        enums[method_name] = set(schema["properties"]["action_type"]["enum"])
    return enums


def test_3_3_fix3_01_action_types_match_orders_openapi_enums() -> None:
    """Case 3.3-fix3#01: No paid_probe and all action_types match OpenAPI enums."""
    enums = _load_orders_openapi_enums()
    src_root = _repo_root() / "services" / "conversation-brain" / "src"
    py_files = sorted(src_root.rglob("*.py"))
    assert py_files, "Expected Python source files under conversation-brain/src"

    violations: list[str] = []
    for py_file in py_files:
        text = py_file.read_text(encoding="utf-8")
        if '"paid_probe"' in text or "'paid_probe'" in text:
            violations.append(
                f"{py_file.relative_to(_repo_root())}: contains forbidden 'paid_probe'"
            )
        tree = ast.parse(text, filename=str(py_file))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            method_name = (
                func.attr
                if isinstance(func, ast.Attribute)
                else func.id
                if isinstance(func, ast.Name)
                else None
            )
            if method_name not in enums:
                continue
            for kw in node.keywords:
                if kw.arg != "action_type":
                    continue
                if isinstance(kw.value, ast.Constant) and isinstance(
                    kw.value.value, str
                ):
                    val = kw.value.value
                    if val not in enums[method_name]:
                        violations.append(
                            f"{py_file.relative_to(_repo_root())}:{node.lineno}: "
                            f"{method_name}(action_type={val!r}) not in "
                            f"{sorted(enums[method_name])}"
                        )

    assert not violations, "\n".join(violations)


async def test_3_3_fix3_02_http_orders_client_balance_history_contract() -> None:
    """Case 3.3-fix3#02: get_balance_history sends GET with auth/trace headers."""
    captured: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={
                "schema_version": "1.0",
                "status": "Success",
                "data": {
                    "wallet": {
                        "user_id": "usr_1",
                        "available_credits": 15,
                        "held_credits": 0,
                        "welcome_granted": True,
                    },
                    "items": [],
                    "has_more": False,
                },
                "error": None,
                "trace_id": request.headers.get("X-Trace-Id", "trc_1"),
            },
        )

    http_client = SharedHttpClient(
        caller_service="conversation-brain",
        internal_api_key="orders-secret-key",
        base_url="http://orders-payments:8006",
        transport=httpx.MockTransport(_handler),
    )
    client = HttpOrdersClient(http_client)
    try:
        result = await client.get_balance_history(user_id="usr_1", trace_id="trc_1")
    finally:
        await http_client.aclose()

    assert result == BalanceHistoryResult(
        available_credits=15,
        held_credits=0,
        welcome_granted=True,
    )
    assert len(captured) == 1
    req = captured[0]
    assert req.method == "GET"
    assert req.url.path == "/v1/users/usr_1/balance-history"
    assert req.url.params.get("limit") == "1"
    assert req.headers["X-Internal-Api-Key"] == "orders-secret-key"
    assert req.headers["X-Caller-Service"] == "conversation-brain"
    assert req.headers["X-Trace-Id"] == "trc_1"
