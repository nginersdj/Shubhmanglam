"""Async httpx implementation of SourceFetcher."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import time
from collections.abc import AsyncIterator
from urllib.parse import urljoin, urlsplit

import httpx

from media_storage.domain.errors import SourceDownloadFailedError
from media_storage.domain.rules import validate_source_url
from media_storage.ports.providers import FetchedSourceStream

_RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({502, 503, 504})
_REDIRECT_STATUS_CODES: frozenset[int] = frozenset({301, 302, 303, 307, 308})
_CHUNK_SIZE = 65_536


def _is_ip_literal(hostname: str) -> bool:
    try:
        ipaddress.ip_address(hostname)
        return True
    except ValueError:
        return False


class HttpxSourceFetcher:
    """Downloads external temporary source URLs with SSRF guard and retries."""

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        allow_private_urls: bool = False,
        max_redirects: int = 3,
        retry_backoffs: tuple[float, ...] = (0.5, 1.5),
    ) -> None:
        self._transport = transport
        self._allow_private_urls = allow_private_urls
        self._max_redirects = max_redirects
        self._retry_backoffs = retry_backoffs

    async def _validate_target_url(self, url: str) -> None:
        validate_source_url(url, allow_private_urls=self._allow_private_urls)
        if self._allow_private_urls or self._transport is not None:
            return
        hostname = urlsplit(url).hostname
        if hostname is None or _is_ip_literal(hostname):
            return
        try:
            addr_info = await asyncio.to_thread(socket.getaddrinfo, hostname, None)
        except OSError as exc:
            raise SourceDownloadFailedError(
                f"Failed to resolve source host: {hostname}"
            ) from exc
        resolved_ips = [str(info[4][0]) for info in addr_info]
        validate_source_url(
            url,
            allow_private_urls=False,
            resolved_ips=resolved_ips,
        )

    async def _open_with_redirects(
        self,
        client: httpx.AsyncClient,
        start_url: str,
        auth_header: str | None,
        deadline: float,
    ) -> httpx.Response:
        current_url = start_url
        start_origin = (urlsplit(start_url).scheme, urlsplit(start_url).netloc)

        for hop in range(self._max_redirects + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SourceDownloadFailedError("Source download timed out")

            headers: dict[str, str] = {}
            current_origin = (
                urlsplit(current_url).scheme,
                urlsplit(current_url).netloc,
            )
            if auth_header is not None and current_origin == start_origin:
                headers["Authorization"] = auth_header

            request = client.build_request(
                "GET",
                current_url,
                headers=headers,
                timeout=httpx.Timeout(
                    connect=min(10.0, remaining),
                    read=min(20.0, remaining),
                    write=min(10.0, remaining),
                    pool=min(10.0, remaining),
                ),
            )
            response = await client.send(request, stream=True, follow_redirects=False)

            if response.status_code in _REDIRECT_STATUS_CODES:
                location = response.headers.get("location")
                await response.aclose()
                if not location:
                    raise SourceDownloadFailedError(
                        f"Redirect response {response.status_code} missing Location"
                    )
                if hop >= self._max_redirects:
                    raise SourceDownloadFailedError(
                        f"Exceeded maximum redirects ({self._max_redirects})"
                    )
                next_url = urljoin(current_url, location)
                await self._validate_target_url(next_url)
                current_url = next_url
                continue

            return response

        raise SourceDownloadFailedError(
            f"Exceeded maximum redirects ({self._max_redirects})"
        )

    async def fetch(
        self,
        source_url: str,
        auth_header: str | None,
        timeout_seconds: float,
        max_retries: int,
    ) -> FetchedSourceStream:
        await self._validate_target_url(source_url)
        deadline = time.monotonic() + timeout_seconds

        for attempt in range(max_retries + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SourceDownloadFailedError("Source download timed out")

            client = httpx.AsyncClient(
                transport=self._transport,
                follow_redirects=False,
            )
            try:
                response = await self._open_with_redirects(
                    client,
                    source_url,
                    auth_header,
                    deadline,
                )
            except httpx.TransportError as exc:
                await client.aclose()
                if attempt < max_retries:
                    await self._sleep_backoff(attempt, deadline)
                    continue
                raise SourceDownloadFailedError(
                    f"Source download failed: {type(exc).__name__}"
                ) from exc
            except BaseException:
                await client.aclose()
                raise

            if 200 <= response.status_code < 300:
                content_type = response.headers.get("content-type")

                async def _stream_chunks(
                    resp: httpx.Response = response,
                    cli: httpx.AsyncClient = client,
                    stream_deadline: float = deadline,
                ) -> AsyncIterator[bytes]:
                    try:
                        remaining_budget = stream_deadline - time.monotonic()
                        if remaining_budget <= 0:
                            raise SourceDownloadFailedError("Source download timed out")
                        async with asyncio.timeout(remaining_budget):
                            async for chunk in resp.aiter_bytes(chunk_size=_CHUNK_SIZE):
                                if chunk:
                                    yield chunk
                    except TimeoutError as exc:
                        raise SourceDownloadFailedError(
                            "Source download timed out"
                        ) from exc
                    except httpx.TransportError as exc:
                        raise SourceDownloadFailedError(
                            f"Source stream interrupted: {type(exc).__name__}"
                        ) from exc
                    finally:
                        await resp.aclose()
                        await cli.aclose()

                return FetchedSourceStream(
                    content_type=content_type,
                    chunks=_stream_chunks(),
                )

            status_code = response.status_code
            await response.aclose()
            await client.aclose()

            if status_code in _RETRYABLE_STATUS_CODES and attempt < max_retries:
                await self._sleep_backoff(attempt, deadline)
                continue

            raise SourceDownloadFailedError(
                f"External source returned HTTP {status_code}"
            )

        raise SourceDownloadFailedError("Source download failed after retries")

    async def _sleep_backoff(self, attempt: int, deadline: float) -> None:
        if not self._retry_backoffs:
            return
        backoff = self._retry_backoffs[min(attempt, len(self._retry_backoffs) - 1)]
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise SourceDownloadFailedError("Source download timed out")
        delay = min(backoff, remaining)
        if delay > 0:
            await asyncio.sleep(delay)
