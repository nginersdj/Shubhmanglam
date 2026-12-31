"""Centralized WhatsApp interactive button builders backed by domain/copy/catalog."""

from __future__ import annotations

from typing import Any

from conversation_brain.domain.copy.catalog import (
    MessageKey,
    render_buttons,
    render_reply,
)


def consent_buttons(lang: str = "hinglish") -> list[dict[str, str]]:
    """Return Hinglish-first consent prompt interactive buttons from JSON metadata."""
    return render_buttons(MessageKey.GATES_CONSENT_PROMPT, lang)


def wrap_interactive_buttons(
    body_text: str,
    buttons: list[dict[str, str]],
) -> dict[str, Any]:
    """Wrap buttons into an InteractiveButtonsPayload for messaging-gateway."""
    return {
        "subtype": "buttons",
        "body_text": body_text,
        "buttons": buttons,
    }


def precautionary_button_items(lang: str = "hinglish") -> list[dict[str, str]]:
    """Return Confirm/Cancel interactive buttons for precautionary prompts."""
    return [
        {
            "id": "precautionary_confirm",
            "title": render_reply(MessageKey.GATES_BUTTON_CONFIRM, lang).text,
        },
        {
            "id": "precautionary_cancel",
            "title": render_reply(MessageKey.GATES_BUTTON_CANCEL, lang).text,
        },
    ]


def birth_readback_buttons(lang: str = "hinglish") -> list[dict[str, str]]:
    """Return Confirm/Fix interactive buttons for birth-profile read-back."""
    return [
        {
            "id": "birth_confirm",
            "title": render_reply(MessageKey.GATES_BUTTON_CONFIRM, lang).text,
        },
        {
            "id": "birth_fix",
            "title": render_reply(MessageKey.GATES_BUTTON_FIX, lang).text,
        },
    ]


def language_switch_buttons(
    target_lang: str,
    lang: str = "hinglish",
) -> list[dict[str, str]]:
    """Return interactive language-switch buttons targeting English or Hindi."""
    target_key = (
        MessageKey.GATES_BUTTON_LANG_ENGLISH
        if target_lang == "english"
        else MessageKey.GATES_BUTTON_LANG_HINDI
    )
    return [
        {
            "id": f"lang_switch_{target_lang}",
            "title": render_reply(target_key, lang).text,
        },
        {
            "id": "lang_switch_hinglish",
            "title": render_reply(MessageKey.GATES_BUTTON_LANG_HINGLISH, lang).text,
        },
    ]
