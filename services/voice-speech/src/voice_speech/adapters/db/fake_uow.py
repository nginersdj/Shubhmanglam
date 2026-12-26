"""Shared in-memory fakes and test harness for voice-speech unit & contract tests."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import TracebackType
from typing import Any
from zoneinfo import ZoneInfo

from shared.alerts import AlertPayload
from shared.config_store import ConfigEntry, RuntimeConfigStore

from voice_speech.adapters.clients.fake_llm import FakeLlmClient
from voice_speech.adapters.providers.fake_stt import FakeSttProvider
from voice_speech.adapters.providers.fake_tts import FakeTtsProvider
from voice_speech.adapters.providers.registry import ProviderRegistry
from voice_speech.bootstrap import VoiceSpeechContainer
from voice_speech.domain.budget_rules import can_reserve_tts
from voice_speech.domain.entities import (
    DEFAULT_PANDIT_JI_PERSONA,
    DEFAULT_VOICE_CONFIG,
    DailyVoiceCounter,
    PersonaProfile,
    SttCacheEntry,
    VoiceProviderHealth,
    VoiceUsageLog,
)
from voice_speech.ports.clients import (
    MediaStorageError,
    MediaUploadResult,
    TempLinkInfo,
)
from voice_speech.ports.providers import ConcatAudioResult
from voice_speech.settings import VoiceSpeechSettings

IST = ZoneInfo("Asia/Kolkata")


class FakeClock:
    def __init__(self, now: datetime | None = None) -> None:
        self._now = now or datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)
        self._mono = 1000.0

    def now_utc(self) -> datetime:
        return self._now

    def today_ist(self) -> date:
        return self._now.astimezone(IST).date()

    def monotonic(self) -> float:
        return self._mono

    def advance(self, seconds: float) -> None:
        self._now = self._now + timedelta(seconds=seconds)
        self._mono += seconds


class InMemoryConfigRepo:
    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        now = datetime.now(UTC)
        self._entries: dict[str, ConfigEntry] = {
            k: ConfigEntry(key=k, value=v, updated_at=now, updated_by="system")
            for k, v in (initial or {}).items()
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
        for k, v in defaults.items():
            if k not in self._entries:
                self._entries[k] = ConfigEntry(
                    key=k, value=v, updated_at=now, updated_by=updated_by
                )

    async def upsert(
        self,
        key: str,
        value: Any,
        *,
        updated_by: str,
    ) -> ConfigEntry:
        entry = ConfigEntry(
            key=key, value=value, updated_at=datetime.now(UTC), updated_by=updated_by
        )
        self._entries[key] = entry
        return entry


class RecordingAlertSink:
    def __init__(self) -> None:
        self.alerts: list[AlertPayload] = []

    async def emit(self, alert: AlertPayload) -> None:
        self.alerts.append(alert)


class FakeAudioProcessor:
    def __init__(self, duration_sec: float | None = 8.0) -> None:
        self.duration_sec = duration_sec
        self.calls: list[tuple[int, str]] = []
        self.concat_calls: list[list[tuple[int, float]]] = []

    def probe_duration_sec(
        self,
        audio_bytes: bytes,
        mime_type: str,
    ) -> float | None:
        self.calls.append((len(audio_bytes), mime_type))
        return self.duration_sec

    def concat_with_pauses(
        self,
        segments: list[tuple[bytes, float]],
    ) -> ConcatAudioResult:
        self.concat_calls.append([(len(b), p) for b, p in segments])
        total_pause = sum(p for _, p in segments)
        dur = round(max(0.5, len(segments) * 1.0 + total_pause), 2)
        return ConcatAudioResult(
            audio_bytes=b"OggS" + b"\x00" * 256,
            mime_type="audio/ogg; codecs=opus",
            audio_duration_sec=dur,
        )


@dataclass(frozen=True)
class RecordedMediaUpload:
    data: bytes
    category: str
    file_type: str
    filename: str
    idempotency_key: str
    trace_id: str


class FakeMediaStorageClient:
    def __init__(self) -> None:
        self.blobs: dict[str, tuple[bytes, str, str]] = {}
        self.errors: dict[str, Exception] = {}
        self.upload_queue: list[MediaUploadResult | Exception] = []
        self.temp_link_calls: list[str] = []
        self.download_calls: list[str] = []
        self.upload_calls: list[RecordedMediaUpload] = []
        self._upload_seq: int = 0

    def put(
        self,
        media_id: str,
        data: bytes,
        *,
        file_type: str = "audio/ogg",
        temp_url: str | None = None,
    ) -> None:
        url = temp_url or f"http://media-storage:8007/v1/media/download/tok_{media_id}"
        self.blobs[media_id] = (data, file_type, url)

    def fail_media(self, media_id: str, exc: Exception) -> None:
        self.errors[media_id] = exc

    def enqueue_upload(self, item: MediaUploadResult | Exception) -> None:
        self.upload_queue.append(item)

    async def get_temp_link(
        self,
        media_id: str,
        *,
        trace_id: str,
    ) -> TempLinkInfo:
        self.temp_link_calls.append(media_id)
        if media_id in self.errors:
            raise self.errors[media_id]
        if media_id not in self.blobs:
            raise MediaStorageError("Not Found", f"Media {media_id} not found")
        _, file_type, temp_url = self.blobs[media_id]
        return TempLinkInfo(temp_url=temp_url, file_type=file_type)

    async def download_bytes(
        self,
        temp_url: str,
        *,
        max_bytes: int,
        trace_id: str,
    ) -> bytes:
        self.download_calls.append(temp_url)
        for data, _, url in self.blobs.values():
            if url == temp_url:
                return data
        raise MediaStorageError("Not Found", f"Temp URL {temp_url} not found")

    async def store_media(
        self,
        data: bytes,
        *,
        category: str,
        file_type: str,
        filename: str,
        idempotency_key: str,
        trace_id: str,
    ) -> MediaUploadResult:
        self.upload_calls.append(
            RecordedMediaUpload(
                data=data,
                category=category,
                file_type=file_type,
                filename=filename,
                idempotency_key=idempotency_key,
                trace_id=trace_id,
            )
        )
        if self.upload_queue:
            item = self.upload_queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        self._upload_seq += 1
        media_id = f"med_tts_{self._upload_seq:04d}"
        self.put(media_id, data, file_type=file_type)
        return MediaUploadResult(
            media_id=media_id,
            file_type=file_type,
            size_bytes=len(data),
        )


@dataclass
class InMemoryVoiceStore:
    personas: dict[str, PersonaProfile] = field(default_factory=dict)
    stt_cache: dict[str, SttCacheEntry] = field(default_factory=dict)
    leases: dict[str, tuple[str, datetime]] = field(default_factory=dict)
    counters: dict[date, DailyVoiceCounter] = field(default_factory=dict)
    usage_logs: list[VoiceUsageLog] = field(default_factory=list)
    provider_health: dict[str, VoiceProviderHealth] = field(default_factory=dict)


class _InMemoryPersonaRepo:
    def __init__(self, store: InMemoryVoiceStore) -> None:
        self._store = store

    async def get_default(self) -> PersonaProfile | None:
        for p in self._store.personas.values():
            if p.is_default:
                return p
        return None

    async def get_by_id(self, persona_id: str) -> PersonaProfile | None:
        return self._store.personas.get(persona_id)

    async def list_all(self) -> list[PersonaProfile]:
        return list(self._store.personas.values())

    async def upsert(self, profile: PersonaProfile) -> PersonaProfile:
        if profile.is_default:
            for pid, existing in list(self._store.personas.items()):
                if pid != profile.persona_id and existing.is_default:
                    self._store.personas[pid] = replace(existing, is_default=False)
        self._store.personas[profile.persona_id] = profile
        return profile


class _InMemorySttCacheRepo:
    def __init__(self, store: InMemoryVoiceStore) -> None:
        self._store = store

    async def get_unexpired(
        self,
        audio_media_id: str,
        *,
        now: datetime,
    ) -> SttCacheEntry | None:
        entry = self._store.stt_cache.get(audio_media_id)
        if entry is None or entry.expires_at <= now:
            return None
        return entry

    async def upsert_if_absent(self, entry: SttCacheEntry) -> None:
        existing = self._store.stt_cache.get(entry.audio_media_id)
        if existing is None or existing.expires_at <= entry.created_at:
            self._store.stt_cache[entry.audio_media_id] = entry

    async def acquire_lease(
        self,
        audio_media_id: str,
        *,
        holder_id: str,
        now: datetime,
        expires_at: datetime,
    ) -> bool:
        existing = self._store.leases.get(audio_media_id)
        if existing is None or existing[1] <= now:
            self._store.leases[audio_media_id] = (holder_id, expires_at)
            return True
        return existing[0] == holder_id

    async def release_lease(
        self,
        audio_media_id: str,
        *,
        holder_id: str,
    ) -> None:
        existing = self._store.leases.get(audio_media_id)
        if existing is not None and existing[0] == holder_id:
            self._store.leases.pop(audio_media_id, None)


class _InMemoryBudgetCounterRepo:
    def __init__(self, store: InMemoryVoiceStore) -> None:
        self._store = store

    async def get_for_date(self, ist_date: date) -> DailyVoiceCounter | None:
        return self._store.counters.get(ist_date)

    def _get_or_create(self, ist_date: date) -> DailyVoiceCounter:
        counter = self._store.counters.get(ist_date)
        if counter is None:
            counter = DailyVoiceCounter(ist_date=ist_date)
            self._store.counters[ist_date] = counter
        return counter

    async def reserve_tts_chars(
        self,
        ist_date: date,
        *,
        reserved_chars: int,
        priority: str,
        daily_cap: int,
        paid_reserve_pct: int,
    ) -> bool:
        counter = self._get_or_create(ist_date)
        if not can_reserve_tts(
            priority=priority,
            used_total=counter.tts_chars_used_total,
            reserved_chars=reserved_chars,
            daily_cap=daily_cap,
            paid_reserve_pct=paid_reserve_pct,
        ):
            return False
        chars = max(0, reserved_chars)
        counter.tts_chars_used_total += chars
        if priority == "paid":
            counter.tts_chars_used_paid += chars
        else:
            counter.tts_chars_used_free += chars
        return True

    async def refund_tts_chars(
        self,
        ist_date: date,
        *,
        reserved_chars: int,
        priority: str,
        cost_usd_micros: int = 0,
    ) -> DailyVoiceCounter:
        counter = self._get_or_create(ist_date)
        chars = max(0, reserved_chars)
        counter.tts_chars_used_total = max(0, counter.tts_chars_used_total - chars)
        if priority == "paid":
            counter.tts_chars_used_paid = max(0, counter.tts_chars_used_paid - chars)
        else:
            counter.tts_chars_used_free = max(0, counter.tts_chars_used_free - chars)
        counter.estimated_cost_usd_micros += max(0, cost_usd_micros)
        return counter

    async def reconcile_tts_commit(
        self,
        ist_date: date,
        *,
        reserved_chars: int,
        final_chars: int,
        priority: str,
        cost_usd_micros: int,
    ) -> DailyVoiceCounter:
        counter = self._get_or_create(ist_date)
        delta = max(0, final_chars) - max(0, reserved_chars)
        counter.tts_chars_used_total = max(0, counter.tts_chars_used_total + delta)
        if priority == "paid":
            counter.tts_chars_used_paid = max(0, counter.tts_chars_used_paid + delta)
        else:
            counter.tts_chars_used_free = max(0, counter.tts_chars_used_free + delta)
        counter.tts_requests_count += 1
        counter.estimated_cost_usd_micros += max(0, cost_usd_micros)
        return counter

    async def record_stt_usage(
        self,
        ist_date: date,
        *,
        seconds_used: Decimal,
        cost_usd_micros: int,
    ) -> DailyVoiceCounter:
        counter = self._store.counters.get(ist_date)
        if counter is None:
            counter = DailyVoiceCounter(ist_date=ist_date)
            self._store.counters[ist_date] = counter
        counter.stt_seconds_used += seconds_used
        counter.stt_requests_count += 1
        counter.estimated_cost_usd_micros += cost_usd_micros
        return counter

    async def record_failed_cost(
        self,
        ist_date: date,
        *,
        cost_usd_micros: int,
    ) -> DailyVoiceCounter:
        counter = self._get_or_create(ist_date)
        counter.estimated_cost_usd_micros += max(0, cost_usd_micros)
        return counter


class _InMemoryUsageLogRepo:
    def __init__(self, store: InMemoryVoiceStore) -> None:
        self._store = store

    async def insert(self, entry: VoiceUsageLog) -> None:
        self._store.usage_logs.append(entry)

    async def get_stt_cache_hit_rate(
        self,
        *,
        start_utc: datetime,
        end_utc: datetime,
    ) -> float:
        stt_logs = [
            log
            for log in self._store.usage_logs
            if log.operation == "stt" and start_utc <= log.created_at < end_utc
        ]
        if not stt_logs:
            return 0.0
        hits = sum(1 for log in stt_logs if log.from_cache)
        return float(hits) / float(len(stt_logs))


class _InMemoryProviderHealthRepo:
    def __init__(self, store: InMemoryVoiceStore) -> None:
        self._store = store

    async def get_all(self, operation: str | None = None) -> list[VoiceProviderHealth]:
        if operation is None:
            return list(self._store.provider_health.values())
        return [
            h for h in self._store.provider_health.values() if h.operation == operation
        ]

    async def get(self, provider_id: str) -> VoiceProviderHealth | None:
        return self._store.provider_health.get(provider_id)

    async def upsert(self, health: VoiceProviderHealth) -> None:
        self._store.provider_health[health.provider_id] = health


class FakeVoiceUnitOfWork:
    def __init__(self, store: InMemoryVoiceStore) -> None:
        self.personas = _InMemoryPersonaRepo(store)
        self.stt_cache = _InMemorySttCacheRepo(store)
        self.budget_counters = _InMemoryBudgetCounterRepo(store)
        self.usage_logs = _InMemoryUsageLogRepo(store)
        self.provider_health = _InMemoryProviderHealthRepo(store)
        self.committed = False

    async def __aenter__(self) -> FakeVoiceUnitOfWork:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if exc_type is not None:
            await self.rollback()

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.committed = False


@dataclass
class VoiceTestHarness:
    container: VoiceSpeechContainer
    store: InMemoryVoiceStore
    config_store: RuntimeConfigStore
    media_client: FakeMediaStorageClient
    llm_client: FakeLlmClient
    audio_processor: FakeAudioProcessor
    stt_provider: FakeSttProvider
    tts_provider: FakeTtsProvider
    alert_sink: RecordingAlertSink
    clock: FakeClock


def build_voice_test_harness(
    *,
    config_overrides: dict[str, Any] | None = None,
    duration_sec: float | None = 8.0,
) -> VoiceTestHarness:
    store = InMemoryVoiceStore()
    store.personas[DEFAULT_PANDIT_JI_PERSONA.persona_id] = DEFAULT_PANDIT_JI_PERSONA
    clock = FakeClock()
    merged_config = {**DEFAULT_VOICE_CONFIG, **(config_overrides or {})}
    config_repo = InMemoryConfigRepo(merged_config)
    config_store = RuntimeConfigStore(config_repo, DEFAULT_VOICE_CONFIG)
    media_client = FakeMediaStorageClient()
    llm_client = FakeLlmClient()
    audio_processor = FakeAudioProcessor(duration_sec=duration_sec)
    stt_provider = FakeSttProvider("navana_stt")
    tts_provider = FakeTtsProvider("navana_tts")
    registry = ProviderRegistry(
        stt_providers={"navana_stt": stt_provider},
        tts_providers={"navana_tts": tts_provider},
    )
    alert_sink = RecordingAlertSink()
    settings = VoiceSpeechSettings(
        internal_api_key="test-internal-key",
        admin_api_key="test-admin-key",
        navana_mode="fake",
        bolna_mode="fake",
        local_voice_mode="fake",
    )

    async def _healthy_db() -> bool:
        return True

    container = VoiceSpeechContainer(
        settings=settings,
        uow_factory=lambda: FakeVoiceUnitOfWork(store),
        config_store=config_store,
        media_client=media_client,
        llm_client=llm_client,
        audio_processor=audio_processor,
        provider_registry=registry,
        alert_sink=alert_sink,
        clock=clock,
        db_health_check=_healthy_db,
    )
    return VoiceTestHarness(
        container=container,
        store=store,
        config_store=config_store,
        media_client=media_client,
        llm_client=llm_client,
        audio_processor=audio_processor,
        stt_provider=stt_provider,
        tts_provider=tts_provider,
        alert_sink=alert_sink,
        clock=clock,
    )
