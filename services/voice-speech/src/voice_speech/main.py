"""FastAPI application factory for voice-speech."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from shared.errors import make_validation_error_handler, register_exception_handlers
from shared.logging import configure_logging

from voice_speech.api.health_router import health_router
from voice_speech.api.router import router
from voice_speech.bootstrap import (
    VoiceSpeechContainer,
    build_container,
    build_use_cases,
    seed_startup_defaults,
)
from voice_speech.domain.state_machine import VoiceStatus
from voice_speech.settings import VoiceSpeechSettings


def create_app(
    container: VoiceSpeechContainer | None = None,
    *,
    settings: VoiceSpeechSettings | None = None,
) -> FastAPI:
    """Create the voice-speech FastAPI application."""
    owns_container = container is None
    resolved_container = (
        container if container is not None else build_container(settings)
    )
    use_cases = build_use_cases(resolved_container)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        configure_logging(resolved_container.settings.service_name)
        await seed_startup_defaults(resolved_container)
        try:
            yield
        finally:
            if owns_container and resolved_container.close_callback is not None:
                await resolved_container.close_callback()

    app = FastAPI(
        title="Voice & Speech Service",
        version="1.0.0",
        lifespan=lifespan,
    )

    register_exception_handlers(app)
    app.add_exception_handler(
        RequestValidationError,
        make_validation_error_handler(VoiceStatus.INVALID_INPUT),
    )

    app.state.container = resolved_container
    app.state.transcribe_voice_use_case = use_cases.transcribe_voice
    app.state.generate_voice_use_case = use_cases.generate_voice

    app.include_router(health_router)
    app.include_router(router)
    return app
