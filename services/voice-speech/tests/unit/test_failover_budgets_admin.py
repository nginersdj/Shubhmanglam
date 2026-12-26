"""Unit tests for 180s failover, budgets, kill switches, cost & admin (2.3c#1-12)."""

from __future__ import annotations

import asyncio
import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
import structlog
from shared.config_store import RuntimeConfigStore
from shared.logging import configure_logging
from voice_speech.adapters.clients.fake_llm import FakeLlmClient
from voice_speech.adapters.db.fake_uow import (
    FakeAudioProcessor,
    FakeClock,
    FakeMediaStorageClient,
    FakeVoiceUnitOfWork,
    InMemoryConfigRepo,
    InMemoryVoiceStore,
    RecordingAlertSink,
)
from voice_speech.adapters.providers.fake_stt import FakeSttProvider
from voice_speech.adapters.providers.fake_tts import FakeTtsProvider
from voice_speech.adapters.providers.registry import ProviderRegistry
from voice_speech.bootstrap import VoiceSpeechContainer
from voice_speech.domain.entities import (
    DEFAULT_PANDIT_JI_PERSONA,
    DEFAULT_VOICE_CONFIG,
    DailyVoiceCounter,
    SttCacheEntry,
    VoiceProviderHealth,
    VoiceUsageLog,
)
from voice_speech.domain.state_machine import ProviderHealthState, VoiceStatus
from voice_speech.main import create_app
from voice_speech.ports.clients import LlmRewriteResult, MediaStorageError
from voice_speech.ports.providers import (
    ProviderSttOutput,
    ProviderTtsOutput,
    SttProviderError,
    TtsProviderError,
)
from voice_speech.settings import VoiceSpeechSettings


def _internal_headers(*, trace_id: str = "trc_23c_unit") -> dict[str, str]:
    return {
        "X-Internal-Api-Key": "test-internal-key",
        "X-Caller-Service": "conversation-brain",
        "X-Trace-Id": trace_id,
    }


def _admin_headers(
    *,
    operator_id: str | None = "ops_alice",
    trace_id: str = "trc_23c_admin",
) -> dict[str, str]:
    headers = {
        "X-Admin-Api-Key": "test-admin-key",
        "X-Trace-Id": trace_id,
    }
    if operator_id is not None:
        headers["X-Operator-Id"] = operator_id
    return headers


def _build_multi_provider_harness(
    *,
    config_overrides: dict[str, Any] | None = None,
    stt_ids: tuple[str, ...] = ("navana_stt", "bolna_stt"),
    tts_ids: tuple[str, ...] = ("navana_tts", "bolna_tts"),
    start_now: datetime | None = None,
    duration_sec: float | None = 8.0,
) -> dict[str, Any]:
    store = InMemoryVoiceStore()
    store.personas[DEFAULT_PANDIT_JI_PERSONA.persona_id] = DEFAULT_PANDIT_JI_PERSONA
    clock = FakeClock(now=start_now)
    merged_config = {**DEFAULT_VOICE_CONFIG, **(config_overrides or {})}
    config_repo = InMemoryConfigRepo(merged_config)
    config_store = RuntimeConfigStore(config_repo, DEFAULT_VOICE_CONFIG)
    media_client = FakeMediaStorageClient()
    llm_client = FakeLlmClient()
    audio_processor = FakeAudioProcessor(duration_sec=duration_sec)
    stt_providers = {pid: FakeSttProvider(pid) for pid in stt_ids}
    tts_providers = {pid: FakeTtsProvider(pid) for pid in tts_ids}
    registry = ProviderRegistry(
        stt_providers=stt_providers,
        tts_providers=tts_providers,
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
    return {
        "container": container,
        "store": store,
        "config_store": config_store,
        "media_client": media_client,
        "llm_client": llm_client,
        "audio_processor": audio_processor,
        "stt_providers": stt_providers,
        "tts_providers": tts_providers,
        "alert_sink": alert_sink,
        "clock": clock,
    }


def _patch_instant_sleep(monkeypatch: pytest.MonkeyPatch, clock: FakeClock) -> None:
    """Replace asyncio.sleep with instant fake-clock advancement."""

    async def _fake_sleep(delay: float) -> None:
        if delay > 0:
            clock.advance(delay)

    monkeypatch.setattr(asyncio, "sleep", _fake_sleep)


async def test_2_3c_1_circuit_breaker_cooldown_and_probe_stt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3c#1: STT primary fails 3x -> 60s cooldown, backup serves, probe resets."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    h = _build_multi_provider_harness(
        config_overrides={
            "stt_provider_order": ["navana_stt", "bolna_stt"],
            "provider_failure_threshold": 3,
            "provider_cooldown_sec": 60,
            "stt_retry_window_sec": 180,
        }
    )
    clock: FakeClock = h["clock"]
    _patch_instant_sleep(monkeypatch, clock)

    navana: FakeSttProvider = h["stt_providers"]["navana_stt"]
    bolna: FakeSttProvider = h["stt_providers"]["bolna_stt"]
    store: InMemoryVoiceStore = h["store"]
    media: FakeMediaStorageClient = h["media_client"]

    # Queue 3 failures on navana so requests 1..3 fail primary and succeed on bolna
    for i in range(3):
        media.put(f"med_cb_{i}", b"OggS" + b"\x00" * 128)
        navana.enqueue(SttProviderError("timeout", f"fail {i}"))
        bolna.enqueue(
            ProviderSttOutput(
                transcript=f"Fallback transcript {i}",
                detected_language="hinglish",
                audio_duration_sec=5.0,
            )
        )
    media.put("med_cb_skip", b"OggS" + b"\x00" * 128)
    media.put("med_cb_probe_fail", b"OggS" + b"\x00" * 128)
    media.put("med_cb_probe_ok", b"OggS" + b"\x00" * 128)

    app = create_app(h["container"])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for i in range(3):
            r = await client.post(
                "/v1/stt",
                headers=_internal_headers(trace_id=f"trc_cb_{i}"),
                json={"audio_media_id": f"med_cb_{i}", "language_hint": "hinglish"},
            )
            assert r.status_code == 200
            assert r.json()["status"] == "Success"

        health = store.provider_health["navana_stt"]
        assert health.state == ProviderHealthState.UNHEALTHY
        assert health.consecutive_failures >= 3
        assert health.cooldown_until is not None
        expected_cooldown = clock.now_utc() + timedelta(seconds=60)
        assert abs((health.cooldown_until - expected_cooldown).total_seconds()) <= 5

        # 4th request during 60s cooldown must skip navana immediately
        navana_calls_before = len(navana.calls)
        bolna_calls_before = len(bolna.calls)
        r4 = await client.post(
            "/v1/stt",
            headers=_internal_headers(trace_id="trc_cb_skip"),
            json={"audio_media_id": "med_cb_skip", "language_hint": "hinglish"},
        )
        assert r4.status_code == 200
        assert r4.json()["status"] == "Success"
        assert len(navana.calls) == navana_calls_before
        assert len(bolna.calls) == bolna_calls_before + 1

        # Advance past 60s cooldown: probe fails -> stays unhealthy, resets cooldown
        clock.advance(61)
        prev_cooldown = store.provider_health["navana_stt"].cooldown_until
        navana.enqueue(SttProviderError("503", "still down"))
        r5 = await client.post(
            "/v1/stt",
            headers=_internal_headers(trace_id="trc_cb_probe_fail"),
            json={"audio_media_id": "med_cb_probe_fail", "language_hint": "hinglish"},
        )
        assert r5.status_code == 200
        assert len(navana.calls) == navana_calls_before + 1
        assert (
            store.provider_health["navana_stt"].state == ProviderHealthState.UNHEALTHY
        )
        new_cooldown = store.provider_health["navana_stt"].cooldown_until
        assert new_cooldown is not None and prev_cooldown is not None
        assert new_cooldown > prev_cooldown

        # Advance past new cooldown: probe succeeds -> healthy & failures=0
        clock.advance(61)
        navana.enqueue(
            ProviderSttOutput(
                transcript="Primary recovered",
                detected_language="hinglish",
                audio_duration_sec=5.0,
            )
        )
        r6 = await client.post(
            "/v1/stt",
            headers=_internal_headers(trace_id="trc_cb_probe_ok"),
            json={"audio_media_id": "med_cb_probe_ok", "language_hint": "hinglish"},
        )
        assert r6.status_code == 200
        assert r6.json()["data"]["transcript"] == "Primary recovered"
        assert (
            store.provider_health["navana_stt"].state.value
            == ProviderHealthState.HEALTHY.value
        )
        assert store.provider_health["navana_stt"].consecutive_failures == 0


async def test_2_3c_1_circuit_breaker_cooldown_and_probe_tts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3c#1: TTS primary fails 3x -> 60s cooldown, backup serves, probe resets."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    h = _build_multi_provider_harness(
        config_overrides={
            "tts_provider_order": ["navana_tts", "bolna_tts"],
            "provider_failure_threshold": 3,
            "provider_cooldown_sec": 60,
            "tts_retry_window_sec": 180,
        }
    )
    clock: FakeClock = h["clock"]
    _patch_instant_sleep(monkeypatch, clock)

    navana: FakeTtsProvider = h["tts_providers"]["navana_tts"]
    bolna: FakeTtsProvider = h["tts_providers"]["bolna_tts"]
    store: InMemoryVoiceStore = h["store"]

    for i in range(3):
        navana.enqueue(TtsProviderError("timeout", f"tts fail {i}"))
        bolna.enqueue(
            ProviderTtsOutput(
                audio_bytes=b"OggS" + b"\x00" * 128,
                audio_duration_sec=1.5,
                estimated_cost_usd_micros=600,
            )
        )

    app = create_app(h["container"])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for i in range(3):
            r = await client.post(
                "/v1/tts",
                headers=_internal_headers(trace_id=f"trc_tts_cb_{i}"),
                json={
                    "text": "Namaste Ramesh ji.",
                    "language": "hindi",
                    "priority": "paid",
                },
            )
            assert r.status_code == 200
            assert r.json()["status"] == "Success"

        assert (
            store.provider_health["navana_tts"].state == ProviderHealthState.UNHEALTHY
        )
        navana_calls_before = len(navana.calls)
        bolna_calls_before = len(bolna.calls)

        r_skip = await client.post(
            "/v1/tts",
            headers=_internal_headers(trace_id="trc_tts_cb_skip"),
            json={
                "text": "Namaste Ramesh ji.",
                "language": "hindi",
                "priority": "paid",
            },
        )
        assert r_skip.status_code == 200
        assert len(navana.calls) == navana_calls_before
        assert len(bolna.calls) == bolna_calls_before + 1

        clock.advance(61)
        r_probe = await client.post(
            "/v1/tts",
            headers=_internal_headers(trace_id="trc_tts_cb_probe"),
            json={
                "text": "Namaste Ramesh ji.",
                "language": "hindi",
                "priority": "paid",
            },
        )
        assert r_probe.status_code == 200
        assert len(navana.calls) == navana_calls_before + 1
        assert (
            store.provider_health["navana_tts"].state.value
            == ProviderHealthState.HEALTHY.value
        )
        assert store.provider_health["navana_tts"].consecutive_failures == 0


async def test_2_3c_2_180s_retry_exhaustion_stt_and_tts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3c#2: All providers fail past 180s -> 503, alert, reserved refunded."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    h = _build_multi_provider_harness(
        config_overrides={
            "stt_provider_order": ["navana_stt", "bolna_stt"],
            "tts_provider_order": ["navana_tts", "bolna_tts"],
            "stt_retry_window_sec": 180,
            "tts_retry_window_sec": 180,
        }
    )
    clock: FakeClock = h["clock"]
    _patch_instant_sleep(monkeypatch, clock)

    # Make all STT and TTS providers always fail
    class _AlwaysFailStt(FakeSttProvider):
        async def transcribe(self, *args: Any, **kwargs: Any) -> ProviderSttOutput:
            self.calls.append(None)  # type: ignore[arg-type]
            clock.advance(20)
            raise SttProviderError("503", "down")

    class _AlwaysFailTts(FakeTtsProvider):
        async def synthesize(self, *args: Any, **kwargs: Any) -> ProviderTtsOutput:
            self.calls.append(None)  # type: ignore[arg-type]
            clock.advance(20)
            raise TtsProviderError("503", "down")

    fail_stt_1 = _AlwaysFailStt("navana_stt")
    fail_stt_2 = _AlwaysFailStt("bolna_stt")
    fail_tts_1 = _AlwaysFailTts("navana_tts")
    fail_tts_2 = _AlwaysFailTts("bolna_tts")
    h["container"].provider_registry = ProviderRegistry(
        stt_providers={"navana_stt": fail_stt_1, "bolna_stt": fail_stt_2},
        tts_providers={"navana_tts": fail_tts_1, "bolna_tts": fail_tts_2},
    )
    h["media_client"].put("med_exhaust", b"OggS" + b"\x00" * 128)
    store: InMemoryVoiceStore = h["store"]
    alert_sink: RecordingAlertSink = h["alert_sink"]

    app = create_app(h["container"])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        t0 = clock.monotonic()
        r_stt = await client.post(
            "/v1/stt",
            headers=_internal_headers(trace_id="trc_stt_ex"),
            json={"audio_media_id": "med_exhaust", "language_hint": "hinglish"},
        )
        assert r_stt.status_code == 503
        assert r_stt.json()["status"] == VoiceStatus.PROVIDER_FAILED
        assert clock.monotonic() - t0 >= 180
        assert (len(fail_stt_1.calls) + len(fail_stt_2.calls)) > 2
        assert any(
            a.category == "voice_provider_retry_exhausted" and a.severity == "error"
            for a in alert_sink.alerts
        )

        alert_sink.alerts.clear()
        today_ist = clock.today_ist()
        store.counters[today_ist] = DailyVoiceCounter(
            ist_date=today_ist,
            tts_chars_used_total=1000,
            tts_chars_used_paid=1000,
        )
        t1 = clock.monotonic()
        r_tts = await client.post(
            "/v1/tts",
            headers=_internal_headers(trace_id="trc_tts_ex"),
            json={
                "text": "Namaste Ramesh ji.",
                "language": "hindi",
                "priority": "paid",
            },
        )
        assert r_tts.status_code == 503
        assert r_tts.json()["status"] == VoiceStatus.PROVIDER_FAILED
        assert clock.monotonic() - t1 >= 180
        assert any(
            a.category == "voice_provider_retry_exhausted" and a.severity == "error"
            for a in alert_sink.alerts
        )
        # Upfront reserved_chars must be refunded back to 1000
        assert store.counters[today_ist].tts_chars_used_total == 1000
        assert store.counters[today_ist].tts_chars_used_paid == 1000


async def test_2_3c_3_manual_bypass_and_all_unhealthy_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3c#3: Bypassed skipped; all-unhealthy falls back to non-bypassed."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    h = _build_multi_provider_harness(
        config_overrides={
            "stt_provider_order": ["navana_stt", "bolna_stt"],
            "bypassed_providers": ["navana_stt"],
            "provider_cooldown_sec": 60,
        }
    )
    clock: FakeClock = h["clock"]
    store: InMemoryVoiceStore = h["store"]
    navana: FakeSttProvider = h["stt_providers"]["navana_stt"]
    bolna: FakeSttProvider = h["stt_providers"]["bolna_stt"]
    h["media_client"].put("med_bp_1", b"OggS" + b"\x00" * 128)
    h["media_client"].put("med_bp_2", b"OggS" + b"\x00" * 128)
    h["media_client"].put("med_bp_3", b"OggS" + b"\x00" * 128)

    # Mark bolna as unhealthy in cooldown while navana is manually bypassed
    store.provider_health["bolna_stt"] = VoiceProviderHealth(
        provider_id="bolna_stt",
        operation="stt",
        state=ProviderHealthState.UNHEALTHY,
        consecutive_failures=3,
        cooldown_until=clock.now_utc() + timedelta(seconds=60),
    )

    app = create_app(h["container"])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Must NOT call navana (bypassed); must attempt bolna despite cooldown
        r1 = await client.post(
            "/v1/stt",
            headers=_internal_headers(trace_id="trc_bp_1"),
            json={"audio_media_id": "med_bp_1"},
        )
        assert r1.status_code == 200
        assert len(navana.calls) == 0
        assert len(bolna.calls) == 1

        # Unbypass navana via admin config -> transitions manually_bypassed -> healthy
        store.provider_health["navana_stt"] = VoiceProviderHealth(
            provider_id="navana_stt",
            operation="stt",
            state=ProviderHealthState.MANUALLY_BYPASSED,
            consecutive_failures=0,
        )
        rp = await client.patch(
            "/v1/admin/config",
            headers=_admin_headers(operator_id="ops_alice"),
            json={"bypassed_providers": []},
        )
        assert rp.status_code == 200
        assert store.provider_health["navana_stt"].state == ProviderHealthState.HEALTHY

        r2 = await client.post(
            "/v1/stt",
            headers=_internal_headers(trace_id="trc_bp_2"),
            json={"audio_media_id": "med_bp_2"},
        )
        assert r2.status_code == 200
        assert len(navana.calls) == 1


async def test_2_3c_4_independent_kill_switches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3c#4: Disabled returns 503 Service Disabled (0 calls); other works."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    h = _build_multi_provider_harness(
        config_overrides={"tts_enabled": False, "stt_enabled": True}
    )
    h["media_client"].put("med_ks_1", b"OggS" + b"\x00" * 128)
    app = create_app(h["container"])

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_tts = await client.post(
            "/v1/tts",
            headers=_internal_headers(trace_id="trc_ks_tts"),
            json={
                "text": "Namaste Ramesh ji.",
                "language": "hinglish",
                "priority": "paid",
            },
        )
        assert r_tts.status_code == 503
        assert r_tts.json()["status"] == VoiceStatus.SERVICE_DISABLED
        assert len(h["tts_providers"]["navana_tts"].calls) == 0
        assert len(h["llm_client"].calls) == 0
        assert len(h["media_client"].upload_calls) == 0
        today_ist = h["clock"].today_ist()
        if today_ist in h["store"].counters:
            assert h["store"].counters[today_ist].tts_chars_used_total == 0

        r_stt = await client.post(
            "/v1/stt",
            headers=_internal_headers(trace_id="trc_ks_stt"),
            json={"audio_media_id": "med_ks_1"},
        )
        assert r_stt.status_code == 200
        assert r_stt.json()["status"] == VoiceStatus.SUCCESS

        # Flip kill switches: stt off, tts on
        await h["config_store"].patch(
            {"stt_enabled": False, "tts_enabled": True}, updated_by="ops_test"
        )
        r_stt2 = await client.post(
            "/v1/stt",
            headers=_internal_headers(trace_id="trc_ks_stt2"),
            json={"audio_media_id": "med_ks_1"},
        )
        assert r_stt2.status_code == 503
        assert r_stt2.json()["status"] == VoiceStatus.SERVICE_DISABLED
        assert len(h["stt_providers"]["navana_stt"].calls) == 1  # unchanged

        r_tts2 = await client.post(
            "/v1/tts",
            headers=_internal_headers(trace_id="trc_ks_tts2"),
            json={
                "text": "Namaste Ramesh ji.",
                "language": "hindi",
                "priority": "paid",
            },
        )
        assert r_tts2.status_code == 200
        assert r_tts2.json()["status"] == VoiceStatus.SUCCESS


async def test_2_3c_5_tts_daily_cap_paid_reserve_and_reconciliation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3c#5: Free rejected at 70% reserve (429); paid reconciles exact delta."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    h = _build_multi_provider_harness(
        config_overrides={"tts_daily_char_cap": 120000, "tts_paid_reserve_pct": 30}
    )
    today_ist = h["clock"].today_ist()
    h["store"].counters[today_ist] = DailyVoiceCounter(
        ist_date=today_ist,
        tts_chars_used_total=83500,
        tts_chars_used_free=83500,
    )
    # 1,000-char input whose rewritten spoken script is 1,150 chars
    input_text = "a" * 1000
    rewritten_text = "b" * 1150
    h["llm_client"].enqueue(LlmRewriteResult(status="Success", text=rewritten_text))

    app = create_app(h["container"])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_free = await client.post(
            "/v1/tts",
            headers=_internal_headers(trace_id="trc_bgt_free"),
            json={"text": input_text, "language": "hindi", "priority": "free"},
        )
        assert r_free.status_code == 429
        assert r_free.json()["status"] == VoiceStatus.BUDGET_EXCEEDED
        assert len(h["tts_providers"]["navana_tts"].calls) == 0
        assert h["store"].counters[today_ist].tts_chars_used_total == 83500
        assert any(
            a.category == "voice_budget_exceeded" for a in h["alert_sink"].alerts
        )

        # Paid request passes reserve check and reconciles +150 delta -> 84,650 total
        r_paid = await client.post(
            "/v1/tts",
            headers=_internal_headers(trace_id="trc_bgt_paid"),
            json={
                "text": input_text,
                "language": "hinglish",
                "priority": "paid",
                "include_final_script": True,
            },
        )
        assert r_paid.status_code == 200
        final_len = len(r_paid.json()["data"]["final_spoken_script"])
        assert final_len == 1150
        c = h["store"].counters[today_ist]
        assert c.tts_chars_used_paid == 1150
        assert c.tts_chars_used_total == 83500 + 1150


async def test_2_3c_6_tts_paid_cap_and_refund_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3c#6: Paid over cap -> 429; mid-flight failure refunds chars, keeps cost."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    h = _build_multi_provider_harness(
        config_overrides={
            "tts_daily_char_cap": 120000,
            "tts_paid_reserve_pct": 30,
            "tts_provider_order": ["navana_tts"],
        }
    )
    today_ist = h["clock"].today_ist()
    h["store"].counters[today_ist] = DailyVoiceCounter(
        ist_date=today_ist,
        tts_chars_used_total=119500,
        tts_chars_used_paid=119500,
    )
    app = create_app(h["container"])

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_cap = await client.post(
            "/v1/tts",
            headers=_internal_headers(trace_id="trc_paid_cap"),
            json={"text": "x" * 600, "language": "hindi", "priority": "paid"},
        )
        assert r_cap.status_code == 429
        assert r_cap.json()["status"] == VoiceStatus.BUDGET_EXCEEDED
        assert any(
            a.category == "voice_budget_exceeded" for a in h["alert_sink"].alerts
        )

        # Reset counter to 80,000 and fail on script_rewrite -> refund 1,000 chars
        h["store"].counters[today_ist] = DailyVoiceCounter(
            ist_date=today_ist,
            tts_chars_used_total=80000,
            tts_chars_used_paid=80000,
        )
        h["llm_client"].enqueue(
            LlmRewriteResult(status="All Providers Failed", error_message="boom")
        )
        r_llm_fail = await client.post(
            "/v1/tts",
            headers=_internal_headers(trace_id="trc_refund_llm"),
            json={"text": "a" * 1000, "language": "hinglish", "priority": "paid"},
        )
        assert r_llm_fail.status_code == 503
        assert h["store"].counters[today_ist].tts_chars_used_total == 80000
        assert h["store"].counters[today_ist].tts_chars_used_paid == 80000

        # Fail on upload AFTER billable TTS -> refund chars, keep cost
        h["media_client"].enqueue_upload(
            MediaStorageError("Storage Unavailable", "disk full")
        )
        h["media_client"].enqueue_upload(
            MediaStorageError("Storage Unavailable", "disk full")
        )
        r_up_fail = await client.post(
            "/v1/tts",
            headers=_internal_headers(trace_id="trc_refund_up"),
            json={"text": "b" * 1000, "language": "hindi", "priority": "paid"},
        )
        assert r_up_fail.status_code == 503
        c = h["store"].counters[today_ist]
        assert c.tts_chars_used_total == 80000
        assert c.tts_chars_used_paid == 80000
        assert c.estimated_cost_usd_micros > 0


async def test_2_3c_7_stt_daily_cap_and_cache_hit_bypass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3c#7: STT cap reached rejects uncached (429); cache hit returns 200."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    h = _build_multi_provider_harness(config_overrides={"stt_daily_cap_minutes": 1000})
    clock: FakeClock = h["clock"]
    today_ist = clock.today_ist()
    h["store"].counters[today_ist] = DailyVoiceCounter(
        ist_date=today_ist,
        stt_seconds_used=Decimal("60000.00"),
    )
    h["media_client"].put("med_uncached", b"OggS" + b"\x00" * 128)
    h["store"].stt_cache["med_cached"] = SttCacheEntry(
        audio_media_id="med_cached",
        status=VoiceStatus.SUCCESS,
        transcript="Cached transcript",
        detected_language="hinglish",
        audio_duration_sec=Decimal("10.00"),
        provider_id="navana_stt",
        expires_at=clock.now_utc() + timedelta(days=20),
        created_at=clock.now_utc(),
    )

    app = create_app(h["container"])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_new = await client.post(
            "/v1/stt",
            headers=_internal_headers(trace_id="trc_stt_cap"),
            json={"audio_media_id": "med_uncached"},
        )
        assert r_new.status_code == 429
        assert r_new.json()["status"] == VoiceStatus.BUDGET_EXCEEDED
        assert len(h["stt_providers"]["navana_stt"].calls) == 0
        assert any(
            a.category == "voice_budget_exceeded" for a in h["alert_sink"].alerts
        )

        r_hit = await client.post(
            "/v1/stt",
            headers=_internal_headers(trace_id="trc_stt_hit"),
            json={"audio_media_id": "med_cached"},
        )
        assert r_hit.status_code == 200
        assert r_hit.json()["status"] == VoiceStatus.SUCCESS
        assert r_hit.json()["data"]["from_cache"] is True
        assert h["store"].counters[today_ist].stt_seconds_used == Decimal("60000.00")


async def test_2_3c_8_ist_midnight_date_pinning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3c#8: IST midnight crossed mid-request -> updates stay on start ist_date."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    # 2026-12-26 23:59:59 IST == 2026-12-26 18:29:59 UTC
    start_utc = datetime(2026, 12, 26, 18, 29, 59, tzinfo=UTC)
    h = _build_multi_provider_harness(start_now=start_utc)
    clock: FakeClock = h["clock"]
    start_ist_date = clock.today_ist()
    assert str(start_ist_date) == "2026-12-26"

    class _CrossingStt(FakeSttProvider):
        async def transcribe(self, *args: Any, **kwargs: Any) -> ProviderSttOutput:
            clock.advance(5)  # now 2026-12-27 00:00:04 IST
            return ProviderSttOutput(
                transcript="Midnight voice note",
                detected_language="hinglish",
                audio_duration_sec=12.0,
            )

    class _CrossingTts(FakeTtsProvider):
        async def synthesize(self, *args: Any, **kwargs: Any) -> ProviderTtsOutput:
            clock.advance(5)
            return ProviderTtsOutput(
                audio_bytes=b"OggS" + b"\x00" * 128,
                audio_duration_sec=1.5,
                estimated_cost_usd_micros=500,
            )

    h["container"].provider_registry = ProviderRegistry(
        stt_providers={"navana_stt": _CrossingStt("navana_stt")},
        tts_providers={"navana_tts": _CrossingTts("navana_tts")},
    )
    h["media_client"].put("med_mid", b"OggS" + b"\x00" * 128)
    store: InMemoryVoiceStore = h["store"]
    next_ist_date = start_ist_date + timedelta(days=1)

    app = create_app(h["container"])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_stt = await client.post(
            "/v1/stt",
            headers=_internal_headers(trace_id="trc_mid_stt"),
            json={"audio_media_id": "med_mid"},
        )
        assert r_stt.status_code == 200
        assert start_ist_date in store.counters
        assert next_ist_date not in store.counters

        # Reset clock back to 23:59:59 IST for TTS crossing test
        clock._now = start_utc
        r_tts = await client.post(
            "/v1/tts",
            headers=_internal_headers(trace_id="trc_mid_tts"),
            json={
                "text": "Namaste Ramesh ji.",
                "language": "hindi",
                "priority": "paid",
            },
        )
        assert r_tts.status_code == 200
        assert start_ist_date in store.counters
        assert next_ist_date not in store.counters
        assert store.counters[start_ist_date].tts_chars_used_paid > 0


async def test_2_3c_9_cost_sums_all_billable_attempts_and_unpriced_warns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3c#9: Sum cost across failed+winning attempts; unpriced logs warning."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    buf = io.StringIO()
    configure_logging("voice-speech", stream=buf)
    h = _build_multi_provider_harness(
        config_overrides={
            "tts_provider_order": ["navana_tts", "bolna_tts"],
            "provider_pricing_usd_micros": {
                "navana_tts_per_1k_chars": 15000,
                "bolna_tts_per_1k_chars": 18000,
            },
        },
        tts_ids=("navana_tts", "bolna_tts", "custom_tts"),
    )
    clock: FakeClock = h["clock"]
    _patch_instant_sleep(monkeypatch, clock)

    navana_tts: FakeTtsProvider = h["tts_providers"]["navana_tts"]
    bolna_tts: FakeTtsProvider = h["tts_providers"]["bolna_tts"]

    # Attempt 1 on navana fails after incurring vendor cost; attempt 2 on bolna succeeds
    err_with_cost = TtsProviderError("500", "partial billable fail")
    err_with_cost.estimated_cost_usd_micros = 4000  # type: ignore[attr-defined]
    navana_tts.enqueue(err_with_cost)
    bolna_tts.enqueue(
        ProviderTtsOutput(
            audio_bytes=b"OggS" + b"\x00" * 128,
            audio_duration_sec=2.0,
            estimated_cost_usd_micros=6000,
        )
    )

    app = create_app(h["container"])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r = await client.post(
            "/v1/tts",
            headers=_internal_headers(trace_id="trc_cost_sum"),
            json={
                "text": "Namaste Ramesh ji.",
                "language": "hindi",
                "priority": "paid",
            },
        )
        assert r.status_code == 200
        log = h["store"].usage_logs[-1]
        assert log.attempts_count == 2
        assert log.estimated_cost_usd_micros >= 10000
        counter = h["store"].counters[clock.today_ist()]
        assert counter.estimated_cost_usd_micros >= log.estimated_cost_usd_micros

        # Unpriced custom_tts records 0 cost and emits a warning log/alert
        await h["config_store"].patch(
            {"tts_provider_order": ["custom_tts"]}, updated_by="ops_test"
        )
        h["tts_providers"]["custom_tts"].enqueue(
            ProviderTtsOutput(
                audio_bytes=b"OggS" + b"\x00" * 128,
                audio_duration_sec=1.0,
                estimated_cost_usd_micros=0,
            )
        )
        r_unp = await client.post(
            "/v1/tts",
            headers=_internal_headers(trace_id="trc_unpriced"),
            json={"text": "Namaste.", "language": "hindi", "priority": "paid"},
        )
        assert r_unp.status_code == 200
        assert h["store"].usage_logs[-1].estimated_cost_usd_micros == 0
        raw_logs = buf.getvalue().lower()
        assert ("unpriced" in raw_logs or "pricing" in raw_logs) or any(
            "price" in a.category.lower() or "cost" in a.category.lower()
            for a in h["alert_sink"].alerts
        )
    structlog.reset_defaults()


async def test_2_3c_10_admin_config_get_patch_cache_invalidation_and_no_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3c#10: PATCH /v1/admin/config persists, invalidates cache, hides secrets."""
    monkeypatch.setenv("INTERNAL_API_KEY", "test-internal-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    monkeypatch.setenv("NAVANA_API_KEY", "SUPER_SECRET_NAVANA")
    monkeypatch.setenv("BOLNA_API_KEY", "SUPER_SECRET_BOLNA")

    h = _build_multi_provider_harness()
    app = create_app(h["container"])

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_get = await client.get("/v1/admin/config", headers=_admin_headers())
        assert r_get.status_code == 200
        body = r_get.text
        assert "SUPER_SECRET_NAVANA" not in body
        assert "SUPER_SECRET_BOLNA" not in body
        assert r_get.json()["status"] == "Success"

        r_patch = await client.patch(
            "/v1/admin/config",
            headers=_admin_headers(operator_id="ops_alice"),
            json={
                "tts_enabled": False,
                "supported_languages": ["hindi", "hinglish", "english", "marathi"],
                "bypassed_providers": ["bolna_tts"],
            },
        )
        assert r_patch.status_code == 200
        data = r_patch.json()["data"]
        assert data["tts_enabled"] is False
        assert "marathi" in data["supported_languages"]
        assert data["bypassed_providers"] == ["bolna_tts"]

        # Cache must be invalidated immediately so /v1/tts sees tts_enabled=False
        r_tts = await client.post(
            "/v1/tts",
            headers=_internal_headers(trace_id="trc_after_patch"),
            json={"text": "Namaste.", "language": "marathi", "priority": "paid"},
        )
        assert r_tts.status_code == 503
        assert r_tts.json()["status"] == VoiceStatus.SERVICE_DISABLED


async def test_2_3c_11_admin_personas_get_and_put_switch_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3c#11: PUT /v1/admin/personas flips old default & persists updated_by."""
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    h = _build_multi_provider_harness()
    app = create_app(h["container"])

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r_list = await client.get("/v1/admin/personas", headers=_admin_headers())
        assert r_list.status_code == 200
        personas = r_list.json()["data"]
        assert any(
            p["persona_id"] == "pandit_ji_v1" and p["is_default"] for p in personas
        )

        r_put = await client.put(
            "/v1/admin/personas",
            headers=_admin_headers(operator_id="ops_bob"),
            json={
                "persona_id": "pandit_ji_v2",
                "display_name": "Pandit Ji V2",
                "is_default": True,
                "is_active": True,
                "tone_description": "Warm calm guide",
                "speaking_pace": 0.92,
                "pronunciation_dict_json": {"dharm": "dharam"},
                "pause_timings_json": {"sentence_sec": 0.75},
            },
        )
        assert r_put.status_code == 200
        assert r_put.json()["data"]["persona_id"] == "pandit_ji_v2"
        assert r_put.json()["data"]["is_default"] is True

        v1 = h["store"].personas["pandit_ji_v1"]
        v2 = h["store"].personas["pandit_ji_v2"]
        assert v1.is_default is False
        assert v2.is_default is True
        assert v2.updated_by == "ops_bob"


async def test_2_3c_12_admin_metrics_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.3c#12: GET /v1/admin/metrics returns usage, budgets, hit rate & health."""
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")
    h = _build_multi_provider_harness(
        config_overrides={
            "stt_daily_cap_minutes": 1000,
            "tts_daily_char_cap": 120000,
            "tts_paid_reserve_pct": 30,
        }
    )
    clock: FakeClock = h["clock"]
    today_ist = clock.today_ist()
    store: InMemoryVoiceStore = h["store"]
    store.counters[today_ist] = DailyVoiceCounter(
        ist_date=today_ist,
        stt_seconds_used=Decimal("600.00"),
        tts_chars_used_total=50000,
        tts_chars_used_paid=20000,
        tts_chars_used_free=30000,
        estimated_cost_usd_micros=123456,
    )
    store.usage_logs.extend(
        [
            VoiceUsageLog(
                log_id="vlg_1",
                operation="stt",
                status=VoiceStatus.SUCCESS,
                provider_id="navana_stt",
                priority=None,
                language="hinglish",
                persona_id=None,
                chars_billed=0,
                audio_duration_sec=Decimal("10.00"),
                estimated_cost_usd_micros=1000,
                latency_ms=100,
                attempts_count=1,
                from_cache=True,
                trace_id="trc_m1",
                turn_id=None,
                part_index=None,
                created_at=clock.now_utc(),
            ),
            VoiceUsageLog(
                log_id="vlg_2",
                operation="stt",
                status=VoiceStatus.SUCCESS,
                provider_id="navana_stt",
                priority=None,
                language="hinglish",
                persona_id=None,
                chars_billed=0,
                audio_duration_sec=Decimal("10.00"),
                estimated_cost_usd_micros=1000,
                latency_ms=500,
                attempts_count=1,
                from_cache=False,
                trace_id="trc_m2",
                turn_id=None,
                part_index=None,
                created_at=clock.now_utc(),
            ),
        ]
    )
    store.provider_health["navana_stt"] = VoiceProviderHealth(
        provider_id="navana_stt",
        operation="stt",
        state=ProviderHealthState.HEALTHY,
        consecutive_failures=0,
    )

    app = create_app(h["container"])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r = await client.get("/v1/admin/metrics", headers=_admin_headers())
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "Success"
        d = body["data"]
        assert d["ist_date"] == str(today_ist)
        assert d["stt_seconds_used"] == 600.0
        assert d["stt_seconds_remaining"] == 59400.0
        assert d["tts_chars_used_total"] == 50000
        assert d["tts_chars_used_paid"] == 20000
        assert d["tts_chars_used_free"] == 30000
        assert d["tts_free_remaining"] == 34000  # 84000 - 50000
        assert d["tts_total_remaining"] == 70000  # 120000 - 50000
        assert d["estimated_cost_usd_micros"] == 123456
        assert d["stt_cache_hit_rate"] == pytest.approx(0.5)
        assert isinstance(d["provider_health"], list)
        assert any(p["provider_id"] == "navana_stt" for p in d["provider_health"])
