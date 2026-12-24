"""Unit tests for HttpxSourceFetcher with httpx.MockTransport (1.1a#6)."""

from __future__ import annotations

import httpx
import pytest
from media_storage.adapters.providers.httpx_source_fetcher import HttpxSourceFetcher
from media_storage.domain.errors import InvalidFileError, SourceDownloadFailedError


async def _drain(chunks: object) -> bytes:
    buf = bytearray()
    async for part in chunks:  # type: ignore[attr-defined]
        buf.extend(part)
    return bytes(buf)


async def test_1_1a_6_httpx_source_fetcher_retries_errors_redirects_and_ssrf() -> None:
    """1.1a#6: Retries 503/TransportError, 410 no-retry, timeout, redirects, SSRF."""
    # (a) Fails twice with 503 then succeeds 200 on attempt 3
    attempts_503 = 0

    def handler_503(request: httpx.Request) -> httpx.Response:
        nonlocal attempts_503
        attempts_503 += 1
        if attempts_503 < 3:
            return httpx.Response(503, text="Service Unavailable")
        return httpx.Response(
            200,
            headers={"Content-Type": "audio/ogg"},
            content=b"OggS-audio-bytes",
        )

    fetcher_503 = HttpxSourceFetcher(
        transport=httpx.MockTransport(handler_503),
        allow_private_urls=True,
        retry_backoffs=(0.0, 0.0),
    )
    stream = await fetcher_503.fetch(
        "https://cdn.example.com/voice.ogg",
        auth_header="Bearer tok",
        timeout_seconds=5.0,
        max_retries=2,
    )
    assert attempts_503 == 3
    assert stream.content_type == "audio/ogg"
    assert await _drain(stream.chunks) == b"OggS-audio-bytes"

    # (b) Fails twice with TransportError then succeeds 200 on attempt 3
    attempts_net = 0

    def handler_net(request: httpx.Request) -> httpx.Response:
        nonlocal attempts_net
        attempts_net += 1
        if attempts_net < 3:
            raise httpx.ConnectError("transient network drop", request=request)
        return httpx.Response(200, content=b"OggS-recovered")

    fetcher_net = HttpxSourceFetcher(
        transport=httpx.MockTransport(handler_net),
        allow_private_urls=True,
        retry_backoffs=(0.0, 0.0),
    )
    stream_net = await fetcher_net.fetch(
        "https://cdn.example.com/voice2.ogg",
        auth_header=None,
        timeout_seconds=5.0,
        max_retries=2,
    )
    assert attempts_net == 3
    assert await _drain(stream_net.chunks) == b"OggS-recovered"

    # (c) 410 Gone performs 0 retries and raises SourceDownloadFailedError
    attempts_410 = 0

    def handler_410(request: httpx.Request) -> httpx.Response:
        nonlocal attempts_410
        attempts_410 += 1
        return httpx.Response(410, text="Gone")

    fetcher_410 = HttpxSourceFetcher(
        transport=httpx.MockTransport(handler_410),
        allow_private_urls=True,
        retry_backoffs=(0.0, 0.0),
    )
    with pytest.raises(SourceDownloadFailedError):
        await fetcher_410.fetch(
            "https://cdn.example.com/expired.ogg",
            auth_header=None,
            timeout_seconds=5.0,
            max_retries=2,
        )
    assert attempts_410 == 1

    # (d) Timeout raises SourceDownloadFailedError
    def handler_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    fetcher_timeout = HttpxSourceFetcher(
        transport=httpx.MockTransport(handler_timeout),
        allow_private_urls=True,
        retry_backoffs=(0.0, 0.0),
    )
    with pytest.raises(SourceDownloadFailedError):
        await fetcher_timeout.fetch(
            "https://cdn.example.com/slow.ogg",
            auth_header=None,
            timeout_seconds=0.5,
            max_retries=1,
        )

    # (e) >3 redirects raises SourceDownloadFailedError
    def handler_too_many_redirects(request: httpx.Request) -> httpx.Response:
        hop = int(request.url.path.strip("/").split("-")[-1])
        return httpx.Response(
            302,
            headers={"Location": f"https://cdn.example.com/hop-{hop + 1}"},
        )

    fetcher_redir = HttpxSourceFetcher(
        transport=httpx.MockTransport(handler_too_many_redirects),
        allow_private_urls=True,
        max_redirects=3,
        retry_backoffs=(0.0, 0.0),
    )
    with pytest.raises(SourceDownloadFailedError):
        await fetcher_redir.fetch(
            "https://cdn.example.com/hop-0",
            auth_header=None,
            timeout_seconds=5.0,
            max_retries=0,
        )

    # (f) Redirect to private IP with allow_private_urls=False raises InvalidFileError
    def handler_ssrf_redirect(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            302,
            headers={"Location": "https://127.0.0.1/internal-secret"},
        )

    fetcher_ssrf = HttpxSourceFetcher(
        transport=httpx.MockTransport(handler_ssrf_redirect),
        allow_private_urls=False,
        max_redirects=3,
        retry_backoffs=(0.0, 0.0),
    )
    with pytest.raises(InvalidFileError):
        await fetcher_ssrf.fetch(
            "https://93.184.216.34/start.ogg",
            auth_header=None,
            timeout_seconds=5.0,
            max_retries=0,
        )
