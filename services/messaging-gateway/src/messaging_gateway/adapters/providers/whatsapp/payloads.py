"""WhatsApp Cloud API outbound validation limits and JSON payload builders."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from messaging_gateway.domain.errors import InvalidGatewayInputError
from messaging_gateway.domain.messages import (
    InteractiveButtonsPayload,
    InteractiveCtaUrlPayload,
    InteractiveFlowFormPayload,
    InteractiveListPayload,
    InteractivePayload,
    SendMessageCommand,
)

WHATSAPP_WINDOW_HOURS = 24
WHATSAPP_MAX_TEXT_LENGTH = 4096
WHATSAPP_MAX_CAPTION_LENGTH = 1024
WHATSAPP_MAX_BUTTONS = 3
WHATSAPP_MAX_LIST_ITEMS = 10


def _validate_text_outbound(command: SendMessageCommand) -> None:
    if command.text is None or not command.text.strip():
        raise InvalidGatewayInputError("text must not be empty")
    if len(command.text) > WHATSAPP_MAX_TEXT_LENGTH:
        raise InvalidGatewayInputError(
            f"text must not exceed {WHATSAPP_MAX_TEXT_LENGTH} characters"
        )


def _validate_voice_outbound(command: SendMessageCommand) -> None:
    if not command.media_id or not command.media_id.strip():
        raise InvalidGatewayInputError("voice message requires media_id")
    if (
        command.fallback_text is not None
        and len(command.fallback_text) > WHATSAPP_MAX_TEXT_LENGTH
    ):
        raise InvalidGatewayInputError(
            f"fallback_text must not exceed {WHATSAPP_MAX_TEXT_LENGTH} characters"
        )


def _validate_image_outbound(command: SendMessageCommand) -> None:
    if not command.media_id or not command.media_id.strip():
        raise InvalidGatewayInputError("image message requires media_id")
    if (
        command.caption is not None
        and len(command.caption) > WHATSAPP_MAX_CAPTION_LENGTH
    ):
        raise InvalidGatewayInputError(
            f"caption must not exceed {WHATSAPP_MAX_CAPTION_LENGTH} characters"
        )


_OUTBOUND_VALIDATORS: dict[str, Callable[[SendMessageCommand], None]] = {
    "text": _validate_text_outbound,
    "voice": _validate_voice_outbound,
    "image": _validate_image_outbound,
}


def validate_whatsapp_outbound(command: SendMessageCommand) -> None:
    """Validate WhatsApp Cloud API outbound rules (raises 400 Invalid Input)."""
    msg_type = command.message_type
    validator = _OUTBOUND_VALIDATORS.get(msg_type)
    if validator is not None:
        validator(command)
        return
    if msg_type == "interactive":
        interactive = command.interactive
        if interactive is None:
            raise InvalidGatewayInputError(
                "interactive message requires interactive object"
            )
        _validate_interactive(interactive)
        return
    raise InvalidGatewayInputError(f"Unsupported message_type: {msg_type!r}")


def _validate_buttons_interactive(interactive: InteractiveButtonsPayload) -> None:
    if not (1 <= len(interactive.buttons) <= WHATSAPP_MAX_BUTTONS):
        raise InvalidGatewayInputError(
            f"buttons must contain between 1 and {WHATSAPP_MAX_BUTTONS} items"
        )
    for idx, btn in enumerate(interactive.buttons):
        if not btn.id.strip() or len(btn.id) > 256:
            raise InvalidGatewayInputError(f"buttons[{idx}].id must be 1..256 chars")
        if not btn.title.strip() or len(btn.title) > 20:
            raise InvalidGatewayInputError(f"buttons[{idx}].title must be 1..20 chars")


def _validate_list_interactive(interactive: InteractiveListPayload) -> None:
    if (
        not interactive.list_button_text.strip()
        or len(interactive.list_button_text) > 20
    ):
        raise InvalidGatewayInputError("list_button_text must be 1..20 chars")
    if not (1 <= len(interactive.list_items) <= WHATSAPP_MAX_LIST_ITEMS):
        raise InvalidGatewayInputError(
            f"list_items must contain between 1 and {WHATSAPP_MAX_LIST_ITEMS} items"
        )
    for idx, item in enumerate(interactive.list_items):
        if not item.id.strip() or len(item.id) > 200:
            raise InvalidGatewayInputError(f"list_items[{idx}].id must be 1..200 chars")
        if not item.title.strip() or len(item.title) > 24:
            raise InvalidGatewayInputError(
                f"list_items[{idx}].title must be 1..24 chars"
            )


def _validate_cta_url_interactive(interactive: InteractiveCtaUrlPayload) -> None:
    if (
        not interactive.cta_display_text.strip()
        or len(interactive.cta_display_text) > 20
    ):
        raise InvalidGatewayInputError("cta_display_text must be 1..20 chars")
    trimmed_url = interactive.cta_url.strip()
    if not trimmed_url.startswith("https://") or len(trimmed_url) <= len("https://"):
        raise InvalidGatewayInputError("cta_url must be a valid https:// URL")


def _validate_flow_form_interactive(interactive: InteractiveFlowFormPayload) -> None:
    if not interactive.flow_id.strip():
        raise InvalidGatewayInputError("flow_form requires non-empty flow_id")
    if not interactive.flow_cta.strip():
        raise InvalidGatewayInputError("flow_form requires non-empty flow_cta")


def _validate_interactive(interactive: InteractivePayload) -> None:
    if not interactive.body_text.strip():
        raise InvalidGatewayInputError("interactive body_text must not be empty")
    if isinstance(interactive, InteractiveButtonsPayload):
        _validate_buttons_interactive(interactive)
        return
    if isinstance(interactive, InteractiveListPayload):
        _validate_list_interactive(interactive)
        return
    if isinstance(interactive, InteractiveCtaUrlPayload):
        _validate_cta_url_interactive(interactive)
        return
    if isinstance(interactive, InteractiveFlowFormPayload):
        _validate_flow_form_interactive(interactive)
        return


def build_text_payload(channel_user_id: str, text: str) -> dict[str, Any]:
    return {
        "messaging_product": "whatsapp",
        "to": channel_user_id,
        "type": "text",
        "text": {"body": text},
    }


def build_voice_payload(channel_user_id: str, media_id: str) -> dict[str, Any]:
    return {
        "messaging_product": "whatsapp",
        "to": channel_user_id,
        "type": "audio",
        "audio": {"id": media_id},
    }


def build_image_payload(
    channel_user_id: str, media_id: str, caption: str | None
) -> dict[str, Any]:
    image_obj: dict[str, Any] = {"id": media_id}
    if caption:
        image_obj["caption"] = caption
    return {
        "messaging_product": "whatsapp",
        "to": channel_user_id,
        "type": "image",
        "image": image_obj,
    }


def _build_buttons_interactive(
    interactive: InteractiveButtonsPayload,
) -> dict[str, Any]:
    return {
        "type": "button",
        "body": {"text": interactive.body_text},
        "action": {
            "buttons": [
                {
                    "type": "reply",
                    "reply": {"id": b.id, "title": b.title},
                }
                for b in interactive.buttons
            ]
        },
    }


def _build_list_interactive(interactive: InteractiveListPayload) -> dict[str, Any]:
    return {
        "type": "list",
        "body": {"text": interactive.body_text},
        "action": {
            "button": interactive.list_button_text,
            "sections": [
                {
                    "rows": [
                        {
                            "id": item.id,
                            "title": item.title,
                            **(
                                {"description": item.description}
                                if item.description
                                else {}
                            ),
                        }
                        for item in interactive.list_items
                    ]
                }
            ],
        },
    }


def _build_cta_url_interactive(interactive: InteractiveCtaUrlPayload) -> dict[str, Any]:
    return {
        "type": "cta_url",
        "body": {"text": interactive.body_text},
        "action": {
            "name": "cta_url",
            "parameters": {
                "display_text": interactive.cta_display_text,
                "url": interactive.cta_url,
            },
        },
    }


def _build_flow_form_interactive(
    interactive: InteractiveFlowFormPayload,
) -> dict[str, Any]:
    flow_params: dict[str, Any] = {
        "flow_message_version": "3",
        "flow_id": interactive.flow_id,
        "flow_cta": interactive.flow_cta,
    }
    if interactive.flow_token is not None:
        flow_params["flow_token"] = interactive.flow_token
    if interactive.flow_screen is not None or interactive.flow_data is not None:
        flow_action_payload: dict[str, Any] = {}
        if interactive.flow_screen is not None:
            flow_action_payload["screen"] = interactive.flow_screen
        if interactive.flow_data is not None:
            flow_action_payload["data"] = interactive.flow_data
        flow_params["flow_action_payload"] = flow_action_payload
    return {
        "type": "flow",
        "body": {"text": interactive.body_text},
        "action": {
            "name": "flow",
            "parameters": flow_params,
        },
    }


def build_interactive_payload(
    channel_user_id: str, interactive: InteractivePayload
) -> dict[str, Any]:
    wa_interactive: dict[str, Any]
    if isinstance(interactive, InteractiveButtonsPayload):
        wa_interactive = _build_buttons_interactive(interactive)
    elif isinstance(interactive, InteractiveListPayload):
        wa_interactive = _build_list_interactive(interactive)
    elif isinstance(interactive, InteractiveCtaUrlPayload):
        wa_interactive = _build_cta_url_interactive(interactive)
    elif isinstance(interactive, InteractiveFlowFormPayload):
        wa_interactive = _build_flow_form_interactive(interactive)
    else:
        raise InvalidGatewayInputError(
            f"Unsupported interactive payload: {type(interactive).__name__}"
        )

    if interactive.header_text:
        wa_interactive["header"] = {"type": "text", "text": interactive.header_text}
    if interactive.footer_text:
        wa_interactive["footer"] = {"text": interactive.footer_text}

    return {
        "messaging_product": "whatsapp",
        "to": channel_user_id,
        "type": "interactive",
        "interactive": wa_interactive,
    }
