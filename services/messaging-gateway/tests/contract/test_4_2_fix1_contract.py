"""Contract tests for Task 4.2-fix1: canonical interactive_reply specs & .env.example.

Covers: 4.2-fix1#03 (contract), 4.2-fix1#11.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_4_2_fix1_03_events_and_openapi_match_canonical_interactive_reply() -> None:
    """4.2-fix1#03: events.md & messaging-gateway.yaml align to conversation-brain."""
    events_md = (REPO_ROOT / "docs/tech/contracts/events.md").read_text(
        encoding="utf-8"
    )
    gw_yaml = (REPO_ROOT / "docs/tech/contracts/api/messaging-gateway.yaml").read_text(
        encoding="utf-8"
    )

    # events.md §1 uses reply_type + flow_response + response_json
    assert "reply_type" in events_md
    assert "flow_response" in events_md
    assert "response_json" in events_md
    assert '"subtype": "flow_reply"' not in events_md

    # messaging-gateway.yaml InteractiveReply uses reply_type + flow_response
    assert "reply_type" in gw_yaml
    assert "flow_response" in gw_yaml
    assert "const: flow_reply" not in gw_yaml


def test_4_2_fix1_11_env_example_documents_messaging_gateway_vars() -> None:
    """4.2-fix1#11: .env.example includes all required messaging-gateway env vars."""
    env_text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    defined_keys = {
        line.split("=", 1)[0].strip()
        for line in env_text.splitlines()
        if line.strip() and not line.strip().startswith("#") and "=" in line
    }
    required_vars = {
        "MESSAGING_GATEWAY_PORT",
        "WHATSAPP_APP_SECRET",
        "WHATSAPP_ACCESS_TOKEN",
        "WHATSAPP_PHONE_NUMBER_ID",
        "WHATSAPP_VERIFY_TOKEN",
        "WHATSAPP_API_BASE_URL",
        "WHATSAPP_API_VERSION",
        "MEDIA_STORAGE_URL",
        "VOICE_SPEECH_URL",
        "CONVERSATION_BRAIN_URL",
    }
    missing = sorted(required_vars - defined_keys)
    assert not missing, f"Missing messaging-gateway vars in .env.example: {missing}"
