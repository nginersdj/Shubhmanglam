"""Pure domain rules for self-contained voice script & text chunk splitting."""

from __future__ import annotations

_BOUNDARY_DELIMITERS: tuple[str, ...] = ("\n\n", "\n", "। ", ". ", "! ", "? ", " ")


def _find_split_index(segment: str, max_chars: int) -> int:
    """Find the best boundary index <= max_chars without dropping content."""
    window = segment[:max_chars]
    for delim in _BOUNDARY_DELIMITERS:
        idx = window.rfind(delim)
        if idx > 0:
            return idx + len(delim)
    return max_chars


def _split_by_limit(text: str, *, max_chars: int) -> list[str]:
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    parts: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= max_chars:
            parts.append(remaining)
            break
        split_at = _find_split_index(remaining, max_chars)
        chunk = remaining[:split_at]
        tail = remaining[split_at:]
        if chunk.strip():
            # Strip only trailing whitespace on natural breaks to keep segments clean,
            # except when doing a hard mid-word cut where exact concatenation matters.
            if split_at < max_chars or remaining[split_at - 1].isspace():
                parts.append(chunk.rstrip())
                remaining = tail.lstrip()
            else:
                parts.append(chunk)
                remaining = tail
        else:
            parts.append(remaining[:max_chars])
            remaining = remaining[max_chars:]
    return parts


def split_voice_script(text: str, *, max_chars: int = 4000) -> list[str]:
    """Split a voice reading script into self-contained segments <= max_chars."""
    return _split_by_limit(text, max_chars=max_chars)


def split_text_chunks(text: str, *, max_chars: int = 4096) -> list[str]:
    """Split a text message into ordered chunks <= max_chars."""
    return _split_by_limit(text, max_chars=max_chars)
