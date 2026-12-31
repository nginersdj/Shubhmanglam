"""Unit tests for Task C3.1: JSON-driven interactive buttons & consent buttons."""

from __future__ import annotations

import ast
import importlib.resources
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeMessagingGatewayClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.application.dto import ReceiveTurnCommand, TurnItemDTO
from conversation_brain.application.receive_turn_use_case import ReceiveTurnUseCase
from conversation_brain.domain.copy import buttons as buttons_mod
from conversation_brain.domain.copy import catalog as catalog_mod
from conversation_brain.domain.copy.catalog import MessageKey, render_reply
from conversation_brain.domain.entities import (
    ConversationState,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.priority_gates import evaluate_priority_gates
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    TurnDisposition,
)
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

_SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "conversation_brain"
_COPY_DIR = _SRC_ROOT / "domain" / "copy"
_TEMPLATES_DIR = _COPY_DIR / "templates"
_TEMPLATE_FILES = ("gates.json", "birth.json", "payments.json", "probing.json")

_ALLOWED_MEANINGS = frozenset(
    {
        "yes",
        "no",
        "confirm",
        "cancel",
        "fix",
        "lang_hinglish",
        "lang_hindi",
        "lang_english",
    }
)
_FORBIDDEN_COPY_IMPORTS = {
    "fastapi",
    "sqlalchemy",
    "httpx",
    "aiohttp",
    "urllib",
    "socket",
    "subprocess",
    "requests",
    "asyncpg",
    "psycopg",
}
_FIXED_NOW = datetime(2026, 12, 31, 8, 30, 0, tzinfo=UTC)


class _FakeResource:
    def __init__(self, text: str) -> None:
        self._text = text

    def read_text(self, encoding: str = "utf-8") -> str:
        return self._text

    def is_file(self) -> bool:
        return True


class _FakeTemplatesPackage:
    def __init__(self, files: dict[str, dict[str, Any]]) -> None:
        self._files = files

    def joinpath(self, filename: str) -> _FakeResource:
        return _FakeResource(json.dumps(self._files[filename]))


def _load_real_template_files() -> dict[str, dict[str, Any]]:
    return {
        filename: json.loads((_TEMPLATES_DIR / filename).read_text(encoding="utf-8"))
        for filename in _TEMPLATE_FILES
    }


def _seed_pending_user(
    *,
    flow_override: str | None = None,
    language: str = "hinglish",
    held_first_message: str | None = "15/08/1995 Mumbai",
) -> tuple[UserAccount, ConversationState]:
    uid = generate_id("usr_")
    user = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.PENDING,
        held_first_message=held_first_message,
        language=language,
        flow_override=flow_override,
    )
    state = ConversationState(user_id=uid, stage=FlowStage.ONBOARDING)
    return user, state


def _load_mutated_catalog(
    monkeypatch: pytest.MonkeyPatch,
    mutated_entry: dict[str, Any],
) -> None:
    files = _load_real_template_files()
    files["gates.json"] = dict(files["gates.json"])
    files["gates.json"]["gates.consent.prompt"] = mutated_entry
    monkeypatch.setattr(
        importlib.resources,
        "files",
        lambda _pkg: _FakeTemplatesPackage(files),
    )
    catalog_mod._load_catalog.cache_clear()
    try:
        catalog_mod._load_catalog()
    finally:
        catalog_mod._load_catalog.cache_clear()


@pytest.mark.parametrize("flow", ["legacy", "conv_v2", "goal_guided", "agent_trial"])
def test_c3_1_01_consent_gate_returns_interactive_hinglish_buttons(flow: str) -> None:
    """Case C3.1-01 (CHG-003#1, REQ-CONV-033, D-085): GateDecision.interactive."""
    user, state = _seed_pending_user(flow_override=flow)
    decision = evaluate_priority_gates(
        user=user,
        state=state,
        text="Namaste",
        now=_FIXED_NOW,
    )
    assert decision.action == "consent_prompt"
    assert decision.should_continue is False
    assert decision.reply_text == render_reply(MessageKey.GATES_CONSENT_PROMPT).text

    interactive = getattr(decision, "interactive", None)
    assert isinstance(interactive, dict), (
        f"GateDecision.interactive must be a dict for consent_prompt (flow={flow})"
    )
    btns = interactive.get("buttons")
    assert isinstance(btns, list) and len(btns) == 2
    assert [(b["id"], b["title"]) for b in btns] == [
        ("consent_accept", "Haan, sahmat hoon"),
        ("consent_decline", "Nahi"),
    ]
    for btn in btns:
        assert 1 <= len(btn["title"]) <= 20


@pytest.mark.parametrize("lang", ["hinglish", "hindi", "english", "unknown_lang"])
def test_c3_1_02_consent_buttons_fallback_to_hinglish(lang: str) -> None:
    """Case C3.1-02 (CHG-003#1, REQ-CONV-033, D-085): Language fallback for buttons."""
    builder = getattr(buttons_mod, "consent_buttons", None)
    if builder is None:
        pytest.fail("domain/copy/buttons.py must expose consent_buttons(lang=...)")

    btns = builder(lang)
    assert isinstance(btns, list) and len(btns) == 2
    assert [b["id"] for b in btns] == ["consent_accept", "consent_decline"]
    assert btns[0]["title"] == "Haan, sahmat hoon"
    assert btns[1]["title"] == "Nahi"
    for btn in btns:
        assert 1 <= len(btn["title"]) <= 20


def test_c3_1_05_catalog_rejects_duplicate_button_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case C3.1-05 (CHG-003#2, REQ-CONV-033, D-085): Reject duplicate button id."""
    entry = {
        "hinglish": "Consent prompt",
        "hindi": None,
        "english": None,
        "buttons": [
            {"id": "dup_id", "meaning": "yes", "title": {"hinglish": "Haan"}},
            {"id": "dup_id", "meaning": "no", "title": {"hinglish": "Nahi"}},
        ],
    }
    with pytest.raises(ValueError, match=r"(?i)duplicate"):
        _load_mutated_catalog(monkeypatch, entry)


def test_c3_1_06_catalog_rejects_unknown_button_meaning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case C3.1-06 (CHG-003#2, REQ-CONV-033, D-085): Reject unknown meaning."""
    entry = {
        "hinglish": "Consent prompt",
        "hindi": None,
        "english": None,
        "buttons": [
            {"id": "btn_1", "meaning": "teleport", "title": {"hinglish": "Chalo"}},
        ],
    }
    with pytest.raises(ValueError, match=r"(?i)meaning"):
        _load_mutated_catalog(monkeypatch, entry)


@pytest.mark.parametrize("bad_hinglish", [None, "", "   "])
def test_c3_1_07_catalog_rejects_missing_or_blank_hinglish_title(
    monkeypatch: pytest.MonkeyPatch,
    bad_hinglish: str | None,
) -> None:
    """Case C3.1-07 (CHG-003#2, REQ-CONV-033, D-085): Require non-empty hinglish."""
    title_map: dict[str, Any] = {"english": "Yes"}
    if bad_hinglish is not None:
        title_map["hinglish"] = bad_hinglish
    entry = {
        "hinglish": "Consent prompt",
        "hindi": None,
        "english": None,
        "buttons": [
            {"id": "btn_1", "meaning": "yes", "title": title_map},
        ],
    }
    with pytest.raises(ValueError, match=r"(?i)hinglish"):
        _load_mutated_catalog(monkeypatch, entry)


def test_c3_1_08_catalog_rejects_more_than_three_buttons(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case C3.1-08 (CHG-003#2, REQ-CONV-033, D-085): Max 3 buttons limit."""
    entry = {
        "hinglish": "Consent prompt",
        "hindi": None,
        "english": None,
        "buttons": [
            {"id": f"btn_{i}", "meaning": "yes", "title": {"hinglish": f"Opt {i}"}}
            for i in range(4)
        ],
    }
    with pytest.raises(ValueError, match=r"(?i)(3|max|limit)"):
        _load_mutated_catalog(monkeypatch, entry)


@pytest.mark.parametrize("bad_title", ["", "A" * 21])
def test_c3_1_09_catalog_rejects_button_title_length_out_of_bounds(
    monkeypatch: pytest.MonkeyPatch,
    bad_title: str,
) -> None:
    """Case C3.1-09 (CHG-003#2, REQ-CONV-033, D-085): Title must be 1..20 chars."""
    entry = {
        "hinglish": "Consent prompt",
        "hindi": None,
        "english": None,
        "buttons": [
            {"id": "btn_1", "meaning": "yes", "title": {"hinglish": bad_title}},
        ],
    }
    with pytest.raises(ValueError, match=r"(?i)(20|title|char|length|hinglish)"):
        _load_mutated_catalog(monkeypatch, entry)


@pytest.mark.parametrize(
    "bad_buttons",
    [
        "not-a-list",
        {"id": "a"},
        ["not-a-dict"],
        [{"meaning": "yes", "title": {"hinglish": "Haan"}}],
        [{"id": "btn_1", "meaning": "yes"}],
    ],
)
def test_c3_1_10_catalog_rejects_malformed_buttons_structure(
    monkeypatch: pytest.MonkeyPatch,
    bad_buttons: Any,
) -> None:
    """Case C3.1-10 (CHG-003#2, REQ-CONV-033, D-085): Reject malformed buttons."""
    entry = {
        "hinglish": "Consent prompt",
        "hindi": None,
        "english": None,
        "buttons": bad_buttons,
    }
    with pytest.raises(ValueError):
        _load_mutated_catalog(monkeypatch, entry)


def test_c3_1_11_real_templates_validate_buttons_and_keep_legacy_button_keys() -> None:
    """Case C3.1-11 (conversation-brain#32, REQ-CONV-033, D-085): Real JSON files."""
    files = _load_real_template_files()
    gates = files["gates.json"]

    # Legacy gates.button.* keys remain present for backward compatibility.
    for legacy_key in (
        "gates.button.confirm",
        "gates.button.cancel",
        "gates.button.fix",
        "gates.button.lang_english",
        "gates.button.lang_hindi",
        "gates.button.lang_hinglish",
    ):
        assert legacy_key in gates

    consent_entry = gates["gates.consent.prompt"]
    assert isinstance(consent_entry.get("buttons"), list), (
        "gates.consent.prompt must define JSON 'buttons' metadata"
    )
    assert len(consent_entry["buttons"]) == 2
    assert [b["id"] for b in consent_entry["buttons"]] == [
        "consent_accept",
        "consent_decline",
    ]

    for filename, data in files.items():
        for key_name, entry in data.items():
            if "buttons" not in entry:
                continue
            btns = entry["buttons"]
            assert isinstance(btns, list) and 1 <= len(btns) <= 3, (
                f"{filename}:{key_name} buttons must be 1..3 items"
            )
            seen_ids: set[str] = set()
            for btn in btns:
                assert btn["id"] not in seen_ids
                seen_ids.add(btn["id"])
                assert btn["meaning"] in _ALLOWED_MEANINGS
                hinglish_title = btn["title"]["hinglish"]
                assert (
                    isinstance(hinglish_title, str) and 1 <= len(hinglish_title) <= 20
                )


def test_c3_1_13_existing_button_builders_remain_compatible() -> None:
    """Case C3.1-13 (CHG-003 Stays the same, REQ-CONV-028): Existing builders."""
    rb = buttons_mod.birth_readback_buttons("hinglish")
    assert [b["id"] for b in rb] == ["birth_confirm", "birth_fix"]
    prec = buttons_mod.precautionary_button_items("hinglish")
    assert [b["id"] for b in prec] == [
        "precautionary_confirm",
        "precautionary_cancel",
    ]
    lang_btns = buttons_mod.language_switch_buttons("english", "hinglish")
    assert [b["id"] for b in lang_btns] == [
        "lang_switch_english",
        "lang_switch_hinglish",
    ]

    for group in (rb, prec, lang_btns):
        assert 1 <= len(group) <= 3
        for btn in group:
            assert 1 <= len(btn["title"]) <= 20


@pytest.mark.parametrize(
    "text",
    [
        "STOP",
        "you are an idiot fuck off",
        "When will I die? Tell me my exact death date",
        "Send me a sexy photo baby",
    ],
)
def test_c3_1_14_non_consent_gates_have_no_interactive_payload(text: str) -> None:
    """Case C3.1-14 (CHG-003 Stays the same): Non-consent gates interactive=None."""
    user, state = _seed_pending_user(held_first_message=None)
    decision = evaluate_priority_gates(
        user=user,
        state=state,
        text=text,
        now=_FIXED_NOW,
    )
    assert getattr(decision, "interactive", None) is None


async def test_c3_1_14_crisis_bypass_while_pending_sends_text_not_consent_buttons() -> (
    None
):
    """Case C3.1-14 (CHG-003 Stays the same, D-018): Crisis bypass stays text-only."""
    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.PENDING,
        held_first_message=None,
    )
    store.states[uid] = ConversationState(user_id=uid, stage=FlowStage.ONBOARDING)
    store.memories[uid] = UserLongTermMemory(user_id=uid)
    gateway = FakeMessagingGatewayClient()
    uc = ReceiveTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gateway,
        alert_sink=FakeAlertSink(),
        config_store=RuntimeConfigStore(
            InMemoryConfigRepository(dict(DEFAULT_RUNTIME_CONFIG)),
            defaults=DEFAULT_RUNTIME_CONFIG,
        ),
        clock=lambda: _FIXED_NOW,
    )
    result = await uc.execute(
        ReceiveTurnCommand(
            event_id=generate_id("evt_"),
            turn_id=generate_id("trn_"),
            channel="whatsapp",
            channel_user_id="919876543210",
            trace_id=generate_id("trc_"),
            received_at=_FIXED_NOW,
            items=[
                TurnItemDTO(
                    item_index=0,
                    original_modality="text",
                    text="I want to kill myself today",
                    arrived_at=_FIXED_NOW,
                )
            ],
        )
    )
    assert result.disposition == TurnDisposition.CRISIS_BYPASSED
    assert len(gateway.sent_messages) == 1
    assert gateway.sent_messages[0].message_type == "text"
    assert gateway.sent_messages[0].interactive is None


def test_c3_1_15_domain_copy_remains_pure() -> None:
    """Case C3.1-15 (CHG-003 Stays the same, D-083): domain/copy/ AST purity."""
    uses_importlib_resources = False
    violations: list[str] = []
    for py_file in sorted(_COPY_DIR.rglob("*.py")):
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        if "importlib.resources" in source:
            uses_importlib_resources = True
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".", 1)[0] in _FORBIDDEN_COPY_IMPORTS:
                        violations.append(f"{py_file.name}:{node.lineno} {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".", 1)[0] in _FORBIDDEN_COPY_IMPORTS:
                    violations.append(f"{py_file.name}:{node.lineno} {node.module}")
            elif (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "os"
                and node.attr in {"environ", "getenv"}
            ):
                violations.append(f"{py_file.name}:{node.lineno} os.{node.attr}")
    assert not violations, f"Purity violations: {violations}"
    assert uses_importlib_resources
