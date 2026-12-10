"""SH7a: the whole of Shuffle's public app library, per customer: search it, preview an app's actions, and (admins only)
add an app to the customer's Shuffle organization or remove it.

**Search** runs in CoPilot over an in-memory copy (the *mirror*) of Shuffle's public library index (Algolia, the one
Shuffle's own UI searches), read with Shuffle's own public *search-only* key at most once per
``SHUFFLE_LIBRARY_REFRESH_HOURS`` (default 24 h): one refresh at a time, at most ``MIRROR_MAX_REQUESTS`` sequential
requests, every record bounded (``_project_hit``). Algolia limits that key per IP, and in production every analyst's
search would come from CoPilot's one address, so nothing per query leaves CoPilot: no search term, no customer data, never
CoPilot's Shuffle key or an org id. A held mirror is always served at once; a due one is refreshed in the background. A
read cut short (a failed or timed-out request, the deadline) keeps what it read when that is more than the mirror held,
as a partial mirror; a failed refresh keeps serving the last good mirror. Either way the library is not asked again for
``MIRROR_RETRY_SECONDS`` (15 min); with no mirror at all it is a 502, or a 503 (``BUSY``) when Algolia answered 429.
Whether an app is in the customer's organization (``installed``) is worked out per request from that org's app list
(``shuffle_catalogue.load_org_apps``), never cached with the hit.
``SHUFFLE_LIBRARY_ENABLED=false`` turns the library off (air-gapped deployments): the routes answer 404 and nothing is
asked. ``SHUFFLE_LIBRARY_ALGOLIA_APP_ID`` / ``_KEY`` / ``_URL`` override where it is searched.

**Preview** reads the app's definition from the customer's Shuffle (``GET /apps/{id}/config``, which answers for a public
app the org hasn't added too) and lists its actions and their inputs' names (never values, defaults or examples). An
action that runs code or needs a secret input is marked ``excluded`` (CoPilot will never offer it). An action's risk is
unknown until the app is in the organization (it comes from the activated app's safety hints), so it is ``None`` here.

**Activate / deactivate** are admin-only (token scope and database role, checked by the route), audited
(``playbook.shuffle_app_activate|deactivate``, through the core audit helper), and forget the org's cached catalogue so the
app's actions appear (or go) at once. Removing an app that saved playbooks use is refused unless forced, and names them.
Shuffle's refusal is a 502 with a fixed text, plus Shuffle's own short ``reason`` only when it is a plain short string.
CoPilot never takes an app's credential: the catalogue links to Shuffle's own page (``credential_setup_url``).
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json
import os
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from dataclasses import field
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Sequence
from typing import Tuple
from urllib.parse import urlsplit

import httpx
from loguru import logger
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.playbooks.domain import shuffle as S
from app.playbooks.domain.sanitize import strip_unsafe_chars
from app.playbooks.services.shuffle_catalogue import OrgApp
from app.playbooks.services.shuffle_catalogue import forget_org
from app.playbooks.services.shuffle_catalogue import load_org_apps
from app.playbooks.services.shuffle_catalogue import load_workflows
from app.playbooks.services.shuffle_client import ShuffleClient
from app.playbooks.services.shuffle_client import ShuffleError
from app.playbooks.services.shuffle_client import ShuffleTarget
from app.playbooks.services.shuffle_client import _usable_url
from app.playbooks.services.shuffle_client import require_unshared
from app.playbooks.services.shuffle_client import target_key

# --- configuration -----------------------------------------------------------------------------------------------------

#: Shuffle's own public *search-only* key for its app library, as published in Shuffle's open-source frontend
#: (``frontend/src/algolia.js``). It can only search the public app index; it is not a secret and is no CoPilot credential.
ALGOLIA_APP_ID = "JNSS5CFDZZ"
ALGOLIA_KEY = "c8f882473ff42d41158430be09ec2b4e"
ALGOLIA_INDEX = "appsearch"
_ALGOLIA_APP_ID_SHAPE = re.compile(r"[A-Za-z0-9]{1,32}")
_ALGOLIA_KEY_SHAPE = re.compile(r"[A-Za-z0-9]{1,128}")

HITS_PER_PAGE = 24
MAX_PAGE = 200
#: The longest search term (a longer URL makes CoPilot's own request logging fail into a 500).
Q_MAX = 100
#: A category or action label a search may filter on: no quotes, no leading ``-`` (Algolia's negation), so the filter
#: syntax can't be bent.
FACET_VALUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 &/_.,()+-]{0,63}")
#: A library app id (Algolia's ``objectID``: Shuffle's app id).
LIBRARY_ID = re.compile(r"[a-f0-9]{32}")

#: One library request (a page of up to 1000 apps of the mirror): its time and raw size.
SEARCH_SECONDS = 30.0
CONNECT_SECONDS = 5.0
SEARCH_CAP = 24 * 1024 * 1024
#: The mirror: read in sequential pages of 1000, at most ``MIRROR_QUERY_LIMIT`` hits per query (Algolia's default
#: ``paginationLimitedTo``), its bounds, and the deadline of one whole refresh: with the org's app list read first
#: (``shuffle_client.CALL_TIMEOUT``, 15 s), the first search of a cold CoPilot stays under nginx's 60 s. A failed or
#: interrupted refresh waits ``MIRROR_RETRY_SECONDS`` before the library is asked again.
MIRROR_HITS_PER_PAGE = 1000
MIRROR_QUERY_LIMIT = 1000
MIRROR_MAX_RECORDS = 5000
MIRROR_MAX_REQUESTS = 40
MIRROR_DEADLINE_SECONDS = 40.0
MIRROR_RETRY_SECONDS = 900.0
MIRROR_ATTRIBUTES = [
    "objectID",
    "name",
    "description",
    "categories",
    "action_labels",
    "image_url",
    "verified",
    "actions",
    "app_version",
]
REFRESH_HOURS_DEFAULT = 24
REFRESH_HOURS_MIN = 1
REFRESH_HOURS_MAX = 168
PREVIEW_TTL = 600.0
PREVIEW_CACHE_SIZE = 128
MAX_FACETS = 100
MAX_CATEGORIES = 20
MAX_LABELS = 50
FACET_TEXT_MAX = 64
#: How long an action or input name the preview shows whole (CoPilot can use only ``S.PARAM_NAME`` names, 64 at most;
#: a longer one is shown, marked ``excluded``, and only past this bound is it cut).
PREVIEW_NAME_MAX = 256
IMAGE_URL_MAX = 2048
MAX_PREVIEW_ACTIONS = 500
MAX_PREVIEW_PARAMS = 100
MAX_DESTINATION_INPUTS = 50
MAX_IN_USE_NAMES = 50
REASON_MAX = 200

# --- fixed texts ---------------------------------------------------------------------------------------------------------
SEARCH_FAILED = "The Shuffle app library could not be searched"
BUSY = "Shuffle's app library is busy; try again in a few minutes"
DISABLED = "The Shuffle app library is turned off in this deployment"
BAD_QUERY = "The search may not hold control or hidden characters"
BAD_FILTER = "Invalid category or label filter"
BAD_APP_ID = "Invalid Shuffle app id"
APP_UNKNOWN = "Shuffle does not know this app"
ALREADY_INSTALLED = "This app is already in this customer's Shuffle organization"
NOT_INSTALLED = "This app is not in this customer's Shuffle organization"
NAME_AMBIGUOUS = "More than one app of this customer's Shuffle organization has this name; remove it in Shuffle"
ACTIVATE_REFUSED = "Shuffle refused to add the app"
DEACTIVATE_REFUSED = "Shuffle refused to remove the app"
IN_USE = "Saved playbooks use this app; remove it anyway only if they no longer need it"
ADMIN_ONLY = "Only an admin can add or remove Shuffle apps"
RISK_NOTE = "An action’s risk is known once the app is in this customer’s Shuffle (from its safety hints)"
EXCLUDED_CODE = "runs code"
EXCLUDED_SECRET = "needs a secret input"
EXCLUDED_NAME = "name CoPilot can't use"
#: Facet values the library carries that name nothing (Shuffle's placeholder for an action without a label).
FACET_PLACEHOLDERS = frozenset({"no_label", "no label", "none"})

#: Tests install an ``httpx.MockTransport`` here; ``None`` is the real network.
_ALGOLIA_TRANSPORT: Optional[httpx.AsyncBaseTransport] = None


def library_enabled() -> bool:
    raw = str(os.environ.get("SHUFFLE_LIBRARY_ENABLED", "true")).strip().lower()
    return raw not in ("false", "0", "no", "off")


def _algolia() -> Tuple[str, str, str]:
    """``(url, application id, key)``: the defaults, or valid overrides from the environment (read at call time)."""
    app_id = str(os.environ.get("SHUFFLE_LIBRARY_ALGOLIA_APP_ID") or "").strip()
    if not _ALGOLIA_APP_ID_SHAPE.fullmatch(app_id):
        app_id = ALGOLIA_APP_ID
    key = str(os.environ.get("SHUFFLE_LIBRARY_ALGOLIA_KEY") or "").strip()
    if not _ALGOLIA_KEY_SHAPE.fullmatch(key):
        key = ALGOLIA_KEY
    url = f"https://{app_id}-dsn.algolia.net/1/indexes/{ALGOLIA_INDEX}/query"
    override = str(os.environ.get("SHUFFLE_LIBRARY_ALGOLIA_URL") or "").strip()
    if override:
        try:
            parts = urlsplit(override)
        except ValueError:
            parts = None
        if parts is not None and parts.scheme == "https" and parts.hostname and not parts.username and not parts.password:
            url = override
    return url, app_id, key


def refresh_seconds() -> float:
    """How long the mirror is fresh: ``SHUFFLE_LIBRARY_REFRESH_HOURS`` (1-168, default 24), read at call time."""
    try:
        hours = int(str(os.environ.get("SHUFFLE_LIBRARY_REFRESH_HOURS") or "").strip())
    except ValueError:
        hours = REFRESH_HOURS_DEFAULT
    return float(min(max(hours, REFRESH_HOURS_MIN), REFRESH_HOURS_MAX) * 3600)


def _clock() -> float:
    return time.monotonic()


# --- errors ----------------------------------------------------------------------------------------------------------------


class LibraryUnavailable(Exception):
    """The library could not be searched (a 502 with ``SEARCH_FAILED``)."""


class LibraryBusy(LibraryUnavailable):
    """Algolia answered 429 (it limits Shuffle's public key per IP): a 503 with ``BUSY``."""


class AppNotFound(Exception):
    """Shuffle does not know the app (a 404 with ``APP_UNKNOWN``)."""


class LibraryConflict(Exception):
    """A 409: the app is already there (``already_installed``), isn't there (``not_installed``), or its name is ambiguous
    (``name_ambiguous``). ``message`` is a fixed text, ``code`` says which, ``app_id`` is the org's app when there is one."""

    def __init__(self, message: str, code: str, app_id: Optional[str] = None) -> None:
        self.message = message
        self.code = code
        self.app_id = app_id
        super().__init__(message)


class LibraryInUse(Exception):
    """A 409: saved playbooks use the app (their names, bounded)."""

    def __init__(self, names: List[str]) -> None:
        self.names = names
        super().__init__(IN_USE)


class LibraryRefused(Exception):
    """A 502: Shuffle refused the change. ``message`` is the fixed text, with Shuffle's short reason when it is plain."""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


# --- caches ---------------------------------------------------------------------------------------------------------------
_PREVIEWS: "OrderedDict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]]" = OrderedDict()


@dataclass(frozen=True)
class _Entry:
    """One app of the mirror: the bounded app the search answers with, and what it is searched and filtered on."""

    app: Dict[str, Any]
    name: str
    text: Tuple[str, ...]
    description: str
    #: The record's categories and action labels a filter may name (``facet_usable``: whole and plain), one per spelling.
    categories: Tuple[str, ...]
    labels: Tuple[str, ...]


@dataclass(frozen=True)
class _Mirror:
    source: str
    entries: Tuple[_Entry, ...]
    loaded_at: float
    #: Left by an interrupted read (a failed or timed-out request, the deadline): fresh only for ``MIRROR_RETRY_SECONDS``.
    partial: bool = False
    #: The library's own count (``nbHits``), its categories by count (largest first) and the per-query limit the read
    #: found (0: unknown), kept so the next read of a partial mirror resumes where this one stopped.
    total: int = 0
    cats: Tuple[Tuple[str, int], ...] = ()
    limit: int = 0


@dataclass
class _Fetched:
    """What one read of the library gave: its records in order, the library's own count, and whether the read stopped
    early (``busy``: on a 429)."""

    entries: List[_Entry] = field(default_factory=list)
    total: int = 0
    interrupted: bool = False
    busy: bool = False
    cats: Tuple[Tuple[str, int], ...] = ()
    limit: int = 0


#: The library as last read, for one source (its url, application id and key), per process.
_MIRROR: Optional[_Mirror] = None
#: The last failed refresh: ``(source, retry at, busy)``; nothing is asked for that source before ``retry at``.
_FAILURE: Optional[Tuple[str, float, bool]] = None
#: The refresh in flight: ``(source, task)``, held here so it is never collected mid-read; one at a time.
_REFRESH: Optional[Tuple[str, "asyncio.Task[None]"]] = None


def _reset_caches() -> None:
    """Forget the mirror, its refresh state and every cached preview (tests)."""
    global _MIRROR, _FAILURE, _REFRESH
    _MIRROR = None
    _FAILURE = None
    _REFRESH = None
    _PREVIEWS.clear()


def _cache_get(cache: "OrderedDict", key: Tuple[Any, ...]) -> Optional[Dict[str, Any]]:
    hit = cache.get(key)
    if hit is None:
        return None
    expires, value = hit
    if time.monotonic() >= expires:
        cache.pop(key, None)
        return None
    cache.move_to_end(key)
    return value


def _cache_put(cache: "OrderedDict", key: Tuple[Any, ...], value: Dict[str, Any], ttl: float, size: int) -> None:
    if ttl <= 0:
        return
    cache[key] = (time.monotonic() + ttl, value)
    cache.move_to_end(key)
    while len(cache) > size:
        cache.popitem(last=False)


def _copy(value: Dict[str, Any]) -> Dict[str, Any]:
    return json.loads(json.dumps(value))


# --- request checks (pure) -------------------------------------------------------------------------------------------------


def query_ok(q: Any) -> bool:
    """A search term with no control, hidden or reordering character (a plain string up to ``Q_MAX``)."""
    return isinstance(q, str) and len(q) <= Q_MAX and strip_unsafe_chars(q, strict=True) == q


def facet_ok(value: Any) -> bool:
    """A category or label filter: none (``None`` or ``""`` mean no filter), or a plain value (``FACET_VALUE``)."""
    return value is None or value == "" or (isinstance(value, str) and FACET_VALUE.fullmatch(value) is not None)


def facet_usable(name: Any) -> bool:
    """A facet value the search answers with only when it can be sent back as a filter as it is: plain, whole, and not
    the library's "no label" placeholder."""
    if not isinstance(name, str) or not name or FACET_VALUE.fullmatch(name) is None:
        return False
    return S.clean(name, FACET_TEXT_MAX) == name and name.casefold() not in FACET_PLACEHOLDERS


def library_id_ok(value: Any) -> bool:
    return isinstance(value, str) and LIBRARY_ID.fullmatch(value) is not None


# --- search ---------------------------------------------------------------------------------------------------------------


def _strings(raw: Any, limit: int, size: int) -> List[str]:
    out: List[str] = []
    if not isinstance(raw, list):
        return out
    for item in raw:
        if len(out) >= limit:
            break
        if not isinstance(item, str):
            continue
        text = S.clean(item, size)
        if text and text not in out:
            out.append(text)
    return out


def _image_url(raw: Any) -> Optional[str]:
    if not isinstance(raw, str) or not raw or len(raw) > IMAGE_URL_MAX or raw != raw.strip():
        return None
    if strip_unsafe_chars(raw, strict=True) != raw or " " in raw:
        return None
    try:
        parts = urlsplit(raw)
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return None
    return raw


def _count(raw: Any) -> Optional[int]:
    if isinstance(raw, list):
        return len(raw)
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
        return raw
    return None


def _project_hit(hit: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(hit, dict):
        return None
    library_id = hit.get("objectID")
    if not library_id_ok(library_id):
        return None
    return {
        "library_id": library_id,
        "name": S.clean(hit.get("name"), S.NAME_MAX) or library_id,
        "description": S.clean(hit.get("description"), S.DESCRIPTION_MAX) or None,
        "categories": _strings(hit.get("categories"), MAX_CATEGORIES, FACET_TEXT_MAX),
        "labels": _strings(hit.get("action_labels"), MAX_LABELS, FACET_TEXT_MAX),
        "image_url": _image_url(hit.get("image_url")),
        "verified": hit.get("verified") is True,
        "installed": False,
        "app_id": None,
        "actions_count": _count(hit.get("actions")),
        "credential_required": None,
    }


def _project_facet(raw: Any) -> Dict[str, int]:
    pairs: List[Tuple[str, int]] = []
    seen: set = set()
    if isinstance(raw, dict):
        for name, count in raw.items():
            if not facet_usable(name) or name in seen or not isinstance(count, int) or isinstance(count, bool) or count < 0:
                continue
            seen.add(name)
            pairs.append((name, count))
    pairs.sort(key=lambda kv: (-kv[1], kv[0].casefold()))
    return dict(pairs[:MAX_FACETS])


def _plain_int(raw: Any) -> int:
    return raw if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0 else 0


async def _algolia_read(url: str, app_id: str, key: str, body: Dict[str, Any]) -> Any:
    headers = {
        "X-Algolia-Application-Id": app_id,
        "X-Algolia-API-Key": key,
        "Accept": "application/json",
        "Accept-Encoding": "identity",
    }
    async with httpx.AsyncClient(
        follow_redirects=False,
        verify=True,
        timeout=httpx.Timeout(SEARCH_SECONDS, connect=CONNECT_SECONDS),
        transport=_ALGOLIA_TRANSPORT,
    ) as client:
        async with client.stream("POST", url, headers=headers, json=body) as resp:
            status = resp.status_code
            if status == 429:
                logger.warning("Response Builder Shuffle library search answered 429")
                raise LibraryBusy()
            if status != 200:
                logger.warning(f"Response Builder Shuffle library search answered {status}")
                raise LibraryUnavailable()
            encoding = (resp.headers.get("content-encoding") or "identity").strip().lower()
            if encoding not in ("", "identity"):
                logger.warning("Response Builder Shuffle library search answered an encoded body")
                raise LibraryUnavailable()
            chunks: List[bytes] = []
            size = 0
            async for chunk in resp.aiter_raw():
                size += len(chunk)
                if size > SEARCH_CAP:
                    logger.warning("Response Builder Shuffle library search answered too much")
                    raise LibraryUnavailable()
                chunks.append(chunk)
    try:
        return json.loads(b"".join(chunks))
    except (ValueError, UnicodeDecodeError, RecursionError):
        logger.warning("Response Builder Shuffle library search answered no JSON")
        raise LibraryUnavailable() from None


# --- the mirror -------------------------------------------------------------------------------------------------------------


def _usable_values(raw: Any, limit: int) -> Tuple[str, ...]:
    """A record's categories or action labels a filter may name (``facet_usable``), one per spelling (case ignored)."""
    out: List[str] = []
    seen: set = set()
    if not isinstance(raw, list):
        return ()
    for item in raw[:limit]:
        if facet_usable(item) and item.casefold() not in seen:
            seen.add(item.casefold())
            out.append(item)
    return tuple(out)


def _entry(hit: Dict[str, Any], app: Dict[str, Any]) -> _Entry:
    return _Entry(
        app=app,
        name=_name_key(app["name"]),
        text=tuple(_name_key(v) for v in [*app["categories"], *app["labels"]]),
        description=_name_key(app["description"] or ""),
        categories=_usable_values(hit.get("categories"), MAX_CATEGORIES),
        labels=_usable_values(hit.get("action_labels"), MAX_LABELS),
    )


def _cats_of(answer: Dict[str, Any]) -> Tuple[Tuple[str, int], ...]:
    """The categories a first unfiltered answer counts, those a filter can name, largest first."""
    facets = answer.get("facets") if isinstance(answer.get("facets"), dict) else {}
    counted = facets.get("categories") if isinstance(facets.get("categories"), dict) else {}
    return tuple(
        sorted(
            (
                (name, count)
                for name, count in counted.items()
                if isinstance(name, str) and FACET_VALUE.fullmatch(name) and isinstance(count, int) and not isinstance(count, bool)
            ),
            key=lambda kv: (-kv[1], kv[0].casefold()),
        ),
    )


def _pack_categories(cats: Sequence[Tuple[str, int]], limit: int) -> List[List[Tuple[str, int]]]:
    """Categories (largest first) packed first-fit into groups whose counts add up to at most ``limit``; a category over
    the limit is a group of its own. Order: each group by its largest category, as given."""
    groups: List[List[Tuple[str, int]]] = []
    sums: List[int] = []
    for name, count in cats:
        if count > limit:
            groups.append([(name, count)])
            sums.append(limit + 1)
            continue
        for i, total in enumerate(sums):
            if total + count <= limit:
                groups[i].append((name, count))
                sums[i] = total + count
                break
        else:
            groups.append([(name, count)])
            sums.append(count)
    return groups


async def _fetch_mirror(url: str, app_id: str, key: str, resume: Optional[_Mirror] = None) -> _Fetched:
    """The whole public library, read with as few sequential requests as Algolia allows (at most ``MIRROR_MAX_REQUESTS``,
    all within ``MIRROR_DEADLINE_SECONDS``).

    Algolia gives at most ``MIRROR_QUERY_LIMIT`` hits per query whatever the page, so when the unfiltered pages hold fewer
    records than ``nbHits`` the rest comes from the categories, packed into OR queries of at most ``MIRROR_QUERY_LIMIT``
    counted records each (largest first; a category already seen whole is left out, a category over the limit asked
    alone); a category over the limit and still short is then read once more without every other category (its records
    in no other one); last, one query for the records outside every category (no category, or only ones a filter can't
    name), for which one request is always kept. Records are kept once, the unfiltered ranking first.

    Never raises for the library: a request that fails (``busy`` on a 429), times out or would start past the deadline
    stops the read, and what was read so far comes back marked ``interrupted``."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + MIRROR_DEADLINE_SECONDS
    out = _Fetched()
    seen: set = set()
    raw_counts: Dict[str, int] = {}
    budget = {"left": MIRROR_MAX_REQUESTS}

    class _Stop(Exception):
        pass

    async def read(body: Dict[str, Any], reserve: int) -> Optional[Dict[str, Any]]:
        if budget["left"] <= reserve:
            return None
        if loop.time() >= deadline:
            logger.warning("Response Builder Shuffle library mirror ran out of time")
            out.interrupted = True
            raise _Stop()
        budget["left"] -= 1
        try:
            async with asyncio.timeout_at(deadline):
                data = await _algolia_read(url, app_id, key, body)
            if not isinstance(data, dict) or not isinstance(data.get("hits"), list):
                logger.warning("Response Builder Shuffle library search answered no hits")
                raise LibraryUnavailable()
        except LibraryBusy:
            out.interrupted = out.busy = True
            raise _Stop() from None
        except Exception as exc:  # noqa: BLE001 - one failed request ends the read; logged by type only
            if not isinstance(exc, LibraryUnavailable):
                logger.warning(f"Response Builder Shuffle library search failed ({type(exc).__name__})")
            out.interrupted = True
            raise _Stop() from None
        return data

    def full() -> bool:
        return len(out.entries) >= MIRROR_MAX_RECORDS

    dropped = {"unreadable": 0, "hits": 0}

    def take(hits: List[Any]) -> None:
        for hit in hits[:MIRROR_HITS_PER_PAGE]:
            if full():
                return
            dropped["hits"] += 1
            app = _project_hit(hit)
            if app is None:
                dropped["unreadable"] += 1
                continue
            if app["library_id"] in seen:
                continue
            seen.add(app["library_id"])
            out.entries.append(_entry(hit, app))
            raw = hit.get("categories")
            for name in {c for c in raw if isinstance(c, str)} if isinstance(raw, list) else ():
                raw_counts[name] = raw_counts.get(name, 0) + 1

    async def pages(facet_filters: Optional[List[Any]], want_facets: bool, reserve: int) -> Optional[Dict[str, Any]]:
        first: Optional[Dict[str, Any]] = None
        page = 0
        while True:
            body: Dict[str, Any] = {
                "query": "",
                "page": page,
                "hitsPerPage": MIRROR_HITS_PER_PAGE,
                "attributesToRetrieve": MIRROR_ATTRIBUTES,
                "attributesToHighlight": [],
                "attributesToSnippet": [],
            }
            if facet_filters:
                body["facetFilters"] = facet_filters
            if page == 0 and want_facets:
                body["facets"] = ["categories"]
                body["maxValuesPerFacet"] = 1000
            data = await read(body, reserve)
            if data is None:
                return first
            if first is None:
                first = data
                if not facet_filters:
                    # Known from the first answer, so a read stopped on a later page still says how much it missed,
                    # and a later read can resume from the categories.
                    out.total = _plain_int(data.get("nbHits"))
                    if want_facets:
                        out.cats = _cats_of(data)
            take(data["hits"])
            if not data["hits"] or page + 1 >= _plain_int(data.get("nbPages")) or full():
                return first
            page += 1

    def done() -> bool:
        return len(out.entries) >= out.total or full()

    def short(name: str, count: int) -> bool:
        return raw_counts.get(name, 0) < count

    try:
        if resume is not None and resume.total and resume.cats and resume.entries:
            # A partial mirror's next read starts where it stopped: what it holds is kept, the unfiltered pages are not
            # asked again, and only the categories still short are (Algolia's per-IP limit let a read through one
            # request at a time, so starting over each time never got past the first page).
            for entry in resume.entries:
                if full():
                    break
                seen.add(entry.app["library_id"])
                out.entries.append(entry)
                for name in set(entry.categories):
                    raw_counts[name] = raw_counts.get(name, 0) + 1
            out.total, out.cats, out.limit = resume.total, resume.cats, resume.limit
            proceed = True
        else:
            first = await pages(None, True, 0)
            out.total = _plain_int(first.get("nbHits")) if first else 0
            # The per-query limit as the library applies it: an unfiltered read that stopped short of nbHits shows it
            # (the public index answered 600, not MIRROR_QUERY_LIMIT), so groups are packed to what one query returns.
            unfiltered = dropped["hits"]
            out.limit = unfiltered if 0 < unfiltered < min(out.total, MIRROR_QUERY_LIMIT) else MIRROR_QUERY_LIMIT
            proceed = first is not None
        limit = out.limit or MIRROR_QUERY_LIMIT
        cats = list(out.cats)
        if proceed and not done():
            # Categories are packed into OR queries whose counts add up to at most the per-query limit (a sum of counts
            # is never below the records they cover, so each query is read whole): a few requests instead of one per
            # category, which Algolia's per-IP rate limit cut short. A category over the limit is asked alone.
            # One request is always kept for the records outside every category.
            for group in _pack_categories(cats, limit):
                if done() or budget["left"] <= 1:
                    break
                wanted = [name for name, count in group if short(name, count)]
                if wanted:
                    await pages([[f"categories:{name}" for name in wanted]], False, 1)
            for name, count in cats:
                if done() or budget["left"] <= 1:
                    break
                if count > limit and short(name, count):
                    others = [f"categories:-{other}" for other, _ in cats if other != name]
                    await pages([f"categories:{name}", *others], False, 1)
            if cats and not done():
                await pages([f"categories:-{name}" for name, _ in cats], False, 0)
    except _Stop:
        pass
    if dropped["unreadable"]:
        logger.warning(
            f"Response Builder Shuffle library mirror skipped {dropped['unreadable']} of {dropped['hits']} hits it could not read",
        )
    if len(out.entries) < out.total:
        logger.warning(f"Response Builder Shuffle library mirror holds {len(out.entries)} of {out.total} apps")
    return out


def _source(url: str, app_id: str, key: str) -> str:
    return hashlib.sha256(f"{url}\n{app_id}\n{key}".encode()).hexdigest()


def _held(source: str) -> Optional[_Mirror]:
    return _MIRROR if _MIRROR is not None and _MIRROR.source == source else None


def _fresh(mirror: _Mirror, now: float) -> bool:
    """A whole mirror is fresh for ``refresh_seconds()``; one an interrupted read left, for ``MIRROR_RETRY_SECONDS``."""
    return now < mirror.loaded_at + (MIRROR_RETRY_SECONDS if mirror.partial else refresh_seconds())


def _backing_off(source: str, now: float) -> bool:
    return _FAILURE is not None and _FAILURE[0] == source and now < _FAILURE[1]


async def _refresh(source: str, url: str, app_id: str, key: str) -> None:
    """Read the library into the mirror. An interrupted read keeps what it read when that is more than the mirror held
    (served as partial for ``MIRROR_RETRY_SECONDS``), and the library is not asked again for ``MIRROR_RETRY_SECONDS``."""
    global _MIRROR, _FAILURE
    try:
        held_before = _held(source)
        fetched = await _fetch_mirror(url, app_id, key, held_before if held_before is not None and held_before.partial else None)
    except Exception as exc:  # noqa: BLE001 - a refresh never breaks a search; logged by type only
        logger.warning(f"Response Builder Shuffle library refresh failed ({type(exc).__name__})")
        fetched = _Fetched(interrupted=True)
    now = _clock()
    held = _held(source)
    if not fetched.interrupted and fetched.entries:
        _MIRROR = _Mirror(
            source=source,
            entries=tuple(fetched.entries),
            loaded_at=now,
            partial=False,
            total=fetched.total,
            cats=fetched.cats,
            limit=fetched.limit,
        )
        _FAILURE = None
        logger.info(f"Response Builder Shuffle library mirror: {len(fetched.entries)} apps")
        return
    if not fetched.interrupted:
        logger.warning("Response Builder Shuffle library answered an empty library")
    elif fetched.entries and (held is None or len(fetched.entries) > len(held.entries)):
        _MIRROR = _Mirror(
            source=source,
            entries=tuple(fetched.entries),
            loaded_at=now,
            partial=True,
            total=fetched.total,
            cats=fetched.cats,
            limit=fetched.limit,
        )
        logger.warning(f"Response Builder Shuffle library mirror: {len(fetched.entries)} apps, read interrupted")
    _FAILURE = (source, now + MIRROR_RETRY_SECONDS, fetched.busy)


def _refresh_task(source: str, url: str, app_id: str, key: str) -> "asyncio.Task[None]":
    global _REFRESH
    loop = asyncio.get_running_loop()
    if _REFRESH is not None:
        held_source, task = _REFRESH
        if held_source == source and not task.done() and task.get_loop() is loop:
            return task
    task = loop.create_task(_refresh(source, url, app_id, key))
    _REFRESH = (source, task)
    return task


async def _settle_refresh() -> None:
    """Wait for the refresh in flight on this loop, if any (tests)."""
    if _REFRESH is not None:
        task = _REFRESH[1]
        if not task.done() and task.get_loop() is asyncio.get_running_loop():
            await asyncio.shield(task)


async def load_library_mirror() -> Tuple[_Entry, ...]:
    """The public library as CoPilot holds it. A held mirror is always served at once: when it is due (past
    ``refresh_seconds()``, or ``MIRROR_RETRY_SECONDS`` for a partial one) and no failed refresh is waiting out its
    backoff, one refresh starts in the background. Only with no mirror at all does a caller wait, on the one refresh in
    flight (shielded from a caller that goes away). Raises ``LibraryUnavailable`` (``LibraryBusy`` after a 429) when
    there is no mirror to serve."""
    url, app_id, key = _algolia()
    source = _source(url, app_id, key)
    now = _clock()
    held = _held(source)
    if held is not None:
        if not _fresh(held, now) and not _backing_off(source, now):
            _refresh_task(source, url, app_id, key)
        return held.entries
    if _backing_off(source, now):
        raise LibraryBusy() if _FAILURE is not None and _FAILURE[2] else LibraryUnavailable()
    task = _refresh_task(source, url, app_id, key)
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        if not task.cancelled():
            raise
    held = _held(source)
    if held is not None:
        return held.entries
    if _FAILURE is not None and _FAILURE[0] == source and _FAILURE[2]:
        raise LibraryBusy()
    raise LibraryUnavailable()


# --- local search (pure) ----------------------------------------------------------------------------------------------------


def _rank(entry: _Entry, qn: str, tokens: List[str]) -> Optional[int]:
    """0 exact name, 1 name prefix, 2 name contains, 3 a category or label matches, 4 the description does; ``None`` no
    match. Every token must be found (ANDed)."""
    if not qn:
        return 0
    if entry.name == qn:
        return 0
    if entry.name.startswith(qn):
        return 1
    if qn in entry.name or all(t in entry.name for t in tokens):
        return 2
    if all(t in entry.name or any(t in v for v in entry.text) for t in tokens):
        return 3
    if all(t in entry.name or t in entry.description or any(t in v for v in entry.text) for t in tokens):
        return 4
    return None


def _spellings(entries: Sequence[_Entry], attr: str) -> Dict[str, str]:
    """Each value's display spelling: the first the mirror carries (values differing only in case are one)."""
    out: Dict[str, str] = {}
    for entry in entries:
        for value in getattr(entry, attr):
            out.setdefault(value.casefold(), value)
    return out


def _count_facet(entries: Sequence[_Entry], attr: str, spellings: Dict[str, str]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for entry in entries:
        for folded in {v.casefold() for v in getattr(entry, attr)}:
            name = spellings.get(folded)
            if name is not None:
                counts[name] = counts.get(name, 0) + 1
    return _project_facet(counts)


def search_mirror(
    entries: Sequence[_Entry],
    q: str,
    page: int,
    category: Optional[str] = None,
    label: Optional[str] = None,
) -> Dict[str, Any]:
    """One page of the mirror: ``{apps, total, page, has_more, facets}``. ``q`` is matched case-insensitively, its words
    ANDed, ranked exact name > name prefix > name contains > category or label > description, ties in the library's own
    order. ``category``/``label`` match exactly (case ignored). Facets are counted disjunctively: categories under the
    query and the label filter, labels under the query and the category filter, so a picker still offers every value."""
    qn = " ".join(q.replace("_", " ").split()).casefold()
    tokens = qn.split()
    cat = category.casefold() if category else None
    lab = label.casefold() if label else None
    ranked: List[Tuple[int, int, _Entry]] = []
    for index, entry in enumerate(entries):
        rank = _rank(entry, qn, tokens)
        if rank is not None:
            ranked.append((rank, index, entry))
    ranked.sort(key=lambda r: (r[0], r[1]))
    matches = [r[2] for r in ranked]

    def in_cat(entry: _Entry) -> bool:
        return cat is None or any(v.casefold() == cat for v in entry.categories)

    def in_lab(entry: _Entry) -> bool:
        return lab is None or any(v.casefold() == lab for v in entry.labels)

    hits = [e for e in matches if in_cat(e) and in_lab(e)]
    start = page * HITS_PER_PAGE
    return {
        "apps": [_copy(e.app) for e in hits[start : start + HITS_PER_PAGE]],
        "total": len(hits),
        "page": page,
        "has_more": start + HITS_PER_PAGE < len(hits),
        "facets": {
            "categories": _count_facet([e for e in matches if in_lab(e)], "categories", _spellings(entries, "categories")),
            "labels": _count_facet([e for e in matches if in_cat(e)], "labels", _spellings(entries, "labels")),
        },
    }


async def search_library(q: str, page: int, category: Optional[str] = None, label: Optional[str] = None) -> Dict[str, Any]:
    """One page of the public library, searched in CoPilot over the mirror (``load_library_mirror``): ``{apps, total,
    page, has_more, facets, library_total, library_partial}`` (every app ``installed: False``; the caller applies the customer's org with
    ``apply_installed``). Nothing about the search leaves CoPilot. Raises ``LibraryUnavailable`` (``LibraryBusy``)."""
    entries = await load_library_mirror()
    result = search_mirror(entries, q.strip(), page, category or None, label or None)
    url, app_id, key = _algolia()
    held = _held(_source(url, app_id, key))
    mine = held is not None and held.entries is entries
    result["library_total"] = held.total if mine and held.total else len(entries)
    result["library_partial"] = bool(mine and held.partial and len(entries) < held.total)
    return result


def _name_key(name: Any) -> str:
    """A name compared the way the library and an org write it: case, underscores and runs of spaces ignored."""
    return " ".join(str(name or "").replace("_", " ").split()).casefold()


def match_org_app(library_id: str, name: str, org_apps: Sequence[OrgApp]) -> Tuple[Optional[OrgApp], int]:
    """The org's app for a library app and how many org apps it matched: by id (``(app, 1)``), else by name, the newest
    version of the ones with that name (``(app, n)``; several versions of one app may sit in an org). ``(None, 0)`` when
    the org has no such app. A caller that must act on exactly one app (a removal) refuses ``n > 1``."""
    for app in org_apps:
        if app.app_id == library_id:
            return app, 1
    wanted = _name_key(name)
    named = [a for a in org_apps if wanted and _name_key(a.name) == wanted]
    if not named:
        return None, 0
    return max(named, key=lambda a: (S.version_key(a.version), a.app_id)), len(named)


def apply_installed(apps: List[Dict[str, Any]], org_apps: Optional[Sequence[OrgApp]]) -> List[Dict[str, Any]]:
    """Mark each library app the org has (``installed``, its ``app_id`` there, ``credential_required``). ``org_apps``
    ``None`` (the org's app list couldn't be read) leaves every app ``installed: False`` and ``app_id: None``."""
    for app in apps:
        if org_apps is None:
            app["installed"], app["app_id"], app["credential_required"] = False, None, None
            continue
        found, _n = match_org_app(app["library_id"], app["name"], org_apps)
        app["installed"] = found is not None
        app["app_id"] = found.app_id if found is not None else None
        app["credential_required"] = found.credential_required if found is not None else None
    return apps


# --- preview --------------------------------------------------------------------------------------------------------------


def _decode_app(raw: Any) -> Dict[str, Any]:
    """The app definition in ``/config``'s answer: a JSON object, its JSON text, or its base64-encoded JSON text."""
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        text = raw.strip()
        candidates: List[Any] = []
        if text.startswith("{"):
            candidates.append(lambda: json.loads(text))
        candidates.append(lambda: json.loads(base64.b64decode(text, validate=False)))
        for attempt in candidates:
            try:
                value = attempt()
            except (binascii.Error, ValueError, UnicodeDecodeError, RecursionError, TypeError):
                continue
            if isinstance(value, dict):
                return value
    raise ShuffleError("bad_answer")


def _project_action(action: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    raw_name = action.get("name")
    name = S.clean(raw_name, PREVIEW_NAME_MAX)
    if not name:
        return None
    params: List[Dict[str, Any]] = []
    all_names: List[str] = []
    secret_required = False
    raw_params = action.get("parameters") if isinstance(action.get("parameters"), list) else []
    for param in raw_params:
        if not isinstance(param, dict):
            continue
        pname = S.clean(param.get("name"), PREVIEW_NAME_MAX)
        if not pname or param.get("configuration") is True:
            continue  # a credential's or configuration field: filled by the saved credential, never listed
        all_names.append(pname)
        required = param.get("required") is True
        if required and S.SECRET_NAME.search(pname):
            secret_required = True
        if len(params) < MAX_PREVIEW_PARAMS:
            params.append({"name": pname, "required": required})
    reason: Optional[str] = None
    # The catalogue offers only actions whose name CoPilot can carry (``S.PARAM_NAME``), so the preview says so too.
    if not isinstance(raw_name, str) or S.PARAM_NAME.fullmatch(raw_name) is None:
        reason = EXCLUDED_NAME
    elif S.is_code_execution(name, all_names):
        reason = EXCLUDED_CODE
    elif secret_required:
        reason = EXCLUDED_SECRET
    destinations = [p["name"] for p in params if S.is_destination_input(p["name"], name)][:MAX_DESTINATION_INPUTS]
    return {
        "name": name,
        "label": S.clean(action.get("label") or name.replace("_", " "), S.TITLE_MAX) or name,
        "description": S.clean(action.get("description"), S.PROP_DESCRIPTION_MAX) or None,
        "parameters": params,
        "parameters_truncated": len(all_names) > len(params),
        "excluded": reason is not None,
        "excluded_reason": reason,
        "destination_inputs": destinations,
        "risk": None,
    }


def project_preview(app: Dict[str, Any], library_id: str) -> Dict[str, Any]:
    raw_actions = [a for a in app.get("actions") or [] if isinstance(a, dict)] if isinstance(app.get("actions"), list) else []
    actions: List[Dict[str, Any]] = []
    for action in raw_actions[:MAX_PREVIEW_ACTIONS]:
        projected = _project_action(action)
        if projected is not None:
            actions.append(projected)
    auth = app.get("authentication") if isinstance(app.get("authentication"), dict) else {}
    return {
        "library_id": library_id,
        "name": S.clean(app.get("name"), S.NAME_MAX) or library_id,
        "description": S.clean(app.get("description"), S.DESCRIPTION_MAX) or None,
        "categories": _strings(app.get("categories"), MAX_CATEGORIES, FACET_TEXT_MAX),
        "credential_required": auth.get("required") is True,
        "actions": actions,
        "actions_truncated": len(raw_actions) > MAX_PREVIEW_ACTIONS,
        "risk_note": RISK_NOTE,
    }


async def preview_app(target: ShuffleTarget, library_id: str) -> Dict[str, Any]:
    """An app's definition, projected (``project_preview``), read through the customer's Shuffle. Raises ``AppNotFound``
    (Shuffle doesn't know it) or ``ShuffleError``."""
    key = (target_key(target), library_id)
    hit = _cache_get(_PREVIEWS, key)
    if hit is not None:
        return _copy(hit)
    try:
        async with ShuffleClient(target) as client:
            answer = await client.get_app_config(library_id)
    except ShuffleError as exc:
        if exc.kind == "not_found":
            raise AppNotFound() from None
        raise
    if not isinstance(answer, dict) or answer.get("success") is False or answer.get("app") in (None, ""):
        raise AppNotFound()
    projected = project_preview(_decode_app(answer.get("app")), library_id)
    _cache_put(_PREVIEWS, key, projected, PREVIEW_TTL, PREVIEW_CACHE_SIZE)
    return _copy(projected)


# --- saved playbooks that use an app ----------------------------------------------------------------------------------------


async def load_reference_rows(session: AsyncSession, customer_code: str) -> List[Tuple[str, Any]]:
    """``(name, graph)`` of the saved playbooks a customer's runs may use: its own and the shared ones (read before the
    request's session is closed)."""
    from app.playbooks.models.saved import ResponsePlaybook

    rows = await session.execute(
        select(ResponsePlaybook.name, ResponsePlaybook.graph).where(
            or_(ResponsePlaybook.customer_code == customer_code, ResponsePlaybook.customer_code.is_(None)),
        ),
    )
    return [(str(name or ""), graph) for name, graph in rows.all()]


def _workflow_ref_uses(ref: Any, workflows: Sequence[Tuple[str, str]]) -> bool:
    if not isinstance(ref, str):
        return False
    named = S.name_ref(ref)
    return any(ref == wid or (named is not None and named == wname) for wid, wname in workflows)


def referencing_names(
    rows: Sequence[Tuple[str, Any]],
    app_id: str,
    app_name: str,
    workflows: Sequence[Tuple[str, str]] = (),
) -> List[str]:
    """The saved playbooks (by name, cleaned, sorted, at most ``MAX_IN_USE_NAMES``) with a Shuffle action block naming
    the app by its id or by ``name:<app name>`` (exact, as a launch resolves it), or a Shuffle workflow block naming (by
    id or ``name:``) one of ``workflows`` (``(id, name)`` of the org's workflows whose steps use the app)."""
    found: List[str] = []
    for name, graph in rows:
        nodes = graph.get("nodes") if isinstance(graph, dict) else None
        if not isinstance(nodes, list):
            continue
        for node in nodes:
            if not isinstance(node, dict):
                continue
            inputs = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}
            if node.get("type") in S.SHUFFLE_ACTION_TYPES:
                ref = inputs.get("app_id")
                uses = ref == app_id or (isinstance(ref, str) and S.name_ref(ref) == app_name)
            elif node.get("type") in S.SHUFFLE_WORKFLOW_TYPES:
                uses = _workflow_ref_uses(inputs.get("workflow_id"), workflows)
            else:
                continue
            if uses:
                shown = S.clean(name, S.NAME_MAX) or "(unnamed)"
                if shown not in found:
                    found.append(shown)
                break
    return sorted(found, key=str.casefold)[:MAX_IN_USE_NAMES]


# --- activate / deactivate ------------------------------------------------------------------------------------------------


async def _workflows_using(target: ShuffleTarget, app: OrgApp) -> List[Tuple[str, str]]:
    """``(id, name)`` of the org's workflows with a step on ``app`` (by its id, else its name), for the in-use check.
    Best effort: a workflow list that can't be read adds nothing (the action blocks are still checked)."""
    try:
        listed = await load_workflows(target)
    except ShuffleError as exc:
        logger.warning(f"Response Builder could not read Shuffle workflows for an app removal ({exc.kind})")
        return []
    wanted = _name_key(app.name)
    return [
        (wf.id, wf.name)
        for wf in listed.workflows.values()
        if app.app_id in wf.app_ids or (wanted and any(_name_key(n) == wanted for n in wf.apps))
    ]


def _refusal_text(base: str, reason: Optional[str], target: ShuffleTarget) -> str:
    if not isinstance(reason, str):
        return base
    text = S.clean(reason, REASON_MAX).rstrip(" .")
    key = target.api_key or ""
    if not text or "http" in text.lower() or (key and (key in reason or key in text)):
        return base
    return f"{base}: {text}"


async def audit_library_change(
    *,
    activate: bool,
    user: Any,
    customer_code: Optional[str],
    library_id: Optional[str],
    result: str,
    app_id: Optional[str] = None,
    app_name: Optional[str] = None,
    force: bool = False,
    playbooks_using: int = 0,
    details: str = "",
) -> None:
    """One audit row through the core helper (best effort: never raises). Shuffle's own text is never written."""
    try:
        from app.audit.models.audit import AuditResult
        from app.audit.services.audit import record_audit_event

        ok = result in ("activated", "deactivated")
        await record_audit_event(
            action="playbook.shuffle_app_activate" if activate else "playbook.shuffle_app_deactivate",
            actor_user_id=getattr(user, "id", None),
            actor_username=getattr(user, "username", None),
            customer_code=customer_code,
            entity_type="shuffle_app",
            entity_id=library_id,
            result=AuditResult.SUCCESS if ok else AuditResult.FAILURE,
            new_value={
                "library_id": library_id,
                "app_id": app_id,
                "app": app_name,
                "result": result,
                "force": bool(force),
                "playbooks_using": int(playbooks_using),
            },
            details=details or None,
        )
    except Exception as exc:  # best effort: the answer stands either way
        logger.warning(f"Response Builder could not audit a Shuffle app change ({type(exc).__name__})")


async def set_app_active(
    target: ShuffleTarget,
    library_id: str,
    activate: bool,
    user: Any,
    customer_code: str,
    force: bool = False,
    ref_rows: Sequence[Tuple[str, Any]] = (),
) -> Dict[str, Any]:
    """Add the library app to the customer's Shuffle organization (``activate``) or remove it. Returns ``{app_id, name,
    library_id, playbooks}``. Raises ``AppNotFound``, ``LibraryConflict``, ``LibraryInUse``, ``LibraryRefused`` or
    ``ShuffleError``; every outcome is audited. SB-1: never on a shared org (``ShuffleError("shared")`` before anything is
    read; the route refuses it first)."""
    require_unshared(target, "library_change")

    async def audit(result: str, app_id: Optional[str], name: Optional[str], used: int = 0, details: str = "") -> None:
        await audit_library_change(
            activate=activate,
            user=user,
            customer_code=customer_code,
            library_id=library_id,
            result=result,
            app_id=app_id,
            app_name=name,
            force=force,
            playbooks_using=used,
            details=details,
        )

    if activate:
        try:
            preview = await preview_app(target, library_id)
        except AppNotFound:
            await audit("unknown_app", None, None, details=APP_UNKNOWN)
            raise
        except ShuffleError as exc:
            await audit("shuffle_failed", None, None, details=str(exc))
            raise
        name = preview["name"]
        try:
            org = await load_org_apps(target, refresh=True)
        except ShuffleError as exc:
            await audit("shuffle_failed", None, name, details=str(exc))
            raise
        found, _n = match_org_app(library_id, name, org)
        if found is not None:  # by id, or any version by name: adding it again would make a name reference ambiguous
            await audit("already_installed", found.app_id, name, details=ALREADY_INSTALLED)
            raise LibraryConflict(ALREADY_INSTALLED, "already_installed", found.app_id)
        try:
            async with ShuffleClient(target) as client:
                done, reason = await client.toggle_app(library_id, True)
        except ShuffleError as exc:
            await audit("unknown_app" if exc.kind == "not_found" else "shuffle_failed", None, name, details=str(exc))
            if exc.kind == "not_found":
                raise AppNotFound() from None
            raise
        if not done:
            await audit("refused", None, name, details=ACTIVATE_REFUSED)
            raise LibraryRefused(_refusal_text(ACTIVATE_REFUSED, reason, target))
        forget_org(target)
        await audit("activated", library_id, name)
        return {"app_id": library_id, "name": name, "library_id": library_id, "playbooks": []}

    try:
        org = await load_org_apps(target, refresh=True)
    except ShuffleError as exc:
        await audit("shuffle_failed", None, None, details=str(exc))
        raise
    found = next((a for a in org if a.app_id == library_id), None)
    if found is None:
        # Not there by id: the org may hold the public app under another id; find it by the library's name.
        try:
            preview = await preview_app(target, library_id)
        except AppNotFound:
            await audit("not_installed", None, None, details=NOT_INSTALLED)
            raise LibraryConflict(NOT_INSTALLED, "not_installed") from None
        except ShuffleError as exc:
            await audit("shuffle_failed", None, None, details=str(exc))
            raise
        found, count = match_org_app(library_id, preview["name"], org)
        if found is None or count > 1:
            code = "name_ambiguous" if count > 1 else "not_installed"
            text = NAME_AMBIGUOUS if count > 1 else NOT_INSTALLED
            await audit(code, None, preview["name"], details=text)
            raise LibraryConflict(text, code)
    names = referencing_names(ref_rows, found.app_id, found.name, await _workflows_using(target, found))
    if names and not force:
        await audit("in_use", found.app_id, found.name, used=len(names), details=IN_USE)
        raise LibraryInUse(names)
    try:
        async with ShuffleClient(target) as client:
            done, reason = await client.toggle_app(found.app_id, False)
    except ShuffleError as exc:
        await audit("shuffle_failed", found.app_id, found.name, used=len(names), details=str(exc))
        raise
    if not done:
        await audit("refused", found.app_id, found.name, used=len(names), details=DEACTIVATE_REFUSED)
        raise LibraryRefused(_refusal_text(DEACTIVATE_REFUSED, reason, target))
    forget_org(target)
    await audit("deactivated", found.app_id, found.name, used=len(names))
    return {"app_id": found.app_id, "name": found.name, "library_id": library_id, "playbooks": names}


# --- the catalogue's credential link -----------------------------------------------------------------------------------------


def credential_setup_url(target: ShuffleTarget, app: Any) -> Optional[str]:
    """Shuffle's page where an admin saves an app's credential, only when the app needs one and none is saved.
    ``PLAYBOOKS_SHUFFLE_UI_URL`` names Shuffle's UI when it is not at the API's address."""
    if not getattr(app, "credential_required", False) or getattr(app, "credentials", None):
        return None
    base = _usable_url(os.environ.get("PLAYBOOKS_SHUFFLE_UI_URL")) or _usable_url(target.base_url)
    if not base:
        return None
    return f"{base}/admin?tab=app_auth"
