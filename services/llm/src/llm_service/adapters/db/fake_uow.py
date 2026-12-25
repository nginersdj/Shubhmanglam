"""In-memory fakes and test harness for llm_service unit and contract tests."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from types import TracebackType
from typing import Any

from shared.alerts import AlertPayload
from shared.config_store import ConfigEntry, RuntimeConfigStore

from llm_service.adapters.providers.fake_provider import FakeProviderAdapter
from llm_service.application.generate_use_case import GenerateUseCase
from llm_service.application.manage_keys_use_case import ManageKeysUseCase
from llm_service.bootstrap import LlmContainer
from llm_service.domain.entities import (
    LlmUsageLogRecord,
    ProviderKeyRecord,
    ProviderKeyStatus,
    ProviderName,
    TaskProfile,
)
from llm_service.domain.rules import (
    default_pricing_config,
    default_service_config,
    default_task_profiles,
)
from llm_service.ports.providers import LlmProviderAdapter, ProviderRegistry
from llm_service.settings import LlmSettings

DEFAULT_PRICING_CONFIG: dict[str, dict[str, int]] = default_pricing_config()
DEFAULT_SERVICE_CONFIG: dict[str, Any] = default_service_config()
_DEFAULT_PROFILES_BY_TYPE: dict[str, TaskProfile] = {
    p.task_type: p for p in default_task_profiles()
}


def make_chat_profile(*, max_input_chars: int = 40000) -> TaskProfile:
    return replace(_DEFAULT_PROFILES_BY_TYPE["chat"], max_input_chars=max_input_chars)


def make_evaluation_profile() -> TaskProfile:
    return _DEFAULT_PROFILES_BY_TYPE["evaluation"]


def make_paid_reading_profile() -> TaskProfile:
    return _DEFAULT_PROFILES_BY_TYPE["paid_reading"]


class FakeCipher:
    """Simple reversible cipher for unit/contract tests (not for real encryption)."""

    def encrypt(self, plaintext: str) -> str:
        return f"enc::{plaintext}"

    def decrypt(self, ciphertext: str) -> str:
        if not ciphertext.startswith("enc::"):
            raise ValueError("Invalid ciphertext")
        return ciphertext.removeprefix("enc::")


class FakeConfigRepository:
    """In-memory ConfigRepository for RuntimeConfigStore."""

    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        now = datetime(2026, 12, 26, 0, 0, tzinfo=UTC)
        self._entries: dict[str, ConfigEntry] = {
            k: ConfigEntry(
                key=k,
                value=v,
                updated_at=now,
                updated_by="system_seed",
            )
            for k, v in (initial or DEFAULT_SERVICE_CONFIG).items()
        }

    async def get_all(self) -> dict[str, ConfigEntry]:
        return dict(self._entries)

    async def seed_missing(
        self,
        defaults: dict[str, Any],
        *,
        updated_by: str = "system",
    ) -> None:
        now = datetime.now(UTC)
        for key, value in defaults.items():
            if key not in self._entries:
                self._entries[key] = ConfigEntry(
                    key=key,
                    value=value,
                    updated_at=now,
                    updated_by=updated_by,
                )

    async def upsert(
        self,
        key: str,
        value: Any,
        *,
        updated_by: str,
    ) -> ConfigEntry:
        entry = ConfigEntry(
            key=key,
            value=value,
            updated_at=datetime.now(UTC),
            updated_by=updated_by,
        )
        self._entries[key] = entry
        return entry


class RecordingAlertSink:
    """In-memory AlertSink recording emitted alerts."""

    def __init__(self) -> None:
        self.alerts: list[AlertPayload] = []

    async def emit(self, alert: AlertPayload) -> None:
        self.alerts.append(alert)


class FakeProviderRegistry(ProviderRegistry):
    """Concrete in-memory ProviderRegistry for tests."""

    def __init__(self, adapters: dict[ProviderName, LlmProviderAdapter]) -> None:
        super().__init__(adapters)

    def get(self, provider: ProviderName | str) -> LlmProviderAdapter:
        key = ProviderName(provider) if isinstance(provider, str) else provider
        return self._adapters[key]

    def registered_providers(self) -> frozenset[ProviderName]:
        return frozenset(self._adapters.keys())


@dataclass
class FakeLlmDb:
    """Shared in-memory state backing FakeLlmUnitOfWork."""

    task_profiles: dict[str, TaskProfile] = field(default_factory=dict)
    provider_keys: dict[ProviderName, ProviderKeyRecord] = field(default_factory=dict)
    usage_logs: list[LlmUsageLogRecord] = field(default_factory=list)


class FakeTaskProfileRepo:
    def __init__(self, db: FakeLlmDb) -> None:
        self._db = db

    async def get_by_task_type(self, task_type: str) -> TaskProfile | None:
        return self._db.task_profiles.get(task_type)

    async def list_all(self) -> list[TaskProfile]:
        return list(self._db.task_profiles.values())

    async def upsert(self, profile: TaskProfile, *, updated_by: str) -> None:
        _ = updated_by
        self._db.task_profiles[profile.task_type] = profile


class FakeProviderKeyRepo:
    def __init__(self, db: FakeLlmDb) -> None:
        self._db = db

    async def get_by_provider(
        self, provider_name: ProviderName
    ) -> ProviderKeyRecord | None:
        return self._db.provider_keys.get(provider_name)

    async def list_all(self) -> list[ProviderKeyRecord]:
        return list(self._db.provider_keys.values())

    async def upsert(self, record: ProviderKeyRecord) -> ProviderKeyRecord:
        self._db.provider_keys[record.provider_name] = record
        return record

    async def update_status(
        self,
        provider_name: ProviderName,
        status: ProviderKeyStatus,
        *,
        updated_by: str,
        updated_at: datetime,
    ) -> ProviderKeyRecord | None:
        existing = self._db.provider_keys.get(provider_name)
        if existing is None:
            return None
        updated = replace(
            existing,
            status=status,
            updated_by=updated_by,
            updated_at=updated_at,
        )
        self._db.provider_keys[provider_name] = updated
        return updated


class FakeUsageLogRepo:
    def __init__(self, db: FakeLlmDb) -> None:
        self._db = db

    async def insert(self, record: LlmUsageLogRecord) -> None:
        self._db.usage_logs.append(record)


class FakeLlmUnitOfWork:
    """In-memory async UnitOfWork implementing LlmUnitOfWork."""

    def __init__(self, db: FakeLlmDb) -> None:
        self.task_profiles = FakeTaskProfileRepo(db)
        self.provider_keys = FakeProviderKeyRepo(db)
        self.usage_logs = FakeUsageLogRepo(db)
        self.committed = False
        self.rolled_back = False

    async def __aenter__(self) -> FakeLlmUnitOfWork:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if exc_type is not None:
            await self.rollback()

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True


@dataclass
class LlmTestHarness:
    """Fully wired in-memory harness for GenerateUseCase & contract tests."""

    db: FakeLlmDb
    providers: dict[ProviderName, FakeProviderAdapter]
    registry: FakeProviderRegistry
    cipher: FakeCipher
    config_store: RuntimeConfigStore
    alert_sink: RecordingAlertSink
    generate_use_case: GenerateUseCase
    manage_keys_use_case: ManageKeysUseCase
    container: LlmContainer
    ready_flag: list[bool]


def build_test_harness(
    *,
    profiles: list[TaskProfile] | None = None,
    api_keys: dict[ProviderName, str] | None = None,
    now_utc: datetime | None = None,
) -> LlmTestHarness:
    now = now_utc or datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    db = FakeLlmDb()
    for profile in profiles or [
        make_chat_profile(),
        make_evaluation_profile(),
        make_paid_reading_profile(),
    ]:
        db.task_profiles[profile.task_type] = profile

    cipher = FakeCipher()
    default_keys = api_keys or {
        ProviderName.ANTHROPIC: "sk-ant-test-1111",
        ProviderName.OPENAI: "sk-oai-test-2222",
        ProviderName.GEMINI: "sk-gem-test-3333",
        ProviderName.GROQ: "sk-grq-test-4444",
        ProviderName.CEREBRAS: "sk-cbr-test-5555",
    }
    for provider, raw_key in default_keys.items():
        db.provider_keys[provider] = ProviderKeyRecord(
            provider_name=provider,
            encrypted_api_key=cipher.encrypt(raw_key),
            key_fingerprint=f"...{raw_key[-4:]}",
            status=ProviderKeyStatus.ACTIVE,
            rotated_at=now,
            updated_by="system_seed",
            updated_at=now,
        )

    providers: dict[ProviderName, FakeProviderAdapter] = {
        ProviderName.ANTHROPIC: FakeProviderAdapter(
            ProviderName.ANTHROPIC, supports_prompt_reuse=True
        ),
        ProviderName.OPENAI: FakeProviderAdapter(ProviderName.OPENAI),
        ProviderName.GEMINI: FakeProviderAdapter(ProviderName.GEMINI),
        ProviderName.GROQ: FakeProviderAdapter(
            ProviderName.GROQ, supports_thinking_control=False
        ),
        ProviderName.CEREBRAS: FakeProviderAdapter(
            ProviderName.CEREBRAS, supports_thinking_control=False
        ),
    }
    registry = FakeProviderRegistry(dict(providers))
    config_store = RuntimeConfigStore(
        FakeConfigRepository(),
        defaults=DEFAULT_SERVICE_CONFIG,
    )
    alert_sink = RecordingAlertSink()

    def uow_factory() -> FakeLlmUnitOfWork:
        return FakeLlmUnitOfWork(db)

    generate_uc = GenerateUseCase(
        uow_factory=uow_factory,
        provider_registry=registry,
        cipher=cipher,
        config_store=config_store,
        alert_sink=alert_sink,
        now_fn=lambda: now,
    )
    manage_keys_uc = ManageKeysUseCase(
        uow_factory=uow_factory,
        cipher=cipher,
        now_fn=lambda: now,
    )

    ready_flag = [True]

    async def _check_ready() -> bool:
        return ready_flag[0]

    async def _close() -> None:
        return None

    container = LlmContainer(
        settings=LlmSettings(
            internal_api_key="test-internal-key",
            admin_api_key="test-admin-key",
            llm_key_encryption_key="fake-test-key",
            llm_provider_mode="fake",
        ),
        generate_use_case=generate_uc,
        manage_keys_use_case=manage_keys_uc,
        provider_registry=registry,
        cipher=cipher,
        config_store=config_store,
        alert_sink=alert_sink,
        check_ready=_check_ready,
        close=_close,
    )
    return LlmTestHarness(
        db=db,
        providers=providers,
        registry=registry,
        cipher=cipher,
        config_store=config_store,
        alert_sink=alert_sink,
        generate_use_case=generate_uc,
        manage_keys_use_case=manage_keys_uc,
        container=container,
        ready_flag=ready_flag,
    )
