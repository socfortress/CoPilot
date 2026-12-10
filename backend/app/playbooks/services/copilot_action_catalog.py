"""The CoPilot Actions catalogue, for the Response Builder's ``copilot_action`` node.

A CoPilot Action is a vetted remediation/response script (kill a process, block an IP, isolate a
host, collect triage…) that runs on an endpoint through Velociraptor. The list is read from the
SOCFortress CoPilot Action inventory service with this deployment's ``COPILOT_API_KEY`` — the same
source and key the standalone Copilot Action page uses. Each action becomes a change action in the
builder (behind approval, admin/responder), with its declared parameters rendered as fields.

This is a read-only projection: fetching the catalogue runs nothing on any endpoint. The answer says
what it is showing: ``status`` is ``ok``, ``not_configured`` (no key; the inventory is never asked) or
``unavailable`` (the inventory could not be read), with a fixed ``status_reason`` — never upstream or
exception text: the key was rejected, the service answered with data CoPilot could not read, or it
could not be reached. The unfiltered inventory is cached in process (``COPILOT_ACTION_CATALOG_TTL_SECONDS``,
default 600, 0 disables it; a failure is cached for 60 s), read by one caller at a time, and filtered
in memory; an admin may re-read it now (``refresh``), and a refresh is answered only by a read that
refreshed. A re-read that fails never blanks a good inventory: it keeps being served (``ok``, its own
``fetched_at``, ``STALE_REASON``) for up to an hour past its TTL. The key is never logged or returned:
the cache is keyed on its SHA-256.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from datetime import timezone
from typing import Any
from typing import List
from typing import Optional
from typing import Tuple
from urllib.parse import urlsplit

from loguru import logger

from app.playbooks.schema.playbooks import CopilotActionCatalogResponse
from app.playbooks.schema.playbooks import CopilotActionItem
from app.playbooks.schema.playbooks import CopilotActionParam

#: Fixed texts for a catalogue that is not ``ok`` (never upstream or exception text).
NOT_CONFIGURED_REASON = "COPILOT_API_KEY is not set"
UNAVAILABLE_REASON = "The CoPilot Action service could not be reached or returned an error. Try again in a minute."
KEY_REJECTED_REASON = "The CoPilot Action service rejected COPILOT_API_KEY"
#: The service answered, but its inventory didn't validate. The upstream client validates every action
#: while it builds the page, so one malformed action loses the whole page; retrying won't help until the
#: service's data is fixed.
UNREADABLE_REASON = "The CoPilot Action service answered, but CoPilot could not read its inventory"
#: An ``ok`` catalogue served from the last good read because a re-read failed (``fetched_at`` says when).
STALE_REASON = "The last re-read of the CoPilot Action service failed; showing the inventory from the previous read"

DEFAULT_TTL_SECONDS = 600
FAILURE_TTL_SECONDS = 60
#: How long past its TTL a good inventory may still be served while re-reads fail.
STALE_GRACE_SECONDS = 3600
MAX_TTL_SECONDS = 86400
PAGE_SIZE = 500
MAX_PAGES = 4
FETCH_DEADLINE_SECONDS = 45
TTL_ENV = "COPILOT_ACTION_CATALOG_TTL_SECONDS"

#: Kept upper case in a display name. UFW is an addition to the reviewed list, so LINUX-UFW-* never
#: reads "Ufw".
ACRONYMS = frozenset({"IP", "DNS", "RDP", "SMB", "USB", "WMI", "LSASS", "MFT", "AV", "EDR", "URL", "SSH", "MFA", "UFW"})

#: Same rule as the Velociraptor catalogue's (copied so this module doesn't import the Velociraptor stack).
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_PREFIX = re.compile(r"^(?:windows|linux|macos)[-_\s]+", re.IGNORECASE)
_SUFFIX = re.compile(r"[-_\s]+copilot[-_\s]+action$", re.IGNORECASE)
#: httpx's HTTPStatusError text for a refused key, as the upstream client relays it in its message. Only
#: this form counts: a bare 401 also appears as a list index in a validation error.
_KEY_REJECTED_STATUS = re.compile(r"Client error '(?:401|403)\b")
#: The upstream client's messages for an answer it could not parse or validate.
_UNREADABLE_PREFIXES = ("Unexpected error", "Invalid response format")


def copilot_action_key() -> Optional[str]:
    """This deployment's CoPilot Action API key (``COPILOT_API_KEY``), or ``None`` if unset."""
    key = os.getenv("COPILOT_API_KEY")
    return key.strip() if key and key.strip() else None


# --- Pure mapping helpers ----------------------------------------------------------------------


def display_name(name: str) -> str:
    """``WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION`` -> ``Firewall IP block``. Lossy and not unique: the
    real ``name`` stays the identity."""
    core = name or ""
    stripped = _PREFIX.sub("", core, count=1)
    if stripped.strip(" -_"):
        core = stripped
    stripped = _SUFFIX.sub("", core, count=1)
    if stripped.strip(" -_"):
        core = stripped
    words = [w for w in re.split(r"[-_\s]+", _CAMEL.sub(" ", core)) if w]
    if not words:
        return name
    out = []
    for i, word in enumerate(words):
        if word.upper() in ACRONYMS:
            out.append(word.upper())
        elif i == 0:
            out.append(word.capitalize())
        else:
            out.append(word.lower())
    return " ".join(out)


def _text(value: Any) -> Optional[str]:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _iso_utc(value: Any) -> Optional[str]:
    try:
        if isinstance(value, datetime):
            moment = value
        elif isinstance(value, str) and value.strip():
            raw = value.strip()
            moment = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw)
        else:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, OverflowError):
        return None


def _https_url(value: Any) -> Optional[str]:
    """An https URL with a host and no credentials, else None."""
    if not isinstance(value, str):
        return None
    url = value.strip()
    if not url or len(url) > 2048:
        return None
    if any(ch.isspace() or ch == "\\" or unicodedata.category(ch) in ("Cc", "Cf") for ch in url):
        return None
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.username is not None or parts.password is not None:
            return None
    except ValueError:
        return None
    return url


def _to_item(action: Any) -> CopilotActionItem:
    params: List[CopilotActionParam] = []
    for p in action.script_parameters or []:
        # ScriptURL is injected by the invoke route from the action's repo — never an analyst field.
        if p.name == "ScriptURL":
            continue
        params.append(
            CopilotActionParam(
                name=p.name,
                label=p.name.replace("_", " "),
                type=p.type,
                required=bool(p.required),
                description=p.description,
                enum=list(p.enum) if p.enum else None,
                default=None if p.default is None else str(p.default),
            ),
        )
    name = action.copilot_action_name
    return CopilotActionItem(
        name=name,
        description=action.description or "",
        technology=action.technology.value if action.technology is not None else None,
        category=action.category,
        tags=list(action.tags or []),
        parameters=params,
        display_name=display_name(name),
        version=_text(getattr(action, "version", None)),
        last_updated=_iso_utc(getattr(action, "last_updated", None)),
        script_name=_text(getattr(action, "script_name", None)),
        repo_url=_https_url(getattr(action, "repo_url", None)),
    )


# --- Fetch, cache, single flight ---------------------------------------------------------------


def _clock() -> float:
    return time.monotonic()


_TTL_WARNED = False


def _ttl_seconds() -> int:
    global _TTL_WARNED
    raw = (os.getenv(TTL_ENV) or "").strip()
    if not raw:
        return DEFAULT_TTL_SECONDS
    try:
        n = int(raw)
        if n < 0:
            raise ValueError
    except ValueError:
        if not _TTL_WARNED:
            _TTL_WARNED = True
            logger.warning(f"{TTL_ENV} is not a whole number of seconds >= 0; using {DEFAULT_TTL_SECONDS}")
        return DEFAULT_TTL_SECONDS
    return min(n, MAX_TTL_SECONDS)


@dataclass(frozen=True)
class _Snapshot:
    #: SHA-256 of the key the inventory was read with (never the key itself).
    fingerprint: str
    status: str
    status_reason: Optional[str]
    items: Tuple[CopilotActionItem, ...]
    fetched_at: str
    expires_at: float
    #: When (monotonic) these items were read; bounds how long they may be served stale.
    fetched_mono: float = 0.0


_STATE: Optional[_Snapshot] = None
#: Counts completed refreshing reads (a plain read never moves it). A refresh that waited for the lock
#: reuses the snapshot only if a refresh completed while it waited, never a plain read already in flight.
_REFRESH_GENERATION = 0
_LOCK: Optional[asyncio.Lock] = None
_LOCK_LOOP: Optional[asyncio.AbstractEventLoop] = None


def _lock() -> asyncio.Lock:
    """One lock per event loop (a lock bound to a finished loop can't be awaited from a new one)."""
    global _LOCK, _LOCK_LOOP
    loop = asyncio.get_running_loop()
    if _LOCK is None or _LOCK_LOOP is not loop:
        _LOCK = asyncio.Lock()
        _LOCK_LOOP = loop
    return _LOCK


def _reset_cache() -> None:
    """Forget the cached inventory (tests)."""
    global _STATE, _REFRESH_GENERATION, _LOCK, _LOCK_LOOP
    _STATE = None
    _REFRESH_GENERATION = 0
    _LOCK = None
    _LOCK_LOOP = None


def _refusal_reason(upstream_message: str) -> str:
    """The fixed reason for a page the upstream client reported as failed (its message is never relayed)."""
    message = upstream_message.strip()
    if message.startswith(_UNREADABLE_PREFIXES):
        return UNREADABLE_REASON
    if _KEY_REJECTED_STATUS.search(message):
        return KEY_REJECTED_REASON
    return UNAVAILABLE_REASON


async def _fetch(key: str, upstream_refresh: bool) -> Tuple[str, Optional[str], List[CopilotActionItem]]:
    """Read the whole inventory. Never raises (but for cancellation); never logs the key or upstream text."""
    # Lazy import: keep this module importable without the whole copilot_action stack, and dodge cycles.
    from app.integrations.copilot_action.services.copilot_action import (
        CopilotActionService,
    )

    async def _pages():
        collected: List[Any] = []
        offset = 0
        for _ in range(MAX_PAGES):
            kwargs = {}
            if offset:
                kwargs["offset"] = offset
            if upstream_refresh:
                kwargs["refresh"] = True
            resp = await CopilotActionService.get_inventory(license_key=key, limit=PAGE_SIZE, **kwargs)
            if resp is None or getattr(resp, "success", True) is False:
                return None, _refusal_reason(str(getattr(resp, "message", "") or ""))
            collected.extend(getattr(resp, "copilot_actions", None) or [])
            next_offset = getattr(resp, "next_offset", None)
            if not (getattr(resp, "has_more", False) is True and isinstance(next_offset, int) and next_offset > offset):
                return collected, None
            offset = next_offset
        logger.warning(f"CoPilot Actions inventory: more than {MAX_PAGES * PAGE_SIZE} actions; listing the first {len(collected)}")
        return collected, None

    try:
        raw, reason = await asyncio.wait_for(_pages(), FETCH_DEADLINE_SECONDS)
    except Exception as exc:  # network / auth / shape / deadline — never let the builder's palette break
        logger.warning(f"CoPilot Actions inventory lookup failed ({type(exc).__name__})")
        return "unavailable", UNAVAILABLE_REASON, []
    if raw is None:
        logger.warning("CoPilot Actions inventory lookup was refused by the service")
        return "unavailable", reason, []

    # Defence in depth: the upstream client has already validated each action (a malformed one fails the
    # whole page, reported above as UNREADABLE_REASON), so this skip only guards the mapping below.
    items: List[CopilotActionItem] = []
    skipped = 0
    for action in raw:
        try:
            items.append(_to_item(action))
        except Exception as exc:
            skipped += 1
            logger.warning(f"CoPilot Actions inventory: skipped an action that could not be read ({type(exc).__name__})")
    if skipped:
        logger.warning(f"CoPilot Actions inventory: {skipped} of {len(raw)} action(s) skipped")
    return "ok", None, items


def _still_servable(prev: Optional[_Snapshot], fingerprint: str, ttl: int) -> bool:
    """A good inventory for this key that is recent enough to serve while a re-read fails."""
    return (
        prev is not None
        and prev.fingerprint == fingerprint
        and prev.status == "ok"
        and _clock() - prev.fetched_mono < ttl + STALE_GRACE_SECONDS
    )


async def _inventory(key: str, refresh: bool) -> _Snapshot:
    global _STATE, _REFRESH_GENERATION
    fingerprint = hashlib.sha256(key.encode("utf-8")).hexdigest()
    ttl = _ttl_seconds()
    if ttl == 0:  # caching disabled: read every time, keep nothing
        status, reason, items = await _fetch(key, refresh)
        return _Snapshot(fingerprint, status, reason, tuple(items), datetime.now(timezone.utc).isoformat(), 0.0, _clock())

    state = _STATE
    if not refresh and state is not None and state.fingerprint == fingerprint and _clock() < state.expires_at:
        return state

    arrived_at = _REFRESH_GENERATION
    async with _lock():
        state = _STATE
        if state is not None and state.fingerprint == fingerprint:
            # Fresh enough for a plain read; or, for a refresh, a refreshing read completed while this one
            # waited (a plain read that was in flight when the refresh arrived never answers it).
            if (not refresh and _clock() < state.expires_at) or (refresh and _REFRESH_GENERATION != arrived_at):
                return state
        status, reason, items = await _fetch(key, refresh)
        if status != "ok" and _still_servable(state, fingerprint, ttl):
            # A failed re-read (a refresh, or the read after expiry) never blanks a good inventory: keep its
            # items and fetched_at, say the re-read failed, and try again after the failure TTL.
            logger.warning("CoPilot Actions inventory re-read failed; serving the previous inventory")
            _STATE = _Snapshot(
                fingerprint=fingerprint,
                status="ok",
                status_reason=STALE_REASON,
                items=state.items,
                fetched_at=state.fetched_at,
                expires_at=_clock() + min(FAILURE_TTL_SECONDS, ttl),
                fetched_mono=state.fetched_mono,
            )
        else:
            lifetime = ttl if status == "ok" else min(FAILURE_TTL_SECONDS, ttl)
            _STATE = _Snapshot(
                fingerprint=fingerprint,
                status=status,
                status_reason=reason,
                items=tuple(items),
                fetched_at=datetime.now(timezone.utc).isoformat(),
                expires_at=_clock() + lifetime,
                fetched_mono=_clock(),
            )
        if refresh:
            _REFRESH_GENERATION += 1
        return _STATE


# --- Public API --------------------------------------------------------------------------------


def _matches_technology(item: CopilotActionItem, technology: Optional[str]) -> bool:
    return technology is None or (item.technology or "").casefold() == technology


def _matches_search(item: CopilotActionItem, terms: List[str]) -> bool:
    if not terms:
        return True
    haystack = [item.name, item.display_name, item.description, item.category or ""]
    haystack.extend(item.tags)
    haystack.extend(p.name for p in item.parameters)
    folded = [h.casefold() for h in haystack if h]
    return all(any(term in h for h in folded) for term in terms)


def _technology_filter(technology: Optional[str]) -> Optional[str]:
    """The known technology a filter names (case-insensitively), casefolded; an unknown one means no filter."""
    if not technology or not technology.strip():
        return None
    from app.integrations.copilot_action.schema.copilot_action import Technology

    wanted = technology.strip().casefold()
    for tech in Technology:
        if tech.value.casefold() == wanted:
            return wanted
    return None


async def load_copilot_action_catalog(
    search: Optional[str] = None,
    technology: Optional[str] = None,
    *,
    refresh: bool = False,
) -> CopilotActionCatalogResponse:
    """The CoPilot Actions an analyst may run, filtered in memory, with what the catalogue is showing."""
    key = copilot_action_key()
    if not key:
        logger.info("COPILOT_API_KEY not configured — the CoPilot Actions catalogue is empty")
        return CopilotActionCatalogResponse(
            success=True,
            message=NOT_CONFIGURED_REASON,
            actions=[],
            status="not_configured",
            status_reason=NOT_CONFIGURED_REASON,
        )

    snap = await _inventory(key, refresh)
    tech = _technology_filter(technology)
    terms = (search or "").casefold().split()
    matched = [i for i in snap.items if _matches_technology(i, tech) and _matches_search(i, terms)]
    actions = [i.model_copy(deep=True) for i in matched]
    return CopilotActionCatalogResponse(
        success=True,
        message=snap.status_reason or f"{len(actions)} action(s)",
        actions=actions,
        status=snap.status,
        status_reason=snap.status_reason,
        fetched_at=snap.fetched_at,
        total=len(snap.items),
    )


async def list_copilot_actions(search: Optional[str] = None, technology: Optional[str] = None) -> List[CopilotActionItem]:
    """The CoPilot Actions an analyst may run; ``[]`` (never raises) when the key is missing or the lookup fails."""
    return (await load_copilot_action_catalog(search, technology)).actions
