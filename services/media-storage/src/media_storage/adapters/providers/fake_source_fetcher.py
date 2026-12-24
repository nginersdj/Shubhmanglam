"""Deterministic fake SourceFetcher for unit and contract tests."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass

from media_storage.domain.errors import SourceDownloadFailedError
from media_storage.ports.providers import FetchedSourceStream


@dataclass(frozen=True)
class FakeSourceResponse:
    """Programmed response or error for a URL."""

    body: bytes = b""
    content_type: str | None = None
    error: Exception | None = None
    required_auth_header: str | None = None


class FakeSourceFetcher:
    """In-memory SourceFetcher recording calls and returning programmed payloads."""

    def __init__(self) -> None:
        self.responses: dict[str, FakeSourceResponse] = {}
        self.calls: list[tuple[str, str | None, float, int]] = []

    def register(self, url: str, response: FakeSourceResponse) -> None:
        self.responses[url] = response

    async def fetch(
        self,
        source_url: str,
        auth_header: str | None,
        timeout_seconds: float,
        max_retries: int,
    ) -> FetchedSourceStream:
        self.calls.append((source_url, auth_header, timeout_seconds, max_retries))
        resp = self.responses.get(source_url)
        if resp is None:
            raise SourceDownloadFailedError(f"Unregistered fake URL: {source_url}")
        if resp.error is not None:
            raise resp.error
        if (
            resp.required_auth_header is not None
            and auth_header != resp.required_auth_header
        ):
            raise SourceDownloadFailedError("Upstream rejected authorization header")

        async def _chunks() -> AsyncIterator[bytes]:
            if resp.body:
                yield resp.body

        return FetchedSourceStream(content_type=resp.content_type, chunks=_chunks())
