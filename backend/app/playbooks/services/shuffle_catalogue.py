"""A customer's Shuffle catalogue for the Response Builder (SH1): its apps and their actions (from MCP ``tools/list``,
each with a risk from Shuffle's own safety hints), its saved credentials (id and label only) and its workflows.

Read per org and kept in memory for a few minutes (``PLAYBOOKS_SHUFFLE_CATALOGUE_TTL_SECONDS``, default 300; a read
that failed in part, 30 s), keyed by the org **and** a digest of the URL and key, so one org's catalogue is never served
for another and a rotated key reads afresh. One read per key at a time (single flight). Nothing here is persisted.

Every string from Shuffle is untrusted: names, titles and descriptions are cleaned and capped (``domain.shuffle.clean``).
``shuffle_graph_issues`` is the launch (and ``/validate``) check: it recomputes each Shuffle block's risk from Shuffle and
refuses a block type weaker than Shuffle's hint, never trusting the browser's choice.

SH5: ``shuffle_launch_graph`` is the same check, and it also resolves a block's portable reference (``app_id`` or
``workflow_id`` written ``name:<exact name>``, as the starter templates are) to the run customer's own id, on a copy of the
graph, once. SH7b: an action block may also name ``category:<Category>`` + ``label:<Label>`` ("this customer's EDR tool,
Isolate host"), resolved the same way to the app the customer's Shuffle chose for the category and its one action carrying
that label (``resolve_category_ref``). The launch stores that resolved graph, so the queue snapshot, the approval, the
runner and the helper all read the real id, and nothing re-resolves later (a newer app version installed between queue and approval could
otherwise be picked). ``library_app_names`` tells the library which of a template's apps a customer has.

SB-22: on a shared org (``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``) a ``category:`` block is refused
(``shuffle_category_shared``) and the org's chosen tool per category is never read (launch, catalogue, approval, run):
on a parent org it may name another customer's app.

SB-24: ``/validate`` (only) may reuse the fresh reads its launch check makes (the apps' hints, each workflow's risk and
dataflow, the chosen tool per category) for ``VALIDATE_FRESH_SECONDS`` (20 s), per org and URL/key digest and only while
the org's cached catalogue is the same object, one check per org at a time; a catalogue refresh, a credential re-check
and ``forget_org`` drop it. A launch, a dry run, an approval and a run always read Shuffle now.

SB-25: Shuffle's app list (``GET /api/v1/apps``) can't be paged: it takes no limit, offset or cursor and answers every
app at once (on-premises at most 1000; on Shuffle Cloud the org's own apps plus its active ones), which ``list_apps``
reads in one bounded call. So the catalogue lists up to ``MAX_APPS`` (2000) of them, and ``name:``, ``category:`` and the
library resolve against that whole list. Only reading the apps' actions (``tools/list`` each) costs: it is made for at
most ``MAX_APPS_WITH_ACTIONS`` apps: first the ones the builder is known to need (the starter templates' ``name:`` apps
and the apps the org chose per category, when cached), then the newest version of each name (the one ``name:`` and the
library pick). Each answer is projected as soon as it is read (its raw JSON dropped), no read starts once the projected
apps hold ``HELD_ACTIONS`` / ``HELD_ACTION_BYTES``, and the actions kept are bounded by ``MAX_CATALOGUE_ACTIONS`` and
``MAX_CATALOGUE_ACTION_BYTES`` (all of an app's, or none). An app past those, or whose read the deadline cut, is listed
with ``actions_unread``: a block on it is refused (``shuffle_actions_unread``), never guessed, and the library says it
can't be checked (``LibraryShuffleState.unchecked``).
"""
from __future__ import annotations

import asyncio
import copy
import dataclasses
import json
import os
import time
import weakref
from collections import Counter
from collections import OrderedDict
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple

from loguru import logger

from app.playbooks.domain import shuffle as S
from app.playbooks.domain.taint import compute_output_taint
from app.playbooks.domain.taint import untrusted_input_sources
from app.playbooks.domain.validate import MAX_NODES
from app.playbooks.domain.validate import Issue
from app.playbooks.domain.validate import _issue
from app.playbooks.domain.validate import shuffle_run_weight
from app.playbooks.schema.playbooks import ItemRef
from app.playbooks.schema.playbooks import NodeRef
from app.playbooks.services.shuffle_client import _RUNS_BLOCKED
from app.playbooks.services.shuffle_client import SETUP_KINDS
from app.playbooks.services.shuffle_client import SHARED_KINDS
from app.playbooks.services.shuffle_client import ShuffleClient
from app.playbooks.services.shuffle_client import ShuffleError
from app.playbooks.services.shuffle_client import ShuffleTarget
from app.playbooks.services.shuffle_client import check_org_family
from app.playbooks.services.shuffle_client import family_cached
from app.playbooks.services.shuffle_client import require_unshared
from app.playbooks.services.shuffle_client import reset_org_family
from app.playbooks.services.shuffle_client import resolve_target
from app.playbooks.services.shuffle_client import runs_blocked_noted
from app.playbooks.services.shuffle_client import shared_kind
from app.playbooks.services.shuffle_client import target_key
from app.time_utils import now_utc

#: SB-25: the most apps a catalogue lists, which is what ``name:``, ``category:`` and the library resolve against.
#: Shuffle's ``GET /apps`` can't be paged (no limit, offset or cursor; on-premises it answers at most 1000 apps), so the
#: whole list is already read in one bounded call (``ShuffleClient.list_apps``): this only cuts what is kept.
MAX_APPS = 2000
#: SB-25: the most apps whose actions (``tools/list``) one catalogue read reads, the newest version of each name first.
MAX_APPS_WITH_ACTIONS = 500
#: SB-25: the most actions, and the most bytes of them (as the browser gets them: name, title, description and input
#: schema), a catalogue keeps across all its apps; an app that doesn't fit keeps none (``actions_unread``).
MAX_CATALOGUE_ACTIONS = 20_000
MAX_CATALOGUE_ACTION_BYTES = 8 * 1024 * 1024
#: SB-25: what one action's row carries besides its name, title, description and schema (the JSON keys, its risk, hints
#: and block type), counted toward ``MAX_CATALOGUE_ACTION_BYTES`` so the budget is what the browser gets.
ACTION_OVERHEAD_BYTES = 256
#: SB-25: what a catalogue read may hold of the apps it has already read (projected: their raw answers are dropped as
#: each is read). Past either, no further ``tools/list`` starts: those apps are listed ``actions_unread``. Twice the
#: catalogue's budgets, since the budgets keep whole apps in read order and the reads finish in any order.
HELD_ACTIONS = 2 * MAX_CATALOGUE_ACTIONS
HELD_ACTION_BYTES = 2 * MAX_CATALOGUE_ACTION_BYTES
#: The most actions one app keeps (per app, enforced in ``_project_app``).
MAX_ACTIONS_PER_APP = 500
MAX_WORKFLOWS = 500
#: How many apps' ``tools/list`` run at once, and the whole read's budget (seconds).
TOOLS_CONCURRENCY = 4
TOOLS_BUDGET_SECONDS = 45.0
#: How long a catalogue read that failed in part is kept, and how long a workflow list is.
FAILURE_TTL_SECONDS = 30.0
WORKFLOWS_TTL_SECONDS = 60.0
CACHE_SIZE = 64
#: The environment a helper step runs in when the org's workflows and settings name none.
FALLBACK_ENVIRONMENT = "Cloud"
#: SH3: how long an org's runner list is kept, and how long ``GET /getinfo``'s app-run verdict is (a failure, or no
#: verdict, shorter).
ENVIRONMENTS_TTL_SECONDS = 60.0
USAGE_TTL_SECONDS = 300.0
USAGE_FAILURE_TTL_SECONDS = 60.0
#: SH7a: how long an org's plain app list (which apps it has, for the public library's "installed") is kept.
ORG_APPS_TTL_SECONDS = 60.0
#: SB-8: how often an org's credentials may be re-checked (``recheck_credentials``); a second ask inside the window gets
#: the first answer, and Shuffle is not asked again. Per process and event loop (in memory).
CREDENTIAL_RECHECK_SECONDS = 30.0
#: SB-8: the most credentials a re-check answer lists for one app.
MAX_CREDENTIALS_PER_APP = 100


def catalogue_ttl() -> float:
    raw = os.environ.get("PLAYBOOKS_SHUFFLE_CATALOGUE_TTL_SECONDS")
    try:
        value = int(str(raw).strip()) if raw is not None and str(raw).strip() else 300
    except ValueError:
        value = 300
    return float(max(0, min(3600, value)))


class ShuffleUnavailable(Exception):
    """The Shuffle source can't be read for this customer: ``http_status`` (409 no Shuffle for it, 502 Shuffle failed)
    and a fixed ``reason``."""

    def __init__(self, http_status: int, reason: str) -> None:
        self.http_status = http_status
        self.reason = reason
        super().__init__(reason)


def unavailable(exc: ShuffleError) -> ShuffleUnavailable:
    """A ``ShuffleError`` as the routes answer it (an upstream 401/403 is never relayed: it is a 502)."""
    return ShuffleUnavailable(409 if exc.kind in SETUP_KINDS else 502, str(exc))


@dataclass
class ActionInfo:
    name: str
    title: str
    description: str
    input_schema: Dict[str, Any]
    params: List[str]
    required: List[str]
    defaults: Dict[str, str]
    risk: str
    hints: Dict[str, Optional[bool]]
    template: Dict[str, Any] = field(repr=False)
    #: SH7b: the capabilities Shuffle labels this action with (``category_label``, normalised: ``isolate host``).
    labels: frozenset = frozenset()


@dataclass
class AppInfo:
    app_id: str
    name: str
    version: str
    categories: List[str]
    credential_required: bool
    credentials: List[Dict[str, str]]
    actions: Dict[str, ActionInfo]
    actions_error: bool = False
    excluded_actions: int = 0
    excluded_names: frozenset = frozenset()
    #: SH7b: the labels only actions CoPilot doesn't offer carry (code, a secret input, not in ``tools/list``), so a
    #: category block naming one is told why it can't run rather than that the tool has no such action.
    excluded_labels: frozenset = frozenset()
    #: SB-8: the app's name exactly as Shuffle sent it (``name`` is cleaned and cut), so a credential re-check ties a
    #: credential to the app by name exactly as the full read did. Server-side only: never sent to the browser.
    raw_name: Any = field(default=None, repr=False)
    #: SB-25: the app is listed (name, version, credentials) but its actions were not read: it was past
    #: ``MAX_APPS_WITH_ACTIONS``, the catalogue's action or byte budget, or the read's deadline. Its ``actions`` is empty
    #: for that reason; it is not a Shuffle failure (``partial`` is not set), and a block on it is refused
    #: (``shuffle_actions_unread``).
    actions_unread: bool = False


@dataclass
class Catalogue:
    apps: Dict[str, AppInfo]
    partial: bool = False
    #: SH5: the org lists more apps than ``MAX_APPS`` (2000 since SB-25), so some were left out: a ``name:`` reference
    #: can't be resolved reliably (its newest version may be past the cut), and the library can't say an app is missing.
    truncated: bool = False
    #: SB-25: how many valid, distinct apps Shuffle listed past ``MAX_APPS`` (a count, never Shuffle's text).
    apps_left_out: int = 0
    #: SB-25: how many listed apps carry ``actions_unread``.
    actions_unread_apps: int = 0

    def action(self, app_id: Any, action: Any) -> Optional[ActionInfo]:
        app = self.apps.get(app_id) if isinstance(app_id, str) else None
        return app.actions.get(action) if app is not None and isinstance(action, str) else None

    def risk_lookup(self, app_id: str, action: str) -> Optional[str]:
        info = self.action(app_id, action)
        return info.risk if info is not None else None


@dataclass(frozen=True)
class OrgApp:
    """SH7a: one app the org has, as the public library needs it (no actions read)."""

    app_id: str
    name: str
    credential_required: bool
    actions_count: Optional[int]
    #: The app's version (several versions of one app may sit in an org: the newest is the one a name names).
    version: str = ""


@dataclass
class WorkflowInfo:
    id: str
    name: str
    description: str
    steps: int
    apps: List[str]
    triggers: List[str]
    risk: str
    environments: List[str] = field(default_factory=list)
    app_ids: List[str] = field(default_factory=list)
    #: True when an app one of its steps uses could not be read (its risk is then a guess: ``change``).
    unchecked: bool = False
    #: SH3: each step ``{label, app, action, risk}`` in Shuffle's order (a step it can't judge: ``change``).
    steps_detail: List[Dict[str, str]] = field(default_factory=list)
    #: SB-2: what its steps do with CoPilot's argument (template code, arguments that reach a destination).
    dataflow: S.WorkflowDataflow = S.EMPTY_DATAFLOW
    #: SB-2: why it is a change beyond its steps' actions (fixed texts).
    risk_reasons: List[str] = field(default_factory=list)
    #: SB-16: the key each step of ``steps_detail`` (same index) reads under in a run block's ``step_results``:
    #: ``{key, label, duplicate_label}`` (``domain.shuffle.workflow_step_keys``).
    step_keys: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class WorkflowList:
    workflows: Dict[str, WorkflowInfo]
    #: app id -> environment -> how many of the org's workflow steps use it (for a helper's environment).
    environments: Dict[str, Counter] = field(default_factory=dict)


@dataclass
class CredentialRecheck:
    """SB-8: one re-read of an org's saved credentials. ``rows`` are the active ones only, each ``{id, label, app_id,
    app_name, valid}`` (the id checked, the label cleaned; never a credential's fields); ``failed_kind`` when the read
    failed (a ``ShuffleError`` kind: no rows, nothing patched, the same refusal served for the window);
    ``catalogue_updated`` when a cached catalogue was patched with them."""

    rows: List[Dict[str, Any]]
    checked_at: datetime
    failed_kind: Optional[str] = None
    catalogue_updated: bool = False

    @property
    def rate_limited(self) -> bool:
        return self.failed_kind == "credentials_rate_limited"


# --- caches (in memory, per org + URL/key digest, LRU) --------------------------------------------------------------
_CATALOGUES: "OrderedDict[Tuple[str, str], Tuple[float, Catalogue]]" = OrderedDict()
_WORKFLOWS: "OrderedDict[Tuple[str, str], Tuple[float, WorkflowList]]" = OrderedDict()
_ENVIRONMENTS: "OrderedDict[Tuple[str, str], Tuple[float, List[Dict[str, Any]]]]" = OrderedDict()
_USAGE: "OrderedDict[Tuple[str, str], Tuple[float, bool]]" = OrderedDict()
_ORG_APPS: "OrderedDict[Tuple[str, str], Tuple[float, List[OrgApp]]]" = OrderedDict()
#: SH7b: the org's chosen app per tool category (``domain.shuffle.project_framework``), kept as long as its catalogue.
_FRAMEWORK: "OrderedDict[Tuple[str, str], Tuple[float, Dict[str, Tuple[str, str]]]]" = OrderedDict()
#: SB-8: the last credential re-check per org (``CredentialRecheck``), kept ``CREDENTIAL_RECHECK_SECONDS``.
_RECHECKS: "OrderedDict[Tuple[str, str], Tuple[float, CredentialRecheck]]" = OrderedDict()
#: Held weakly: a lock lives as long as someone holds or waits for it, so it is never dropped under a holder.
_LOCKS: "weakref.WeakValueDictionary[Tuple[str, str, str, int], asyncio.Lock]" = weakref.WeakValueDictionary()


def _reset_caches() -> None:
    """Forget every cached catalogue and workflow list (tests)."""
    _CATALOGUES.clear()
    _WORKFLOWS.clear()
    _ENVIRONMENTS.clear()
    _USAGE.clear()
    _ORG_APPS.clear()
    _FRAMEWORK.clear()
    _RECHECKS.clear()
    _RUNS_BLOCKED.clear()
    _LOCKS.clear()
    _LIBRARY_READS.clear()
    _LIBRARY_INFLIGHT.clear()
    _LIBRARY_FAILED.clear()
    _VALIDATE_FRESH.clear()
    reset_org_family()


def cache_key(target: ShuffleTarget) -> Tuple[str, str]:
    return target_key(target)


def _lock(kind: str, key: Tuple[str, str]) -> asyncio.Lock:
    lk = (kind, key[0], key[1], id(asyncio.get_running_loop()))
    lock = _LOCKS.get(lk)
    if lock is None:
        lock = asyncio.Lock()
        _LOCKS[lk] = lock
    return lock


def _get(cache: "OrderedDict", key: Tuple[str, str]) -> Any:
    hit = cache.get(key)
    if hit is None:
        return None
    expires, value = hit
    if time.monotonic() >= expires:
        cache.pop(key, None)
        return None
    cache.move_to_end(key)
    return value


def _put(cache: "OrderedDict", key: Tuple[str, str], value: Any, ttl: float) -> None:
    if ttl <= 0:
        return
    cache[key] = (time.monotonic() + ttl, value)
    cache.move_to_end(key)
    while len(cache) > CACHE_SIZE:
        cache.popitem(last=False)


def cached_catalogue(target: ShuffleTarget) -> Optional[Catalogue]:
    """The cached catalogue for ``target``, or ``None``. Never asks Shuffle (a dry run's check)."""
    return _get(_CATALOGUES, cache_key(target))


def cached_workflows(target: ShuffleTarget) -> Optional[WorkflowList]:
    return _get(_WORKFLOWS, cache_key(target))


# --- the catalogue ---------------------------------------------------------------------------------------------------


def _hashable(value: Any) -> bool:
    try:
        hash(value)
    except TypeError:
        return False
    return True


class _CredentialIndex:
    """SB-25: an org's credentials indexed once by ``app_id`` and by ``app_name``, so 2000 apps never scan every
    credential each. ``rows_for(app_id, name)`` gives, in their original order, exactly the rows ``_credentials_for``
    compares as matching (same ``app_id`` or same ``app_name``, with ``==``): the index only narrows the candidates, the
    match itself is the same comparison. A value that can't be hashed falls back to comparing every row."""

    def __init__(self, credentials: List[Dict[str, Any]]) -> None:
        self.rows = list(credentials)
        self.by_id: Dict[Any, List[int]] = {}
        self.by_name: Dict[Any, List[int]] = {}
        self.odd: List[int] = []
        for i, cred in enumerate(self.rows):
            cred_id, cred_name = cred.get("app_id"), cred.get("app_name")
            if not (_hashable(cred_id) and _hashable(cred_name)):
                self.odd.append(i)
                continue
            self.by_id.setdefault(cred_id, []).append(i)
            self.by_name.setdefault(cred_name, []).append(i)

    def rows_for(self, app_id: Any, name: Any) -> List[Dict[str, Any]]:
        if _hashable(app_id) and _hashable(name):
            candidates = set(self.by_id.get(app_id, ())) | set(self.by_name.get(name, ())) | set(self.odd)
        else:
            candidates = set(range(len(self.rows)))
        return [self.rows[i] for i in sorted(candidates) if self.rows[i].get("app_id") == app_id or self.rows[i].get("app_name") == name]


def _credentials_for(app: Dict[str, Any], credentials: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    for cred in credentials:
        if not cred.get("active"):
            continue
        if cred.get("app_id") != app.get("id") and cred.get("app_name") != app.get("name"):
            continue
        cid = cred.get("id")
        if isinstance(cid, str) and S.SHUFFLE_ID.fullmatch(cid):
            out.append({"id": cid, "label": S.clean(cred.get("label"), S.NAME_MAX) or cid})
    return out


def _project_app(
    app: Dict[str, Any],
    tools: Optional[List[Dict[str, Any]]],
    credentials: List[Dict[str, Any]],
    *,
    unread: bool = False,
) -> Optional[AppInfo]:
    """The app as the catalogue lists it. SB-25: ``unread`` lists it without its actions (``actions_unread``)."""
    app_id = app.get("id")
    if not isinstance(app_id, str) or not S.SHUFFLE_ID.fullmatch(app_id):
        return None
    if unread:
        listed_categories = [S.clean(c, 64) for c in (app.get("categories") or []) if isinstance(c, str)][:20]
        listed_auth = app.get("authentication") if isinstance(app.get("authentication"), dict) else {}
        return AppInfo(
            app_id=app_id,
            name=S.clean(app.get("name"), S.NAME_MAX) or app_id,
            version=S.clean(app.get("app_version"), 32),
            categories=[c for c in listed_categories if c],
            credential_required=listed_auth.get("required") is True,
            credentials=_credentials_for(app, credentials),
            actions={},
            raw_name=app.get("name"),
            actions_unread=True,
        )
    templates = {a.get("name"): a for a in app.get("actions") or [] if isinstance(a, dict) and isinstance(a.get("name"), str)}
    labels = S.action_labels(app.get("actions"))  # SH7b: every action of a name counted (an app may list one twice)
    actions: Dict[str, ActionInfo] = {}
    excluded: List[str] = []
    for tool in tools or []:
        name = tool.get("name")
        if not isinstance(name, str) or not S.PARAM_NAME.fullmatch(name):
            continue
        template = templates.get(name)
        schema = tool.get("inputSchema")
        has_props = isinstance(schema, dict) and isinstance(schema.get("properties"), dict)
        props = list(schema["properties"]) if has_props else []
        projected = S.project_input_schema(schema) if template is not None else None
        if template is None or projected is None or S.is_code_execution(name, props):
            excluded.append(name)
            continue
        if len(actions) >= MAX_ACTIONS_PER_APP:
            excluded.append(name)
            continue
        clean_schema, params, required, defaults = projected
        # Only inputs the action really has, and that its credential or configuration doesn't fill, are exposed.
        own = {p.get("name") for p in template.get("parameters") or [] if isinstance(p, dict) and not p.get("configuration")}
        if any(r not in own for r in required):
            excluded.append(name)
            continue
        params = [p for p in params if p in own]
        clean_schema = {**clean_schema, "properties": {k: v for k, v in clean_schema["properties"].items() if k in own}}
        annotations = tool.get("annotations")
        ann_title = annotations.get("title") if isinstance(annotations, dict) else None
        actions[name] = ActionInfo(
            name=name,
            title=S.clean(tool.get("title") or ann_title, S.TITLE_MAX) or name,
            description=S.clean(tool.get("description"), S.DESCRIPTION_MAX),
            input_schema=clean_schema,
            params=params,
            required=required,
            defaults={k: v for k, v in defaults.items() if k in params},
            risk=S.risk_from_hints(annotations),
            hints=S.hints_of(annotations),
            template=template,
            labels=labels.get(name, frozenset()),
        )
    categories = [S.clean(c, 64) for c in (app.get("categories") or []) if isinstance(c, str)][:20]
    auth = app.get("authentication") if isinstance(app.get("authentication"), dict) else {}
    offered_labels = frozenset().union(*(i.labels for i in actions.values()))
    hidden_labels = frozenset().union(*(held for name, held in labels.items() if name not in actions)) - offered_labels
    return AppInfo(
        app_id=app_id,
        name=S.clean(app.get("name"), S.NAME_MAX) or app_id,
        version=S.clean(app.get("app_version"), 32),
        categories=[c for c in categories if c],
        credential_required=auth.get("required") is True,
        credentials=_credentials_for(app, credentials),
        actions=actions,
        actions_error=tools is None,
        excluded_actions=len(excluded),
        excluded_names=frozenset(excluded),
        excluded_labels=hidden_labels,
        raw_name=app.get("name"),
    )


def _action_bytes(info: ActionInfo) -> int:
    """SB-25: what one action weighs in the catalogue the browser gets: its name, title, description, input schema and
    (RB-17) destination input names as compact JSON (ASCII-escaped, so characters are bytes), plus
    ``ACTION_OVERHEAD_BYTES`` for the rest of its row (the keys, its risk, hints and block type)."""
    destinations = S.destination_input_names(info.name, info.params)
    body = json.dumps([info.name, info.title, info.description, info.input_schema, destinations], separators=(",", ":"), default=str)
    return len(body) + ACTION_OVERHEAD_BYTES


def _listed_apps(listed: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """SB-25: the listed apps with a usable id, each id once (the first listed wins), in Shuffle's order."""
    out: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for app in listed:
        app_id = app.get("id")
        if isinstance(app_id, str) and S.SHUFFLE_ID.fullmatch(app_id) and app_id not in seen:
            seen.add(app_id)
            out.append(app)
    return out


def _listed_name(app: Dict[str, Any]) -> Any:
    """SB-25: an app's name as ``_project_app`` names it (cleaned and cut; no name: its id)."""
    return S.clean(app.get("name"), S.NAME_MAX) or app.get("id")


def _detail_order(
    apps: List[Dict[str, Any]],
    priority_names: Optional[Set[str]] = None,
    priority_ids: Optional[Set[str]] = None,
) -> List[int]:
    """SB-25: the order the apps' actions are read in. First the apps the builder is known to need (``priority_ids``: the
    apps the org chose per category; then the newest version of each of ``priority_names``: the starter templates' and
    the chosen apps' names), then, for every other name (as ``_project_app`` names it), the index of its newest version
    (``domain.shuffle.version_key``; the earlier listed on a tie), in listing order; then every other index in listing
    order. Pure."""
    names = {S.clean(n, S.NAME_MAX) for n in priority_names or () if isinstance(n, str)}
    ids = {i for i in priority_ids or () if isinstance(i, str)}
    newest: Dict[Any, int] = {}
    for i, app in enumerate(apps):
        name = _listed_name(app)
        held = newest.get(name)
        if held is None or S.version_key(S.clean(app.get("app_version"), 32)) > S.version_key(S.clean(apps[held].get("app_version"), 32)):
            newest[name] = i
    first = sorted(newest.values())
    head: List[int] = [i for i, app in enumerate(apps) if app.get("id") in ids]
    head += [i for i in first if _listed_name(apps[i]) in names and i not in head]
    chosen = set(head)
    order = head + [i for i in first if i not in chosen]
    chosen.update(first)
    return order + [i for i in range(len(apps)) if i not in chosen]


def _priority_refs(target: ShuffleTarget) -> Tuple[Set[str], Set[str]]:
    """SB-25: ``(names, ids)`` of the apps whose actions a catalogue read reads first: the apps the starter templates name
    (``name:``) and, when already cached, the apps the org chose per category (never on a shared org: SB-22). Read from
    memory only (no Shuffle call); never raises."""
    names: Set[str] = set()
    ids: Set[str] = set()
    try:
        from app.playbooks.services.library import (
            STARTER_TEMPLATES,  # the library imports this module
        )

        for template in STARTER_TEMPLATES:
            names.update(n for n in template.get("requires_shuffle_apps") or () if isinstance(n, str))
        framework = None if getattr(target, "shared", False) else cached_framework(target)
        for key, chosen in (framework or {}).items():
            if key in S.CATEGORIES and isinstance(chosen, tuple) and len(chosen) == 2:
                if isinstance(chosen[0], str):
                    ids.add(chosen[0])
                if isinstance(chosen[1], str):
                    names.add(chosen[1])
    except Exception as exc:  # an ordering hint only: the read goes on in listing order
        logger.warning(f"Response Builder could not order the Shuffle catalogue read ({type(exc).__name__})")
    return names, ids


@dataclass
class _DetailRead:
    """SB-25: one app's ``tools/list`` read, projected as soon as it is read so its raw answer is dropped (credentials are
    attached later). ``status``: ``read`` (``info``, ``count`` actions of ``size`` bytes), ``failed`` (Shuffle refused or
    failed: ``actions_error``) or ``unread`` (not read: past the read's deadline or its held budget)."""

    status: str
    info: Optional[AppInfo] = None
    count: int = 0
    size: int = 0


def _project_read(app: Dict[str, Any], tools: List[Dict[str, Any]]) -> _DetailRead:
    """SB-25: an app's ``tools/list`` answer projected (no credentials yet), with its action count and bytes. Pure."""
    info = _project_app(app, tools, [])
    if info is None:
        return _DetailRead("failed")
    return _DetailRead("read", info, len(info.actions), sum(_action_bytes(a) for a in info.actions.values()))


def _project_catalogue(
    apps: List[Dict[str, Any]],
    order: List[int],
    reads: Dict[int, _DetailRead],
    credentials: List[Dict[str, Any]],
    truncated: bool,
    left_out: int,
) -> Catalogue:
    """SB-25: the catalogue from what was read (pure; run off the event loop). The first ``MAX_APPS_WITH_ACTIONS`` apps of
    ``order`` keep their projected ``tools/list`` (failed: ``actions_error``; not read: ``actions_unread``), each kept
    whole while the catalogue's action and byte budgets allow, else listed ``actions_unread``; the rest are listed
    ``actions_unread``. The apps come out in Shuffle's order."""
    index = _CredentialIndex(credentials)
    projected: Dict[int, AppInfo] = {}
    total_actions = 0
    total_bytes = 0
    for rank, i in enumerate(order):
        app = apps[i]
        rows = index.rows_for(app.get("id"), app.get("name"))
        read = reads.get(i) if rank < MAX_APPS_WITH_ACTIONS else None
        if read is None or read.status == "unread" or (read.status == "read" and read.info is None):
            info = _project_app(app, None, rows, unread=True)
        elif read.status == "failed":
            info = _project_app(app, None, rows)
        elif total_actions + read.count > MAX_CATALOGUE_ACTIONS or total_bytes + read.size > MAX_CATALOGUE_ACTION_BYTES:
            # All of the app's actions or none: a half-listed app would read as "no such action" for the rest.
            info = _project_app(app, None, rows, unread=True)
        else:
            total_actions += read.count
            total_bytes += read.size
            info = dataclasses.replace(read.info, credentials=_credentials_for(app, rows))
        if info is not None:
            projected[i] = info
    out: Dict[str, AppInfo] = {}
    for i in range(len(apps)):
        info = projected.get(i)
        if info is not None and info.app_id not in out:
            out[info.app_id] = info
    return Catalogue(
        apps=out,
        partial=any(a.actions_error for a in out.values()),
        truncated=truncated,
        apps_left_out=left_out,
        actions_unread_apps=sum(1 for a in out.values() if a.actions_unread),
    )


async def _read_catalogue(target: ShuffleTarget) -> Catalogue:
    async with ShuffleClient(target) as client:
        valid = _listed_apps(await client.list_apps())
        truncated = len(valid) > MAX_APPS
        left_out = max(0, len(valid) - MAX_APPS)
        apps = valid[:MAX_APPS]
        credentials = await client.list_credentials()
        names, ids = _priority_refs(target)
        order = _detail_order(apps, names, ids)
        detailed = order[:MAX_APPS_WITH_ACTIONS]
        sem = asyncio.Semaphore(TOOLS_CONCURRENCY)
        # SB-25: what the reads already projected holds; past ``HELD_ACTIONS`` / ``HELD_ACTION_BYTES`` no read starts.
        held = {"actions": 0, "bytes": 0}

        async def tools_of(app: Dict[str, Any]) -> _DetailRead:
            async with sem:
                if held["actions"] >= HELD_ACTIONS or held["bytes"] >= HELD_ACTION_BYTES:
                    return _DetailRead("unread")
                try:
                    tools = await client.tools_list(app.get("id"))
                except ShuffleError:
                    return _DetailRead("failed")
                # Projected at once, under the read's slot: at most ``TOOLS_CONCURRENCY`` raw answers are held at a time.
                read = await asyncio.to_thread(_project_read, app, tools)
                del tools
                held["actions"] += read.count
                held["bytes"] += read.size
                return read

        tasks = {i: asyncio.ensure_future(tools_of(apps[i])) for i in detailed}
        try:
            if tasks:
                await asyncio.wait(list(tasks.values()), timeout=TOOLS_BUDGET_SECONDS)
        finally:
            for task in tasks.values():  # past the budget, or the read itself stopped: no read is left running
                if not task.done():
                    task.cancel()
        reads: Dict[int, _DetailRead] = {}
        for i, task in tasks.items():
            if not task.done() or task.cancelled():
                reads[i] = _DetailRead("unread")  # SB-25: the deadline cut it: not read, not a Shuffle failure
            elif task.exception() is not None:
                reads[i] = _DetailRead("failed")
            else:
                reads[i] = task.result()
    # SB-25: up to 2000 apps and their credentials, projected off the event loop.
    return await asyncio.to_thread(_project_catalogue, apps, order, reads, credentials, truncated, left_out)


async def load_catalogue(target: ShuffleTarget, refresh: bool = False) -> Catalogue:
    """The org's catalogue, cached (``refresh`` reads it afresh). Raises ``ShuffleError`` when Shuffle can't be read."""
    key = cache_key(target)
    if refresh:
        forget_validate_reads(target)  # SB-24: a refresh is never answered from ``/validate``'s memo afterwards
    else:
        hit = _get(_CATALOGUES, key)
        if hit is not None:
            return hit
    async with _lock("catalogue", key):
        if not refresh:
            hit = _get(_CATALOGUES, key)
            if hit is not None:
                return hit
        catalogue = await _read_catalogue(target)
        _put(_CATALOGUES, key, catalogue, FAILURE_TTL_SECONDS if catalogue.partial else catalogue_ttl())
        return catalogue


# --- SB-8: re-checking an org's credentials without waiting for the catalogue's TTL -----------------------------------


def _recheck_rows(raw: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The active credentials of a ``list_credentials`` answer with a usable id, label cleaned, ``valid`` kept."""
    out: List[Dict[str, Any]] = []
    for cred in raw:
        if not cred.get("active"):
            continue
        cid = cred.get("id")
        if not isinstance(cid, str) or not S.SHUFFLE_ID.fullmatch(cid):
            continue
        valid = cred.get("valid")
        out.append(
            {
                "id": cid,
                "label": S.clean(cred.get("label"), S.NAME_MAX) or cid,
                "app_id": cred.get("app_id"),
                "app_name": cred.get("app_name"),
                "active": True,
                "valid": valid if isinstance(valid, bool) else None,
            },
        )
    return out


def _patch_catalogue_credentials(key: Tuple[str, str], rows: List[Dict[str, Any]]) -> bool:
    """Replace each cached app's credentials with ``rows`` (``_credentials_for``, so still ``{id, label}``), keeping the
    catalogue's expiry (never extended). A new ``Catalogue`` and new ``AppInfo``s: nothing another coroutine holds is
    changed under it. ``False`` when no unexpired catalogue is cached (nothing is read to make one)."""
    hit = _CATALOGUES.get(key)
    if hit is None:
        return False
    expires, catalogue = hit
    if time.monotonic() >= expires:
        _CATALOGUES.pop(key, None)
        return False
    index = _CredentialIndex(rows)  # SB-25: one pass over the credentials, not one per app
    apps = {
        # The raw name, as ``_project_app`` compared it: a cleaned one would stop (or start) matching a credential saved
        # for another version of the app by name.
        app_id: dataclasses.replace(
            app,
            credentials=_credentials_for({"id": app.app_id, "name": app.raw_name}, index.rows_for(app.app_id, app.raw_name)),
        )
        for app_id, app in catalogue.apps.items()
    }
    _CATALOGUES[key] = (expires, dataclasses.replace(catalogue, apps=apps))
    return True


def recheck_seconds_left(target: ShuffleTarget) -> float:
    """How long until ``target``'s org may be re-checked again (0 when it may now)."""
    hit = _RECHECKS.get(cache_key(target))
    return max(0.0, hit[0] - time.monotonic()) if hit is not None else 0.0


async def recheck_credentials(target: ShuffleTarget) -> Tuple[CredentialRecheck, bool, float]:
    """SB-8: re-read the org's saved credentials (``GET /apps/authentication`` only: no app list, no ``tools/list``) and
    patch the cached catalogue's ``AppInfo.credentials``, without reloading the rest of it. At most once per
    ``CREDENTIAL_RECHECK_SECONDS`` per org: inside the window the stored answer comes back (``cached`` true) and Shuffle
    is not asked. Returns ``(entry, cached, seconds until the next re-check)``.

    A 429 raises ``ShuffleError("credentials_rate_limited")`` with nothing patched; any other ``ShuffleError`` (an
    unreachable Shuffle, a timeout, a refused key) is raised as it is. Either is remembered for the window too: a retry
    inside it gets the same refusal without asking Shuffle, so a failing Shuffle is still asked at most once per window.
    The patch is made under the catalogue's own lock, so a catalogue read already in flight (which may have
    read the credentials earlier) can't overwrite the fresher list."""
    key = cache_key(target)
    async with _lock("credentials", key):
        held = _get(_RECHECKS, key)
        if held is not None:
            if held.failed_kind is not None:
                raise ShuffleError(held.failed_kind)
            return held, True, recheck_seconds_left(target)
        try:
            async with ShuffleClient(target) as client:
                raw = await client.list_credentials(rate_limit_kind="credentials_rate_limited")
        except ShuffleError as exc:
            failed = CredentialRecheck(rows=[], checked_at=now_utc(), failed_kind=exc.kind)
            _put(_RECHECKS, key, failed, CREDENTIAL_RECHECK_SECONDS)
            forget_validate_reads(target)  # SB-24
            raise
        rows = _recheck_rows(raw)
        async with _lock("catalogue", key):
            updated = _patch_catalogue_credentials(key, rows)
        forget_validate_reads(target)  # SB-24: ``/validate`` reads afresh after a re-check
        entry = CredentialRecheck(rows=rows, checked_at=now_utc(), catalogue_updated=updated)
        _put(_RECHECKS, key, entry, CREDENTIAL_RECHECK_SECONDS)
        return entry, False, recheck_seconds_left(target)


def recheck_listing(target: ShuffleTarget, entry: CredentialRecheck) -> List[Dict[str, Any]]:
    """SB-8: the re-check's answer per app. With a cached catalogue: each app that needs a credential or has one, with
    its credentials (``{id, label, valid}``), ``ready`` and Shuffle's page to add one (``credential_setup_url``, only
    while one is needed and none is saved). Without one: the credentials grouped by their app (``credential_required``
    and ``ready`` unknown). Never a key, an org id or a credential's fields."""
    from app.playbooks.services.shuffle_library import (
        credential_setup_url,  # shuffle_library imports this module
    )

    valid = {r["id"]: r.get("valid") for r in entry.rows}
    catalogue = _get(_CATALOGUES, cache_key(target))
    out: List[Dict[str, Any]] = []
    if catalogue is not None:
        for app in catalogue.apps.values():
            if not app.credential_required and not app.credentials:
                continue
            if len(out) >= MAX_APPS:
                break
            out.append(
                {
                    "app_id": app.app_id,
                    "name": app.name,
                    "version": app.version,
                    "credential_required": app.credential_required,
                    "credentials": [
                        {"id": c["id"], "label": c["label"], "valid": valid.get(c["id"])} for c in app.credentials[:MAX_CREDENTIALS_PER_APP]
                    ],
                    "ready": (not app.credential_required) or bool(app.credentials),
                    "credential_setup_url": credential_setup_url(target, app),
                },
            )
        return out
    grouped: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    for row in entry.rows:
        app_id = row.get("app_id")
        if not isinstance(app_id, str) or not S.SHUFFLE_ID.fullmatch(app_id):
            continue
        app = grouped.get(app_id)
        if app is None:
            if len(grouped) >= MAX_APPS:
                continue
            app = {
                "app_id": app_id,
                "name": S.clean(row.get("app_name"), S.NAME_MAX) or app_id,
                "version": "",
                "credential_required": None,
                "credentials": [],
                "ready": None,
                "credential_setup_url": None,
            }
            grouped[app_id] = app
        if len(app["credentials"]) < MAX_CREDENTIALS_PER_APP:
            app["credentials"].append({"id": row["id"], "label": row["label"], "valid": row.get("valid")})
    return list(grouped.values())


def cached_framework(target: ShuffleTarget) -> Optional[Dict[str, Tuple[str, str]]]:
    """SH7b: the cached chosen app per category for ``target``, or ``None``. Never asks Shuffle (a dry run's check)."""
    return _get(_FRAMEWORK, cache_key(target))


async def load_framework(target: ShuffleTarget, refresh: bool = False) -> Dict[str, Tuple[str, str]]:
    """SH7b: the org's chosen app per tool category (``{key: (app id, name)}``, ``domain.shuffle.project_framework``),
    kept as long as a catalogue (``refresh`` reads it afresh). One read per org at a time; a failure is not kept. Raises
    ``ShuffleError``."""
    key = cache_key(target)
    if not refresh:
        hit = _get(_FRAMEWORK, key)
        if hit is not None:
            return hit
    async with _lock("framework", key):
        if not refresh:
            hit = _get(_FRAMEWORK, key)
            if hit is not None:
                return hit
        async with ShuffleClient(target) as client:
            raw = await client.framework_configuration()
        projected = S.project_framework(raw)
        _put(_FRAMEWORK, key, projected, catalogue_ttl())
        return projected


# --- workflows -------------------------------------------------------------------------------------------------------


def _project_workflows(raw: List[Dict[str, Any]], catalogue: Catalogue, key_secrets: Tuple[str, ...] = ()) -> WorkflowList:
    """The org's workflows as CoPilot lists them. SB-16: ``key_secrets`` (the key and the org id) are scrubbed from a
    step's label before it makes its ``step_results`` key."""
    out: Dict[str, WorkflowInfo] = {}
    environments: Dict[str, Counter] = {}
    for wf in raw:
        name = wf.get("name") if isinstance(wf.get("name"), str) else ""
        if name.startswith(S.HELPER_PREFIX):
            # PB-11: CoPilot's own helper workflows are neither listed nor counted. Their runners came from a block's
            # choice, so counting them would make that choice every other block's automatic runner.
            continue
        actions = [a for a in wf.get("actions") or [] if isinstance(a, dict)]
        for a in actions:
            env = a.get("environment")
            app_id = a.get("app_id")
            if isinstance(env, str) and env.strip() and isinstance(app_id, str):
                environments.setdefault(app_id, Counter())[env.strip()] += 1
        wid = wf.get("id")
        if not isinstance(wid, str) or not S.SHUFFLE_ID.fullmatch(wid):
            continue
        if len(out) >= MAX_WORKFLOWS:
            continue
        apps: List[str] = []
        for a in actions:
            label = S.clean(a.get("app_name"), S.NAME_MAX)
            if label and label not in apps:
                apps.append(label)
        triggers = [S.clean(t.get("trigger_type"), 32).upper() for t in wf.get("triggers") or [] if isinstance(t, dict)]
        unread = {a.get("app_id") for a in actions if getattr(catalogue.apps.get(a.get("app_id")), "actions_error", False)}
        flow = S.workflow_dataflow(wf)
        out[wid] = WorkflowInfo(
            id=wid,
            name=S.clean(name, S.NAME_MAX) or wid,
            description=S.clean(wf.get("description"), S.DESCRIPTION_MAX),
            steps=len(actions),
            apps=apps[:50],
            triggers=[t for t in triggers if t][:20],
            risk=S.workflow_risk(wf, catalogue.risk_lookup, flow),
            unchecked=bool(unread),
            steps_detail=S.workflow_steps(wf, catalogue.risk_lookup),
            app_ids=sorted({a["app_id"] for a in actions if isinstance(a.get("app_id"), str) and S.SHUFFLE_ID.fullmatch(a["app_id"])})[
                :200
            ],
            dataflow=flow,
            risk_reasons=S.workflow_risk_reasons(wf, flow),
            step_keys=S.workflow_step_keys(wf, key_secrets),
        )
    return WorkflowList(workflows=out, environments=environments)


async def load_workflows(target: ShuffleTarget, refresh: bool = False) -> WorkflowList:
    """The org's workflows (CoPilot's helpers left out), each with its risk. Raises ``ShuffleError`` (SB-1:
    ``shared_workflows`` for a shared org, before anything is read)."""
    require_unshared(target, "workflows")
    key = cache_key(target)
    if not refresh:
        hit = _get(_WORKFLOWS, key)
        if hit is not None:
            return hit
    catalogue = await load_catalogue(target, refresh=refresh)
    async with _lock("workflows", key):
        if not refresh:
            hit = _get(_WORKFLOWS, key)
            if hit is not None:
                return hit
        async with ShuffleClient(target) as client:
            raw = (await client.list_workflows())[: MAX_WORKFLOWS * 4]
        # SB-2 reads every step's values (bounded, but up to megabytes a workflow): off the event loop.
        listed = await asyncio.to_thread(_project_workflows, raw, catalogue, S.target_secrets(target))
        ttl = min(WORKFLOWS_TTL_SECONDS, catalogue_ttl()) if catalogue_ttl() > 0 else 0
        # Risks computed from a catalogue read in part are kept no longer than that catalogue.
        _put(_WORKFLOWS, key, listed, min(ttl, FAILURE_TTL_SECONDS) if catalogue.partial else ttl)
        return listed


async def environment_for(target: ShuffleTarget, app_id: str) -> str:
    """Where a helper step for ``app_id`` runs: the environment the org's own workflows use most for that app, else the
    org's default environment, else ``Cloud``. It names the helper (``domain.shuffle.helper_digest``), so a Shuffle that
    can't be read raises ``ShuffleError`` rather than guessing (a guess would make a second helper on another runner).

    SB-1: on a shared org (only under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``) it is the org's Shuffle Cloud runner
    (``domain.shuffle.cloud_runner``), never an on-premises one (it may sit in another customer's network), and the
    org's workflows are never read; with no Cloud runner it raises ``shared_no_cloud``."""
    if target.shared:
        runner = S.cloud_runner(await load_environments(target))
        if runner is None:
            raise ShuffleError("shared_no_cloud")
        return runner
    listed = await load_workflows(target)
    counts = listed.environments.get(app_id)
    if counts:
        return counts.most_common(1)[0][0]
    async with ShuffleClient(target) as client:
        env = await client.default_environment()
    return env or FALLBACK_ENVIRONMENT


def cached_environments(target: ShuffleTarget) -> Optional[List[Dict[str, Any]]]:
    """The cached runner list for ``target``, or ``None``. Never asks Shuffle (a dry run's check)."""
    return _get(_ENVIRONMENTS, cache_key(target))


async def load_environments(target: ShuffleTarget, refresh: bool = False) -> List[Dict[str, Any]]:
    """The org's runners (``domain.shuffle.project_environments``: archived ones left out), kept ``ENVIRONMENTS_TTL_SECONDS``
    (``refresh`` reads them afresh). One read per org at a time; a failure is not kept. Raises ``ShuffleError``."""
    key = cache_key(target)
    if not refresh:
        hit = _get(_ENVIRONMENTS, key)
        if hit is not None:
            return hit
    async with _lock("environments", key):
        if not refresh:
            hit = _get(_ENVIRONMENTS, key)
            if hit is not None:
                return hit
        async with ShuffleClient(target) as client:
            raw = await client.list_environments()
        projected = S.project_environments(raw, time.time())
        _put(_ENVIRONMENTS, key, projected, ENVIRONMENTS_TTL_SECONDS)
        return projected


async def usage_blocked(target: ShuffleTarget) -> bool:
    """Whether ``GET /getinfo`` says the org's app runs are used up (``domain.shuffle.runs_blocked_from_info``). Kept
    ``USAGE_TTL_SECONDS``; a failure, or an answer that says nothing for this org, reads ``False`` and is kept
    ``USAGE_FAILURE_TTL_SECONDS``. Never raises: it only informs the UI (an execute is never made to find out)."""
    key = cache_key(target)
    hit = _get(_USAGE, key)
    if hit is not None:
        return hit
    async with _lock("usage", key):
        hit = _get(_USAGE, key)
        if hit is not None:
            return hit
        verdict: Optional[bool] = None
        try:
            async with ShuffleClient(target) as client:
                verdict = S.runs_blocked_from_info(await client.get_info(), target.org_id)
        except ShuffleError:
            verdict = None
        except Exception as exc:
            logger.warning(f"Response Builder Shuffle usage check failed ({type(exc).__name__})")
            verdict = None
        _put(_USAGE, key, bool(verdict), USAGE_TTL_SECONDS if verdict is not None else USAGE_FAILURE_TTL_SECONDS)
        return bool(verdict)


def forget_usage(target: ShuffleTarget) -> None:
    """Drop the org's cached getinfo verdict (a run just started, so its app runs aren't used up)."""
    _USAGE.pop(cache_key(target), None)


def runs_known_blocked(target: ShuffleTarget) -> bool:
    """SB-4: whether this process knows the org's app runs are used up: Shuffle refused a run for its app-run limit
    lately (``runs_blocked_noted``), or a cached getinfo verdict says so (``usage_blocked``'s cache, as ``/shuffle/status``
    left it). Memory only, never a Shuffle call; unknown reads ``False`` (Shuffle's own refusal is still the real gate)."""
    return runs_blocked_noted(target) or bool(_get(_USAGE, cache_key(target)))


# --- SH7a: the org's plain app list, and forgetting an org after its apps change ----------------------------------------


def _project_org_apps(listed: List[Dict[str, Any]]) -> List[OrgApp]:
    out: List[OrgApp] = []
    seen: Set[str] = set()
    for app in listed:
        app_id = app.get("id")
        if not isinstance(app_id, str) or not S.SHUFFLE_ID.fullmatch(app_id) or app_id in seen:
            continue
        seen.add(app_id)
        auth = app.get("authentication") if isinstance(app.get("authentication"), dict) else {}
        actions = app.get("actions")
        out.append(
            OrgApp(
                app_id=app_id,
                name=S.clean(app.get("name"), S.NAME_MAX) or app_id,
                credential_required=auth.get("required") is True,
                actions_count=len(actions) if isinstance(actions, list) else None,
                version=S.clean(app.get("app_version"), 64),
            ),
        )
    return out


async def load_org_apps(target: ShuffleTarget, refresh: bool = False) -> List[OrgApp]:
    """The org's apps (id, name, whether one needs a credential, how many actions), from one ``GET /apps``, kept
    ``ORG_APPS_TTL_SECONDS`` (``refresh`` reads them afresh). One read per org at a time. Raises ``ShuffleError``."""
    key = cache_key(target)
    if not refresh:
        hit = _get(_ORG_APPS, key)
        if hit is not None:
            return hit
    async with _lock("org_apps", key):
        if not refresh:
            hit = _get(_ORG_APPS, key)
            if hit is not None:
                return hit
        async with ShuffleClient(target) as client:
            listed = await client.list_apps()
        apps = _project_org_apps(listed)
        _put(_ORG_APPS, key, apps, ORG_APPS_TTL_SECONDS)
        return apps


def forget_org(target: ShuffleTarget) -> None:
    """SH7a: drop everything kept about the org's apps (its catalogue, workflow risks, app list, chosen tool per category
    (SH7b), a remembered library failure and SB-24's ``/validate`` memo), so an app just added or removed shows at the
    next read."""
    key = cache_key(target)
    for cache in (_CATALOGUES, _WORKFLOWS, _ORG_APPS, _FRAMEWORK, _LIBRARY_FAILED, _VALIDATE_FRESH):
        cache.pop(key, None)


def credential_for(app: AppInfo, given: Any, *, shared: bool = False) -> Tuple[Optional[str], Optional[str]]:
    """``(credential id, None)`` the action runs with, or ``(None, fixed error)``: a named credential must be one of the
    app's active ones for this org; with none named, the app's only one when it needs one (``""`` when it needs none).

    SB-1: on a ``shared`` org (only under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``) nothing is picked for the block: its
    credentials may be another customer's, so an app that needs one runs only with one the block names
    (``SHARED_ORG_CREDENTIAL``)."""
    ids = [c["id"] for c in app.credentials]
    credential_id = str(given or "").strip()
    if credential_id:
        if credential_id not in ids:
            return None, S.CREDENTIAL_INVALID
        return credential_id, None
    if app.credential_required:
        if not ids:
            return None, S.CREDENTIAL_NONE
        if shared:
            return None, S.SHARED_ORG_CREDENTIAL
        if len(ids) != 1:
            return None, S.CREDENTIAL_REQUIRED
        return ids[0], None
    return "", None


def credential_label(app: AppInfo, credential_id: Optional[str]) -> Optional[str]:
    for cred in app.credentials:
        if credential_id and cred.get("id") == credential_id:
            return cred.get("label")
    return None


# --- fresh risk checks (Shuffle read now, not the cache) ---------------------------------------------------------------
#: The most distinct apps a fresh workflow check reads (``tools/list`` each); a workflow using more is a change.
FRESH_MAX_APPS = 10


async def _fresh_tools(client: ShuffleClient, app_ids: List[str]) -> Dict[str, Dict[str, str]]:
    """``{app id: {action name: risk}}`` from each app's ``tools/list`` read now (bounded by ``TOOLS_BUDGET_SECONDS``).
    Raises ``ShuffleError`` when one can't be read (the caller fails closed)."""
    sem = asyncio.Semaphore(TOOLS_CONCURRENCY)

    async def one(app_id: str) -> Tuple[str, Dict[str, str]]:
        async with sem:
            tools = await client.tools_list(app_id)
        risks: Dict[str, str] = {}
        for tool in tools:
            name = tool.get("name")
            if isinstance(name, str) and name not in risks:
                risks[name] = S.risk_from_hints(tool.get("annotations"))
        return app_id, risks

    try:
        async with asyncio.timeout(TOOLS_BUDGET_SECONDS):
            pairs = await asyncio.gather(*(one(a) for a in app_ids))
    except TimeoutError:
        raise ShuffleError("timeout") from None
    return dict(pairs)


async def fresh_action_risk(target: ShuffleTarget, app_id: str, action: str) -> Optional[str]:
    """The action's risk from Shuffle's hints read now (``None``: Shuffle no longer lists it). Raises ``ShuffleError``."""
    async with ShuffleClient(target) as client:
        risks = await _fresh_tools(client, [app_id])
    return risks.get(app_id, {}).get(action)


def _app_rows(apps: List[Dict[str, Any]]) -> List[Tuple[str, str, str]]:
    """``(id, name, version)`` of each of the org's apps as the catalogue names them (``_project_app``)."""
    rows: List[Tuple[str, str, str]] = []
    for app in apps:
        app_id = app.get("id")
        if isinstance(app_id, str) and S.SHUFFLE_ID.fullmatch(app_id):
            rows.append((app_id, S.clean(app.get("name"), S.NAME_MAX) or app_id, S.clean(app.get("app_version"), 32)))
    return rows


async def read_action_state(
    target: ShuffleTarget,
    app_id: str,
    action: str,
    category_ref: Optional[str] = None,
) -> Optional[Tuple[AppInfo, ActionInfo]]:
    """SH3: an app action as Shuffle has it now (its app, its ``tools/list`` entry and the org's credentials, read with
    one client), projected as the catalogue would: ``None`` when the app or the action is gone or no longer offered.
    Raises ``ShuffleError`` when Shuffle can't be read.

    SH7b: with ``category_ref`` (the block was resolved from ``category:`` + ``label:``), the resolution is made again
    from Shuffle now, with the same rules: ``None`` unless the category's chosen app is still ``app_id`` and exactly one
    of its offered actions still carries the label, ``action``. The approval then reads it as gone (``target_changed``),
    and the runner as changed since approval. SB-22: on a shared org a ``category_ref`` is ``None`` at once, before any
    Shuffle call: the org's per-category choice is never read."""
    split = S.split_category_ref(category_ref) if category_ref is not None else None
    if category_ref is not None and split is None:
        return None
    if split is not None and getattr(target, "shared", False):
        return None  # SB-22: a shared org's chosen tool per category is never read (it may be another customer's app)
    async with ShuffleClient(target) as client:
        apps = await client.list_apps()
        if split is not None:
            framework = S.project_framework(await client.framework_configuration())
            if S.pick_category_app(framework.get(split[0]), _app_rows(apps)) != app_id:
                return None
        raw = next((a for a in apps if a.get("id") == app_id), None)
        if raw is None:
            return None
        tools = await client.tools_list(app_id)
        credentials = await client.list_credentials()
    app = _project_app(raw, tools, credentials)
    info = app.actions.get(action) if (app is not None and isinstance(action, str)) else None
    if app is None or info is None:
        return None
    if split is not None:
        offered = [i for i in app.actions.values() if split[1] in i.labels]
        if len(offered) != 1 or offered[0].name != info.name:
            return None
    return app, info


async def fresh_workflow_risk(target: ShuffleTarget, workflow_id: str, catalogue: Catalogue) -> Optional[str]:
    """A workflow's risk from the workflow and its apps' hints read now (``read_workflow_state``); ``None`` when it is
    no longer one of the customer's workflows. Raises ``ShuffleError``."""
    state = await read_workflow_state(target, workflow_id, catalogue)
    return state.get("risk") if state is not None else None


async def read_workflow_state(target: ShuffleTarget, workflow_id: str, catalogue: Catalogue) -> Optional[Dict[str, Any]]:
    """A workflow as Shuffle has it now (a workflow is editable in Shuffle, so the listing may be stale): ``{workflow,
    risk, steps, digest, dataflow}``. Each step's risk is the worse of the catalogue's and the fresh hint's (a step the catalogue
    doesn't offer is a change); ``digest`` is ``domain.shuffle.workflow_definition_digest``. ``None`` when it is no
    longer one of the customer's workflows (gone, or a CoPilot helper). Raises ``ShuffleError`` (``unreachable`` when
    an app it uses could not be listed; SB-1: ``shared_workflows`` for a shared org, before anything is read)."""
    require_unshared(target, "workflows")
    async with ShuffleClient(target) as client:
        try:
            workflow = await client.get_workflow(workflow_id)
        except ShuffleError as exc:
            if exc.kind == "not_found":
                return None
            raise
        name = workflow.get("name") if isinstance(workflow.get("name"), str) else ""
        if workflow.get("id") not in (None, workflow_id) or name.startswith(S.HELPER_PREFIX):
            return None
        steps = [a for a in workflow.get("actions") or [] if isinstance(a, dict)]
        app_ids = sorted({a.get("app_id") for a in steps if isinstance(a.get("app_id"), str) and S.SHUFFLE_ID.fullmatch(a["app_id"])})
        if any(getattr(catalogue.apps.get(a), "actions_error", False) for a in app_ids):
            raise ShuffleError("unreachable")
        too_many = len(app_ids) > FRESH_MAX_APPS
        fresh = {} if too_many else await _fresh_tools(client, app_ids)

    def lookup(app_id: str, action: str) -> Optional[str]:
        cached = catalogue.risk_lookup(app_id, action)
        now = fresh.get(app_id, {}).get(action)
        return None if cached is None or now is None else S.worst([cached, now])

    step_lookup = catalogue.risk_lookup if too_many else lookup

    def judge() -> Dict[str, Any]:
        flow = S.workflow_dataflow(workflow)  # once: the risk reads it too
        return {
            "workflow": workflow,
            "risk": "change" if too_many else S.workflow_risk(workflow, lookup, flow),
            "steps": S.workflow_steps(workflow, step_lookup),
            "digest": S.workflow_definition_digest(workflow),
            "dataflow": flow,
        }

    # SB-2 reads every step's values (bounded, but up to megabytes): off the event loop.
    return await asyncio.to_thread(judge)


# --- the launch check ------------------------------------------------------------------------------------------------


def _literal(value: Any) -> Optional[str]:
    return value.strip() if isinstance(value, str) else None


def _arg_names(inputs: Dict[str, Any]) -> List[str]:
    return [name[len(S.ARG_PREFIX) :] for name in inputs if isinstance(name, str) and name.startswith(S.ARG_PREFIX)]


def _risk_issue(node: Any, required: str) -> Issue:
    return _issue(S.risk_issue_code(required), node_id=node.id)


def _environment_issue(node: Any, environments: Optional[List[Dict[str, Any]]]) -> Optional[Issue]:
    """SH3: a named runner must be one of the org's, not archived (``environments`` ``None``: not read, a dry run with
    nothing cached). A binding that isn't a typed name is refused here too."""
    binding = (node.inputs or {}).get("environment")
    if binding is None or isinstance(binding, (NodeRef, ItemRef)):
        return None  # unset (automatic), or refused structurally (select_must_be_literal)
    name = _literal(binding)
    if name is None:
        return _issue("shuffle_environment_invalid", node_id=node.id, input="environment")
    if name and environments is not None and name not in {e.get("name") for e in environments}:
        return _issue("shuffle_environment_unknown", node_id=node.id, input="environment")
    return None


def _names_environment(node: Any) -> bool:
    return bool(_literal((node.inputs or {}).get("environment")))


def _action_block_issues(
    node: Any,
    catalogue: Catalogue,
    fresh: Optional[Dict[str, Dict[str, str]]] = None,
    environments: Optional[List[Dict[str, Any]]] = None,
    portable: bool = False,
    shared: bool = False,
) -> List[Issue]:
    """The Shuffle-side issues of one action block. ``portable`` (SH5: its app was named ``name:<App>``, as a template
    names it): a credential this customer's org has none, or several, of is ``shuffle_credential_needed`` (the template
    can't know which one; one alone was already filled in by ``_resolve_portable_refs``). ``shared`` (SB-1, a shared org
    under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``): an app that needs a credential must have one named in the block
    (``shuffle_org_shared_credential``), never the org's only one."""
    issues: List[Issue] = []
    inputs = node.inputs or {}
    app_id, action = _literal(inputs.get("app_id")), _literal(inputs.get("action"))
    app = catalogue.apps.get(app_id) if app_id else None
    if app is not None and app.actions_error:
        return [_issue("shuffle_unreachable", node_id=node.id)]
    if app is not None and app.actions_unread:
        # SB-25: listed, but its actions weren't read: its risk can't be checked, so nothing is guessed.
        return [_issue("shuffle_actions_unread", node_id=node.id, input="app_id")]
    info = app.actions.get(action) if (app is not None and action) else None
    if info is None:
        offered = app is not None and action in app.excluded_names
        return [_issue("shuffle_action_not_offered" if offered else "shuffle_unknown_action", node_id=node.id, input="action")]
    required = info.risk
    if fresh is not None:
        now = fresh.get(app.app_id, {}).get(info.name)
        if now is None:
            return [_issue("shuffle_unknown_action", node_id=node.id, input="action")]
        required = S.worst([info.risk, now])
    if S.weaker(S.risk_of_block_type(node.type), required):
        issues.append(_risk_issue(node, required))
    binding = inputs.get("credential_id")
    credential = _literal(binding)
    ids = [c["id"] for c in app.credentials]
    if credential:
        if credential not in ids:
            issues.append(_issue("shuffle_credential_invalid", node_id=node.id, input="credential_id"))
    elif binding is not None and not isinstance(binding, str):
        issues.append(_issue("shuffle_credential_invalid", node_id=node.id, input="credential_id"))
    elif app.credential_required and shared and ids:
        issues.append(_issue("shuffle_org_shared_credential", node_id=node.id, input="credential_id"))
    elif app.credential_required and len(ids) != 1:
        if portable:
            issues.append(_issue("shuffle_credential_needed", node_id=node.id, input="credential_id"))
        elif not ids:
            issues.append(_issue("shuffle_credential_none", node_id=node.id, input="credential_id"))
        else:
            issues.append(_issue("shuffle_credential_required", node_id=node.id, input="credential_id"))
    # Every argument named (each must be one of the action's inputs), and the ones that hold a value, merged exactly as
    # ``build_execution_argument`` merges them at run time (the ``arguments`` object, then each ``arg.*`` over it): an
    # argument left as "" (a template's field to fill) or null is not set. A binding (an entity, a block's output) is set.
    merged: Dict[str, Any] = {}
    args = inputs.get("arguments")
    bound_args = isinstance(args, NodeRef) or (args is not None and not isinstance(args, str))
    if isinstance(args, str):
        parsed, ok = S.parse_json_object(args)
        if ok and parsed is not None:
            merged.update(parsed)
    for key in _arg_names(inputs):
        merged[key] = inputs.get(f"{S.ARG_PREFIX}{key}")
    named: List[str] = list(merged)
    given: List[str] = [k for k, v in merged.items() if v is not None and v != ""]
    for key in named:
        if key not in info.params:
            issues.append(_issue("shuffle_unknown_argument", node_id=node.id, input=f"{S.ARG_PREFIX}{key}"[:64]))
            break
    if not bound_args:
        for name in info.required:
            if name not in given and not info.defaults.get(name):
                issues.append(_issue("shuffle_missing_argument", node_id=node.id, input=f"{S.ARG_PREFIX}{name}"[:64]))
                break
    env_issue = _environment_issue(node, environments)
    if env_issue is not None:
        issues.append(env_issue)
    return issues


def _workflow_block_issues(node: Any, listed: WorkflowList, fresh_risk: Optional[str] = None, fresh: bool = False) -> List[Issue]:
    binding = (node.inputs or {}).get("workflow_id")
    if binding is None or (isinstance(binding, str) and not binding.strip()):
        return [_issue("shuffle_workflow_needed", node_id=node.id, input="workflow_id")]  # SH5: a template's field to fill
    wid = _literal(binding)
    info = listed.workflows.get(wid) if wid else None
    if info is None or (fresh and fresh_risk is None):
        return [_issue("shuffle_unknown_workflow", node_id=node.id, input="workflow_id")]
    if info.unchecked:
        return [_issue("shuffle_unreachable", node_id=node.id)]
    required = S.worst([info.risk, fresh_risk]) if fresh else info.risk
    if S.weaker(S.risk_of_block_type(node.type), required):
        return [_risk_issue(node, required)]
    return []


# --- SB-24: ``/validate``'s short memo of those fresh reads -----------------------------------------------------------
#: How long ``/validate`` may reuse the fresh reads it made for an org (seconds), and the most apps and workflows one
#: org's memo keeps (beyond that they are read, not kept). A launch, a dry run, an approval and a run never use it.
VALIDATE_FRESH_SECONDS = 20.0
VALIDATE_FRESH_MAX_ITEMS = 64


@dataclass
class _FreshMemo:
    """SB-24: what ``/validate`` read from Shuffle now for one org, reused only while ``catalogue`` is still the org's
    cached catalogue (the same object: a refresh or a credential re-check replaces it). Only risks, dataflows and the
    chosen tool per category; never a workflow's body."""

    catalogue: Any
    #: app id -> {action name: risk}, from each app's ``tools/list``.
    tools: Dict[str, Dict[str, str]] = field(default_factory=dict)
    #: workflow id -> (its risk, ``None`` when gone; its dataflow, ``None`` when gone).
    workflows: Dict[str, Tuple[Optional[str], Optional[S.WorkflowDataflow]]] = field(default_factory=dict)
    #: the org's chosen app per category (``load_framework``), when ``/validate`` read it.
    framework: Optional[Dict[str, Tuple[str, str]]] = None


#: Per org + URL/key digest (``cache_key``): never shared across orgs, and a rotated key reads afresh.
_VALIDATE_FRESH: "OrderedDict[Tuple[str, str], Tuple[float, _FreshMemo]]" = OrderedDict()


def forget_validate_reads(target: ShuffleTarget) -> None:
    """SB-24: drop ``/validate``'s memo for ``target``'s org (a catalogue refresh, a credential re-check, an app added or
    removed), so its next check reads Shuffle now."""
    _VALIDATE_FRESH.pop(cache_key(target), None)


def _memo_for(key: Tuple[str, str], catalogue: Any) -> _FreshMemo:
    """The org's current memo for ``catalogue``, or a new (empty) one put in its place."""
    memo = _get(_VALIDATE_FRESH, key)
    if memo is None or memo.catalogue is not catalogue:
        memo = _FreshMemo(catalogue=catalogue)
        _put(_VALIDATE_FRESH, key, memo, VALIDATE_FRESH_SECONDS)
    return memo


def _memo_current(key: Tuple[str, str], memo: _FreshMemo) -> bool:
    """Whether ``memo`` is still the org's memo: one dropped (or replaced) while its reads ran takes nothing more."""
    hit = _VALIDATE_FRESH.get(key)
    return hit is not None and hit[1] is memo


async def _framework_for_check(target: ShuffleTarget, catalogue: Any, reuse: bool) -> Dict[str, Tuple[str, str]]:
    """The org's chosen app per category read now (``load_framework(refresh=True)``); with ``reuse`` (SB-24,
    ``/validate`` only) the one read under ``VALIDATE_FRESH_SECONDS`` ago for this org and catalogue, else read now and
    kept for the next check (one read per org at a time). Raises ``ShuffleError`` (nothing kept)."""
    if not reuse:
        return await load_framework(target, refresh=True)
    key = cache_key(target)
    async with _lock("validate_framework", key):
        memo = _memo_for(key, catalogue)
        if memo.framework is not None:
            return memo.framework
        framework = await load_framework(target, refresh=True)
        if _memo_current(key, memo):
            memo.framework = framework
        return framework


async def _read_fresh(
    target: ShuffleTarget,
    catalogue: Catalogue,
    app_ids: List[str],
    wids: List[str],
) -> Tuple[Dict[str, Dict[str, str]], Dict[str, Tuple[Optional[str], Optional[S.WorkflowDataflow]]]]:
    """``app_ids``' hints (``tools/list``) and ``wids``' risk and dataflow (``read_workflow_state``), read from Shuffle
    now. Raises ``ShuffleError``."""
    tools: Dict[str, Dict[str, str]] = {}
    if app_ids:
        async with ShuffleClient(target) as client:
            tools = await _fresh_tools(client, app_ids)
    states: Dict[str, Tuple[Optional[str], Optional[S.WorkflowDataflow]]] = {}
    for wid in wids:
        state = await read_workflow_state(target, wid, catalogue)
        states[wid] = (state.get("risk"), state["dataflow"]) if state is not None else (None, None)
    return tools, states


async def _fresh_for_launch(
    target: ShuffleTarget,
    catalogue: Catalogue,
    actions: List[Any],
    workflows: List[Any],
    listed: Optional[WorkflowList],
    *,
    reuse: bool = False,
) -> Tuple[Dict[str, Dict[str, str]], Dict[str, Optional[str]], Dict[str, S.WorkflowDataflow]]:
    """What the launch check reads from Shuffle now: the hints of the apps the action blocks use, and each workflow
    block's workflow (its steps and their apps' hints, and SB-2's dataflow: where its steps send the argument). Raises
    ``ShuffleError``.

    SB-24: with ``reuse`` (``/validate`` only), what was read under ``VALIDATE_FRESH_SECONDS`` ago for this org and this
    catalogue is reused and only the rest is read (one check per org at a time: single flight); what is read is kept
    unless the memo was dropped meanwhile. A failure keeps nothing."""
    app_ids = sorted(
        {
            a
            for a in (_literal((n.inputs or {}).get("app_id")) for n in actions)
            if a and a in catalogue.apps and not catalogue.apps[a].actions_error and not catalogue.apps[a].actions_unread
        },
    )
    wids: List[str] = []
    for node in workflows:
        wid = _literal((node.inputs or {}).get("workflow_id"))
        info = listed.workflows.get(wid) if (listed is not None and wid) else None
        if info is None or info.unchecked or wid in wids:
            continue
        wids.append(wid)
    if not reuse:
        tools, states = await _read_fresh(target, catalogue, app_ids, wids)
    else:
        key = cache_key(target)
        async with _lock("validate_fresh", key):
            memo = _memo_for(key, catalogue)
            read_tools, read_states = await _read_fresh(
                target,
                catalogue,
                [a for a in app_ids if a not in memo.tools],
                [w for w in wids if w not in memo.workflows],
            )
            tools = {a: dict(memo.tools[a]) for a in app_ids if a in memo.tools}
            tools.update(read_tools)
            states = {w: memo.workflows[w] for w in wids if w in memo.workflows}
            states.update(read_states)
            if _memo_current(key, memo):
                for app_id, risks in read_tools.items():
                    if len(memo.tools) < VALIDATE_FRESH_MAX_ITEMS:
                        memo.tools[app_id] = dict(risks)
                for wid, state in read_states.items():
                    if len(memo.workflows) < VALIDATE_FRESH_MAX_ITEMS:
                        memo.workflows[wid] = state
    fresh_workflows: Dict[str, Optional[str]] = {}
    fresh_flows: Dict[str, S.WorkflowDataflow] = {}
    for wid in wids:
        risk, flow = states[wid]
        fresh_workflows[wid] = risk
        if flow is not None:
            fresh_flows[wid] = flow
    return tools, fresh_workflows, fresh_flows


# --- SH5: portable references -----------------------------------------------------------------------------------------


def resolve_app_ref(catalogue: Catalogue, value: Any) -> Tuple[Optional[str], Optional[str]]:
    """``(app id, None)`` or ``(None, issue code)`` for an action block's ``app_id``. A value that is not a ``name:``
    reference comes back as it is. ``name:<App>`` matches the app's exact (case-sensitive) name in this customer's
    catalogue: none is ``shuffle_app_missing``; several are the newest version (``domain.shuffle.version_key``, so 1.10.0
    beats 1.9.0), and two at that same newest version are ``shuffle_app_ambiguous`` (never a guess). SB-25: every listed
    app counts (up to ``MAX_APPS``, 2000), its actions read or not; only a catalogue cut past that is
    ``shuffle_app_unresolved``."""
    name = S.name_ref(value)
    if name is None:
        return value, None
    if catalogue.truncated:
        return None, "shuffle_app_unresolved"  # the newest version (or the app itself) may be among the apps not read
    matches = [a for a in catalogue.apps.values() if name and a.name == name]
    if not matches:
        return None, "shuffle_app_missing"
    matches.sort(key=lambda a: S.version_key(a.version), reverse=True)
    if len(matches) > 1 and S.version_key(matches[0].version) == S.version_key(matches[1].version):
        return None, "shuffle_app_ambiguous"
    return matches[0].app_id, None


def resolve_workflow_ref(listed: WorkflowList, value: Any) -> Tuple[Optional[str], Optional[str]]:
    """``(workflow id, None)`` or ``(None, issue code)`` for a workflow block's ``workflow_id``: ``name:<Workflow>`` is
    the one customer workflow of that exact name (CoPilot's helpers are never listed). None is
    ``shuffle_unknown_workflow``, several ``shuffle_workflow_ambiguous``. Anything else comes back as it is."""
    name = S.name_ref(value)
    if name is None:
        return value, None
    matches = [w for w in listed.workflows.values() if name and w.name == name]
    if not matches:
        return None, "shuffle_unknown_workflow"
    if len(matches) > 1:
        return None, "shuffle_workflow_ambiguous"
    return matches[0].id, None


def _app_missing_issue(node_id: Any, name: str) -> Issue:
    """``shuffle_app_missing`` naming the app when its name is plainly printable (``APP_NAME_SHOWN``), else the fixed text."""
    issue = _issue("shuffle_app_missing", node_id=node_id, input="app_id")
    if not S.APP_NAME_SHOWN.fullmatch(name or ""):
        return issue
    message = f"This customer's Shuffle has no {name} app."
    return Issue(code=issue.code, message=message, severity=issue.severity, node_id=issue.node_id, input=issue.input)


def _holds_category_ref(node: Any) -> bool:
    """SH7b: an action block naming ``category:<Category>`` (resolved with the org's chosen app per category)."""
    return node.type in S.SHUFFLE_ACTION_TYPES and S.is_category_ref((node.inputs or {}).get("app_id"))


def _holds_portable_ref(node: Any) -> bool:
    """A Shuffle block holding a reference resolved at launch: ``name:`` (SH5), ``category:`` (SH7b), or a stray
    launch-only ``category_ref`` (never accepted from an author: dropped)."""
    inputs = node.inputs or {}
    if node.type in S.SHUFFLE_ACTION_TYPES:
        return S.name_ref(inputs.get("app_id")) is not None or _holds_category_ref(node) or S.CATEGORY_REF_INPUT in inputs
    if node.type in S.SHUFFLE_WORKFLOW_REF_TYPES:
        # SB-6: "Recent runs of a Shuffle workflow" names its workflow the same way (resolved by the same else-branch).
        return S.name_ref(inputs.get("workflow_id")) is not None
    return False


def _named_issue(code: str, node_id: Any, input_name: Optional[str], message: Optional[str], severity: str = "error") -> Issue:
    """``code``'s issue, with ``message`` in place of its fixed text when one is given (built only from fixed words, the
    category table and names that passed ``APP_NAME_SHOWN`` / ``CATEGORY_LABEL`` / ``PARAM_NAME``)."""
    issue = _issue(code, node_id=node_id, input=input_name, severity=severity)
    if not message:
        return issue
    return Issue(code=issue.code, message=message, severity=issue.severity, node_id=issue.node_id, input=issue.input)


def _category_app(
    catalogue: Catalogue,
    chosen: Tuple[str, str],
    node_id: Any,
    key: Optional[str] = None,
) -> Tuple[Optional[AppInfo], Optional[Issue]]:
    """The catalogue's app a category's chosen ``(id, name)`` is (``domain.shuffle.pick_category_app``'s rule): the id
    when the org has it, else the newest version of that name. Not found is ``shuffle_app_unresolved`` (the catalogue
    was cut), ``shuffle_app_missing`` (saying the customer's Shuffle chose it for the category ``key`` but its
    organization hasn't activated it) or ``shuffle_app_ambiguous``."""
    chosen_id, chosen_name = chosen
    if chosen_id in catalogue.apps:
        return catalogue.apps[chosen_id], None
    app_id, code = resolve_app_ref(catalogue, f"{S.NAME_REF_PREFIX}{chosen_name}")
    if code == "shuffle_app_missing" or (code is None and app_id not in catalogue.apps):
        if key is None:
            return None, _app_missing_issue(node_id, chosen_name)
        category = S.category_name(key)
        if S.APP_NAME_SHOWN.fullmatch(chosen_name or ""):
            message = (
                f"This customer's Shuffle chose {chosen_name} for {category}, but {chosen_name} isn't activated in its "
                "organization; activate it in Shuffle, or choose another tool in Shuffle's app framework."
            )
        else:
            message = (
                f"This customer's Shuffle chose an app for {category} that isn't activated in its organization; activate it "
                "in Shuffle, or choose another tool in Shuffle's app framework."
            )
        return None, _named_issue("shuffle_app_missing", node_id, "app_id", message)
    if code is not None:
        return None, _issue(code, node_id=node_id, input="app_id")
    return catalogue.apps[app_id], None


def resolve_category_ref(
    catalogue: Catalogue,
    framework: Dict[str, Tuple[str, str]],
    app_value: Any,
    action_value: Any,
    node_id: Any = None,
) -> Tuple[Optional[AppInfo], Optional[ActionInfo], Optional[str], Optional[Issue]]:
    """SH7b: ``(app, action, category_ref literal, None)`` an action block's ``category:<Category>`` + ``label:<Label>``
    names for this customer, or ``(None, None, None, issue)``. The app is the one the customer's Shuffle chose for the
    category (``framework``); the action is its one offered action whose ``category_label`` is the label (compared
    case-folded, with ``_``/``-``/spaces alike). Never a guess: none chosen is ``shuffle_category_unset``, no such action
    ``shuffle_category_no_action``, several ``shuffle_category_ambiguous``. An action CoPilot doesn't offer (it runs code,
    or needs a secret) never matches."""
    key = S.category_key(S.category_ref(app_value))
    if key is None:
        return None, None, None, _issue("shuffle_category_unknown", node_id=node_id, input="app_id")
    label = S.label_ref(action_value)
    if label is None:
        return None, None, None, _issue("shuffle_category_label_needed", node_id=node_id, input="action")
    name = S.category_name(key)
    chosen = framework.get(key)
    if chosen is None:
        if S.FRAMEWORK_UNSUPPORTED in framework:
            message = (
                f"This customer's Shuffle has no {name} tool chosen: it doesn't support choosing a tool per category (no "
                "app framework), so pick the app and action in the block."
            )
        else:
            message = f"This customer's Shuffle has no {name} tool chosen; choose one in Shuffle's app framework."
        return None, None, None, _named_issue("shuffle_category_unset", node_id, "app_id", message)
    app, problem = _category_app(catalogue, chosen, node_id, key)
    if problem is not None or app is None:
        return None, None, None, problem
    if app.actions_error:
        return None, None, None, _issue("shuffle_unreachable", node_id=node_id)
    if app.actions_unread:
        return None, None, None, _issue("shuffle_actions_unread", node_id=node_id, input="app_id")
    shown = S.label_display(key, label)
    tool = app.name if S.APP_NAME_SHOWN.fullmatch(app.name or "") else f"This customer's {name} tool"
    matches = [info for info in app.actions.values() if label in info.labels]
    if not matches and label in app.excluded_labels:
        message = f"{tool}'s action for {shown} isn't offered by CoPilot (it runs code, or needs a secret input)."
        return None, None, None, _named_issue("shuffle_category_not_offered", node_id, "action", message)
    if not matches:
        return None, None, None, _named_issue("shuffle_category_no_action", node_id, "action", f"{tool} has no action for {shown}.")
    if len(matches) > 1:
        message = f"{tool} has more than one action for {shown}; pick the app and action in the block."
        return None, None, None, _named_issue("shuffle_category_ambiguous", node_id, "action", message)
    return app, matches[0], S.category_ref_value(key, label), None


def _given_arguments(inputs: Dict[str, Any]) -> List[str]:
    """The arguments a block sets other than ``arg._value``: the ``arguments`` object's keys and each ``arg.*`` holding
    a value, merged as ``build_execution_argument`` merges them (each ``arg.*`` over the object). One left as "" (a
    template's field to fill) or null is not set, as ``_action_block_issues`` reads it: the value may go there."""
    merged: Dict[str, Any] = {}
    args = inputs.get("arguments")
    if isinstance(args, str):
        parsed, ok = S.parse_json_object(args)
        if ok and parsed is not None:
            merged.update({str(k): v for k, v in parsed.items()})
    for name in _arg_names(inputs):
        if name != S.VALUE_ARG:
            merged[name] = inputs.get(f"{S.ARG_PREFIX}{name}")
    return [k for k, v in merged.items() if not _blank(v)]


def _map_value_argument(node: Any, info: ActionInfo) -> Tuple[Optional[Issue], Optional[str]]:
    """SH7b: rename a category block's ``arg._value`` to the resolved action's one input that takes it
    (``domain.shuffle.pick_value_param``; an ``arg.*`` of that name left blank is replaced), ``(None, input name)``, or
    ``(shuffle_category_value_input naming the candidates, None)``. ``(None, None)``: the block has no ``arg._value``, or a blank one (removed).
    """
    inputs = node.inputs
    value_input = f"{S.ARG_PREFIX}{S.VALUE_ARG}"
    if value_input not in inputs:
        return None, None
    if _blank(inputs[value_input]):
        # A Value field cleared to "" (or null) sets nothing, like any blank ``arg.*``: dropped, never mapped onto an
        # input or refused for having no input to take it.
        inputs.pop(value_input)
        return None, None
    name, candidates = S.pick_value_param(info.params, info.required, info.defaults, _given_arguments(inputs))
    if name is None:
        shown = [c for c in candidates if S.PARAM_NAME.fullmatch(c)][: S.MAX_VALUE_CANDIDATES_SHOWN]
        message = None
        if shown:
            more = " or another" if len(candidates) > len(shown) else ""
            message = (
                "CoPilot can't tell which input of this customer's tool takes the block's value "
                f"({', '.join(shown)}{more}); set the input by its name."
            )
        return _named_issue("shuffle_category_value_input", node.id, value_input, message), None
    inputs[f"{S.ARG_PREFIX}{name}"] = inputs.pop(value_input)
    return None, name


def _value_mapped_issue(node_id: Any, app: AppInfo, info: ActionInfo, name: str) -> Issue:
    """A warning naming the input of the resolved action a category block's value went to (``_map_value_argument``
    chose it by elimination, so the analyst sees which one before running)."""
    tool = app.name if S.APP_NAME_SHOWN.fullmatch(app.name or "") else "this customer's tool"
    action = info.name if S.PARAM_NAME.fullmatch(info.name) else "its action"
    message = f"The block's value goes to the {name} input of {tool} · {action}." if S.PARAM_NAME.fullmatch(name) else None
    return _named_issue("shuffle_category_value_mapped", node_id, f"{S.ARG_PREFIX}{name}"[:64], message, severity="warning")


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _resolve_portable_refs(
    graph: Any,
    catalogue: Optional[Catalogue],
    listed: Optional[WorkflowList],
    framework: Optional[Dict[str, Tuple[str, str]]] = None,
    shared: bool = False,
) -> Tuple[Any, List[Issue], Set[str], Set[str]]:
    """``(graph, issues, skipped ids, portable ids)``: each Shuffle block's ``name:`` reference resolved to this
    customer's id, on a deep copy (the caller's graph is never changed; a graph without one comes back as the same
    object). A block whose reference can't be resolved gets its issue and is ``skipped`` by the other checks. A resolved
    action block is ``portable``: an empty credential is filled in when the app has exactly one saved credential in this
    org (several, or none on an app that needs one, is ``shuffle_credential_needed`` from ``_action_block_issues``:
    never a guess); never on a ``shared`` org (SB-1: its only credential may be another customer's). With nothing read (``catalogue`` / ``listed`` ``None``: a dry run with a cold cache) a reference is
    left as it is.

    SH7b: a ``category:`` + ``label:`` block is resolved the same way (``resolve_category_ref``, with ``framework``, the
    org's chosen app per category), its ``arg._value`` renamed to the input that takes it, and the launch-only
    ``category_ref`` written; with ``catalogue`` or ``framework`` not read it is left unresolved and ``skipped``."""
    nodes = list(getattr(graph, "nodes", []) or [])
    if not any(_holds_portable_ref(n) for n in nodes):
        return graph, [], set(), set()
    graph = graph.model_copy(deep=True) if hasattr(graph, "model_copy") else copy.deepcopy(graph)
    issues: List[Issue] = []
    skipped: Set[str] = set()
    portable: Set[str] = set()
    for node in getattr(graph, "nodes", []) or []:
        if not _holds_portable_ref(node):
            continue
        inputs = node.inputs
        if node.type in S.SHUFFLE_ACTION_TYPES:
            inputs.pop(S.CATEGORY_REF_INPUT, None)  # launch-only: only the resolution below writes it
            if _holds_category_ref(node):
                if catalogue is None or framework is None:
                    skipped.add(node.id)  # a dry run with nothing cached: left unresolved, unchecked
                    continue
                app, info, ref, problem = resolve_category_ref(catalogue, framework, inputs.get("app_id"), inputs.get("action"), node.id)
                if problem is not None or app is None or info is None or ref is None:
                    skipped.add(node.id)
                    issues.append(problem or _issue("shuffle_unknown_action", node_id=node.id, input="action"))
                    continue
                inputs["app_id"] = app.app_id
                inputs["action"] = info.name
                inputs[S.CATEGORY_REF_INPUT] = ref
                value_problem, mapped = _map_value_argument(node, info)
                if value_problem is not None:
                    skipped.add(node.id)
                    issues.append(value_problem)
                    continue
                if mapped is not None:
                    issues.append(_value_mapped_issue(node.id, app, info, mapped))
                portable.add(node.id)
                if not shared and _blank(inputs.get("credential_id")) and len(app.credentials) == 1:
                    inputs["credential_id"] = app.credentials[0]["id"]
                continue
            if S.name_ref(inputs.get("app_id")) is None:
                continue  # only a stray ``category_ref``, now dropped
            if catalogue is None:
                continue
            app_id, code = resolve_app_ref(catalogue, inputs.get("app_id"))
            if code is not None:
                skipped.add(node.id)
                if code == "shuffle_app_missing":
                    issues.append(_app_missing_issue(node.id, S.name_ref(inputs.get("app_id")) or ""))
                else:
                    issues.append(_issue(code, node_id=node.id, input="app_id"))
                continue
            inputs["app_id"] = app_id
            portable.add(node.id)
            app = catalogue.apps.get(app_id)
            if not shared and app is not None and _blank(inputs.get("credential_id")) and len(app.credentials) == 1:
                inputs["credential_id"] = app.credentials[0]["id"]
        else:
            if listed is None:
                continue
            workflow_id, code = resolve_workflow_ref(listed, inputs.get("workflow_id"))
            if code is not None:
                skipped.add(node.id)
                issues.append(_issue(code, node_id=node.id, input="workflow_id"))
                continue
            inputs["workflow_id"] = workflow_id
    return graph, issues, skipped, portable


async def shuffle_graph_issues(
    graph: Any,
    customer_code: Optional[str],
    session: Any,
    *,
    network: bool = True,
    reuse_fresh: bool = False,
) -> List[Issue]:
    """Every Shuffle-side reason to refuse ``graph`` for ``customer_code`` (empty = none): ``shuffle_launch_graph``'s
    issues (``/validate``; SB-24: ``reuse_fresh`` as there)."""
    return (await shuffle_launch_graph(graph, customer_code, session, network=network, reuse_fresh=reuse_fresh))[1]


def _shared_issue(exc: ShuffleError, node_id: str) -> Issue:
    """SB-1's ``shuffle_org_shared`` issue on ``node_id``; SB-14's org with sub-organizations carries its own text."""
    issue = _issue("shuffle_org_shared", node_id=node_id)
    if exc.kind == "shared_family":
        issue = dataclasses.replace(issue, message=S.SHARED_ORG_SUBORGS + ".")
    return issue


async def _release_connection(session: Any) -> None:
    """SB-14: end ``session``'s read transaction before Shuffle is asked, so a slow ``getinfo`` (or catalogue read)
    never holds a pooled DB connection. ``commit`` with ``expire_on_commit=False`` (CoPilot's sessions) keeps every
    loaded row usable; the session reconnects when next used. Never when it holds unflushed changes (a caller's write
    is never committed here), and best effort: a session without ``commit`` is left as it is."""
    if session is None:
        return
    if any(getattr(session, name, None) for name in ("new", "dirty", "deleted")):
        return
    in_transaction = getattr(session, "in_transaction", None)
    try:
        if callable(in_transaction) and not in_transaction():
            return
        commit = getattr(session, "commit", None)
        if commit is None:
            return
        await commit()
    except Exception as exc:
        logger.warning(f"Response Builder could not release the request's DB connection before Shuffle ({type(exc).__name__})")
        try:
            await session.rollback()
        except Exception:
            pass


async def shuffle_launch_graph(
    graph: Any,
    customer_code: Optional[str],
    session: Any,
    *,
    network: bool = True,
    family: str = "read",
    reuse_fresh: bool = False,
) -> Tuple[Any, List[Issue]]:
    """``(graph, issues)``: ``graph`` with its Shuffle blocks' ``name:`` references resolved to ``customer_code``'s own
    ids (a copy; SH5), and every Shuffle-side reason to refuse it (empty = none). No I/O for a graph without a Shuffle
    block. With ``network`` (a launch, ``/validate``) each block's risk is checked against Shuffle read now: the hints of
    the apps its action uses, and the workflow itself (editable in Shuffle); a Shuffle that can't be read refuses (fail
    closed). ``network=False`` (a dry run) reads only what is cached: with nothing cached it skips the Shuffle-side checks
    and leaves a reference unresolved. SB-4: an org whose app runs are known used up (``runs_known_blocked``) adds a
    ``shuffle_runs_blocked`` warning per block (after SB-1's shared refusal, which comes first).

    SB-5: the datastore blocks (``SHUFFLE_DATASTORE_TYPES``) need the customer and its org like any Shuffle block, are
    refused on a shared org (also under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``: the org's data is never used), and have
    their own cap (``MAX_DATASTORE_BLOCKS_PER_RUN``); they use no app run, so the app-run cap and SB-4's warning leave them
    out, and a graph holding only datastore blocks asks Shuffle nothing here (its blocks read Shuffle when they run).

    SB-7: a Shuffle read block in a for-each counts one app run per item toward ``MAX_SHUFFLE_BLOCKS_PER_RUN``
    (``domain.validate.shuffle_run_weight``: the item count when the launch can know it, else
    ``MAX_SHUFFLE_FOREACH_ITEMS``); past the cap each for-each Shuffle block gets ``shuffle_foreach_run_budget``, before the
    org is resolved, so it shows beside SB-1's shared refusal too. The run counts again as it goes and stops a loop
    there.

    SB-6: "Recent runs of a Shuffle workflow" (``SHUFFLE_RUNS_TYPES``) needs the customer and its org like any Shuffle
    block and is refused on a shared org (``shuffle_org_shared``; under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``
    ``shuffle_org_shared_workflow``, since a shared org's workflows are never read). It makes no app run, so the app-run
    cap and SB-4's warning leave it out; its own cap is ``MAX_RUNS_BLOCKS_PER_RUN``. Its workflow must be one of the
    customer's listing, whatever its risk (``_runs_block_issues``; a ``name:`` reference resolves as a workflow block's
    does), and nothing else of Shuffle is read for it here.

    SB-26: "Read a Shuffle file" (``SHUFFLE_FILE_TYPES``) needs the customer and its org like any Shuffle block, is
    refused on a shared org as a datastore block is (also under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``: the org's data is
    never read), and has its own cap (``MAX_FILE_BLOCKS_PER_RUN``); it makes no app run, and nothing of Shuffle is read
    for it here (the block reads the file when it runs).

    SB-14: right after the org is resolved, whether it has sub-organizations is applied (``check_org_family`` with
    ``family``: ``read`` for ``/validate``, ``strict`` for a launch, which ``prepare_launch`` passes so a run never starts
    on a verdict its Shuffle blocks would refuse; ``cached`` for a dry run, which never asks Shuffle): one with them is
    refused as SB-1 refuses a shared org (``shuffle_org_shared`` on every Shuffle block, with SB-14's own text), or is
    ``shared`` under ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``; when Shuffle can't tell and nothing recent says it has
    none, the first Shuffle block gets ``shuffle_org_unconfirmed`` (retryable). With ``network``, the session's read
    transaction is ended first (``_release_connection``), so a slow Shuffle never holds a pooled connection.

    SB-22: on a shared org (``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``) an action block naming ``category:`` is refused
    (``shuffle_category_shared`` on its ``app_id``; ``shuffle_org_unconfirmed``, retryable, when the org is shared only
    because Shuffle couldn't say whether it has sub-organizations) and left out of every other check, and the org's chosen
    tool per category (``load_framework``) is never read, nor a cached one used: on a parent org that choice may name
    another customer's app.

    SB-24: ``reuse_fresh`` (``/validate`` only) lets the fresh reads below (the apps' hints, each workflow's risk and
    dataflow, the org's chosen tool per category) come from a read made under ``VALIDATE_FRESH_SECONDS`` ago for the same
    org and the same catalogue (``_fresh_for_launch``'s memo); a launch, a dry run, an approval and a run never pass it,
    so they always read Shuffle now."""
    nodes = getattr(graph, "nodes", []) or []
    blocks = [n for n in nodes if n.type in S.SHUFFLE_TYPES]
    stores = [n for n in nodes if n.type in S.SHUFFLE_DATASTORE_TYPES]
    history = [n for n in nodes if n.type in S.SHUFFLE_RUNS_TYPES]
    files = [n for n in nodes if n.type in S.SHUFFLE_FILE_TYPES]
    if not blocks and not stores and not history and not files:
        return graph, []
    issues: List[Issue] = []
    if len(blocks) > S.MAX_SHUFFLE_BLOCKS_PER_RUN:
        issues.append(_issue("shuffle_too_many_blocks"))
    elif shuffle_run_weight(graph) > S.MAX_SHUFFLE_BLOCKS_PER_RUN:
        # SB-7: each for-each item is one app run; the blocks that would take the run past its cap are named.
        issues += [_issue(S.FOREACH_ISSUE_RUN_BUDGET, node_id=n.id) for n in blocks if getattr(n, "foreach", None) is not None]
    if len(stores) > S.MAX_DATASTORE_BLOCKS_PER_RUN:
        issues.append(_issue(S.DATASTORE_ISSUE_TOO_MANY))
    if len(history) > S.MAX_RUNS_BLOCKS_PER_RUN:
        issues.append(_issue(S.RUNS_ISSUE_TOO_MANY))
    if len(files) > S.MAX_FILE_BLOCKS_PER_RUN:
        issues.append(_issue(S.FILE_ISSUE_TOO_MANY))
    first = (blocks or stores or history or files)[0]
    if not customer_code:
        return graph, issues + [_issue("shuffle_needs_customer", node_id=first.id)]
    try:
        target = await resolve_target(session, customer_code)
        if network:
            # SB-14: Shuffle may be asked now (and its catalogue below): no DB connection is held while it answers.
            await _release_connection(session)
        # SB-14: an org with sub-organizations is shared too (a dry run reads only what is remembered).
        target = await check_org_family(target, family if network else "cached")
    except ShuffleError as exc:
        if exc.kind in SHARED_KINDS:
            # SB-1: a shared org refuses every Shuffle block, each on its own, before Shuffle is asked anything else.
            # SB-14: an org with sub-organizations keeps the code, with its own text (the remedy differs).
            return graph, issues + [_shared_issue(exc, n.id) for n in blocks + stores + history + files]
        if exc.kind == "family_unknown":
            # SB-14: Shuffle couldn't say whether the org has sub-organizations: retryable, never "no Shuffle".
            return graph, issues + [_issue("shuffle_org_unconfirmed", node_id=first.id)]
        return graph, issues + [_issue("shuffle_unavailable", node_id=first.id)]
    except Exception as exc:
        logger.warning(f"Response Builder Shuffle launch check could not resolve the org ({type(exc).__name__})")
        return graph, issues + [_issue("shuffle_unavailable", node_id=first.id)]
    if target.shared:
        # SB-5: an org shared with another customer never has its datastore read or written (``require_unshared('data')``).
        # SB-14 under the opt-in: an org Shuffle couldn't vouch for is "unconfirmed" (retryable), not shared.
        # SB-26: nor its files read (the same rule: ``require_unshared('data')``).
        kind = shared_kind(target)
        if kind == "family_unknown":
            issues += [_issue("shuffle_org_unconfirmed", node_id=n.id) for n in stores + files]
        else:
            issues += [_shared_issue(ShuffleError(kind), n.id) for n in stores + files]
    shared_refused: List[str] = []
    if target.shared:
        # SB-1, ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``: the org's workflows are never read or run; each workflow block (and
        # SB-6's "Recent runs" block) is refused here and left out of every check below (its reference stays unresolved:
        # nothing is listed).
        shared_refused = [n.id for n in blocks if n.type in S.SHUFFLE_WORKFLOW_TYPES] + [n.id for n in history]
        issues += [_issue("shuffle_org_shared_workflow", node_id=nid, input="workflow_id") for nid in shared_refused]
        # SB-22: the org's chosen tool per category is the whole org's (it may be another customer's app): a ``category:``
        # block is refused and skipped, and the org's framework is never read for it.
        # An org shared only because Shuffle couldn't vouch for it (SB-14, "unconfirmed") gets the retryable code, as its
        # datastore blocks do above, never the "shared with other customers" text.
        category_refused = [n.id for n in blocks if n.id not in shared_refused and _holds_category_ref(n)]
        category_code = "shuffle_org_unconfirmed" if shared_kind(target) == "family_unknown" else "shuffle_category_shared"
        issues += [_issue(category_code, node_id=nid, input="app_id") for nid in category_refused]
        shared_refused += category_refused
    if not blocks and (target.shared or not history):
        return graph, issues
    if runs_known_blocked(target):
        # SB-4: the org's app runs are known used up (memory only, no Shuffle call): a warning on each block, never a
        # refusal (a launch drops warnings); approving a change is what is refused (``shuffle_approval``).
        issues += [_issue(S.RUNS_BLOCKED_CODE, node_id=n.id, severity="warning") for n in blocks if n.id not in shared_refused]
    environments: Optional[List[Dict[str, Any]]] = None
    listed: Optional[WorkflowList] = None
    framework: Optional[Dict[str, Tuple[str, str]]] = None
    anchor = (blocks or history)[0].id
    try:
        catalogue = (await load_catalogue(target)) if network else cached_catalogue(target)
        if not target.shared and any(_holds_category_ref(n) for n in blocks):  # SH7b: only when a block names a category
            # Read now at the launch gate (one small GET), as the queue snapshot and the approval re-read it: a tool the
            # customer changed in Shuffle within the cache's TTL never resolves to the old one. A dry run reads the cache.
            # SB-22: never for a shared org (its category blocks were refused above). SB-24: ``/validate`` may reuse a
            # read made moments ago for this org (``_framework_for_check``); a launch never does.
            framework = (await _framework_for_check(target, catalogue, reuse_fresh)) if network else cached_framework(target)
        if any(_names_environment(n) for n in blocks if n.type in S.SHUFFLE_ACTION_TYPES):  # SH3: only when one names a runner
            environments = (await load_environments(target)) if network else cached_environments(target)
        if not target.shared and any(n.type in S.SHUFFLE_WORKFLOW_REF_TYPES for n in blocks + history):
            listed = (await load_workflows(target)) if network else cached_workflows(target)
    except ShuffleError:
        return graph, issues + [_issue("shuffle_unreachable", node_id=anchor)]
    # SH5: the portable references first, so every check below (and the fresh hints read now) sees the real ids.
    graph, ref_issues, skipped, portable = _resolve_portable_refs(graph, catalogue, listed, framework, shared=target.shared)
    issues += ref_issues
    skipped |= set(shared_refused)
    if target.shared:
        try:
            issues += await _shared_runner_issues(target, graph, skipped, network)
        except ShuffleError:
            return graph, issues + [_issue("shuffle_unreachable", node_id=anchor)]
    blocks = [n for n in getattr(graph, "nodes", []) or [] if n.type in S.SHUFFLE_TYPES]
    actions = [n for n in blocks if n.type in S.SHUFFLE_ACTION_TYPES and n.id not in skipped]
    workflows = [n for n in blocks if n.type in S.SHUFFLE_WORKFLOW_TYPES and n.id not in skipped]
    fresh_tools: Optional[Dict[str, Dict[str, str]]] = None
    fresh_workflows: Dict[str, Optional[str]] = {}
    fresh_flows: Dict[str, S.WorkflowDataflow] = {}
    try:
        if network and catalogue is not None and len(blocks) <= S.MAX_SHUFFLE_BLOCKS_PER_RUN:
            fresh_tools, fresh_workflows, fresh_flows = await _fresh_for_launch(
                target,
                catalogue,
                actions,
                workflows,
                listed,
                reuse=reuse_fresh,
            )
    except ShuffleError:
        return graph, issues + [_issue("shuffle_unreachable", node_id=anchor)]
    if catalogue is not None:
        for node in actions:
            issues += _action_block_issues(node, catalogue, fresh_tools, environments, portable=node.id in portable, shared=target.shared)
    if listed is not None:
        checked = fresh_tools is not None
        taint: Optional[Dict[str, bool]] = None
        for node in workflows:
            wid = _literal((node.inputs or {}).get("workflow_id"))
            block_issues = _workflow_block_issues(node, listed, fresh_workflows.get(wid or ""), fresh=checked and wid in fresh_workflows)
            issues += block_issues
            if block_issues or node.type not in _INLINE_WORKFLOW_TYPES or len(graph.nodes) > MAX_NODES:
                continue
            # SB-2: where the workflow sends the argument, as read now when the launch read it (else the listing).
            flow = fresh_flows.get(wid or "") or listed.workflows[wid].dataflow
            if not (flow.dest_keys or flow.any_to_dest or flow.json_keys or flow.json_whole or flow.json_laundered):
                continue
            if taint is None:
                taint = compute_output_taint(graph)
            issues += _dataflow_issues(graph, node, flow, taint)
        # SB-6: a "Recent runs" block's workflow, as resolved above (its risk doesn't matter: nothing runs).
        for node in getattr(graph, "nodes", []) or []:
            if node.type in S.SHUFFLE_RUNS_TYPES and node.id not in skipped:
                issues += _runs_block_issues(node, listed)
    return graph, issues


def _runs_block_issues(node: Any, listed: WorkflowList) -> List[Issue]:
    """SB-6: a "Recent runs of a Shuffle workflow" block's workflow must be one of the customer's (``listed`` never holds
    a CoPilot helper, so a helper's id is ``shuffle_unknown_workflow`` exactly as when running it). No risk, freshness or
    dataflow check: the block runs nothing."""
    binding = (node.inputs or {}).get("workflow_id")
    if binding is None or (isinstance(binding, str) and not binding.strip()):
        return [_named_issue("shuffle_workflow_needed", node.id, "workflow_id", S.RUNS_WORKFLOW_NEEDED + ".")]
    wid = _literal(binding)
    if not wid or wid not in listed.workflows:
        return [_issue("shuffle_unknown_workflow", node_id=node.id, input="workflow_id")]
    return []


async def _shared_runner_issues(target: ShuffleTarget, graph: Any, skipped: Set[str], network: bool) -> List[Issue]:
    """SB-1, ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``: an action block naming no runner runs on the org's Shuffle Cloud
    runner only (``environment_for``); with none, each such block is ``shuffle_org_shared_no_cloud`` on its ``environment``.
    A dry run reads only cached runners (nothing cached: unchecked here, the run refuses it). Raises ``ShuffleError``."""
    unnamed = [
        n
        for n in getattr(graph, "nodes", []) or []
        if n.type in S.SHUFFLE_ACTION_TYPES and n.id not in skipped and not _names_environment(n)
    ]
    if not unnamed:
        return []
    envs = (await load_environments(target)) if network else cached_environments(target)
    if envs is None or S.cloud_runner(envs) is not None:
        return []
    return [_issue("shuffle_org_shared_no_cloud", node_id=n.id, input="environment") for n in unnamed]


#: SB-2: the workflow blocks that run inline with no approval (a change block refuses any fetched argument already).
_INLINE_WORKFLOW_TYPES = frozenset({S.block_type_for("workflow", "read"), S.block_type_for("workflow", "write")})


def _dataflow_issues(graph: Any, node: Any, flow: S.WorkflowDataflow, taint: Dict[str, bool]) -> List[Issue]:
    """SB-2, the run's own checks ahead of time (``domain.shuffle.destination_refusal``):

    - ``shuffle_workflow_untrusted_destination`` (error, on the ``arg.<key>``) when one bound to fetched data reaches a
      destination;
    - ``shuffle_workflow_sends_whole_argument`` (error, on the block: no one argument is to blame) when the whole
      argument or another step's output reaches one and any ``arg.<key>`` is fetched data;
    - ``shuffle_workflow_json_untrusted_value`` (a warning: the run refuses only a value holding a quote or backslash)
      when a fetched ``arg.<key>`` sits inside a JSON parameter (``json_value_at_risk``).

    An untrusted ``execution_argument`` alone is left to CF-B2 (``untrusted_command_input``), which already reports it."""
    names = untrusted_input_sources(graph, node.id, taint=taint)
    keys = S.untrusted_arg_keys(names)
    refusal = S.destination_refusal(flow, keys, "execution_argument" in names)
    if refusal is not None and refusal.input != "execution_argument":
        return [_issue(refusal.issue, node_id=node.id, input=refusal.input)]
    at_risk = S.json_value_at_risk(flow, keys)
    if at_risk is not None:
        return [_issue(S.ISSUE_JSON_UNTRUSTED, node_id=node.id, input=at_risk or None, severity="warning")]
    return []


# --- SH7b: the catalogue's "any tool" listing ------------------------------------------------------------------------
#: The most labels one category lists.
MAX_CATEGORY_LABELS = 10


#: The most labels one category lists beyond Shuffle's vocabulary (those the chosen app's own actions carry).
MAX_CATEGORY_EXTRA_LABELS = 10


def _label_entry(app: Optional[AppInfo], label: str, normal: str, extra: bool) -> Dict[str, Any]:
    entry: Dict[str, Any] = {"label": label, "action": None, "risk": None, "block_type": None, "ambiguous": False, "extra": extra}
    if app is not None and not (app.actions_error or app.actions_unread):
        matches = [i for i in app.actions.values() if normal in i.labels]
        if len(matches) == 1:
            entry["action"], entry["risk"] = matches[0].name, matches[0].risk
            entry["block_type"] = S.block_type_for("action", matches[0].risk)
        elif len(matches) > 1:
            entry["ambiguous"] = True
    return entry


def category_listing(catalogue: Catalogue, framework: Dict[str, Tuple[str, str]]) -> List[Dict[str, Any]]:
    """Each category CoPilot offers (``domain.shuffle.CATEGORIES``, in its order): the app this customer's Shuffle chose
    for it (``app_id``/``app_name``, ``None`` when none is chosen; ``app_installed`` when the org has it, as
    ``resolve_category_ref`` finds it; ``actions_unavailable`` when its actions couldn't be read, so no label says what
    it resolves to) and each of Shuffle's labels for it with the action it resolves to now (``None``: none, or
    ``ambiguous``) and the block type to place for it (``block_type``: a weaker one is refused), then (``extra``) the
    labels the chosen app's own offered actions carry beyond Shuffle's vocabulary. Pure; bounded (``MAX_CATEGORY_LABELS``
    of the vocabulary, ``MAX_CATEGORY_EXTRA_LABELS`` more)."""
    out: List[Dict[str, Any]] = []
    for key, (display, vocabulary) in S.CATEGORIES.items():
        chosen = framework.get(key)
        app: Optional[AppInfo] = None
        if chosen is not None:
            app, _problem = _category_app(catalogue, chosen, None)
        labels: List[Dict[str, Any]] = []
        seen: Set[str] = set()
        for label in vocabulary:
            normal = S.norm_label(label)
            if normal in seen or len(labels) >= MAX_CATEGORY_LABELS:
                continue
            seen.add(normal)
            labels.append(_label_entry(app, label, normal, False))
        if app is not None and not (app.actions_error or app.actions_unread):
            own = sorted({lab for info in app.actions.values() for lab in info.labels} - seen)
            for normal in own[:MAX_CATEGORY_EXTRA_LABELS]:
                labels.append(_label_entry(app, S.label_display(key, normal), normal, True))
        out.append(
            {
                "category": display,
                "key": key,
                "app_id": app.app_id if app is not None else (chosen[0] if chosen else None),
                "app_name": app.name if app is not None else ((chosen[1] or None) if chosen else None),
                "app_installed": app is not None,
                "actions_unavailable": app is not None and (app.actions_error or app.actions_unread),
                "labels": labels,
            },
        )
    return out


# --- SH5: which apps a customer's Shuffle has (the library's "missing apps") -------------------------------------------
#: The most the library waits for a customer's catalogue (seconds); past it the answer is "unknown" (``None``) and the
#: read goes on in the background, filling the cache for the next listing.
LIBRARY_SHUFFLE_SECONDS = 3.0
#: The background catalogue reads the library started (held, so none is collected mid-read).
_LIBRARY_READS: Set["asyncio.Future"] = set()
#: The library's read in flight per org (another listing meanwhile answers "unknown" at once instead of waiting again).
_LIBRARY_INFLIGHT: Dict[Tuple[str, str], "asyncio.Future"] = {}
#: Orgs whose catalogue read failed lately -> until when the library answers "unknown" at once (``FAILURE_TTL_SECONDS``).
_LIBRARY_FAILED: "OrderedDict[Tuple[str, str], float]" = OrderedDict()


@dataclass
class LibraryShuffleState:
    """What the library tells about a customer's Shuffle: ``available`` False when none is set up (not configured, or no
    org mapped; ``apps`` then empty), else ``apps``: each app name -> whether it can run (its newest version needs no
    saved credential, or has at least one)."""

    available: bool
    apps: Dict[str, bool]
    #: SH7b: the category keys this customer's Shuffle has a usable tool for (chosen, the app in its org, and SB-25 its
    #: actions read); ``None`` when its choices couldn't be read (unknown, never "missing").
    categories: Optional[Set[str]] = None
    #: SB-25: the app names whose newest version CoPilot didn't read the actions of (``actions_unread``): the org has them,
    #: but a template naming one can't be checked (its blocks are refused with ``shuffle_actions_unread``).
    unchecked: Set[str] = field(default_factory=set)


def _library_failed_recently(key: Tuple[str, str]) -> bool:
    until = _LIBRARY_FAILED.get(key)
    if until is None:
        return False
    if until <= time.monotonic():
        _LIBRARY_FAILED.pop(key, None)
        return False
    return True


def _settle_library_read(key: Tuple[str, str], task: "asyncio.Future") -> None:
    _LIBRARY_READS.discard(task)
    if _LIBRARY_INFLIGHT.get(key) is task:
        _LIBRARY_INFLIGHT.pop(key, None)
    failed = task.cancelled() or task.exception() is not None  # read, so a failed read is never "never retrieved"
    if failed:
        _LIBRARY_FAILED[key] = time.monotonic() + FAILURE_TTL_SECONDS
        _LIBRARY_FAILED.move_to_end(key)
        while len(_LIBRARY_FAILED) > CACHE_SIZE:
            _LIBRARY_FAILED.popitem(last=False)
    else:
        _LIBRARY_FAILED.pop(key, None)


def _newest_by_name(catalogue: Catalogue) -> Dict[str, AppInfo]:
    """Each app name -> its newest version, as ``resolve_app_ref`` picks it."""
    newest: Dict[str, AppInfo] = {}
    for app in catalogue.apps.values():
        held = newest.get(app.name)
        if held is None or S.version_key(app.version) > S.version_key(held.version):
            newest[app.name] = app
    return newest


def _app_readiness(catalogue: Catalogue) -> Dict[str, bool]:
    """Each app name -> whether its newest version (as ``resolve_app_ref`` picks it) has what it needs to run: no
    credential needed, or one saved at least. Several saved is still ready (the analyst picks one in the block); none on
    an app that needs one is not (only a Shuffle admin can add it). Whether its actions were read is ``_unchecked_apps``."""
    return {name: (not app.credential_required) or bool(app.credentials) for name, app in _newest_by_name(catalogue).items()}


def _unchecked_apps(catalogue: Catalogue) -> Set[str]:
    """SB-25: the app names whose newest version's actions weren't read (``actions_unread``): a block on one is refused."""
    return {name for name, app in _newest_by_name(catalogue).items() if app.actions_unread}


def _usable_categories(catalogue: Catalogue, framework: Optional[Dict[str, Tuple[str, str]]]) -> Optional[Set[str]]:
    """SH7b: the category keys whose chosen app the org has (as ``resolve_category_ref`` finds it) and (SB-25) whose
    actions were read (an ``actions_unread`` app is refused by ``resolve_category_ref``), ``None`` unknown."""
    if framework is None:
        return None
    usable: Set[str] = set()
    for key in S.CATEGORIES:
        app = _category_app(catalogue, framework[key], None)[0] if key in framework else None
        if app is not None and not app.actions_unread:
            usable.add(key)
    return usable


def cached_usable_categories(target: ShuffleTarget) -> Optional[Set[str]]:
    """SB-27: the category keys ``target``'s org has a usable tool for (``_usable_categories``), from what CoPilot already
    holds only: ``None`` when the catalogue or the chosen tools aren't cached, or the catalogue was truncated. Never asks
    Shuffle."""
    catalogue = cached_catalogue(target)
    framework = cached_framework(target)
    if catalogue is None or catalogue.truncated or framework is None:
        return None
    return _usable_categories(catalogue, framework)


async def _library_read(target: ShuffleTarget) -> Tuple[Catalogue, Optional[Dict[str, Tuple[str, str]]]]:
    """The library's read: SB-14's sub-organization check (raises when the org has them or Shuffle can't tell, so the
    read counts as failed), the catalogue (raises on failure), then the chosen tool per category (``None`` when that
    can't be read: the categories are then unknown, the apps still told)."""
    checked = await check_org_family(target, "read")
    if checked.shared:
        raise ShuffleError(shared_kind(checked))  # SB-14 under PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG: says nothing of this customer
    catalogue = await load_catalogue(target)
    try:
        framework: Optional[Dict[str, Tuple[str, str]]] = await load_framework(target)
    except ShuffleError:
        framework = None
    return catalogue, framework


async def library_shuffle_state(session: Any, customer_code: Optional[str]) -> Optional[LibraryShuffleState]:
    """What ``customer_code``'s Shuffle org has, for the library (``LibraryShuffleState``), or ``None`` when that can't be
    told now: Shuffle failed lately (for ``FAILURE_TTL_SECONDS``), a read is already in flight, it didn't answer within
    ``LIBRARY_SHUFFLE_SECONDS`` (the read finishes in the background, one per org at a time, and is cached for the next
    listing), or the org lists more apps than CoPilot keeps (``Catalogue.truncated``: over ``MAX_APPS``, 2000). An app
    listed without its actions (SB-25 ``actions_unread``) is still told (the org has it, its credentials are known), and
    is named in ``unchecked``: a template naming it can't be checked; a category whose chosen app it is isn't usable.
    Read-only; never raises.

    SB-14: whether the org has sub-organizations is read from memory only (``check_org_family(..., "cached")``): one
    remembered to have them reads as SB-1's shared org; one not known isolated right now is ``None`` (the background
    read checks it first, so the next listing can tell)."""
    try:
        try:
            target = await resolve_target(session, customer_code)
            target = await check_org_family(target, "cached")
        except ShuffleError as exc:
            return LibraryShuffleState(available=False, apps={}) if exc.kind in SETUP_KINDS else None
        if target.shared:
            # SB-1, ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``: a shared org's apps say nothing about this customer (they may be
            # another customer's), so the templates library can't tell, as the library search route says.
            return None
        catalogue = cached_catalogue(target)
        framework = cached_framework(target)
        known_isolated = family_cached(target) is False
        if catalogue is None or framework is None or not known_isolated:
            key = cache_key(target)
            if _library_failed_recently(key):
                return None
            running = _LIBRARY_INFLIGHT.get(key)
            if running is not None and not running.done():
                return None
            # SH7b: the chosen tool per category is read beside the catalogue, under the same budget (a cached catalogue
            # costs nothing; a framework that can't be read leaves the categories unknown, never refuses).
            task = asyncio.ensure_future(_library_read(target))
            _LIBRARY_READS.add(task)
            _LIBRARY_INFLIGHT[key] = task
            task.add_done_callback(lambda done, k=key: _settle_library_read(k, done))
            await asyncio.wait({task}, timeout=LIBRARY_SHUFFLE_SECONDS)
            if not task.done() or task.cancelled() or task.exception() is not None:
                return None
            catalogue, framework = task.result()
        if catalogue.truncated:
            return None
        return LibraryShuffleState(
            available=True,
            apps=_app_readiness(catalogue),
            categories=_usable_categories(catalogue, framework),
            unchecked=_unchecked_apps(catalogue),
        )
    except Exception as exc:
        logger.warning(f"Response Builder could not tell which Shuffle apps a customer has ({type(exc).__name__})")
        return None


async def library_app_names(session: Any, customer_code: Optional[str]) -> Optional[Set[str]]:
    """The names of the apps ``customer_code``'s Shuffle org has (empty when it has no Shuffle set up), or ``None`` when
    that can't be told now (``library_shuffle_state``)."""
    state = await library_shuffle_state(session, customer_code)
    return None if state is None else set(state.apps)
