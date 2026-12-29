"""Channel-neutral outbound message, interactive payload, and media DTOs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from messaging_gateway.domain.entities import MediaSourceInfo


class InteractiveButtonItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)


class InteractiveButtonsPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    subtype: Literal["buttons"]
    body_text: str = Field(min_length=1)
    header_text: str | None = None
    footer_text: str | None = None
    buttons: list[InteractiveButtonItem] = Field(min_length=1)


class InteractiveListItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str | None = None


class InteractiveListPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    subtype: Literal["list"]
    body_text: str = Field(min_length=1)
    header_text: str | None = None
    footer_text: str | None = None
    list_button_text: str = Field(min_length=1)
    list_items: list[InteractiveListItem] = Field(min_length=1)


class InteractiveCtaUrlPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    subtype: Literal["cta_url"]
    body_text: str = Field(min_length=1)
    header_text: str | None = None
    footer_text: str | None = None
    cta_display_text: str = Field(min_length=1)
    cta_url: str = Field(min_length=1)


class InteractiveFlowFormPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    subtype: Literal["flow_form"]
    body_text: str = Field(min_length=1)
    header_text: str | None = None
    footer_text: str | None = None
    flow_id: str = Field(min_length=1)
    flow_cta: str = Field(min_length=1)
    flow_token: str | None = None
    flow_screen: str | None = None
    flow_data: dict[str, Any] | None = None


InteractivePayload = Annotated[
    InteractiveButtonsPayload
    | InteractiveListPayload
    | InteractiveCtaUrlPayload
    | InteractiveFlowFormPayload,
    Field(discriminator="subtype"),
]


class SendMessageCommand(BaseModel):
    model_config = ConfigDict(extra="ignore")
    channel: str = Field(min_length=1)
    channel_user_id: str
    message_type: Literal["text", "voice", "image", "interactive"]
    turn_id: str | None = None
    text: str | None = None
    media_id: str | None = None
    fallback_text: str | None = None
    caption: str | None = None
    interactive: InteractivePayload | None = None


@dataclass(slots=True)
class MediaResolveResult:
    ok: bool
    retryable: bool = False
    error_code: str | None = None
    source: MediaSourceInfo | None = None
