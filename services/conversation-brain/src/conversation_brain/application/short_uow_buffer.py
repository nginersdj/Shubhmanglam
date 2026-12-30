"""Detached unit-of-work buffer for keeping DB sessions closed across slow calls."""

from __future__ import annotations

from collections.abc import Callable

from conversation_brain.domain.entities import (
    BirthProfile,
    ChatMessage,
    CompactedSummary,
    UserLongTermMemory,
)
from conversation_brain.ports.repositories import BrainUnitOfWork


class _ShortUoWProfilesFacade:
    """Buffers profile writes and performs brief read-only fetches outside locks."""

    def __init__(self, buffer: ShortUoWBuffer) -> None:
        self._buffer = buffer

    async def get_by_id(self, profile_id: str) -> BirthProfile | None:
        if profile_id in self._buffer.profiles_cache:
            return self._buffer.profiles_cache[profile_id]
        async with self._buffer.uow_factory() as read_uow:
            prof = await read_uow.profiles.get_by_id(profile_id)
        if prof is not None:
            self._buffer.profiles_cache[profile_id] = prof
        return prof

    async def list_for_user(self, user_id: str) -> list[BirthProfile]:
        async with self._buffer.uow_factory() as read_uow:
            rows = await read_uow.profiles.list_for_user(user_id)
        merged: dict[str, BirthProfile] = {p.profile_id: p for p in rows}
        for p in self._buffer.profiles_cache.values():
            if p.user_id == user_id:
                merged[p.profile_id] = p
        for p in merged.values():
            self._buffer.profiles_cache[p.profile_id] = p
        return list(merged.values())

    async def get_self_profile(self, user_id: str) -> BirthProfile | None:
        for prof in self._buffer.profiles_cache.values():
            if prof.user_id == user_id and prof.relationship == "self":
                return prof
        async with self._buffer.uow_factory() as read_uow:
            found = await read_uow.profiles.get_self_profile(user_id)
        if found is not None:
            self._buffer.profiles_cache[found.profile_id] = found
        return found

    async def create(self, profile: BirthProfile) -> BirthProfile:
        self._buffer.profiles_cache[profile.profile_id] = profile
        self._buffer.pending_profile_saves.pop(profile.profile_id, None)
        self._buffer.pending_profile_creates[profile.profile_id] = profile
        return profile

    async def save(self, profile: BirthProfile) -> BirthProfile:
        self._buffer.profiles_cache[profile.profile_id] = profile
        if profile.profile_id in self._buffer.pending_profile_creates:
            self._buffer.pending_profile_creates[profile.profile_id] = profile
        else:
            self._buffer.pending_profile_saves[profile.profile_id] = profile
        return profile


class _ShortUoWMemoriesFacade:
    """Buffers long-term memory writes and serves cached snapshot reads."""

    def __init__(self, buffer: ShortUoWBuffer) -> None:
        self._buffer = buffer

    async def get(self, user_id: str) -> UserLongTermMemory | None:
        if user_id == self._buffer.user_id and self._buffer.memory_loaded:
            return self._buffer.memory_cache
        async with self._buffer.uow_factory() as read_uow:
            mem = await read_uow.memories.get(user_id)
        if user_id == self._buffer.user_id:
            self._buffer.memory_cache = mem
            self._buffer.memory_loaded = True
        return mem

    async def create(self, memory: UserLongTermMemory) -> UserLongTermMemory:
        if memory.user_id == self._buffer.user_id:
            self._buffer.memory_cache = memory
            self._buffer.memory_loaded = True
        self._buffer.pending_memory_create = memory
        self._buffer.pending_memory_save = None
        return memory

    async def save(self, memory: UserLongTermMemory) -> UserLongTermMemory:
        if memory.user_id == self._buffer.user_id:
            self._buffer.memory_cache = memory
            self._buffer.memory_loaded = True
        if self._buffer.pending_memory_create is not None:
            self._buffer.pending_memory_create = memory
        else:
            self._buffer.pending_memory_save = memory
        return memory


class _ShortUoWSummariesFacade:
    """Buffers compacted summary writes and lazily loads user summaries."""

    def __init__(self, buffer: ShortUoWBuffer) -> None:
        self._buffer = buffer

    async def list_for_user(self, user_id: str) -> list[CompactedSummary]:
        if user_id == self._buffer.user_id and self._buffer.summaries_loaded:
            return list(self._buffer.summaries_cache)
        async with self._buffer.uow_factory() as read_uow:
            rows = await read_uow.compacted_summaries.list_for_user(user_id)
        if user_id == self._buffer.user_id:
            self._buffer.summaries_cache = list(rows)
            self._buffer.summaries_loaded = True
        return list(rows)

    async def create(self, summary: CompactedSummary) -> CompactedSummary:
        if summary.user_id == self._buffer.user_id and self._buffer.summaries_loaded:
            self._buffer.summaries_cache.append(summary)
        self._buffer.pending_summaries.append(summary)
        return summary


class _ShortUoWChatMessagesFacade:
    """Buffers chat message writes/compaction marks and serves snapshot reads."""

    def __init__(self, buffer: ShortUoWBuffer) -> None:
        self._buffer = buffer

    async def list_for_user(self, user_id: str) -> list[ChatMessage]:
        if user_id == self._buffer.user_id and self._buffer.history_loaded:
            return list(self._buffer.history_cache)
        async with self._buffer.uow_factory() as read_uow:
            rows = await read_uow.chat_messages.list_for_user(user_id)
        if user_id == self._buffer.user_id:
            self._buffer.history_cache = list(rows)
            self._buffer.history_loaded = True
        return list(rows)

    async def list_uncompacted_for_user(self, user_id: str) -> list[ChatMessage]:
        if user_id == self._buffer.user_id and self._buffer.uncompacted_loaded:
            return list(self._buffer.uncompacted_cache)
        async with self._buffer.uow_factory() as read_uow:
            rows = await read_uow.chat_messages.list_uncompacted_for_user(user_id)
        if user_id == self._buffer.user_id:
            self._buffer.uncompacted_cache = list(rows)
            self._buffer.uncompacted_loaded = True
        return list(rows)

    async def create(self, message: ChatMessage) -> ChatMessage:
        self._buffer.pending_messages.append(message)
        if message.user_id == self._buffer.user_id:
            if self._buffer.history_loaded:
                self._buffer.history_cache.append(message)
            if self._buffer.uncompacted_loaded and not message.is_compacted:
                self._buffer.uncompacted_cache.append(message)
        return message

    async def mark_compacted(self, message_ids: list[str]) -> int:
        if not message_ids:
            return 0
        self._buffer.pending_compacted_ids.extend(message_ids)
        id_set = set(message_ids)
        if self._buffer.uncompacted_loaded:
            self._buffer.uncompacted_cache = [
                m for m in self._buffer.uncompacted_cache if m.id not in id_set
            ]
        return len(message_ids)


class ShortUoWBuffer:
    """Implements TurnWorkRepos so no DB session/lock stays open across slow calls."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], BrainUnitOfWork],
        user_id: str,
        active_profile: BirthProfile | None,
        memory: UserLongTermMemory | None,
        uncompacted: list[ChatMessage],
        summaries: list[CompactedSummary] | None = None,
        history: list[ChatMessage] | None = None,
    ) -> None:
        self.uow_factory = uow_factory
        self.user_id = user_id
        self.profiles_cache: dict[str, BirthProfile] = (
            {active_profile.profile_id: active_profile}
            if active_profile is not None
            else {}
        )
        self.memory_cache = memory
        self.memory_loaded = True
        self.summaries_cache = list(summaries) if summaries is not None else []
        self.summaries_loaded = summaries is not None
        self.history_cache = list(history) if history is not None else []
        self.history_loaded = history is not None
        self.uncompacted_cache = list(uncompacted)
        self.uncompacted_loaded = True

        self.pending_profile_creates: dict[str, BirthProfile] = {}
        self.pending_profile_saves: dict[str, BirthProfile] = {}
        self.pending_memory_create: UserLongTermMemory | None = None
        self.pending_memory_save: UserLongTermMemory | None = None
        self.pending_summaries: list[CompactedSummary] = []
        self.pending_messages: list[ChatMessage] = []
        self.pending_compacted_ids: list[str] = []

        self.profiles = _ShortUoWProfilesFacade(self)
        self.memories = _ShortUoWMemoriesFacade(self)
        self.compacted_summaries = _ShortUoWSummariesFacade(self)
        self.chat_messages = _ShortUoWChatMessagesFacade(self)

    async def flush(self, write_uow: BrainUnitOfWork) -> None:
        for profile in self.pending_profile_creates.values():
            await write_uow.profiles.create(profile)
        for profile in self.pending_profile_saves.values():
            await write_uow.profiles.save(profile)
        if self.pending_memory_create is not None:
            await write_uow.memories.create(self.pending_memory_create)
        elif self.pending_memory_save is not None:
            await write_uow.memories.save(self.pending_memory_save)
        for summary in self.pending_summaries:
            await write_uow.compacted_summaries.create(summary)
        for message in self.pending_messages:
            await write_uow.chat_messages.create(message)
        if self.pending_compacted_ids:
            await write_uow.chat_messages.mark_compacted(self.pending_compacted_ids)
