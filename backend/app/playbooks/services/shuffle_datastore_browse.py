"""A read-only browse of the customer's Shuffle datastore (SB-17): the org's categories, and one page of a category's
keys with a short preview of each value, for the pickers of the datastore blocks.

Only Shuffle's ``GET list_cache`` is called (``ShuffleClient.datastore_page``): never a get, set or delete, and never a
whole value. The routes have already checked the customer (``require_visible_customer``), resolved its org
(``resolve_target``: SB-1's shared org refused before any call), closed the DB session and asked Shuffle whether the org
has sub-organizations (SB-14, ``read``). This module refuses a shared org again for ``data`` (``require_unshared``), so
even ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG`` never lists another customer's data.

- **Categories** (``browse_categories``): one categoryless listing of ``CATEGORY_SCAN_TOP`` keys, whose answer names the
  org's categories; key counts are what was seen among those keys (``None``, never 0, for a category not seen). A page
  too large for the client's cap is read again with ``CATEGORY_SCAN_FALLBACK_TOP`` key (names only, no counts).
  Restricted categories are never listed or counted; no value is projected.
- **Keys** (``browse_keys``): one page (1 to ``MAX_BROWSE_LIMIT``, never more) of a category's entries, each projected
  as a read's (``domain.shuffle.datastore_browse_entry``: SB-10's hiding, SB-13's scrubbing) with a preview of at most
  ``DATASTORE_PREVIEW_MAX`` characters. A page reads ``offset + limit`` entries from Shuffle's cursor (none on the first
  page) and shows this org's ``[offset, offset + limit)``. Shuffle's own next cursor is followed when it gives one
  (Cloud Datastore); without one (OpenSearch, the usual on-premises Shuffle) a full page goes on by offset, re-reading
  the rows before it, to at most ``MAX_BROWSE_DEPTH`` keys. Every page is read under ``BROWSE_PAGE_CAP`` bytes; one over
  it is read again with half as many keys past the offset, down to one (``page_shortened``).
- **Shuffle's list cache.** On-premises Shuffle keeps each listing for up to 30 minutes, and can answer a ``top`` from
  a list cached for another one: more entries than asked (the page is cut to ``limit``, the rest offered next) or
  fewer than the category holds. A short answer is therefore never taken as the end: there is simply no next page, and
  ``end_uncertain`` says older keys may exist.
- **``default``** (no category) lists, on OpenSearch, the org's newest keys of every category (Shuffle drops the filter
  for an empty category), dropped by name but for the uncategorised ones: the answer says so (``category_note``), and
  after ``BROWSE_EMPTY_PAGES_STOP`` pages in a row with no key of the category no further page is offered (any
  category: OpenSearch's word match can return another one's keys too).
- **The next-page token** is CoPilot's own: a Fernet token keyed from the deployment's JWT secret, holding Shuffle's cursor
  (which encodes the entity key ``<org>_<key>_<category>``), the offset from it and the run of empty pages, bound to the
  customer, the org (``org_ref``), the Shuffle URL and key (a digest) and the category, valid ``BROWSE_CURSOR_TTL``
  seconds. Any mismatch, tamper or expiry is a 400 (``DATASTORE_BROWSE_CURSOR_INVALID``) before Shuffle is asked.

Every Shuffle call of a request shares ``BROWSE_DEADLINE_SECONDS``. A 429 is ``BrowseRefusal(503)`` (nothing read), a
keys page over the cap even at one key past the offset a 502; every other failure is the caller's ``ShuffleError``. Nothing is logged but kinds and class
names: never a category, key, cursor, org or value.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import time
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

from cryptography.fernet import Fernet
from cryptography.fernet import InvalidToken
from loguru import logger

from app.playbooks.domain import shuffle as S
from app.playbooks.services.shuffle_client import SMALL_CAP
from app.playbooks.services.shuffle_client import ShuffleClient
from app.playbooks.services.shuffle_client import ShuffleError
from app.playbooks.services.shuffle_client import ShuffleTarget
from app.playbooks.services.shuffle_client import require_unshared
from app.playbooks.services.shuffle_client import target_key
from app.time_utils import now_utc

_CURSOR_VERSION = 1
_KEY_CONTEXT = b"copilot-playbooks-shuffle-datastore-browse\x00"


class BrowseRefusal(Exception):
    """A browse CoPilot answers itself: ``status`` with a fixed ``message`` and ``code`` (and, for a 503,
    ``retry_after`` seconds)."""

    def __init__(self, status: int, message: str, code: str, retry_after: Optional[int] = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code
        self.retry_after = retry_after


def _now() -> int:
    return int(time.time())


def _fernet() -> Fernet:
    from app.auth.utils import AuthHandler

    secret = str(AuthHandler.secret or "").encode("utf-8")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(_KEY_CONTEXT + secret).digest()))


def _cursor_invalid() -> BrowseRefusal:
    return BrowseRefusal(400, S.DATASTORE_BROWSE_CURSOR_INVALID, S.DATASTORE_BROWSE_CURSOR_CODE)


def _binding(customer_code: str, target: ShuffleTarget, category: str) -> Dict[str, Any]:
    return {
        "c": customer_code,
        "r": S.org_ref(target.org_id),
        "d": target_key(target)[1][:16],
        "k": S.datastore_norm_category(category),
    }


def seal_cursor(
    customer_code: str,
    target: ShuffleTarget,
    category: str,
    shuffle_cursor: Optional[str],
    offset: int,
    empty: int = 0,
) -> str:
    """The next-page token for the browser: Shuffle's cursor (or ``None``), the offset from it and how many pages in a row
    held no key of the category, bound to the customer, the org, the Shuffle URL and key and the category, encrypted
    (never readable in the browser)."""
    payload = {
        "v": _CURSOR_VERSION,
        **_binding(customer_code, target, category),
        "s": shuffle_cursor,
        "o": int(offset),
        "e": int(empty),
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return _fernet().encrypt_at_time(raw, _now()).decode("ascii")


def open_cursor(token: str, customer_code: str, target: ShuffleTarget, category: str) -> Tuple[Optional[str], int, int]:
    """``(Shuffle's cursor or None, offset, empty pages)`` from a token ``seal_cursor`` made for exactly this customer,
    org, Shuffle and category within ``BROWSE_CURSOR_TTL`` seconds; anything else raises ``BrowseRefusal(400)``."""
    if not isinstance(token, str) or not S.BROWSE_TOKEN.fullmatch(token):
        raise _cursor_invalid()
    try:
        raw = _fernet().decrypt_at_time(token.encode("ascii"), S.BROWSE_CURSOR_TTL, _now())
        payload = json.loads(raw)
    except (InvalidToken, ValueError, TypeError, UnicodeDecodeError, RecursionError):
        raise _cursor_invalid() from None
    if not isinstance(payload, dict) or payload.get("v") != _CURSOR_VERSION:
        raise _cursor_invalid()
    for name, want in _binding(customer_code, target, category).items():
        if payload.get(name) != want:
            raise _cursor_invalid()
    offset = payload.get("o")
    if isinstance(offset, bool) or not isinstance(offset, int) or not 0 <= offset < S.MAX_BROWSE_DEPTH:
        raise _cursor_invalid()
    shuffle_cursor = payload.get("s")
    if shuffle_cursor is not None and (not isinstance(shuffle_cursor, str) or not S.DATASTORE_CURSOR.fullmatch(shuffle_cursor)):
        raise _cursor_invalid()
    empty = payload.get("e")
    if isinstance(empty, bool) or not isinstance(empty, int) or not 0 <= empty < S.BROWSE_EMPTY_PAGES_STOP:
        raise _cursor_invalid()
    return shuffle_cursor, offset, empty


def _rate_limited() -> BrowseRefusal:
    return BrowseRefusal(
        503,
        S.DATASTORE_BROWSE_RATE_LIMITED,
        S.DATASTORE_BROWSE_RATE_LIMITED_CODE,
        retry_after=S.BROWSE_RETRY_AFTER_SECONDS,
    )


def _too_large() -> BrowseRefusal:
    return BrowseRefusal(502, S.DATASTORE_BROWSE_TOO_LARGE, S.DATASTORE_BROWSE_TOO_LARGE_CODE)


async def _page(
    target: ShuffleTarget,
    category: Optional[str],
    *,
    top: int,
    cursor: Optional[str] = None,
    cap: int = SMALL_CAP,
) -> Tuple[List[Dict[str, Any]], Optional[str], List[str]]:
    async with ShuffleClient(target) as client:
        return await client.datastore_page(category, top=top, cursor=cursor, cap=cap)


async def _within_deadline(work: Any) -> Any:
    try:
        async with asyncio.timeout(S.BROWSE_DEADLINE_SECONDS):
            return await work()
    except TimeoutError:
        logger.warning("Response Builder Shuffle datastore browse timed out")
        raise ShuffleError("timeout") from None


async def browse_categories(target: ShuffleTarget) -> Dict[str, Any]:
    """The org's datastore categories (``domain.shuffle.datastore_browse_categories``), from one categoryless listing of
    ``CATEGORY_SCAN_TOP`` keys, or, when that page is over the client's cap, one of ``CATEGORY_SCAN_FALLBACK_TOP`` key
    without counts. Raises ``BrowseRefusal`` (429: 503; still over the cap: 502) or ``ShuffleError``."""
    require_unshared(target, "data")

    async def work() -> Tuple[List[Dict[str, Any]], Optional[str], List[str], int, bool]:
        try:
            keys, nxt, names = await _page(target, None, top=S.CATEGORY_SCAN_TOP)
            return keys, nxt, names, S.CATEGORY_SCAN_TOP, True
        except ShuffleError as exc:
            if not exc.over_cap:
                raise
            logger.warning("Response Builder Shuffle datastore categories: the page was over the cap; reading names only")
        keys, nxt, names = await _page(target, None, top=S.CATEGORY_SCAN_FALLBACK_TOP)
        return keys, nxt, names, S.CATEGORY_SCAN_FALLBACK_TOP, False

    try:
        keys, nxt, names, top, counted = await _within_deadline(work)
    except ShuffleError as exc:
        if exc.kind == "datastore_rate_limited":
            raise _rate_limited() from None
        if exc.over_cap:
            raise _too_large() from None
        raise
    listing = S.datastore_browse_categories(names, keys, target.org_id, S.target_secrets(target), counted=counted)
    return {
        **listing,
        "scan_full": counted and (len(keys) >= top or nxt is not None),
        "counts_available": counted,
        "counts_note": S.DATASTORE_BROWSE_COUNTS_NOTE if counted else S.DATASTORE_BROWSE_COUNTS_UNAVAILABLE,
        "default_category": S.DATASTORE_DEFAULT_CATEGORY,
        "checked_at": now_utc().isoformat(),
        "shared": bool(target.shared),
    }


async def browse_keys(target: ShuffleTarget, customer_code: str, category: str, token: Optional[str], limit: int) -> Dict[str, Any]:
    """One page of ``category``'s keys (``category`` already checked as a listing's: ``datastore_list_category``), each a
    ``datastore_browse_entry`` row, with the next page's token. ``token`` is opened before Shuffle is asked. Raises
    ``BrowseRefusal`` (a bad token or category: 400; 429: 503; over the cap even at one key: 502) or ``ShuffleError``."""
    limit = max(1, min(int(limit), S.MAX_BROWSE_LIMIT))
    require_unshared(target, "data")
    if S.datastore_word_match_restricted(category):
        raise BrowseRefusal(400, S.DATASTORE_CATEGORY_WORD_RESTRICTED, S.DATASTORE_CATEGORY_RESTRICTED_CODE)
    shuffle_cursor, offset, empty = open_cursor(token, customer_code, target, category) if token else (None, 0, 0)
    top = min(offset + limit, S.MAX_BROWSE_DEPTH)

    async def work() -> Tuple[List[Dict[str, Any]], Optional[str], int]:
        wanted = top
        while True:
            try:
                raw, nxt, _names = await _page(target, category, top=wanted, cursor=shuffle_cursor, cap=S.BROWSE_PAGE_CAP)
                return raw, nxt, wanted
            except ShuffleError as exc:
                if not exc.over_cap or wanted - offset <= 1:
                    raise
            # Half as many keys past the offset (never fewer than one): the page is shorter, never skipped.
            wanted = offset + max(1, (wanted - offset) // 2)
            logger.warning("Response Builder Shuffle datastore browse: the page was over the cap; reading fewer keys")

    try:
        raw, nxt, read_top = await _within_deadline(work)
    except ShuffleError as exc:
        if exc.kind == "datastore_rate_limited":
            raise _rate_limited() from None
        if exc.over_cap:
            raise _too_large() from None
        raise
    own = S.datastore_own_entries(raw, target.org_id)
    window_end = min(offset + limit, read_top)
    secrets = S.target_secrets(target)
    rows: List[Dict[str, Any]] = []
    skipped = 0
    for entry in own[offset:window_end]:
        row = S.datastore_browse_entry(entry, target.org_id, secrets, category)
        if row is None:
            skipped += 1
            continue
        rows.append(row)
    # Where the next page starts: further into this same answer (Shuffle's list cache answered more than asked, or a
    # full page without a cursor: OpenSearch), else at Shuffle's own next cursor (Cloud Datastore).
    resume: Optional[Tuple[Optional[str], int]] = None
    if len(own) > window_end or (shuffle_cursor is None and nxt is None and len(own) >= read_top):
        resume = (shuffle_cursor, window_end)
    elif nxt is not None:
        resume = (nxt, 0)
    empty_next = 0 if rows else empty + 1
    uncategorised = S.datastore_norm_category(category) == ""
    next_token: Optional[str] = None
    depth_note: Optional[str] = None
    if resume is not None and resume[1] >= S.MAX_BROWSE_DEPTH:
        depth_note = S.DATASTORE_BROWSE_DEFAULT_DEPTH_NOTE if uncategorised else S.DATASTORE_BROWSE_DEPTH_NOTE
    elif resume is not None and empty_next >= S.BROWSE_EMPTY_PAGES_STOP:
        depth_note = S.DATASTORE_BROWSE_SPARSE_NOTE
    elif resume is not None:
        next_token = seal_cursor(customer_code, target, category, resume[0], resume[1], empty_next)
    # No next page from a short answer: Shuffle's list cache can make it short, so it is never called the end.
    end_uncertain = resume is None and len(own) < read_top
    shortened = read_top < top
    return {
        "category": S.browse_category_name(category),
        "keys": rows,
        "count": len(rows),
        "skipped": skipped,
        "next_cursor": next_token,
        "more": next_token is not None,
        "depth_limited": depth_note is not None,
        "depth_note": depth_note,
        "order_note": S.DATASTORE_BROWSE_ORDER_NOTE,
        "category_note": S.DATASTORE_BROWSE_DEFAULT_NOTE if uncategorised else None,
        "end_uncertain": end_uncertain,
        "end_note": S.DATASTORE_BROWSE_END_NOTE if end_uncertain else None,
        "page_shortened": shortened,
        "page_note": S.DATASTORE_BROWSE_SHORTENED_NOTE if shortened else None,
        "shared": bool(target.shared),
    }
