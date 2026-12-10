"""The Response Builder's own Shuffle client (SH1). Core CoPilot's Shuffle code is never edited or called for this.

Every call names the customer's Shuffle organization (``Org-Id``) and carries the deployment's Shuffle key
(``Authorization: Bearer``); the key reaches every organization, so the org is always the one mapped to the *run's*
customer (``resolve_target``), never the connector's own and never one a request names.

SB-1, one customer per organization: an org another customer's mapping also names (disabled or not), or the connector's
own parent org (``connector_extra_data``), is *shared*: its runners, credentials, workflows and data may be another
customer's. ``resolve_target`` refuses it (``ShuffleError("shared")``, a fixed text and a 409 on the routes) before
any Shuffle call, so no surface lists or runs anything of it. ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG=true`` (off by
default, read at each call) lets it through as ``ShuffleTarget.shared``: its apps run on Shuffle Cloud or a runner the
block names, and its workflows are never listed or run (``require_unshared``). The database verdict is read with the
mapping on every call (no cache), so an org that just became shared is never used again.

SB-14: an org with sub-organizations (an MSSP parent: Shuffle's ``child_orgs``) is shared too, but only Shuffle knows
that, so ``resolve_target`` stays database-only (SB-1's refusal still comes before any Shuffle call) and
``check_org_family(target, purpose)`` asks ``GET /getinfo`` (``domain.shuffle.org_family_from_info``) once the caller
has closed its DB session or ended its transaction. Its verdict is cached per org (``FAMILY_TTL_SECONDS``; a failed
read ``FAMILY_FAILURE_SECONDS``), apart from SB-4's usage verdict. An org with sub-organizations is refused as SB-1
refuses (``ShuffleError("shared_family")``: a shared kind, its own text), or comes back ``shared=True`` under
``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``. When Shuffle can't tell, CoPilot fails closed
(``ShuffleError("family_unknown")``, a 502 on the routes), except that ``read`` accepts an org confirmed isolated
within ``FAMILY_STALE_SECONDS`` and ``cached`` (a dry run, the template library) never asks Shuffle. No org id is ever
logged. The key is never logged,
returned or stored: ``ShuffleTarget`` keeps it out of its ``repr`` and every failure is a ``ShuffleError`` whose text is
fixed (``domain.shuffle``), logged by class, path template and status only.

Transport rules: ``trust_env=False`` (no host proxy carries the key), no redirects (a 3xx is no answer), a timeout per
call, ``Accept-Encoding: identity`` with any other ``Content-Encoding`` refused (httpx would inflate it without a
limit), and the body read raw under a byte cap. TLS is verified unless ``PLAYBOOKS_SHUFFLE_VERIFY_TLS=false`` (an
on-premises Shuffle with a self-signed certificate).

``tools/call`` is never used: Shuffle Cloud routes it through its AI agent (not deterministic, AI-quota-bound). Actions
run through one-step helper workflows (``services.shuffle_blocks``).

SB-3: ``execution_record`` reads Shuffle's record of one execution (GET only; status, steps and a scrubbed result,
never its authorization) and ``abort_execution`` asks Shuffle to stop one (a read block's run only).

SB-5: ``datastore_get`` / ``datastore_list`` / ``datastore_set`` / ``datastore_delete`` reach the org's datastore through
Shuffle's cache API (``/api/v1/orgs/{org}/get_cache|list_cache|set_cache|delete_cache``): no app run, no workflow. The
org in the path, in the body and in ``Org-Id`` is always the target's (``resolve_target``); a shared org is refused
(``require_unshared('data')``) before anything is sent; a 429 is ``datastore_rate_limited`` (nothing was done; never
retried, never the app-run memory). No key, value or category is ever logged.

SB-17: ``datastore_page`` reads one page of ``list_cache`` for the read-only browse routes (a category's keys, or
every category's newest keys and the org's category names), following Shuffle's own cursor; same refusals and 429.

SB-26: ``list_files`` / ``file_meta`` / ``file_content`` read the org's files (GETs only: never an upload, edit, delete,
config or share), refused on a shared org (``require_unshared('data')``) before anything is sent; a 429 is
``files_rate_limited``. A file's content is streamed raw and hashed as it comes (``FileRead``); none of it is logged.

SB-27: ``list_usecases`` reads Shuffle's use-case list (``GET /api/v1/workflows/usecases``, one static list Shuffle serves
to every org), refused on a shared org (``require_unshared('data')``) before anything is sent; a 429 is
``usecases_rate_limited``. Never a use-case's own route (``/workflows/usecases/{key}`` writes the org's interests).
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import re
import time
import weakref
from collections import OrderedDict
from dataclasses import dataclass
from dataclasses import field
from dataclasses import replace
from typing import Any
from typing import AsyncIterator
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple
from urllib.parse import quote
from urllib.parse import urlencode
from urllib.parse import urlsplit

import httpx
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.playbooks.domain import shuffle as S
from app.playbooks.domain import shuffle_usecases as U

#: Tests install an ``httpx.MockTransport`` here; ``None`` is the real network.
_TRANSPORT: Optional[httpx.AsyncBaseTransport] = None

#: Default per-call limits (seconds) and body caps (bytes). ``CALL_TIMEOUT`` bounds each read operation; the whole call
#: (connect, send, every chunk of the body) is bounded by ``CALL_DEADLINE`` (``LARGE_CALL_DEADLINE`` for a large read),
#: so a Shuffle that trickles a body can't hold a call (and the single-flight lock above it) for long.
CALL_TIMEOUT = 15.0
CONNECT_TIMEOUT = 5.0
CALL_DEADLINE = 25.0
LARGE_CALL_DEADLINE = 60.0
SMALL_CAP = 4 * 1024 * 1024
LARGE_CAP = 32 * 1024 * 1024
#: The most MCP ``tools/list`` pages followed for one app.
MAX_TOOL_PAGES = 10
#: The most executions (with their polling) CoPilot keeps open at once per org.
MAX_CONCURRENT_RUNS_PER_ORG = 4

#: ShuffleError kind -> fixed text.
TEXTS: Dict[str, str] = {
    "not_configured": S.NOT_CONFIGURED,
    "not_mapped": S.NOT_MAPPED,
    "multi_mapped": S.MULTI_MAPPED,
    "unreachable": S.UNREACHABLE,
    "key_rejected": S.KEY_REJECTED,
    "bad_answer": S.BAD_ANSWER,
    "timeout": S.TIMEOUT,
    "not_found": S.NOT_FOUND,
    "refused": S.REFUSED,
    "limit": S.HARD_LIMIT,
    "rate_limited": S.RATE_LIMITED,
    # SB-5: a 429 from the datastore API (nothing was stored, read or deleted).
    "datastore_rate_limited": S.DATASTORE_RATE_LIMITED,
    # SB-8: a 429 on the credential re-check (nothing re-read, nothing patched).
    "credentials_rate_limited": S.CREDENTIALS_RATE_LIMITED,
    # SB-6: a 429 on a workflow's executions listing (nothing was read, nothing was run).
    "runs_rate_limited": S.RUNS_RATE_LIMITED,
    "runs_too_large": S.RUNS_TOO_LARGE,
    # SB-28: a 429 on the org's notifications listing (nothing was read).
    "notifications_rate_limited": S.NOTIFICATIONS_RATE_LIMITED,
    # SB-26: the org's files: a 429 (nothing read), the listing refused (key or admin), a file another org's or the key
    # can't read, a Shuffle without the files API, and a file whose stored content was gone.
    "files_rate_limited": S.FILES_RATE_LIMITED,
    "files_refused": S.FILES_LIST_REFUSED,
    "file_not_readable": S.FILE_NOT_READABLE,
    "files_unsupported": S.FILES_UNSUPPORTED,
    "file_content_missing": S.FILE_CHANGED,
    # SB-27: a 429 on Shuffle's use-case list (nothing read).
    "usecases_rate_limited": U.USECASES_RATE_LIMITED,
    "shared": S.SHARED_ORG,
    "shared_workflows": S.SHARED_ORG_WORKFLOWS,
    "shared_no_cloud": S.SHARED_ORG_NO_CLOUD,
    # SB-14: Shuffle couldn't say whether the org has sub-organizations (neither a setup nor a shared kind: a 502, retryable).
    "family_unknown": S.ORG_FAMILY_UNKNOWN,
    # SB-14: Shuffle says the org has sub-organizations (shared, with its own remedy: map a sub-organization).
    "shared_family": S.SHARED_ORG_SUBORGS,
}
#: SB-1: the kinds that mean "this customer's org is shared with another customer" (each a fixed text). SB-14's
#: ``shared_family`` (the org has sub-organizations) is one of them: the same refusal and code, its own text.
SHARED_KINDS = frozenset({"shared", "shared_workflows", "shared_no_cloud", "shared_family"})
#: Kinds that mean "no Shuffle for this customer" (a 409 on the routes) rather than "Shuffle failed" (a 502).
SETUP_KINDS = frozenset({"not_configured", "not_mapped", "multi_mapped"}) | SHARED_KINDS

_HARD_LIMIT = re.compile(r"app runs hard limit|exceeded app runs", re.IGNORECASE)


class ShuffleError(Exception):
    """A Shuffle call that failed, as one of ``TEXTS``' kinds. ``str()`` is the fixed text, never Shuffle's."""

    def __init__(self, kind: str, *, status: Optional[int] = None, over_cap: bool = False) -> None:
        self.kind = kind if kind in TEXTS else "bad_answer"
        #: The HTTP status Shuffle answered with when that is what failed (``raise_for_status``), else ``None``. SB-6 tells
        #: a 429 apart from a 5xx by it; the kind and text are unchanged for every other caller.
        self.status = status
        #: The body passed the read's cap (``_read``; kind ``bad_answer``). SB-6 words it as "too large".
        self.over_cap = over_cap
        super().__init__(TEXTS[self.kind])

    def __str__(self) -> str:
        return TEXTS[self.kind]


@dataclass(frozen=True)
class ShuffleTarget:
    """Where a call goes: the Shuffle base URL, the customer's org, and the key (never in ``repr``)."""

    base_url: str
    org_id: str
    api_key: str = field(repr=False)
    #: SB-1: the org is shared with another customer and CoPilot uses it only under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``
    #: (Cloud or a named runner; no workflow). Not part of ``target_key``: the org's answers are the same either way.
    shared: bool = False
    #: SB-14: why a ``shared`` target is shared: ``""`` (SB-1's database rule), ``"suborgs"`` (Shuffle says the org has
    #: sub-organizations) or ``"unconfirmed"`` (Shuffle couldn't say, under the opt-in, for a read only). Words the
    #: status and refusals; never compared, never part of ``target_key``.
    shared_reason: str = field(default="", compare=False)


def allow_shared_org() -> bool:
    """SB-1: ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``, read at each call: only ``true``/``1``/``yes``/``on`` allow a shared
    org (with its restrictions); anything else, or unset, refuses it."""
    return str(os.environ.get("PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG", "")).strip().lower() in ("true", "1", "yes", "on")


def shared_kind(target: "ShuffleTarget") -> str:
    """SB-14: the ``ShuffleError`` kind that refuses ``target`` as shared: ``shared_family`` for an org Shuffle says has
    sub-organizations, ``family_unknown`` for one shared only because Shuffle couldn't say (retryable), else SB-1's
    ``shared``."""
    reason = getattr(target, "shared_reason", "")
    if reason == "suborgs":
        return "shared_family"
    if reason == "unconfirmed":
        return "family_unknown"
    return "shared"


def require_unshared(target: "ShuffleTarget", purpose: str) -> None:
    """SB-1: refuse ``purpose`` on a shared org (only reachable under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``):
    ``workflows`` (listing, reading or running the org's workflows) raises ``shared_workflows``; ``library_change``
    (adding or removing an app) and ``data`` (any org data store) raise ``shared_kind(target)`` (SB-1's ``shared``,
    SB-14's ``shared_family``, or ``family_unknown`` when Shuffle couldn't say); ``apps`` is allowed. A no-op for an
    org only this customer has."""
    if not getattr(target, "shared", False):
        return
    if purpose == "apps":
        return
    if purpose == "workflows":
        raise ShuffleError("shared_workflows")
    raise ShuffleError(shared_kind(target))


def target_key(target: "ShuffleTarget") -> Tuple[str, str]:
    """``(org id, digest of the URL and key)``: what every per-org memory is keyed by, so one org's answer is never used
    for another and a rotated key reads afresh."""
    digest = hashlib.sha256(f"{target.base_url}\0{target.api_key}".encode("utf-8")).hexdigest()
    return target.org_id, digest


# --- SH3: "Shuffle refused a run for this org's app-run limit", remembered for a while -------------------------------
#: key -> monotonic expiry. Set where the refusal is recognised (``ShuffleClient.execute``), cleared by a run that starts.
_RUNS_BLOCKED: "OrderedDict[Tuple[str, str], float]" = OrderedDict()
_RUNS_BLOCKED_MAX = 256


def note_runs_blocked(target: "ShuffleTarget") -> None:
    key = target_key(target)
    _RUNS_BLOCKED[key] = time.monotonic() + float(S.RUNS_BLOCKED_SECONDS)
    _RUNS_BLOCKED.move_to_end(key)
    while len(_RUNS_BLOCKED) > _RUNS_BLOCKED_MAX:
        _RUNS_BLOCKED.popitem(last=False)


def clear_runs_blocked(target: "ShuffleTarget") -> None:
    _RUNS_BLOCKED.pop(target_key(target), None)


def runs_blocked_noted(target: "ShuffleTarget") -> bool:
    """Whether Shuffle refused a run for this org's app-run limit within ``RUNS_BLOCKED_SECONDS`` (and no run started
    since)."""
    key = target_key(target)
    expires = _RUNS_BLOCKED.get(key)
    if expires is None:
        return False
    if time.monotonic() >= expires:
        _RUNS_BLOCKED.pop(key, None)
        return False
    return True


# --- SB-14: whether the org has sub-organizations (``GET /getinfo``), remembered for a while ---------------------------
#: How long a verdict is kept, how long a failed read waits before the next try, how long an org confirmed isolated
#: still serves ``read`` callers while Shuffle can't be read, and the most one read may take (seconds).
FAMILY_TTL_SECONDS = 300.0
FAMILY_FAILURE_SECONDS = 30.0
FAMILY_STALE_SECONDS = 3600.0
FAMILY_PROBE_SECONDS = 8.0
#: ``strict``: a fresh verdict only (run-time blocks, approvals, an outcome check, adding or removing an app);
#: ``read``: also an isolated verdict up to ``FAMILY_STALE_SECONDS`` old (the builder's reads, ``/validate``, a launch);
#: ``cached``: memory only, never a Shuffle call (a dry run, the template library).
FAMILY_PURPOSES = ("strict", "read", "cached")
_FAMILY_MAX = 256


@dataclass(frozen=True)
class FamilyMemo:
    """SB-14: what CoPilot last learned of an org's sub-organizations: ``verdict`` (``None``: never told), when it was
    told (``definite_at``, monotonic), until when it is fresh (``expires``) and until when a failed read is not retried
    (``failed_until``)."""

    verdict: Optional[bool]
    definite_at: Optional[float]
    expires: float
    failed_until: float


_FAMILY: "OrderedDict[Tuple[str, str], FamilyMemo]" = OrderedDict()
#: Held weakly, as the run semaphores are: one probe per org (and event loop) at a time.
_FAMILY_LOCKS: "weakref.WeakValueDictionary[Tuple[str, str, int], asyncio.Lock]" = weakref.WeakValueDictionary()


def remember_org_family(target: "ShuffleTarget", verdict: Optional[bool]) -> None:
    """SB-14: record a probe's verdict for ``target``'s org (``None``: the read failed; an earlier verdict is kept, and
    the next read waits ``FAMILY_FAILURE_SECONDS``)."""
    key = target_key(target)
    now = time.monotonic()
    if verdict is not None:
        memo = FamilyMemo(bool(verdict), now, now + float(FAMILY_TTL_SECONDS), 0.0)
    else:
        prev = _FAMILY.get(key)
        memo = FamilyMemo(
            prev.verdict if prev else None,
            prev.definite_at if prev else None,
            prev.expires if prev else 0.0,
            now + float(FAMILY_FAILURE_SECONDS),
        )
    _FAMILY[key] = memo
    _FAMILY.move_to_end(key)
    _evict_family()


def _evict_family() -> None:
    """Keep ``_FAMILY`` within ``_FAMILY_MAX``: the oldest entry that is *not* a "has sub-organizations" verdict goes
    first, so a known parent org is forgotten only when every remembered org is one."""
    while len(_FAMILY) > _FAMILY_MAX:
        victim = next((k for k, m in _FAMILY.items() if m.verdict is not True), None)
        if victim is None:
            _FAMILY.popitem(last=False)
        else:
            _FAMILY.pop(victim, None)


def family_cached(target: "ShuffleTarget") -> Optional[bool]:
    """SB-14: the org's fresh verdict (within ``FAMILY_TTL_SECONDS``), or ``None``. Memory only."""
    memo = _FAMILY.get(target_key(target))
    if memo is None or memo.verdict is None or time.monotonic() >= memo.expires:
        return None
    return memo.verdict


def forget_org_family(target: "ShuffleTarget") -> None:
    """SB-14: an admin's refresh: the org's verdict is expired, not dropped, so the next check asks Shuffle at once
    (no failure wait either), while what CoPilot knew still counts if that read fails: a known parent stays refused,
    and an org confirmed isolated within ``FAMILY_STALE_SECONDS`` still serves ``read`` callers."""
    key = target_key(target)
    memo = _FAMILY.get(key)
    if memo is not None:
        _FAMILY[key] = replace(memo, expires=0.0, failed_until=0.0)


def reset_org_family() -> None:
    """SB-14: forget every org's verdict (tests, ``shuffle_catalogue._reset_caches``)."""
    _FAMILY.clear()
    _FAMILY_LOCKS.clear()


def _family_lock(key: Tuple[str, str]) -> asyncio.Lock:
    lk = (key[0], key[1], id(asyncio.get_running_loop()))
    lock = _FAMILY_LOCKS.get(lk)
    if lock is None:
        lock = asyncio.Lock()
        _FAMILY_LOCKS[lk] = lock
    return lock


async def _probe_family(target: "ShuffleTarget") -> Optional[bool]:
    """SB-14: ask ``GET /getinfo`` (one read per org at a time, at most ``FAMILY_PROBE_SECONDS``) whether the org has
    sub-organizations, remember the verdict and return it; ``None`` when it can't be told (logged by kind or class,
    never an id). A failed read is not retried for ``FAMILY_FAILURE_SECONDS``."""
    key = target_key(target)
    lock = _family_lock(key)
    async with lock:
        memo = _FAMILY.get(key)
        now = time.monotonic()
        if memo is not None and memo.verdict is not None and now < memo.expires:
            return memo.verdict
        if memo is not None and now < memo.failed_until:
            return None
        verdict: Optional[bool] = None
        try:
            async with asyncio.timeout(float(FAMILY_PROBE_SECONDS)):
                async with ShuffleClient(target) as client:
                    data = await client.get_info()
            verdict = S.org_family_from_info(data, target.org_id)
            if verdict is None:
                logger.warning("Response Builder Shuffle org check failed (no verdict for the organization)")
        except ShuffleError as exc:
            logger.warning(f"Response Builder Shuffle org check failed ({exc.kind})")
        except Exception as exc:
            logger.warning(f"Response Builder Shuffle org check failed ({type(exc).__name__})")
        remember_org_family(target, verdict)
        return verdict


def _as_shared(target: "ShuffleTarget") -> "ShuffleTarget":
    """An org Shuffle says has sub-organizations: refused (``shared_family``), or ``shared`` under the opt-in."""
    if not allow_shared_org():
        raise ShuffleError("shared_family")
    return replace(target, shared=True, shared_reason="suborgs")


async def check_org_family(target: "ShuffleTarget", purpose: str = "strict") -> "ShuffleTarget":
    """SB-14: ``target`` once Shuffle's word on its org's sub-organizations is applied. Call it after the caller's DB
    session is closed, or its transaction ended (it may ask Shuffle). An org with sub-organizations raises
    ``ShuffleError("shared_family")`` (SB-1's refusal and code, its own text), or comes back ``shared=True`` (every SB-1
    limit then applies; ``shared_reason="suborgs"``) under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``; one without comes
    back unchanged. When Shuffle can't tell: a remembered "has sub-organizations" still counts; ``read`` accepts an org
    confirmed isolated within ``FAMILY_STALE_SECONDS``; otherwise ``family_unknown``, except that under the opt-in a
    ``read`` gets ``shared=True`` with ``shared_reason="unconfirmed"`` (``strict`` still raises: an approval, a block
    or an app change waits for Shuffle rather than act on a guess). ``cached`` never asks Shuffle: a remembered "has
    sub-organizations" counts, anything else passes. A target already ``shared`` (SB-1, under the opt-in) is returned
    at once."""
    if purpose not in FAMILY_PURPOSES:
        raise ValueError(f"unknown purpose {purpose!r}")
    if target.shared:
        return target
    key = target_key(target)
    memo = _FAMILY.get(key)
    if purpose == "cached":
        return _as_shared(target) if memo is not None and memo.verdict is True else target
    verdict = family_cached(target)
    if verdict is None:
        verdict = await _probe_family(target)
    if verdict is True:
        return _as_shared(target)
    if verdict is False:
        return target
    memo = _FAMILY.get(key)
    if memo is not None and memo.verdict is True:
        return _as_shared(target)
    if (
        purpose == "read"
        and memo is not None
        and memo.verdict is False
        and memo.definite_at is not None
        and time.monotonic() - memo.definite_at <= float(FAMILY_STALE_SECONDS)
    ):
        return target
    if purpose == "read" and allow_shared_org():
        return replace(target, shared=True, shared_reason="unconfirmed")
    raise ShuffleError("family_unknown")


def _verify_tls() -> bool:
    return str(os.environ.get("PLAYBOOKS_SHUFFLE_VERIFY_TLS", "true")).strip().lower() not in ("false", "0", "no", "off")


def _usable_url(url: Any) -> Optional[str]:
    if not isinstance(url, str) or not url.strip():
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        return None
    return url.strip().rstrip("/")


def _field(row: Any, name: str) -> Any:
    return row.get(name) if isinstance(row, dict) else getattr(row, name, None)


async def resolve_target(session: AsyncSession, customer_code: Optional[str]) -> ShuffleTarget:
    """The Shuffle target for ``customer_code``: the connector's URL and key, and the one enabled org mapped to the
    customer (exact case). Raises ``ShuffleError`` (``not_configured``, ``not_mapped``, ``multi_mapped``; SB-1:
    ``shared`` when another customer's mapping, enabled or not, names the org, or it is the connector's parent org, and
    ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG`` is off; with it on the target comes back ``shared=True``). Every mapping is
    read (one row per customer) and filtered here, so the verdict is never stale; nothing about another customer or an
    org is logged."""
    from app.connectors.utils import get_connector_info_from_db
    from app.db.universal_models import CustomerShuffleIntegration

    if not customer_code:
        raise ShuffleError("not_mapped")
    row = await get_connector_info_from_db("Shuffle", session)
    base = _usable_url(_field(row, "connector_url")) if row else None
    key = _field(row, "connector_api_key") if row else None
    if not base or not isinstance(key, str) or not key.strip():
        raise ShuffleError("not_configured")
    # SB-1: every customer's mapping (read only; one row per customer), so a shared org is seen on every call.
    result = await session.execute(
        select(
            CustomerShuffleIntegration.customer_code,
            CustomerShuffleIntegration.shuffle_org_id,
            CustomerShuffleIntegration.enabled,
        ),
    )
    rows = [tuple(mapping) for mapping in result.all()]
    orgs = {str(org) for code, org, enabled in rows if code == customer_code and enabled and org}
    if not orgs:
        raise ShuffleError("not_mapped")
    if len(orgs) > 1:
        raise ShuffleError("multi_mapped")
    org = next(iter(orgs))
    if not S.SHUFFLE_ID.fullmatch(org):
        raise ShuffleError("not_mapped")
    shared = S.org_shared(customer_code, org, rows, _field(row, "connector_extra_data"))
    if shared and not allow_shared_org():
        raise ShuffleError("shared")
    return ShuffleTarget(base_url=base, org_id=org, api_key=key.strip(), shared=shared)


def _id(value: Any) -> str:
    """A Shuffle id for a path, or ``not_found`` (never a path segment CoPilot didn't check)."""
    if not isinstance(value, str) or not S.SHUFFLE_ID.fullmatch(value):
        raise ShuffleError("not_found")
    return quote(value, safe="")


#: Held weakly: a semaphore lives exactly as long as someone holds or waits for it (each holder keeps a reference), so
#: the map never grows without bound and is never cleared under a holder (which would let a second semaphore admit
#: more than ``MAX_CONCURRENT_RUNS_PER_ORG`` runs).
_RUN_SEMAPHORES: "weakref.WeakValueDictionary[Tuple[str, int], asyncio.Semaphore]" = weakref.WeakValueDictionary()


def run_slot(org_id: str) -> asyncio.Semaphore:
    """This event loop's semaphore bounding concurrent executions in ``org_id``. Keep the returned object while waiting
    for and holding a slot."""
    key = (org_id, id(asyncio.get_running_loop()))
    sem = _RUN_SEMAPHORES.get(key)
    if sem is None:
        sem = asyncio.Semaphore(MAX_CONCURRENT_RUNS_PER_ORG)
        _RUN_SEMAPHORES[key] = sem
    return sem


# --- SB-23: read slots per organization, under a small cap for the whole process ---------------------------------------
#: ``(kind, org id, URL/key digest, loop)`` -> the org's slots of that kind; ``(kind, loop)`` -> the process's cap of that
#: kind. Held weakly, as ``run_slot``'s are: a semaphore lives exactly as long as someone holds or waits for it.
_READ_SLOTS: "weakref.WeakValueDictionary[Tuple[str, str, str, int], asyncio.Semaphore]" = weakref.WeakValueDictionary()
_READ_CAPS: "weakref.WeakValueDictionary[Tuple[str, int], asyncio.Semaphore]" = weakref.WeakValueDictionary()


class ReadSlotBusy(Exception):
    """A read slot (the org's, or the process's cap) stayed taken for the whole wait: nothing was asked."""


def read_slot(kind: str, target: "ShuffleTarget", per_org: int) -> asyncio.Semaphore:
    """This event loop's ``kind`` read slots for ``target``'s org (``per_org`` at once), keyed like every per-org memory
    (``target_key``). Keep the returned object while waiting for and holding a slot."""
    key = (kind, *target_key(target), id(asyncio.get_running_loop()))
    sem = _READ_SLOTS.get(key)
    if sem is None:
        sem = asyncio.Semaphore(per_org)
        _READ_SLOTS[key] = sem
    return sem


def read_cap(kind: str, in_process: int) -> asyncio.Semaphore:
    """This event loop's cap on ``kind`` reads across every org (``in_process`` at once)."""
    key = (kind, id(asyncio.get_running_loop()))
    sem = _READ_CAPS.get(key)
    if sem is None:
        sem = asyncio.Semaphore(in_process)
        _READ_CAPS[key] = sem
    return sem


@contextlib.asynccontextmanager
async def holding_read_slot(kind: str, target: "ShuffleTarget", *, per_org: int, in_process: int, wait: float) -> AsyncIterator[None]:
    """SB-23: hold one of ``target``'s org ``kind`` read slots and one of the process's, waiting at most ``wait`` seconds
    for both together (else ``ReadSlotBusy``, holding nothing). The org's slot is taken first: an org's queued reads wait
    on their own org and never sit on the process's cap, so one customer's slow Shuffle can't make another's read busy.
    Whatever was taken is released on a timeout, an error, a cancellation and on exit."""
    org_slot = read_slot(kind, target, per_org)
    cap = read_cap(kind, in_process)
    held: List[asyncio.Semaphore] = []
    try:
        async with asyncio.timeout(wait):
            await org_slot.acquire()
            held.append(org_slot)
            await cap.acquire()
            held.append(cap)
    except TimeoutError:
        for sem in reversed(held):
            sem.release()
        raise ReadSlotBusy() from None
    except BaseException:
        for sem in reversed(held):
            sem.release()
        raise
    try:
        yield
    finally:
        for sem in reversed(held):
            sem.release()


def raise_for_status(status: int, method: str, template: str) -> None:
    """Shuffle's error statuses as ``ShuffleError`` (401/403 ``key_rejected``, 404 ``not_found``, 429 and 5xx
    ``unreachable``); any other status returns. SB-4: an execute maps its own 429 first (``rate_limited``)."""
    if status in (401, 403):
        logger.warning(f"Response Builder Shuffle {method} {template} answered {status}")
        raise ShuffleError("key_rejected", status=status)
    if status == 404:
        raise ShuffleError("not_found", status=status)
    if status == 429 or status >= 500:
        logger.warning(f"Response Builder Shuffle {method} {template} answered {status}")
        raise ShuffleError("unreachable", status=status)


def is_hard_limit(data: Any) -> bool:
    """Whether Shuffle's answer is its app-run limit refusal (``{"success": false, "reason": "... exceeded app runs hard
    limit ..."}``), whatever status it came with."""
    if not isinstance(data, dict) or data.get("success") is not False:
        return False
    reason = data.get("reason")
    return isinstance(reason, str) and _HARD_LIMIT.search(reason[:2000]) is not None


class ShuffleClient:
    """One customer's Shuffle (``async with ShuffleClient(target) as client``)."""

    def __init__(self, target: ShuffleTarget, *, timeout: float = CALL_TIMEOUT) -> None:
        self._target = target
        self._timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None
        #: The size of the last body ``_request`` read (SB-3 bounds an executions listing's pages by it).
        self.last_body_bytes = 0

    async def __aenter__(self) -> "ShuffleClient":
        self._client = httpx.AsyncClient(
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(self._timeout, connect=CONNECT_TIMEOUT),
            verify=_verify_tls(),
            transport=_TRANSPORT,
        )
        return self

    async def __aexit__(self, *exc: Any) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self._target.api_key}",
            "Org-Id": self._target.org_id,
            "Accept": "application/json",
            "Accept-Encoding": "identity",
        }

    async def _read(self, method: str, url: str, body: Any, cap: int) -> Tuple[int, bytes]:
        assert self._client is not None
        async with self._client.stream(method, url, headers=self._headers(), json=body) as resp:
            status = resp.status_code
            if 300 <= status < 400:
                raise ShuffleError("bad_answer")
            encoding = (resp.headers.get("content-encoding") or "identity").strip().lower()
            if encoding not in ("", "identity"):
                raise ShuffleError("bad_answer")
            chunks: List[bytes] = []
            size = 0
            async for chunk in resp.aiter_raw():
                size += len(chunk)
                if size > cap:
                    raise ShuffleError("bad_answer", over_cap=True)
                chunks.append(chunk)
        return status, b"".join(chunks)

    async def _request(
        self,
        method: str,
        path: str,
        template: str,
        *,
        body: Any = None,
        cap: int = SMALL_CAP,
        raise_status: bool = True,
    ) -> Tuple[int, Any]:
        """``(status, parsed JSON)``. A redirect, an encoded or over-cap body, a timeout (each read, or the whole call's
        deadline) or a transport failure raise ``ShuffleError``. With ``raise_status`` a 401/403, 404, 429 or 5xx raise
        too, and so does a body that isn't JSON; without it the caller maps the status, and an error status's body that
        isn't JSON reads as ``None``."""
        if self._client is None:
            raise ShuffleError("unreachable")
        url = f"{self._target.base_url}{path}"
        deadline = LARGE_CALL_DEADLINE if cap > SMALL_CAP else CALL_DEADLINE
        try:
            # ``asyncio.timeout``, not ``wait_for``: on 3.11 ``wait_for`` can swallow a cancel that lands as the read
            # completes, and a run cancel (R17) must stop a read block's polling.
            async with asyncio.timeout(deadline):
                status, raw = await self._read(method, url, body, cap)
        except ShuffleError as exc:
            logger.warning(f"Response Builder Shuffle {method} {template} failed ({exc.kind})")
            raise
        except (httpx.TimeoutException, asyncio.TimeoutError):
            logger.warning(f"Response Builder Shuffle {method} {template} timed out")
            raise ShuffleError("timeout") from None
        except httpx.HTTPError as exc:
            logger.warning(f"Response Builder Shuffle {method} {template} failed ({type(exc).__name__})")
            raise ShuffleError("unreachable") from None
        self.last_body_bytes = len(raw)
        if raise_status:
            raise_for_status(status, method, template)
        if not raw.strip():
            return status, None
        try:
            return status, json.loads(raw)
        except (ValueError, UnicodeDecodeError, RecursionError):
            if not raise_status and not 200 <= status < 300:
                return status, None
            logger.warning(f"Response Builder Shuffle {method} {template} answered {status} with no JSON")
            raise ShuffleError("bad_answer") from None

    async def _ok(self, method: str, path: str, template: str, *, body: Any = None, cap: int = SMALL_CAP) -> Any:
        status, data = await self._request(method, path, template, body=body, cap=cap)
        if not 200 <= status < 300:
            logger.warning(f"Response Builder Shuffle {method} {template} answered {status}")
            raise ShuffleError("refused")
        return data

    # --- reads -------------------------------------------------------------------------------------------------------

    async def list_apps(self) -> List[Dict[str, Any]]:
        data = await self._ok("GET", "/api/v1/apps", "/api/v1/apps", cap=LARGE_CAP)
        if not isinstance(data, list):
            raise ShuffleError("bad_answer")
        return [a for a in data if isinstance(a, dict)]

    async def tools_list(self, app_id: str) -> List[Dict[str, Any]]:
        """An app's actions as MCP tools (``tools/list`` only), following ``nextCursor``."""
        path = f"/api/v1/apps/{_id(app_id)}/mcp"
        tools: List[Dict[str, Any]] = []
        cursor: Optional[str] = None
        for page in range(MAX_TOOL_PAGES):
            params: Dict[str, Any] = {"cursor": cursor} if cursor else {}
            body = {"jsonrpc": "2.0", "id": page + 1, "method": "tools/list", "params": params}
            data = await self._ok("POST", path, "/api/v1/apps/{id}/mcp", body=body)
            if not isinstance(data, dict):
                raise ShuffleError("bad_answer")
            if data.get("error") is not None:
                raise ShuffleError("refused")
            result = data.get("result")
            if not isinstance(result, dict) or not isinstance(result.get("tools"), list):
                raise ShuffleError("bad_answer")
            tools.extend(t for t in result["tools"] if isinstance(t, dict))
            nxt = result.get("nextCursor")
            if not isinstance(nxt, str) or not nxt or nxt == cursor:
                break
            cursor = nxt
        return tools

    async def get_app_config(self, app_id: str) -> Any:
        """SH7a: an app's definition (``GET /apps/{id}/config``), also for a public app the org hasn't activated. The
        answer's ``app`` is Shuffle's (base64) JSON of the app; ``services.shuffle_library`` decodes and bounds it."""
        return await self._ok(
            "GET",
            f"/api/v1/apps/{_id(app_id)}/config?openapi=false",
            "/api/v1/apps/{id}/config",
            cap=LARGE_CAP,
        )

    async def list_credentials(self, *, rate_limit_kind: Optional[str] = None) -> List[Dict[str, Any]]:
        """The org's saved credentials: id, label, app id and name, active, and (SB-8) ``valid`` as Shuffle reports it
        (``domain.shuffle.credential_valid``: true, false or ``None``). Never their ``fields`` or ``validation`` itself.

        SB-8: with ``rate_limit_kind`` a 429 raises ``ShuffleError(rate_limit_kind)`` (the credential re-check's own
        text); without it a 429 stays ``unreachable`` as for every other read."""
        template = "/api/v1/apps/authentication"
        if rate_limit_kind is None:
            data = await self._ok("GET", template, template)
        else:
            status, data = await self._request("GET", template, template, raise_status=False)
            if status == 429:
                logger.warning(f"Response Builder Shuffle GET {template} answered 429 (rate-limited; nothing re-read)")
                raise ShuffleError(rate_limit_kind)
            raise_for_status(status, "GET", template)
            if not 200 <= status < 300:
                logger.warning(f"Response Builder Shuffle GET {template} answered {status}")
                raise ShuffleError("refused")
        rows = data.get("data") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise ShuffleError("bad_answer")
        out: List[Dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            app = row.get("app") if isinstance(row.get("app"), dict) else {}
            out.append(
                {
                    "id": row.get("id"),
                    "label": row.get("label"),
                    "app_id": app.get("id"),
                    "app_name": app.get("name"),
                    "active": row.get("active") is True,
                    "valid": S.credential_valid(row),
                },
            )
        return out

    async def list_workflows(self) -> List[Dict[str, Any]]:
        data = await self._ok("GET", "/api/v1/workflows", "/api/v1/workflows", cap=LARGE_CAP)
        if not isinstance(data, list):
            raise ShuffleError("bad_answer")
        return [w for w in data if isinstance(w, dict)]

    async def get_workflow(self, workflow_id: str) -> Dict[str, Any]:
        data = await self._ok("GET", f"/api/v1/workflows/{_id(workflow_id)}", "/api/v1/workflows/{id}")
        if not isinstance(data, dict):
            raise ShuffleError("bad_answer")
        return data

    async def _environments_raw(self) -> Any:
        return await self._ok("GET", "/api/v1/getenvironments", "/api/v1/getenvironments")

    async def list_environments(self) -> List[Dict[str, Any]]:
        """The org's environments (runners) as Shuffle lists them (``domain.shuffle.project_environments`` keeps what
        CoPilot shows)."""
        data = await self._environments_raw()
        if not isinstance(data, list):
            raise ShuffleError("bad_answer")
        return [e for e in data if isinstance(e, dict)]

    async def get_info(self) -> Dict[str, Any]:
        """``GET /getinfo`` for the org (``Org-Id``): read only for its app-run figures (nothing of it is logged)."""
        data = await self._ok("GET", "/api/v1/getinfo", "/api/v1/getinfo")
        if not isinstance(data, dict):
            raise ShuffleError("bad_answer")
        return data

    async def framework_configuration(self) -> Dict[str, Any]:
        """SH7b: the org's chosen app per tool category (``GET /apps/frameworkConfiguration``: ``{siem: {name, id, ...},
        edr: ...}``, an empty id where none is chosen). A Shuffle without the feature (404) reads as nothing chosen, marked
        so (``{FRAMEWORK_UNSUPPORTED: True}``, which the refusal text names); ``domain.shuffle.project_framework`` keeps
        what CoPilot uses."""
        path = "/api/v1/apps/frameworkConfiguration"
        try:
            data = await self._ok("GET", path, path)
        except ShuffleError as exc:
            if exc.kind == "not_found":
                return {S.FRAMEWORK_UNSUPPORTED: True}
            raise
        if not isinstance(data, dict):
            raise ShuffleError("bad_answer")
        return data

    async def default_environment(self) -> Optional[str]:
        """The org's default environment's name, or ``None``."""
        data = await self._environments_raw()
        if not isinstance(data, list):
            return None
        for env in data:
            if isinstance(env, dict) and env.get("default") is True:
                name = env.get("Name") or env.get("name")
                if isinstance(name, str) and name.strip():
                    return name.strip()
        return None

    # --- writes (helper workflows only) -----------------------------------------------------------------------------

    async def create_workflow(self, name: str, description: str) -> Dict[str, Any]:
        data = await self._ok("POST", "/api/v1/workflows", "/api/v1/workflows", body={"name": name, "description": description})
        if not isinstance(data, dict) or not isinstance(data.get("id"), str) or not S.SHUFFLE_ID.fullmatch(data["id"]):
            raise ShuffleError("bad_answer")
        return data

    async def save_workflow(self, workflow_id: str, workflow: Dict[str, Any]) -> None:
        data = await self._ok("PUT", f"/api/v1/workflows/{_id(workflow_id)}", "/api/v1/workflows/{id}", body=workflow)
        if not isinstance(data, dict) or data.get("success") is not True:
            raise ShuffleError("refused")

    async def delete_helper(self, workflow_id: str) -> None:
        """Delete a CoPilot helper workflow (read first: anything not named as a helper is refused)."""
        workflow = await self.get_workflow(workflow_id)
        if not str(workflow.get("name") or "").startswith(S.HELPER_PREFIX):
            raise ShuffleError("refused")
        await self._ok("DELETE", f"/api/v1/workflows/{_id(workflow_id)}", "/api/v1/workflows/{id}")

    async def toggle_app(self, app_id: str, activate: bool) -> Tuple[bool, Optional[str]]:
        """SH7a: add a public app to the org (``/activate``) or remove it (``/deactivate``): ``(done, Shuffle's reason)``.
        A 401/403 is ``key_rejected``, a 404 ``not_found``, a 429 or 5xx ``unreachable`` (``raise_for_status``: no
        upstream 401 is ever relayed). Any other refusal is ``(False, reason)``, ``reason`` being Shuffle's own string or
        ``None`` (the caller bounds it); the body is never logged."""
        verb = "activate" if activate else "deactivate"
        template = f"/api/v1/apps/{{id}}/{verb}"
        status, data = await self._request("GET", f"/api/v1/apps/{_id(app_id)}/{verb}", template, raise_status=False)
        raise_for_status(status, "GET", template)
        if 200 <= status < 300 and not (isinstance(data, dict) and data.get("success") is False):
            return True, None
        logger.warning(f"Response Builder Shuffle GET {template} refused (status {status})")
        reason = data.get("reason") if isinstance(data, dict) else None
        return False, reason if isinstance(reason, str) else None

    # --- runs ---------------------------------------------------------------------------------------------------------

    async def execute(self, workflow_id: str, execution_argument: str) -> Tuple[str, str]:
        """Start a workflow: ``(execution_id, authorization)``. Shuffle's app-run limit is ``limit`` whatever status it
        comes with (the body is read before the status is mapped); SB-4: any other 429 is ``rate_limited`` (refused
        before a run started: never "may have run"); another refusal is ``refused``. None is retried."""
        status, data = await self._request(
            "POST",
            f"/api/v1/workflows/{_id(workflow_id)}/execute",
            "/api/v1/workflows/{id}/execute",
            body={"execution_argument": execution_argument, "start": ""},
            raise_status=False,
        )
        if is_hard_limit(data):
            logger.warning(f"Response Builder Shuffle execute refused: the org's app-run limit is reached (status {status})")
            note_runs_blocked(self._target)
            raise ShuffleError("limit")
        if status == 429:
            # SB-4: a rate limit is not the app-run limit (nothing is remembered); the run was not sent.
            logger.warning("Response Builder Shuffle execute answered 429 (rate-limited; not sent)")
            raise ShuffleError("rate_limited")
        raise_for_status(status, "POST", "/api/v1/workflows/{id}/execute")
        if isinstance(data, dict) and data.get("success") is False:
            logger.warning(f"Response Builder Shuffle execute refused (status {status})")
            raise ShuffleError("refused")
        if not 200 <= status < 300 or not isinstance(data, dict):
            raise ShuffleError("refused" if 400 <= status < 500 else "bad_answer")
        execution_id = data.get("execution_id")
        authorization = data.get("authorization")
        if not isinstance(execution_id, str) or not S.SHUFFLE_ID.fullmatch(execution_id) or not isinstance(authorization, str):
            raise ShuffleError("bad_answer")
        clear_runs_blocked(self._target)
        return execution_id, authorization

    async def results(self, execution_id: str, authorization: str) -> Dict[str, Any]:
        """A run's state (``/streams/results``). The run's authorization never leaves this module's callers."""
        data = await self._ok(
            "POST",
            "/api/v1/streams/results",
            "/api/v1/streams/results",
            body={"execution_id": execution_id, "authorization": authorization},
        )
        if not isinstance(data, dict):
            raise ShuffleError("bad_answer")
        return data

    # --- SB-3: Shuffle's own record of a run, and stopping a read's run -------------------------------------------

    async def execution_record(self, workflow_id: str, execution_id: str) -> Optional[S.ExecutionRecord]:
        """Shuffle's record of one execution of ``workflow_id`` (read only, GET): its status and steps, its result
        scrubbed as ``parse_result`` does (SB-13: the key, the org id, the run's authorization, its whole argument and
        any argument value under a secret-named key replaced, as the block's inline result), or ``None`` when no entry
        within ``MAX_RECORD_PAGES`` is
        that execution of this org and workflow (``domain.shuffle.find_execution``). The v2 listing is followed by its
        cursor; a Shuffle without it (404 on the first page) is read once through the v1 list. SB-1: refused on a shared
        org (``require_unshared('data')``). Nothing of an execution but its status, steps and scrubbed result leaves
        here: its authorization never does."""
        require_unshared(self._target, "data")
        wid = _id(workflow_id)
        _id(execution_id)
        base = f"/api/v2/workflows/{wid}/executions"
        template = "/api/v2/workflows/{id}/executions"
        cursor: Optional[str] = None
        read = 0
        for page in range(MAX_RECORD_PAGES):
            # Each page at most SMALL_CAP and every page together at most RECORD_TOTAL_CAP: the JSON is parsed on the
            # event loop, so a check never parses a large listing.
            cap = min(SMALL_CAP, RECORD_TOTAL_CAP - read)
            if cap <= 0:
                break
            path = base if cursor is None else f"{base}?cursor={quote(cursor, safe='')}"
            try:
                data = await self._ok("GET", path, template, cap=cap)
            except ShuffleError as exc:
                if page == 0 and exc.kind == "not_found":
                    legacy = await self._ok("GET", f"/api/v1/workflows/{wid}/executions", "/api/v1/workflows/{id}/executions", cap=cap)
                    entries, _next = _execution_page(legacy)
                    return self._record_in(entries, workflow_id, execution_id)
                raise
            read += self.last_body_bytes
            entries, nxt = _execution_page(data)
            found = self._record_in(entries, workflow_id, execution_id)
            if found is not None:
                return found
            if nxt is None or nxt == cursor:
                break
            cursor = nxt
        return None

    def _record_in(self, entries: List[Dict[str, Any]], workflow_id: str, execution_id: str) -> Optional[S.ExecutionRecord]:
        entry = S.find_execution(entries, execution_id, workflow_id, self._target.org_id)
        # SB-13: CoPilot's own run, scrubbed as its inline result is (``every_value=False``), so a check never reads
        # differently from the block it settles.
        secrets = S.run_secrets(entry, S.target_secrets(self._target), every_value=False) if entry is not None else ()
        return S.execution_record_of(entry, secrets) if entry is not None else None

    async def _runs_page(self, path: str, template: str, cap: int) -> Any:
        """One page of a workflow's executions listing for "Recent runs" (SB-6): Shuffle's 429 is ``runs_rate_limited``
        (nothing read, never retried), its other errors as ``raise_for_status`` maps them, any other non-2xx
        ``refused``."""
        status, data = await self._request("GET", path, template, cap=cap, raise_status=False)
        if status == 429:
            logger.warning(f"Response Builder Shuffle GET {template} answered 429 (rate-limited; nothing read)")
            raise ShuffleError("runs_rate_limited")
        raise_for_status(status, "GET", template)
        if not 200 <= status < 300:
            logger.warning(f"Response Builder Shuffle GET {template} answered {status}")
            raise ShuffleError("refused")
        return data

    async def recent_executions(self, workflow_id: str, want: int) -> Tuple[List[Dict[str, Any]], bool, bool]:
        """SB-6: ``(entries, more, cut)``, the last executions of ``workflow_id`` as Shuffle lists them (GET only: nothing
        is run, aborted or changed), for "Recent runs of a Shuffle workflow". The v2 listing is followed by its cursor for
        at most ``MAX_RUNS_PAGES`` pages (each at most ``SMALL_CAP``, all together at most ``RECORD_TOTAL_CAP``, at most
        ``MAX_RUNS_PAGE_ENTRIES`` entries kept of each), stopping once ``want`` entries of this org and workflow
        (``domain.shuffle.execution_belongs``) were read; a Shuffle without it (404 on the first page) is read once through
        the v1 list. ``more``: Shuffle named a page that was not read. ``cut``: a later page failed, or a page (v1's
        included) listed more than ``MAX_RUNS_PAGE_ENTRIES`` entries and the rest were left out, so what is given may not
        hold the newest runs. The first page's failure raises (a 429 is ``runs_rate_limited``; a first page, or v1's list,
        over its cap is ``runs_too_large``). No page size is sent: CoPilot relies on no page-size parameter of Shuffle's
        listing. SB-1: refused on a shared org before anything is sent (``require_unshared('workflows')``). The entries are
        Shuffle's, unprojected: the caller keeps only what ``domain.shuffle.project_recent_runs`` keeps. No id is logged."""
        require_unshared(self._target, "workflows")
        wid = _id(workflow_id)
        base = f"/api/v2/workflows/{wid}/executions"
        template = "/api/v2/workflows/{id}/executions"
        cursor: Optional[str] = None
        read = 0
        entries: List[Dict[str, Any]] = []
        matching = 0
        trimmed = False
        for page in range(S.MAX_RUNS_PAGES):
            cap = min(SMALL_CAP, RECORD_TOTAL_CAP - read)
            if cap <= 0:
                return entries, cursor is not None, True
            path = base if cursor is None else f"{base}?cursor={quote(cursor, safe='')}"
            try:
                data = await self._runs_page(path, template, cap)
                listed, nxt = _execution_page(data)
            except ShuffleError as exc:
                if page == 0 and exc.kind == "not_found":
                    try:
                        legacy = await self._runs_page(f"/api/v1/workflows/{wid}/executions", "/api/v1/workflows/{id}/executions", cap)
                    except ShuffleError as legacy_exc:
                        if legacy_exc.over_cap:
                            raise ShuffleError("runs_too_large") from None
                        raise
                    old, _next = _execution_page(legacy)
                    return old[: S.MAX_RUNS_PAGE_ENTRIES], False, len(old) > S.MAX_RUNS_PAGE_ENTRIES
                if page == 0 and exc.over_cap:
                    raise ShuffleError("runs_too_large") from None
                if page == 0:
                    raise
                # PB-11: Shuffle named this page and it was not read: ``more``, as the byte-budget exit says.
                return entries, cursor is not None, True
            read += self.last_body_bytes
            if len(listed) > S.MAX_RUNS_PAGE_ENTRIES:
                trimmed = True
                listed = listed[: S.MAX_RUNS_PAGE_ENTRIES]
            entries.extend(listed)
            matching += sum(1 for e in listed if S.execution_belongs(e, workflow_id, self._target.org_id))
            if nxt is None or nxt == cursor:
                return entries, False, trimmed
            cursor = nxt
            if matching >= want:
                return entries, True, trimmed
        return entries, cursor is not None, trimmed

    async def abort_execution(self, workflow_id: str, execution_id: str) -> None:
        """Ask Shuffle to stop one execution (``GET /workflows/{id}/executions/{id}/abort``); its answer is not read."""
        await self._ok(
            "GET",
            f"/api/v1/workflows/{_id(workflow_id)}/executions/{_id(execution_id)}/abort",
            "/api/v1/workflows/{id}/executions/{id}/abort",
        )

    # --- SB-28: the org's notifications (read only) ------------------------------------------------------------------

    async def list_notifications(self, *, unread_only: bool = False) -> List[Dict[str, Any]]:
        """SB-28: the org's notifications as Shuffle lists them (``GET /api/v1/notifications``; with ``unread_only``,
        ``?status=unread``), unprojected: the caller keeps only what ``domain.shuffle.project_notifications`` keeps, and
        filters them by org itself (Shuffle answers for the key's user's own org when it can't use ``Org-Id``). Never
        ``personal``, ``type`` or ``origin`` (they switch to the key's user's own notifications), and never the
        mark-as-read or clear routes. A 429 is ``notifications_rate_limited`` (nothing read, never retried); a body over
        ``SMALL_CAP`` ``bad_answer`` with ``over_cap``. SB-1: refused on a shared org before anything is sent
        (``require_unshared('data')``, under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG`` too). Nothing of the answer is logged."""
        require_unshared(self._target, "data")
        template = "/api/v1/notifications"
        path = template + ("?status=unread" if unread_only else "")
        status, data = await self._request("GET", path, template, cap=SMALL_CAP, raise_status=False)
        if status == 429:
            logger.warning(f"Response Builder Shuffle GET {template} answered 429 (rate-limited; nothing read)")
            raise ShuffleError("notifications_rate_limited")
        raise_for_status(status, "GET", template)
        if not 200 <= status < 300:
            logger.warning(f"Response Builder Shuffle GET {template} answered {status}")
            raise ShuffleError("refused")
        if not isinstance(data, dict):
            raise ShuffleError("bad_answer")
        if data.get("success") is False:
            raise ShuffleError("refused")
        listed = data.get("notifications")
        if listed is None:
            return []
        if not isinstance(listed, list):
            raise ShuffleError("bad_answer")
        return [n for n in listed if isinstance(n, dict)]

    # --- SB-26: the org's files (read only) ----------------------------------------------------------------------------

    async def list_files(self) -> List[Dict[str, Any]]:
        """SB-26: the org's files as Shuffle lists them (``GET /api/v1/files``: every file of the caller's active org at
        once, deleted ones included), unprojected: the caller keeps only what ``domain.shuffle.project_files`` keeps, and
        filters them by org itself. No query is sent. A 429 is ``files_rate_limited`` (nothing read, never retried), a 404
        ``files_unsupported`` (no files API), a 401/403 ``files_refused`` (the key rejected, or its user not an org admin:
        Shuffle lists files to admins only), a 5xx ``unreachable``, ``success: false`` ``refused``; a body over
        ``SMALL_CAP`` is ``bad_answer`` with ``over_cap``. SB-1: refused on a shared org before anything is sent
        (``require_unshared('data')``, under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG`` too). Nothing of the answer is logged."""
        require_unshared(self._target, "data")
        template = "/api/v1/files"
        status, data = await self._request("GET", template, template, cap=SMALL_CAP, raise_status=False)
        if status == 429:
            logger.warning(f"Response Builder Shuffle GET {template} answered 429 (rate-limited; nothing read)")
            raise ShuffleError("files_rate_limited", status=status)
        if status == 404:
            raise ShuffleError("files_unsupported", status=status)
        if status in (401, 403):
            logger.warning(f"Response Builder Shuffle GET {template} answered {status}")
            raise ShuffleError("files_refused", status=status)
        raise_for_status(status, "GET", template)
        if not 200 <= status < 300:
            logger.warning(f"Response Builder Shuffle GET {template} answered {status}")
            raise ShuffleError("refused")
        if not isinstance(data, dict):
            raise ShuffleError("bad_answer")
        if data.get("success") is False:
            raise ShuffleError("refused")
        listed = data.get("files")
        if listed is None:
            return []
        if not isinstance(listed, list):
            raise ShuffleError("bad_answer")
        return [f for f in listed if isinstance(f, dict)]

    async def file_meta(self, file_id: str) -> Optional[Dict[str, Any]]:
        """SB-26: one file's record (``GET /api/v1/files/{id}``, the bare ``File``), unprojected, or ``None`` when Shuffle
        has no such file (a 400 or 404, or ``success: false``). A 401/403 is ``file_not_readable`` (another org's file,
        or a key that can't read it: never "no such file"), a 429 ``files_rate_limited``, a 5xx ``unreachable``. The id
        must be a file id (``_file_id``: never a path CoPilot didn't check). Refused on a shared org before anything is
        sent. Nothing of the answer is logged."""
        require_unshared(self._target, "data")
        template = "/api/v1/files/{id}"
        path = f"/api/v1/files/{_file_id(file_id)}"
        status, data = await self._request("GET", path, template, cap=SMALL_CAP, raise_status=False)
        if status == 429:
            logger.warning(f"Response Builder Shuffle GET {template} answered 429 (rate-limited; nothing read)")
            raise ShuffleError("files_rate_limited", status=status)
        if status in (400, 404):
            return None
        if status in (401, 403):
            logger.warning(f"Response Builder Shuffle GET {template} answered {status}")
            raise ShuffleError("file_not_readable", status=status)
        raise_for_status(status, "GET", template)
        if not 200 <= status < 300:
            logger.warning(f"Response Builder Shuffle GET {template} answered {status}")
            raise ShuffleError("refused")
        if not isinstance(data, dict):
            raise ShuffleError("bad_answer")
        if data.get("success") is False:
            return None
        return data

    async def file_content(self, file_id: str, *, keep: int, hash_max: int, known_size: Optional[int] = None) -> "FileRead":
        """SB-26: one file's content (``GET /api/v1/files/{id}/content``), streamed raw within ``FILE_READ_SECONDS``: the
        first ``keep`` bytes are kept, and every byte is hashed (SHA-256) while streaming, up to ``hash_max``; past it the
        read stops (no hash). When the size Shuffle stated (``known_size``) or the answer's ``Content-Length`` is already
        over ``hash_max``, only the first ``keep`` bytes are read. A redirect or a ``Content-Encoding`` other than
        identity is ``bad_answer``; a 429 ``files_rate_limited``, a 400/404 ``file_content_missing`` (Shuffle found its
        stored object gone), a 401/403 ``file_not_readable``, anything else not 2xx ``unreachable``; a timeout
        ``timeout``. No query is sent (never an execution id or an authorization). Refused on a shared org before
        anything is sent. Nothing of the content is logged."""
        require_unshared(self._target, "data")
        if self._client is None:
            raise ShuffleError("unreachable")
        template = "/api/v1/files/{id}/content"
        url = f"{self._target.base_url}/api/v1/files/{_file_id(file_id)}/content"
        headers = {**self._headers(), "Accept": "*/*"}
        try:
            async with asyncio.timeout(S.FILE_READ_SECONDS):
                async with self._client.stream("GET", url, headers=headers) as resp:
                    status = resp.status_code
                    if 300 <= status < 400:
                        raise ShuffleError("bad_answer")
                    encoding = (resp.headers.get("content-encoding") or "identity").strip().lower()
                    if encoding not in ("", "identity"):
                        raise ShuffleError("bad_answer")
                    if not 200 <= status < 300:
                        logger.warning(f"Response Builder Shuffle GET {template} answered {status}")
                        if status == 429:
                            raise ShuffleError("files_rate_limited", status=status)
                        if status in (400, 404):
                            raise ShuffleError("file_content_missing", status=status)
                        if status in (401, 403):
                            raise ShuffleError("file_not_readable", status=status)
                        raise ShuffleError("unreachable", status=status)
                    return await _stream_file(resp, keep, hash_max, known_size)
        except ShuffleError as exc:
            logger.warning(f"Response Builder Shuffle GET {template} failed ({exc.kind})")
            raise
        except (httpx.TimeoutException, asyncio.TimeoutError):
            logger.warning(f"Response Builder Shuffle GET {template} timed out")
            raise ShuffleError("timeout") from None
        except httpx.HTTPError as exc:
            logger.warning(f"Response Builder Shuffle GET {template} failed ({type(exc).__name__})")
            raise ShuffleError("unreachable") from None

    # --- SB-27: Shuffle's use-case list (read only) --------------------------------------------------------------------

    async def list_usecases(self) -> List[Any]:
        """SB-27: Shuffle's use-case list (``GET /api/v1/workflows/usecases``: ``UsecaseLinks``, one static list Shuffle
        serves to every org), unprojected (``domain.shuffle_usecases.project_usecases`` reads it and counts what it drops).
        No query and no body are sent. A 429 is ``usecases_rate_limited`` (nothing read, never retried), a 404
        ``not_found`` (no use-case list), a 401/403 ``key_rejected``, a 5xx ``unreachable``, another non-2xx or
        ``success: false`` ``refused``, anything but a list ``bad_answer``; a body over ``USECASES_CAP`` ``bad_answer``
        with ``over_cap``. SB-1: refused on a shared org before anything is sent (``require_unshared('data')``, under
        ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG`` too).

        Never called: ``/workflows/usecases/{key}`` and ``/usecases/{key}`` (``HandleGetUsecase`` stores the org's
        interests), ``POST /workflows/usecases`` (``UpdateUsecases``), ``/partner_usecases``, ``/partners/{id}/usecases``
        and ``POST`` / ``DELETE /usecases/{key}``. Nothing of the answer is logged."""
        require_unshared(self._target, "data")
        template = U.USECASES_PATH
        status, data = await self._request("GET", template, template, cap=U.USECASES_CAP, raise_status=False)
        if status == 429:
            logger.warning(f"Response Builder Shuffle GET {template} answered 429 (rate-limited; nothing read)")
            raise ShuffleError("usecases_rate_limited", status=status)
        raise_for_status(status, "GET", template)
        if not 200 <= status < 300:
            logger.warning(f"Response Builder Shuffle GET {template} answered {status}")
            raise ShuffleError("refused")
        if isinstance(data, dict) and data.get("success") is False:
            raise ShuffleError("refused")
        if not isinstance(data, list):
            raise ShuffleError("bad_answer")
        return data

    # --- SB-5: the org's datastore (Shuffle's cache API) -------------------------------------------------------------

    async def _cache(self, method: str, suffix: str, body: Any = None, query: str = "", *, cap: int = SMALL_CAP) -> Tuple[int, Any]:
        """One datastore call: ``(status, parsed JSON)``, the status unmapped but for a 429 (``datastore_rate_limited``).
        Refused on a shared org before anything is sent. ``cap`` bounds the body (SB-17's deeper pages)."""
        require_unshared(self._target, "data")
        template = f"/api/v1/orgs/{{id}}/{suffix}"
        path = f"/api/v1/orgs/{_id(self._target.org_id)}/{suffix}{query}"
        status, data = await self._request(method, path, template, body=body, cap=cap, raise_status=False)
        if status == 429:
            logger.warning(f"Response Builder Shuffle {method} {template} answered 429 (rate-limited; nothing done)")
            raise ShuffleError("datastore_rate_limited")
        return status, data

    def _check_entry(self, key: Any, category: Any) -> None:
        """A key and category CoPilot checked already, checked again before they leave (``not_found`` otherwise)."""
        if not isinstance(key, str) or not S.DATASTORE_KEY.fullmatch(key):
            raise ShuffleError("not_found")
        if not isinstance(category, str) or not S.DATASTORE_READ_CATEGORY.fullmatch(category):
            raise ShuffleError("not_found")

    async def datastore_get(self, key: str, category: str) -> Optional[Dict[str, Any]]:
        """One entry (``POST get_cache``), or ``None`` when Shuffle says the key doesn't exist. Shuffle's answer, unprojected
        (``domain.shuffle.project_datastore_entry`` keeps what CoPilot shows)."""
        self._check_entry(key, category)
        template = "/api/v1/orgs/{id}/get_cache"
        status, data = await self._cache("POST", "get_cache", {"org_id": self._target.org_id, "key": key, "category": category})
        if S.datastore_missing(status, data):
            return None
        raise_for_status(status, "POST", template)
        if not 200 <= status < 300:
            raise ShuffleError("refused")
        if not isinstance(data, dict):
            raise ShuffleError("bad_answer")
        if data.get("success") is not True:
            raise ShuffleError("refused")
        return data

    async def datastore_list(self, category: str) -> Tuple[List[Dict[str, Any]], bool]:
        """``(entries, more)``: one page (``DATASTORE_LIST_TOP``) of a category's keys (``GET list_cache``); ``more`` when
        Shuffle names a next page (never followed). A category OpenSearch's word match could widen to a restricted one
        (``datastore_word_match_restricted``) is ``not_found`` before anything is sent."""
        if (
            not isinstance(category, str)
            or not S.DATASTORE_READ_CATEGORY.fullmatch(category)
            or S.datastore_restricted(category)
            or S.datastore_word_match_restricted(category)
        ):
            raise ShuffleError("not_found")
        query = f"?category={quote(category, safe='')}&top={S.DATASTORE_LIST_TOP}"
        status, data = await self._cache("GET", "list_cache", query=query)
        raise_for_status(status, "GET", "/api/v1/orgs/{id}/list_cache")
        if not 200 <= status < 300:
            raise ShuffleError("refused")
        if not isinstance(data, dict):
            raise ShuffleError("bad_answer")
        if data.get("success") is False:
            raise ShuffleError("refused")
        keys = data.get("keys")
        if keys is None:
            keys = []
        if not isinstance(keys, list):
            raise ShuffleError("bad_answer")
        cursor = data.get("cursor")
        return [k for k in keys if isinstance(k, dict)], isinstance(cursor, str) and bool(cursor.strip())

    async def datastore_page(
        self,
        category: Optional[str],
        *,
        top: int,
        cursor: Optional[str] = None,
        cap: int = SMALL_CAP,
    ) -> Tuple[List[Dict[str, Any]], Optional[str], List[str]]:
        """SB-17: ``(entries, next cursor, categories)``: one page of the org's datastore keys (``GET list_cache``), of
        ``category`` or, with ``None``, every category Shuffle lists without one (OpenSearch: the org's newest keys of any
        category; Cloud Datastore: the uncategorised ones). Sent: ``category`` (when given), ``top`` and Shuffle's own
        ``cursor``; never ``org_id``, ``key``, ``search``, ``type``, ``execution_id`` or ``authorization`` (Shuffle
        honours each). The next cursor only in ``DATASTORE_CURSOR``'s form and unlike the one sent; at most 1000
        category names of at most 256 characters. A category CoPilot doesn't read (or one OpenSearch's word match could
        widen to one: ``datastore_word_match_restricted``), a ``top`` outside 1 to ``MAX_BROWSE_DEPTH`` or a malformed
        cursor is ``not_found`` before anything is sent. Shuffle can answer from its list cache: more entries than
        ``top``, or fewer than the category holds; the caller cuts the page and never takes a short answer as the end."""
        if category is not None and (
            not isinstance(category, str)
            or not S.DATASTORE_READ_CATEGORY.fullmatch(category)
            or S.datastore_restricted(category)
            or S.datastore_word_match_restricted(category)
        ):
            raise ShuffleError("not_found")
        if isinstance(top, bool) or not isinstance(top, int) or not 1 <= top <= S.MAX_BROWSE_DEPTH:
            raise ShuffleError("not_found")
        if cursor is not None and (not isinstance(cursor, str) or not S.DATASTORE_CURSOR.fullmatch(cursor)):
            raise ShuffleError("not_found")
        params: List[Tuple[str, str]] = []
        if category is not None:
            params.append(("category", category))
        params.append(("top", str(top)))
        if cursor:
            params.append(("cursor", cursor))
        template = "/api/v1/orgs/{id}/list_cache"
        status, data = await self._cache("GET", "list_cache", query=f"?{urlencode(params)}", cap=cap)
        raise_for_status(status, "GET", template)
        if not 200 <= status < 300:
            raise ShuffleError("refused")
        if not isinstance(data, dict):
            raise ShuffleError("bad_answer")
        if data.get("success") is False:
            raise ShuffleError("refused")
        keys = data.get("keys")
        if keys is None:
            keys = []
        if not isinstance(keys, list):
            raise ShuffleError("bad_answer")
        nxt = data.get("cursor")
        next_cursor = nxt if isinstance(nxt, str) and S.DATASTORE_CURSOR.fullmatch(nxt) and nxt != cursor else None
        raw_categories = data.get("categories")
        categories = [c for c in raw_categories[:1000] if isinstance(c, str) and len(c) <= 256] if isinstance(raw_categories, list) else []
        return [k for k in keys if isinstance(k, dict)], next_cursor, categories

    async def datastore_set(self, key: str, value: str, category: str) -> None:
        """Store ``value`` under ``key`` in ``category`` (``POST set_cache``, exactly ``{org_id, key, value, category}``)."""
        self._check_entry(key, category)
        if not isinstance(value, str) or not value:
            raise ShuffleError("not_found")
        body = {"org_id": self._target.org_id, "key": key, "value": value, "category": category}
        status, data = await self._cache("POST", "set_cache", body)
        raise_for_status(status, "POST", "/api/v1/orgs/{id}/set_cache")
        if not 200 <= status < 300:
            raise ShuffleError("refused")
        if not isinstance(data, dict):
            raise ShuffleError("bad_answer")
        if data.get("success") is not True:
            raise ShuffleError("refused")

    async def datastore_delete(self, key: str, category: str) -> bool:
        """Delete ``key`` in ``category`` (``POST delete_cache``): ``True`` when Shuffle deleted it, ``False`` when it says
        there was no such key."""
        self._check_entry(key, category)
        status, data = await self._cache("POST", "delete_cache", {"org_id": self._target.org_id, "key": key, "category": category})
        if S.datastore_missing(status, data, read=False):
            return False
        raise_for_status(status, "POST", "/api/v1/orgs/{id}/delete_cache")
        if not 200 <= status < 300:
            raise ShuffleError("refused")
        if not isinstance(data, dict):
            raise ShuffleError("bad_answer")
        if data.get("success") is not True:
            raise ShuffleError("refused")
        return True


#: SB-3: the most pages of an executions listing read for one execution, and the most bytes read across them.
MAX_RECORD_PAGES = 5
RECORD_TOTAL_CAP = 8 * 1024 * 1024
_CURSOR = re.compile(r"[A-Za-z0-9._~:=+/-]{1,1024}")


def _execution_page(data: Any) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """``(entries, next cursor)`` of an executions listing: v1's list, or v2's ``{executions, cursor}``. A cursor not in
    the expected form is no cursor (never sent back)."""
    if isinstance(data, list):
        return [e for e in data if isinstance(e, dict)], None
    entries = data.get("executions") if isinstance(data, dict) else None
    if not isinstance(data, dict) or not isinstance(entries if entries is not None else [], list):
        raise ShuffleError("bad_answer")
    cursor = data.get("cursor")
    nxt = cursor if isinstance(cursor, str) and _CURSOR.fullmatch(cursor) else None
    return [e for e in entries or [] if isinstance(e, dict)], nxt


# --- SB-26: a Shuffle file's content, streamed ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FileRead:
    """What ``ShuffleClient.file_content`` read of a file: its first bytes (``kept``), how many bytes were read
    (``bytes_read``), the SHA-256 of the whole content (``sha256``; ``None`` when the read stopped before the end or the
    file was too large to hash), whether the whole content was read (``finished``) and the size the answer stated
    (``size_hint``, its ``Content-Length`` when given)."""

    kept: bytes
    bytes_read: int
    sha256: Optional[str]
    finished: bool
    size_hint: Optional[int] = None


def _file_id(value: Any) -> str:
    """SB-26: a Shuffle file id for a path (``domain.shuffle.SHUFFLE_FILE_ID``), or ``not_found``."""
    if not isinstance(value, str) or not S.SHUFFLE_FILE_ID.fullmatch(value):
        raise ShuffleError("not_found")
    return quote(value, safe="")


def _content_length(resp: Any) -> Optional[int]:
    raw = resp.headers.get("content-length")
    if raw is None:
        return None
    text = raw.strip()
    if not text.isdigit() or len(text) > 15:
        return None
    return int(text)


async def _stream_file(resp: Any, keep: int, hash_max: int, known_size: Optional[int]) -> FileRead:
    """SB-26: read ``resp``'s raw body: keep the first ``keep`` bytes, hash every byte up to ``hash_max`` (stop past it),
    or, when the stated size is already over ``hash_max``, stop once ``keep`` bytes are kept (no hash)."""
    length = _content_length(resp)
    skip_hash = any(isinstance(n, int) and n > hash_max for n in (known_size, length))
    digest = hashlib.sha256()
    kept = bytearray()
    read = 0
    stopped = False
    async for chunk in resp.aiter_raw():
        if not chunk:
            continue
        read += len(chunk)
        if len(kept) < keep:
            kept += chunk[: keep - len(kept)]
        if skip_hash:
            if len(kept) >= keep:
                stopped = True
                break
            continue
        if read > hash_max:
            stopped = True
            break
        digest.update(chunk)
    finished = not stopped
    sha256 = digest.hexdigest() if finished and not skip_hash else None
    return FileRead(bytes(kept), read, sha256, finished, length)
