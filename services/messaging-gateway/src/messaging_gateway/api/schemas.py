"""Pydantic request/response schemas for messaging-gateway API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AdminBlocklistRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    action: Literal["add", "remove"]
    channel_user_id: str = Field(min_length=1)
    reason: str | None = None


class AdminAllowlistRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    action: Literal["add", "remove"]
    channel_user_id: str = Field(min_length=1)
    is_tester: bool = False
    note: str | None = None
