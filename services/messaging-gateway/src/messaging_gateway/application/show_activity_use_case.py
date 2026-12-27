"""ShowActivityUseCase — best-effort read receipt + typing indicator."""

from __future__ import annotations

from collections.abc import Callable

from messaging_gateway.domain.rules import normalize_channel_user_id
from messaging_gateway.ports.providers import ChannelAdapter
from messaging_gateway.ports.repositories import GatewayUnitOfWork


class ShowActivityUseCase:
    """Marks the latest inbound message as read and shows typing indicator."""

    def __init__(
        self,
        uow_factory: Callable[[], GatewayUnitOfWork],
        channel_adapter: ChannelAdapter,
    ) -> None:
        self._uow_factory = uow_factory
        self._channel_adapter = channel_adapter

    async def execute(self, *, channel: str, channel_user_id: str) -> dict[str, bool]:
        normalized_user_id = normalize_channel_user_id(channel, channel_user_id)
        async with self._uow_factory() as uow:
            session = await uow.sessions.get(channel, normalized_user_id)
            await uow.commit()

        if session is None or not session.last_inbound_provider_msg_id:
            return {"sent": False}

        await self._channel_adapter.mark_read_and_typing(
            normalized_user_id, session.last_inbound_provider_msg_id
        )
        return {"sent": True}
