"""Extensible provider registry for STT/TTS providers."""

from __future__ import annotations

from collections.abc import Mapping

import httpx

from voice_speech.adapters.providers.bolna_stt import BolnaSttProvider
from voice_speech.adapters.providers.bolna_tts import BolnaTtsProvider
from voice_speech.adapters.providers.fake_stt import FakeSttProvider
from voice_speech.adapters.providers.fake_tts import FakeTtsProvider
from voice_speech.adapters.providers.local_stt import LocalSttProvider
from voice_speech.adapters.providers.local_tts import LocalTtsProvider
from voice_speech.adapters.providers.navana_stt import NavanaSttProvider
from voice_speech.adapters.providers.navana_tts import NavanaTtsProvider
from voice_speech.domain.errors import UnknownProviderError
from voice_speech.ports.providers import SttProvider, TtsProvider
from voice_speech.settings import VoiceSpeechSettings


class ProviderRegistry:
    """Registers and resolves STT/TTS provider adapters by provider_id."""

    def __init__(
        self,
        stt_providers: Mapping[str, SttProvider] | None = None,
        tts_providers: Mapping[str, TtsProvider] | None = None,
    ) -> None:
        self._stt_providers: dict[str, SttProvider] = dict(stt_providers or {})
        self._tts_providers: dict[str, TtsProvider] = dict(tts_providers or {})

    @classmethod
    def from_settings(
        cls,
        settings: VoiceSpeechSettings,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> ProviderRegistry:
        """Build default registry with real or fake adapters per settings."""
        navana: SttProvider = (
            FakeSttProvider("navana_stt")
            if settings.navana_mode == "fake"
            else NavanaSttProvider(
                base_url=settings.navana_stt_base_url,
                api_key=settings.navana_api_key,
                model=settings.navana_stt_model,
                client=client,
            )
        )
        bolna: SttProvider = (
            FakeSttProvider("bolna_stt")
            if settings.bolna_mode == "fake"
            else BolnaSttProvider(
                base_url=settings.bolna_base_url,
                api_key=settings.bolna_api_key,
                client=client,
            )
        )
        local: SttProvider = (
            FakeSttProvider("local_stt")
            if settings.local_voice_mode == "fake"
            else LocalSttProvider(
                base_url=settings.local_voice_base_url,
                client=client,
            )
        )
        navana_tts: TtsProvider = (
            FakeTtsProvider("navana_tts")
            if settings.navana_mode == "fake"
            else NavanaTtsProvider(
                base_url=settings.navana_tts_base_url,
                api_key=settings.navana_api_key,
                client=client,
            )
        )
        bolna_tts: TtsProvider = (
            FakeTtsProvider("bolna_tts")
            if settings.bolna_mode == "fake"
            else BolnaTtsProvider(
                base_url=settings.bolna_base_url,
                api_key=settings.bolna_api_key,
                client=client,
            )
        )
        local_tts: TtsProvider = (
            FakeTtsProvider("local_tts")
            if settings.local_voice_mode == "fake"
            else LocalTtsProvider(
                base_url=settings.local_voice_base_url,
                client=client,
            )
        )
        return cls(
            stt_providers={
                navana.provider_id: navana,
                bolna.provider_id: bolna,
                local.provider_id: local,
            },
            tts_providers={
                navana_tts.provider_id: navana_tts,
                bolna_tts.provider_id: bolna_tts,
                local_tts.provider_id: local_tts,
            },
        )

    def register_stt(self, provider: SttProvider) -> None:
        self._stt_providers[provider.provider_id] = provider

    def get_stt(self, provider_id: str) -> SttProvider:
        provider = self._stt_providers.get(provider_id)
        if provider is None:
            raise UnknownProviderError(provider_id)
        return provider

    def list_stt_ids(self) -> list[str]:
        return list(self._stt_providers.keys())

    def register_tts(self, provider: TtsProvider) -> None:
        self._tts_providers[provider.provider_id] = provider

    def get_tts(self, provider_id: str) -> TtsProvider:
        provider = self._tts_providers.get(provider_id)
        if provider is None:
            raise UnknownProviderError(provider_id)
        return provider

    def list_tts_ids(self) -> list[str]:
        return list(self._tts_providers.keys())
