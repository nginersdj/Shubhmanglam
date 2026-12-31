"""Unit tests for centralized copy & interactive buttons catalog (C2.2).

Covers approved cases:
- C2.2-01: MessageKey <-> templates/{gates,birth,payments,probing}.json 1:1 mapping
- C2.2-02: render_reply Hinglish-first resolution and fallback for hindi/english/unknown
- C2.2-03: Placeholder consistency across languages and error on missing variable
- C2.2-04: Interactive button builders in domain/copy/buttons.py respect WhatsApp limits
- C2.2-05: AST/source scan across 14 modules for copy extraction & pure domain/copy/
- C2.2-06: DelayedFlowUseCase paid probe uses domain/copy/ with zero LLM calls
- C2.2-07: Safety and money gate copy preserves helpline numbers and exact semantics
"""

from __future__ import annotations

import ast
import importlib.resources
import inspect
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from conversation_brain.adapters.clients.fakes import (
    FakeMessagingGatewayClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.application.delayed_flow_use_case import DelayedFlowUseCase
from conversation_brain.domain.entities import (
    ConversationState,
    DelayedFlowJob,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    DelayedJobStatus,
    FlowStage,
)
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

_SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "conversation_brain"
_COPY_DIR = _SRC_ROOT / "domain" / "copy"
_TEMPLATES_DIR = _COPY_DIR / "templates"

_EXPECTED_TEMPLATE_FILES = (
    "gates.json",
    "birth.json",
    "payments.json",
    "probing.json",
)

_REFACTORED_MODULES = [
    # 6 domain/ modules
    _SRC_ROOT / "domain" / "birth_rules.py",
    _SRC_ROOT / "domain" / "crisis_gate.py",
    _SRC_ROOT / "domain" / "flows" / "legacy_flow.py",
    _SRC_ROOT / "domain" / "language_rules.py",
    _SRC_ROOT / "domain" / "priority_gates.py",
    _SRC_ROOT / "domain" / "probing_rules.py",
    # 8 application/ modules
    _SRC_ROOT / "application" / "birth_collection_service.py",
    _SRC_ROOT / "application" / "chart_reuse_service.py",
    _SRC_ROOT / "application" / "delayed_flow_use_case.py",
    _SRC_ROOT / "application" / "outbound_notification_use_case.py",
    _SRC_ROOT / "application" / "process_turn_use_case.py",
    _SRC_ROOT / "application" / "reading_orchestrator.py",
    _SRC_ROOT / "application" / "receive_turn_use_case.py",
]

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

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")
_SUPPORTED_LANGS = ("hinglish", "hindi", "english")

_LEGACY_INLINE_MARKERS = (
    "Reading shuru karne se pehle ek chhota sa sawaal:",
    "Kya aap apni zindagi mein",
    "Tele-MANAS: 14416",
    "Women Helpline: 181",
)

_FIXED_NOW = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)


def _load_all_template_entries() -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Load all 4 JSON template files and return (combined_entries, duplicate_keys)."""
    combined: dict[str, dict[str, Any]] = {}
    duplicates: list[str] = []
    for filename in _EXPECTED_TEMPLATE_FILES:
        path = _TEMPLATES_DIR / filename
        assert path.is_file(), f"Missing template file: {path}"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(data, dict), (
            f"{filename} must contain a top-level JSON object"
        )
        for key, value in data.items():
            if key in combined:
                duplicates.append(key)
            combined[key] = value
    return combined, duplicates


def _sample_vars_for_template(template_text: str) -> dict[str, str]:
    """Produce deterministic sample values for every {placeholder} in a template."""
    return {
        name: f"sample_{name}"
        for name in dict.fromkeys(_PLACEHOLDER_RE.findall(template_text))
    }


_ALLOWED_BUTTON_MEANINGS = frozenset(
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


def _assert_valid_optional_buttons(key_name: str, raw_buttons: Any) -> None:
    assert isinstance(raw_buttons, list), (
        f"{key_name}.buttons must be a list when present"
    )
    assert 1 <= len(raw_buttons) <= 3, (
        f"{key_name}.buttons must contain 1..3 buttons, got {len(raw_buttons)}"
    )
    seen_ids: set[str] = set()
    for idx, btn in enumerate(raw_buttons):
        assert isinstance(btn, dict), f"{key_name}.buttons[{idx}] must be a dict"
        btn_id = btn.get("id")
        assert isinstance(btn_id, str) and btn_id.strip(), (
            f"{key_name}.buttons[{idx}] missing non-empty id"
        )
        assert btn_id not in seen_ids, f"{key_name}.buttons has duplicate id {btn_id!r}"
        seen_ids.add(btn_id)
        meaning = btn.get("meaning")
        assert meaning in _ALLOWED_BUTTON_MEANINGS, (
            f"{key_name}.buttons[{idx}] invalid meaning {meaning!r}"
        )
        title_map = btn.get("title")
        assert isinstance(title_map, dict), (
            f"{key_name}.buttons[{idx}].title must be a language dict"
        )
        hinglish_title = title_map.get("hinglish")
        assert (
            isinstance(hinglish_title, str) and 1 <= len(hinglish_title.strip()) <= 20
        ), f"{key_name}.buttons[{idx}].title.hinglish must be 1..20 chars"
        for t_lang, t_val in title_map.items():
            assert t_lang in _SUPPORTED_LANGS, (
                f"{key_name}.buttons[{idx}].title unexpected language {t_lang!r}"
            )
            if t_val is not None:
                assert isinstance(t_val, str) and 1 <= len(t_val.strip()) <= 20, (
                    f"{key_name}.buttons[{idx}].title.{t_lang} must be 1..20 chars"
                )


def test_c2_2_01_message_keys_map_one_to_one_to_json_templates() -> None:
    """Case C2.2-01 (CHG-002#2, conversation-brain#27): 1:1 MessageKey <-> JSON."""
    from conversation_brain.domain.copy.catalog import (
        MessageKey,
        ReplySpec,
        render_reply,
    )

    assert callable(render_reply)
    assert ReplySpec is not None

    entries, duplicates = _load_all_template_entries()
    assert not duplicates, f"Duplicate keys across template JSON files: {duplicates}"

    enum_keys = {key.value for key in MessageKey}
    json_keys = set(entries.keys())

    missing_in_json = sorted(enum_keys - json_keys)
    orphan_in_json = sorted(json_keys - enum_keys)
    assert not missing_in_json, (
        f"MessageKey missing in JSON templates: {missing_in_json}"
    )
    assert not orphan_in_json, (
        f"Orphan JSON template keys without MessageKey: {orphan_in_json}"
    )

    for key_name, entry in entries.items():
        assert isinstance(entry, dict), f"{key_name} must be a dict of language entries"
        hinglish = entry.get("hinglish")
        assert isinstance(hinglish, str) and hinglish.strip(), (
            f"{key_name} must define a non-empty 'hinglish' string"
        )
        for lang in entry:
            if lang == "buttons":
                _assert_valid_optional_buttons(key_name, entry["buttons"])
                continue
            assert lang in _SUPPORTED_LANGS, (
                f"{key_name} has unexpected language key {lang!r}; "
                f"allowed: {_SUPPORTED_LANGS} or 'buttons'"
            )


def test_c2_2_02_render_reply_hinglish_first_and_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case C2.2-02 (CHG-002#2, conversation-brain#27): Fallback & override."""
    from conversation_brain.domain.copy import catalog
    from conversation_brain.domain.copy.catalog import (
        MessageKey,
        ReplySpec,
        render_reply,
    )

    entries, _ = _load_all_template_entries()
    target_key = next(iter(MessageKey))
    template_entry = entries[target_key.value]
    sample_vars = _sample_vars_for_template(template_entry["hinglish"])

    expected_hinglish = template_entry["hinglish"].format(**sample_vars)
    res_hinglish = render_reply(target_key, "hinglish", **sample_vars)
    assert isinstance(res_hinglish, ReplySpec)
    assert res_hinglish.text == expected_hinglish

    # Missing/empty/null hindi/english or unknown/empty language falls back to hinglish.
    for lang in ("hindi", "english", "unknown_lang", ""):
        res = render_reply(target_key, lang, **sample_vars)
        assert isinstance(res, ReplySpec)
        if lang in ("hindi", "english") and template_entry.get(lang):
            assert res.text == template_entry[lang].format(**sample_vars)
        else:
            assert res.text == expected_hinglish

    # When a non-empty hindi/english translation IS populated, render_reply returns it.
    if hasattr(catalog, "_load_catalog"):
        fake_catalog = dict(catalog._load_catalog())
        fake_catalog[target_key.value] = {
            "hinglish": "Namaste {name} hinglish",
            "hindi": "Namaste {name} hindi",
            "english": "Hello {name} english",
        }
        monkeypatch.setattr(catalog, "_load_catalog", lambda: fake_catalog)
        assert (
            render_reply(target_key, "hindi", name="Asha").text == "Namaste Asha hindi"
        )
        assert (
            render_reply(target_key, "english", name="Asha").text
            == "Hello Asha english"
        )
        assert (
            render_reply(target_key, "fr", name="Asha").text == "Namaste Asha hinglish"
        )


def test_c2_2_03_placeholders_consistent_and_missing_var_raises() -> None:
    """Case C2.2-03 (CHG-002#2): Placeholder parity & fail-fast on missing var."""
    from conversation_brain.domain.copy.catalog import MessageKey, render_reply

    entries, _ = _load_all_template_entries()
    saw_placeholder_key = False

    for key in MessageKey:
        entry = entries[key.value]
        hinglish_vars = set(_PLACEHOLDER_RE.findall(entry["hinglish"]))
        for lang in ("hindi", "english"):
            text = entry.get(lang)
            if isinstance(text, str) and text.strip():
                lang_vars = set(_PLACEHOLDER_RE.findall(text))
                assert lang_vars == hinglish_vars, (
                    f"{key.value} placeholder mismatch in {lang}: "
                    f"{sorted(lang_vars)} != {sorted(hinglish_vars)}"
                )

        if hinglish_vars:
            saw_placeholder_key = True
            sample_vars = _sample_vars_for_template(entry["hinglish"])
            rendered = render_reply(key, "hinglish", **sample_vars)
            assert "{" not in rendered.text and "}" not in rendered.text, (
                f"{key.value} left unformatted braces: {rendered.text!r}"
            )
            missing_var = next(iter(hinglish_vars))
            incomplete = {k: v for k, v in sample_vars.items() if k != missing_var}
            with pytest.raises((KeyError, ValueError)):
                render_reply(key, "hinglish", **incomplete)
        else:
            rendered = render_reply(key, "hinglish")
            assert "{" not in rendered.text and "}" not in rendered.text

    assert saw_placeholder_key, (
        "Expected at least one MessageKey with {placeholder} variables"
    )


def test_c2_2_04_interactive_button_builders_respect_whatsapp_limits() -> None:
    """Case C2.2-04 (CHG-002#2, conversation-brain#27): Button builders & limits."""
    from conversation_brain.domain.copy import buttons as buttons_mod

    public_builders = [
        (name, obj)
        for name, obj in inspect.getmembers(buttons_mod, inspect.isfunction)
        if not name.startswith("_") and obj.__module__ == buttons_mod.__name__
    ]
    assert public_builders, (
        "domain/copy/buttons.py must expose interactive button builders"
    )

    checked_any = False
    for name, fn in public_builders:
        sig = inspect.signature(fn)
        params = sig.parameters
        for lang in _SUPPORTED_LANGS:
            kwargs: dict[str, Any] = {}
            if "language" in params:
                kwargs["language"] = lang
            elif "lang" in params:
                kwargs["lang"] = lang
            # Skip builders that require extra domain arguments with no defaults.
            try:
                sig.bind(**kwargs)
            except TypeError:
                continue
            payload = fn(**kwargs)
            assert isinstance(payload, list) and len(payload) > 0, (
                f"{name}({lang}) must return a non-empty list of buttons"
            )
            assert len(payload) <= 3, (
                f"{name}({lang}) exceeds WhatsApp 3-button limit: {len(payload)}"
            )
            seen_ids: set[str] = set()
            for btn in payload:
                assert isinstance(btn, dict), f"{name}({lang}) button must be dict"
                btn_id = btn.get("id")
                title = btn.get("title")
                assert isinstance(btn_id, str) and btn_id.strip(), (
                    f"{name}({lang}) button missing non-empty id: {btn!r}"
                )
                assert btn_id not in seen_ids, (
                    f"{name}({lang}) duplicate button id: {btn_id!r}"
                )
                seen_ids.add(btn_id)
                assert isinstance(title, str) and title.strip(), (
                    f"{name}({lang}) button missing non-empty title: {btn!r}"
                )
                assert len(title) <= 20, (
                    f"{name}({lang}) button title exceeds 20 chars: "
                    f"{title!r} ({len(title)})"
                )
            checked_any = True

    for target_lang in ("english", "hindi"):
        for lang in _SUPPORTED_LANGS:
            payload = buttons_mod.language_switch_buttons(target_lang, lang)
            assert isinstance(payload, list) and 0 < len(payload) <= 3
            seen_ids = set()
            for btn in payload:
                assert isinstance(btn, dict)
                btn_id = btn.get("id")
                title = btn.get("title")
                assert isinstance(btn_id, str) and btn_id.strip()
                assert btn_id not in seen_ids
                seen_ids.add(btn_id)
                assert isinstance(title, str) and 0 < len(title.strip()) <= 20
            checked_any = True

    assert checked_any, "Expected at least one zero-arg/language-only button builder"


def test_c2_2_05_refactored_modules_use_copy_catalog_and_domain_copy_is_pure() -> None:
    """Case C2.2-05 (CHG-002#2): 14 modules extracted & domain/copy/ pure."""
    assert _COPY_DIR.is_dir(), f"Missing package directory: {_COPY_DIR}"
    copy_py_files = sorted(_COPY_DIR.rglob("*.py"))
    assert copy_py_files, f"No Python modules found under {_COPY_DIR}"

    uses_importlib_resources = False
    purity_violations: list[str] = []
    for py_file in copy_py_files:
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        rel = py_file.relative_to(_COPY_DIR)
        if "importlib.resources" in source:
            uses_importlib_resources = True
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".", 1)[0] in _FORBIDDEN_COPY_IMPORTS:
                        purity_violations.append(
                            f"{rel}:{node.lineno} imports {alias.name}"
                        )
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".", 1)[0] in _FORBIDDEN_COPY_IMPORTS:
                    purity_violations.append(
                        f"{rel}:{node.lineno} imports from {node.module}"
                    )
            elif (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "os"
                and node.attr in {"environ", "getenv"}
            ):
                purity_violations.append(f"{rel}:{node.lineno} accesses os.{node.attr}")

    assert not purity_violations, (
        "Forbidden imports/env access in domain/copy/:\n" + "\n".join(purity_violations)
    )
    assert uses_importlib_resources, (
        "domain/copy/ must load JSON templates via importlib.resources (D-083)"
    )

    missing_copy_imports: list[str] = []
    marker_hits: list[str] = []
    for module_path in _REFACTORED_MODULES:
        assert module_path.is_file(), f"Missing expected module: {module_path}"
        source = module_path.read_text(encoding="utf-8")
        rel = module_path.relative_to(_SRC_ROOT)
        if "domain.copy" not in source:
            missing_copy_imports.append(str(rel))
        for marker in _LEGACY_INLINE_MARKERS:
            if marker in source:
                marker_hits.append(f"{rel}: contains legacy inline marker {marker!r}")

    assert not missing_copy_imports, (
        "Refactored modules not yet importing domain.copy:\n"
        + "\n".join(missing_copy_imports)
    )
    assert not marker_hits, (
        "Legacy inline user-facing strings found outside domain/copy/:\n"
        + "\n".join(marker_hits)
    )


async def test_c2_2_06_delayed_flow_paid_probe_uses_copy_catalog_without_llm() -> None:
    """Case C2.2-06 (CHG-002#2, conversation-brain#27): Paid probe from copy/."""
    from conversation_brain.domain.copy.catalog import MessageKey, render_reply

    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
        pending_payment_question="Meri shaadi kab hogi?",
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid)

    job = DelayedFlowJob(
        job_id=generate_id("djob_"),
        user_id=uid,
        job_type="post_payment_settle",
        payload_json={"pre_payment_confirmed": False},
        run_at=_FIXED_NOW,
        status=DelayedJobStatus.PENDING,
        created_at=_FIXED_NOW,
    )
    store.delayed_jobs[job.job_id] = job

    gateway = FakeMessagingGatewayClient()
    config_store = RuntimeConfigStore(
        InMemoryConfigRepository(
            {**DEFAULT_RUNTIME_CONFIG, "paid_probe_enabled": True}
        ),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )

    class _NoopStarter:
        async def start_post_payment_reading(self, **kwargs: Any) -> None:
            raise AssertionError(
                "Should not start reading directly when paid_probe_enabled=True"
            )

    uc = DelayedFlowUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gateway,
        reading_orchestrator=_NoopStarter(),
        config_store=config_store,
        clock=lambda: _FIXED_NOW,
    )
    processed = await uc.run_due_jobs(limit=5)
    assert processed == 1
    assert len(gateway.sent_messages) == 1
    sent_text = gateway.sent_messages[0].text
    assert isinstance(sent_text, str)

    # Confirm the sent text matches the paid probe template from domain/copy/.
    assert sent_text == render_reply(MessageKey.PROBING_PAID_PROBE, "hinglish").text
    assert "chinta" in sent_text.lower() or "chintit" in sent_text.lower()
    # C2.3a wires FlowStage.PAID_PROBING when paid probe is sent.
    assert store.states[uid].stage == FlowStage.PAID_PROBING


def test_c2_2_07_safety_and_money_gate_copy_preserves_helplines_and_semantics() -> None:
    """Case C2.2-07: Safety/money copy preserves 14416, 112, 181 helplines."""
    from conversation_brain.domain.copy.catalog import MessageKey, render_reply
    from conversation_brain.domain.crisis_gate import (
        build_crisis_checkin_message,
        build_crisis_helpline_message,
    )
    from conversation_brain.domain.state_machine import CrisisCategory

    crisis_text = "\n".join(
        [
            build_crisis_helpline_message(CrisisCategory.SELF_HARM),
            build_crisis_helpline_message(CrisisCategory.DOMESTIC_VIOLENCE),
            build_crisis_checkin_message(),
        ]
    )
    for helpline in ("14416", "112", "181"):
        assert helpline in crisis_text, f"Missing helpline {helpline} in crisis copy"

    helpline_vars = {"self_harm": "14416", "emergency": "112", "women": "181"}
    for key in (
        MessageKey.GATES_CRISIS_SELF_HARM,
        MessageKey.GATES_CRISIS_DOMESTIC_VIOLENCE,
        MessageKey.GATES_CRISIS_CHECKIN,
    ):
        hinglish = render_reply(key, "hinglish", **helpline_vars).text
        assert render_reply(key, "hindi", **helpline_vars).text == hinglish
        assert render_reply(key, "english", **helpline_vars).text == hinglish

    # Ensure templates package is actually importable via importlib.resources.
    pkg = importlib.resources.files("conversation_brain.domain.copy.templates")
    for filename in _EXPECTED_TEMPLATE_FILES:
        assert pkg.joinpath(filename).is_file()
