"""The run-history page cursor (RB-18): where the next page of ``GET /playbooks/runs`` starts.

Opaque to the client: unpadded base64url of compact JSON ``{"t": launch time, "i": run row id, "s": scope}``, the
launch time as naive UTC with microseconds. It carries no authority: the route re-applies the caller's scope and tenancy
on every page, and the cursor only moves the position within what the caller may already list. The scope it was issued
for is in it, so a cursor sent with another scope is refused like a malformed one. Pure, standard library only.
"""
from __future__ import annotations

import base64
import json
import re
from datetime import datetime
from datetime import timezone
from typing import Any
from typing import Optional
from typing import Tuple

#: The history scopes a cursor can be issued for (``default`` is the view with no ``scope``).
CURSOR_SCOPES = ("default", "mine", "decidable")
_TIME_FORMAT = "%Y-%m-%dT%H:%M:%S.%f"
_RAW = re.compile(r"[A-Za-z0-9_-]{1,200}")
_MAX_ID = 2**63 - 1


def _naive_utc(value: datetime) -> datetime:
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def encode_run_cursor(created_at: datetime, row_id: int, scope: str) -> str:
    """The cursor that continues after the run launched at ``created_at`` with row id ``row_id``, for ``scope``."""
    body = json.dumps(
        {"t": _naive_utc(created_at).strftime(_TIME_FORMAT), "i": int(row_id), "s": scope},
        separators=(",", ":"),
    )
    return base64.urlsafe_b64encode(body.encode("utf-8")).decode("ascii").rstrip("=")


def decode_run_cursor(raw: Any) -> Optional[Tuple[datetime, int, str]]:
    """``(launch time, row id, scope)`` from a cursor, or None for anything that isn't exactly one this module issued.
    Never raises."""
    try:
        if not isinstance(raw, str) or not _RAW.fullmatch(raw):
            return None
        padded = raw + "=" * (-len(raw) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if not isinstance(payload, dict) or set(payload) != {"t", "i", "s"}:
            return None
        row_id, scope, at = payload["i"], payload["s"], payload["t"]
        if isinstance(row_id, bool) or not isinstance(row_id, int) or not 1 <= row_id <= _MAX_ID:
            return None
        if not isinstance(scope, str) or scope not in CURSOR_SCOPES:
            return None
        if not isinstance(at, str):
            return None
        return datetime.strptime(at, _TIME_FORMAT), row_id, scope
    except Exception:  # a malformed cursor of any shape is refused, never an error
        return None


def run_cursor_key(run: Any) -> Optional[Tuple[datetime, int]]:
    """Where a run sits in the history's order (its launch time as naive UTC, its row id), or None when either is
    missing."""
    created_at = getattr(run, "created_at", None)
    row_id = getattr(run, "id", None)
    if not isinstance(created_at, datetime) or row_id is None:
        return None
    return _naive_utc(created_at), int(row_id)
