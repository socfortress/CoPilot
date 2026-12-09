"""Writing CSV that a spreadsheet opens safely."""

from typing import Any


def csv_cell(value: Any) -> str:
    """A cell that a spreadsheet will never run as a formula: hosts name their own packages."""
    text = "" if value is None else str(value)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text
