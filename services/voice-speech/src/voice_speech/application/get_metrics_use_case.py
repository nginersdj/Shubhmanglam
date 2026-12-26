"""Admin metrics use case for voice-speech."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from shared.config_store import RuntimeConfigStore

from voice_speech.domain.budget_rules import free_tts_char_cap
from voice_speech.ports.clock import Clock
from voice_speech.ports.repositories import VoiceUnitOfWork

_IST = ZoneInfo("Asia/Kolkata")


class GetMetricsUseCase:
    """Computes daily STT/TTS budget, cost, cache hit rate, and provider health."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], VoiceUnitOfWork],
        config_store: RuntimeConfigStore,
        clock: Clock,
    ) -> None:
        self._uow_factory = uow_factory
        self._config_store = config_store
        self._clock = clock

    async def execute(self) -> dict[str, Any]:
        """Return today's Asia/Kolkata metrics payload."""
        ist_date = self._clock.today_ist()
        start_utc = datetime.combine(ist_date, time.min, tzinfo=_IST).astimezone(UTC)
        end_utc = start_utc + timedelta(days=1)

        config = await self._config_store.get_all()
        stt_cap_sec = float(int(config.get("stt_daily_cap_minutes", 1000)) * 60)
        tts_daily_cap = int(config.get("tts_daily_char_cap", 120000))
        tts_paid_reserve_pct = int(config.get("tts_paid_reserve_pct", 30))
        tts_free_cap = free_tts_char_cap(tts_daily_cap, tts_paid_reserve_pct)

        async with self._uow_factory() as uow:
            counter = await uow.budget_counters.get_for_date(ist_date)
            cache_hit_rate = await uow.usage_logs.get_stt_cache_hit_rate(
                start_utc=start_utc,
                end_utc=end_utc,
            )
            health_rows = await uow.provider_health.get_all(None)

        stt_used = float(counter.stt_seconds_used) if counter is not None else 0.0
        tts_total = int(counter.tts_chars_used_total) if counter is not None else 0
        tts_paid = int(counter.tts_chars_used_paid) if counter is not None else 0
        tts_free = int(counter.tts_chars_used_free) if counter is not None else 0
        cost_micros = (
            int(counter.estimated_cost_usd_micros) if counter is not None else 0
        )

        return {
            "ist_date": ist_date.isoformat(),
            "stt_seconds_used": stt_used,
            "stt_seconds_remaining": max(0.0, stt_cap_sec - stt_used),
            "tts_chars_used_total": tts_total,
            "tts_chars_used_paid": tts_paid,
            "tts_chars_used_free": tts_free,
            "tts_free_remaining": max(0, tts_free_cap - tts_total),
            "tts_total_remaining": max(0, tts_daily_cap - tts_total),
            "estimated_cost_usd_micros": cost_micros,
            "stt_cache_hit_rate": cache_hit_rate,
            "provider_health": [
                {
                    "provider_id": h.provider_id,
                    "operation": h.operation,
                    "state": h.state.value,
                    "consecutive_failures": h.consecutive_failures,
                    "cooldown_until": (
                        h.cooldown_until.isoformat()
                        if h.cooldown_until is not None
                        else None
                    ),
                }
                for h in health_rows
            ],
        }
