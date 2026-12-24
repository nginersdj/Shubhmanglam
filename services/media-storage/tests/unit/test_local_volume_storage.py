"""Unit tests for LocalVolumeStorageAdapter (1.1a#5)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from media_storage.adapters.providers.local_volume_storage import (
    LocalVolumeStorageAdapter,
)
from media_storage.domain.errors import InvalidFileError


async def _chunks(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


async def _failing_chunks() -> AsyncIterator[bytes]:
    yield b"partial-data"
    raise RuntimeError("simulated mid-stream failure")


async def test_1_1a_5_local_volume_storage_atomic_write_delete_health_and_traversal(
    tmp_path: Path,
) -> None:
    """1.1a#5: Atomic put_stream, cleanup, idempotent delete, health, traversal."""
    adapter = LocalVolumeStorageAdapter(tmp_path)
    key = "chart_images/2026/12/24/med_019test.bin"
    payload = b"\x89PNG\r\n\x1a\n" + b"payload-bytes"

    # Valid atomic write
    written = await adapter.put_stream(key, _chunks(payload[:8], payload[8:]))
    assert written == len(payload)
    final_path = tmp_path / key
    assert final_path.is_file()
    tmp_dir = tmp_path / ".tmp"
    assert not tmp_dir.exists() or list(tmp_dir.iterdir()) == []

    # Stream read returns identical bytes
    read_back = bytearray()
    async for chunk in adapter.open_stream(key):
        read_back.extend(chunk)
    assert bytes(read_back) == payload

    # Failing mid-stream leaves neither final nor .tmp file
    bad_key = "chart_images/2026/12/24/med_019failed.bin"
    with pytest.raises(RuntimeError, match="simulated mid-stream failure"):
        await adapter.put_stream(bad_key, _failing_chunks())
    assert not (tmp_path / bad_key).exists()
    assert not tmp_dir.exists() or list(tmp_dir.iterdir()) == []

    # Idempotent delete (twice)
    await adapter.delete(key)
    assert not final_path.exists()
    await adapter.delete(key)  # Second delete succeeds without error

    # Path traversal rejected
    with pytest.raises(InvalidFileError):
        await adapter.put_stream("../escape.bin", _chunks(b"evil"))
    assert not (tmp_path.parent / "escape.bin").exists()

    # Health check returns disk capacity stats
    health = await adapter.check_health()
    assert health.available is True
    assert health.total_bytes > 0
    assert health.used_bytes >= 0
    assert health.free_bytes >= 0
    assert 0.0 <= health.used_pct <= 100.0
