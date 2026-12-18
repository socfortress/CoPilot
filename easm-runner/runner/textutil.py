"""Bounded, cleaned text from what the tools report.

Everything a scanned host sends (banners, page titles, certificate names, script output)
is untrusted. Control characters are removed here, newlines and tabs kept only where a
field is multi-line; other invisible characters (bidi overrides, zero-width) are kept,
because hiding them would also hide a spoofed name: showing them safely is the UI's job.
"""

from __future__ import annotations

import re
from typing import Any

# C0 controls except tab and newline, DEL, and the C1 controls.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
# The same, plus tab and newline: for one-line fields.
_CONTROL_LINE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
ELLIPSIS = "…"


def clean_text(value: Any, limit: int, *, multiline: bool = False) -> str:
    """`value` as text without control characters, cut to at most `limit` characters.

    A string, or a number, is kept; anything else becomes "". A one-line field has its
    tabs and newlines turned into spaces. A cut string ends with "…".
    """
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        value = str(value)
    if not isinstance(value, str):
        return ""
    if multiline:
        text = _CONTROL.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))
    else:
        text = _CONTROL_LINE.sub(" ", value).strip()
    if len(text) > limit:
        return text[: max(limit - 1, 0)] + ELLIPSIS
    return text


def text_or_none(value: Any, limit: int) -> str | None:
    text = clean_text(value, limit)
    return text or None


def text_list(value: Any, item_limit: int, max_items: int) -> list[str]:
    """The non-empty cleaned strings of a list, each cut to `item_limit`, at most `max_items`, in order, once each."""
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for item in value:
        text = clean_text(item, item_limit)
        if text and text not in result:
            result.append(text)
            if len(result) >= max_items:
                break
    return result


def int_or_none(value: Any, low: int = 0, high: int = 2**53) -> int | None:
    """`value` as a whole number between `low` and `high`, from an int or a string of digits."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,16}", value.strip()):
        value = int(value.strip())
    if isinstance(value, int) and low <= value <= high:
        return value
    return None


def bool_or_none(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None
