"""Local Docker Volume implementation of StorageAdapter."""

from __future__ import annotations

import asyncio
import os
import secrets
import shutil
from collections.abc import AsyncIterator
from pathlib import Path

from shared.logging import get_logger

from media_storage.domain.entities import StorageHealthInfo
from media_storage.domain.errors import (
    InvalidFileError,
    StorageObjectMissingError,
    StorageUnavailableError,
)

_CHUNK_SIZE = 65_536


class LocalVolumeStorageAdapter:
    """Persists binary media atomically under a local directory root."""

    backend_name: str = "local_volume"

    def __init__(self, root_dir: Path | str) -> None:
        self._root_dir = Path(root_dir)
        self._logger = get_logger("media_storage.local_volume")

    def _resolve_key_path(self, storage_key: str) -> Path:
        if not storage_key or storage_key.startswith("/") or "\\" in storage_key:
            raise InvalidFileError("Invalid storage_key path")
        root_resolved = self._root_dir.resolve()
        candidate = (root_resolved / storage_key).resolve()
        try:
            candidate.relative_to(root_resolved)
        except ValueError as exc:
            raise InvalidFileError("storage_key escapes storage root") from exc
        if candidate == root_resolved:
            raise InvalidFileError("storage_key cannot resolve to storage root")
        return candidate

    async def put_stream(
        self,
        storage_key: str,
        chunks: AsyncIterator[bytes],
    ) -> int:
        final_path = self._resolve_key_path(storage_key)
        tmp_dir = self._root_dir / ".tmp"
        tmp_name = f"{final_path.stem}.{secrets.token_hex(8)}.tmp"
        tmp_path = tmp_dir / tmp_name

        try:
            await asyncio.to_thread(tmp_dir.mkdir, parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageUnavailableError(
                f"Failed to prepare temp directory: {exc}"
            ) from exc

        total_bytes = 0
        try:
            handle = await asyncio.to_thread(tmp_path.open, "wb")
            try:
                async for chunk in chunks:
                    if not chunk:
                        continue
                    try:
                        await asyncio.to_thread(handle.write, chunk)
                    except OSError as exc:
                        raise StorageUnavailableError(
                            f"Failed writing media chunk: {exc}"
                        ) from exc
                    total_bytes += len(chunk)

                if total_bytes == 0:
                    raise InvalidFileError("Empty media file is not permitted")

                def _flush_and_sync() -> None:
                    handle.flush()
                    os.fsync(handle.fileno())

                try:
                    await asyncio.to_thread(_flush_and_sync)
                except OSError as exc:
                    raise StorageUnavailableError(
                        f"Failed syncing media file to disk: {exc}"
                    ) from exc
            finally:
                await asyncio.to_thread(handle.close)

            def _move_into_place() -> None:
                final_path.parent.mkdir(parents=True, exist_ok=True)
                os.replace(tmp_path, final_path)

            try:
                await asyncio.to_thread(_move_into_place)
            except OSError as exc:
                raise StorageUnavailableError(
                    f"Failed moving media file into place: {exc}"
                ) from exc
        except BaseException:
            await asyncio.to_thread(tmp_path.unlink, missing_ok=True)
            raise

        return total_bytes

    async def open_stream(self, storage_key: str) -> AsyncIterator[bytes]:
        final_path = self._resolve_key_path(storage_key)
        if not await asyncio.to_thread(final_path.is_file):
            raise StorageObjectMissingError(storage_key)

        try:
            handle = await asyncio.to_thread(final_path.open, "rb")
        except OSError as exc:
            raise StorageUnavailableError(f"Failed opening media file: {exc}") from exc

        try:
            while True:
                try:
                    chunk = await asyncio.to_thread(handle.read, _CHUNK_SIZE)
                except OSError as exc:
                    raise StorageUnavailableError(
                        f"Failed reading media file: {exc}"
                    ) from exc
                if not chunk:
                    break
                yield chunk
        finally:
            await asyncio.to_thread(handle.close)

    async def delete(self, storage_key: str) -> None:
        final_path = self._resolve_key_path(storage_key)
        try:
            await asyncio.to_thread(final_path.unlink, missing_ok=True)
        except OSError as exc:
            raise StorageUnavailableError(f"Failed deleting media file: {exc}") from exc

    async def check_health(self) -> StorageHealthInfo:
        def _probe() -> StorageHealthInfo:
            self._root_dir.mkdir(parents=True, exist_ok=True)
            writable = os.access(self._root_dir, os.W_OK)
            usage = shutil.disk_usage(self._root_dir)
            used_pct = (usage.used / usage.total * 100.0) if usage.total > 0 else 0.0
            return StorageHealthInfo(
                available=writable,
                total_bytes=usage.total,
                used_bytes=usage.used,
                free_bytes=usage.free,
                used_pct=round(used_pct, 2),
            )

        try:
            return await asyncio.to_thread(_probe)
        except OSError as exc:
            self._logger.warning(
                "local_storage_health_check_failed",
                root_dir=str(self._root_dir),
                error_type=type(exc).__name__,
            )
            return StorageHealthInfo(
                available=False,
                total_bytes=0,
                used_bytes=0,
                free_bytes=0,
                used_pct=100.0,
            )
