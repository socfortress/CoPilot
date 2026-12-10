"""SB-27: Shuffle's use-cases offered as CoPilot starter templates, for ``GET /api/playbooks/shuffle/usecases``.

- **One bounded read.** ``ShuffleClient.list_usecases`` (``GET /api/v1/workflows/usecases``, under ``USECASES_CAP``), all
  within ``USECASES_DEADLINE_SECONDS``. Never a write, never a use-case's own route (it stores the org's interests).
- **Mapped, never guessed.** ``domain.shuffle_usecases`` reads only each use-case's structured ``type`` and ``last``;
  the six pairs it offers become one of three CoPilot templates made only of vetted blocks (``RECIPES``): CoPilot's own
  case from the alert plus a neutral comment, or a deep copy of the "any tool" starter templates (``category:`` /
  ``label:`` references, resolved to the customer's own tool at launch). **One template per recipe**, listing every
  use-case it covers (``usecases``), so fifteen notify use-cases are one row, not fifteen copies; a recipe copying a
  starter names it (``based_on``) so the UI links that starter rather than offering a duplicate. No change block, no
  sub-playbook, no code block; nothing launches. Every template passes ``library._validated_graph``,
  ``validate.untrusted_command_issues`` and ``recipe_safe`` before it is offered, else its use-cases are listed as not
  offered (``usecase_template_invalid``). Everything else is listed as not offered with a fixed reason, and a use-case
  ending in an EDR, network or identity tool names the starter template that does that change with approval
  (``suggested_template``).
- **Untrusted text.** A use-case's name, group and description are scrubbed (SB-13: the key, the org id, anything
  secret-looking, link queries, ``credential=value``, e-mail addresses) and bounded, each with a flag when CoPilot cut it
  (``*_cut``; the limits are answered as ``text_limits``); they appear only in a template's ``usecases`` and the
  not-offered rows, never in a template's name, description or graph.
- **Cached per org** (``USECASES_CACHE_SECONDS``), after the shared-org refusal, so an org that became shared is refused
  even with an entry; one read per org at a time. **A failure is remembered too** (``_FAILED``): a 429 for Shuffle's
  retry window (``BROWSE_RETRY_AFTER_SECONDS``), anything else for ``FAILURE_TTL_SECONDS``, so the requests that waited
  for the lock, a double-clicked Retry and every analyst opening the panel get the same refusal without asking Shuffle
  again. Shuffle serves one list to every org (``LoadUsecases`` ignores the org), but the cache, the memory and the
  refusal are per org so a per-org Shuffle can't leak.
- ``shuffle_missing_categories`` is computed per request from what CoPilot already holds (the cached catalogue and
  chosen tools), never by asking Shuffle, and never stored in the cache.

The route has already checked the customer (``require_visible_customer``), resolved its org (``resolve_target``: SB-1's
shared org refused before any call), closed the DB session and asked Shuffle whether the org has sub-organizations
(SB-14, ``read``). A 429 is ``BrowseRefusal(503)``; a Shuffle without the list (404) and an answer over the cap are
502s of their own; any other failure is the caller's ``ShuffleError``. Nothing of the answer is logged.
"""
from __future__ import annotations

import asyncio
import copy
import math
import time
from collections import OrderedDict
from typing import Any
from typing import Callable
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

from loguru import logger
from pydantic import ValidationError

from app.playbooks.domain import shuffle as S
from app.playbooks.domain import shuffle_usecases as U
from app.playbooks.domain.nodes import REGISTRY
from app.playbooks.domain.validate import GraphValidationError
from app.playbooks.domain.validate import untrusted_command_issues
from app.playbooks.schema.playbooks import PlaybookGraph
from app.playbooks.services import library
from app.playbooks.services import shuffle_catalogue
from app.playbooks.services.shuffle_client import ShuffleClient
from app.playbooks.services.shuffle_client import ShuffleError
from app.playbooks.services.shuffle_client import ShuffleTarget
from app.playbooks.services.shuffle_client import require_unshared
from app.playbooks.services.shuffle_datastore_browse import BrowseRefusal
from app.time_utils import now_utc

#: The case recipe: CoPilot is the case system, so the case is CoPilot's own (two alert writes, no change, no Shuffle).
#: Its comment is visible to the customer (``alert_comment``), so it names no internal tooling.
CASE_RECIPE: Dict[str, Any] = {
    "name": "Open a case from the alert",
    "description": (
        "Escalate the alert this playbook is launched from into a CoPilot case, and add a comment on the alert, which the "
        "customer sees in their portal, saying the SOC opened a case for it."
    ),
    "tags": ["triage", "case"],
    "graph": {
        "nodes": [
            {"id": "case", "type": "case_from_alert", "position": {"x": 80, "y": 150}, "inputs": {}},
            {
                "id": "cm",
                "type": "alert_comment",
                "position": {"x": 360, "y": 150},
                "inputs": {"body": "The SOC opened a case for this alert."},
            },
        ],
        "edges": [{"source": "case", "target": "cm"}],
    },
}
#: recipe key -> the CoPilot template it becomes: CoPilot's own case recipe, or a starter template (by slug) copied.
RECIPES: Dict[str, Any] = {
    "case": CASE_RECIPE,
    "notify": "shuffle-any-communication-notify",
    "intel": "shuffle-any-intel-ioc-lookup",
}

_USECASES: "OrderedDict[Tuple[str, str], Tuple[float, Dict[str, Any]]]" = OrderedDict()
#: org -> (until when, the refusal to raise again): a read that failed lately, never asked again inside its window.
_FAILED: "OrderedDict[Tuple[str, str], Tuple[float, Callable[[float], Exception]]]" = OrderedDict()
#: ShuffleError kinds that say something about the org rather than the read, never remembered (SB-1 / SB-14 decide them
#: on every request, before the cache).
_NOT_REMEMBERED = frozenset({"shared", "shared_family", "family_unknown", "shared_workflows"})


def _reset_caches() -> None:
    """Forget every cached use-case list and remembered failure (tests)."""
    _USECASES.clear()
    _FAILED.clear()


def _refusal(exc: ShuffleError) -> Tuple[Callable[[float], Exception], float]:
    """``(make, ttl)`` for a failed read: ``make(remaining seconds)`` builds the refusal the route answers (a 429 as
    ``BrowseRefusal(503)`` with the window left as Retry-After, over the cap and a missing list as 502s of their own,
    anything else the ``ShuffleError`` itself), ``ttl`` how long it is remembered."""
    if exc.kind == "usecases_rate_limited":
        return (
            lambda left: BrowseRefusal(
                503,
                U.USECASES_RATE_LIMITED,
                S.DATASTORE_BROWSE_RATE_LIMITED_CODE,
                retry_after=max(1, min(S.BROWSE_RETRY_AFTER_SECONDS, math.ceil(left))),
            ),
            float(S.BROWSE_RETRY_AFTER_SECONDS),
        )
    if exc.over_cap:
        return (lambda left: BrowseRefusal(502, U.USECASES_TOO_LARGE, U.USECASES_TOO_LARGE_CODE)), shuffle_catalogue.FAILURE_TTL_SECONDS
    if exc.kind == "not_found":
        return (lambda left: BrowseRefusal(502, U.USECASES_UNSUPPORTED, U.USECASES_UNSUPPORTED_CODE)), shuffle_catalogue.FAILURE_TTL_SECONDS
    kind = exc.kind
    return (lambda left: ShuffleError(kind)), shuffle_catalogue.FAILURE_TTL_SECONDS


def _remember(key: Tuple[str, str], make: Callable[[float], Exception], ttl: float) -> None:
    _FAILED[key] = (time.monotonic() + ttl, make)
    _FAILED.move_to_end(key)
    while len(_FAILED) > shuffle_catalogue.CACHE_SIZE:
        _FAILED.popitem(last=False)


def _raise_remembered(key: Tuple[str, str]) -> None:
    """Raise the refusal of a read of this org that failed inside its window (a fresh exception), else nothing."""
    hit = _FAILED.get(key)
    if hit is None:
        return
    until, make = hit
    left = until - time.monotonic()
    if left <= 0:
        _FAILED.pop(key, None)
        return
    raise make(left)


def recipe_safe(graph: Dict[str, Any]) -> bool:
    """Whether a recipe graph holds only what a use-case template may: known blocks, no sub-playbook, no change block, and
    Shuffle blocks only as actions naming the tool by a portable ``category:`` or ``name:`` reference. Pure."""
    nodes = (graph or {}).get("nodes")
    if not isinstance(nodes, list) or not nodes:
        return False
    for node in nodes:
        kind = node.get("type") if isinstance(node, dict) else None
        spec = REGISTRY.get(kind) if isinstance(kind, str) else None
        if spec is None or kind == "subplaybook" or spec.risk == "change" or S.risk_of_block_type(kind) == "change":
            return False
        if kind in S.SHUFFLE_TYPES:
            if kind not in S.SHUFFLE_ACTION_TYPES:
                return False
            app_id = (node.get("inputs") or {}).get("app_id")
            if S.category_ref(app_id) is None and S.name_ref(app_id) is None:
                return False
    return True


def _template_for(recipe_key: str) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """``(graph, meta)`` for a recipe (a deep copy each time), or ``None`` when its source is gone or it fails a check:
    ``library._validated_graph`` (structure and every error-severity issue), ``untrusted_command_issues`` and
    ``recipe_safe``. ``meta``: ``name``, ``description``, ``tags``, ``requires_shuffle``, ``based_on``."""
    source = RECIPES.get(recipe_key)
    if isinstance(source, str):
        starter = next((t for t in library.STARTER_TEMPLATES if t["slug"] == source), None)
        if starter is None:
            return None
        graph = copy.deepcopy(starter["graph"])
        meta = {
            "name": starter["name"],
            "description": starter["description"],
            "tags": list(starter["tags"]),
            "requires_shuffle": bool(starter.get("requires_shuffle")),
            "based_on": f"template:{source}",
        }
    elif isinstance(source, dict):
        graph = copy.deepcopy(source["graph"])
        meta = {
            "name": source["name"],
            "description": source["description"],
            "tags": list(source["tags"]),
            "requires_shuffle": False,
            "based_on": None,
        }
    else:
        return None
    try:
        library._validated_graph(graph)
        if untrusted_command_issues(PlaybookGraph.model_validate(graph)):
            return None
    except (GraphValidationError, ValidationError):
        return None
    if not recipe_safe(graph):
        return None
    return graph, meta


_CUT_FIELDS = ("name_cut", "group_cut", "type_cut", "last_cut")


def _usecase_ref(item: Dict[str, Any]) -> Dict[str, Any]:
    """A use-case a template covers, as ``ShuffleUsecaseRefOut`` (Shuffle's scrubbed text and where CoPilot cut it)."""
    return {
        "name": item["name"],
        "group": item["group"],
        "description": item["description"],
        "type": item.get("type"),
        "last": item.get("last"),
        **{flag: bool(item.get(flag)) for flag in _CUT_FIELDS + ("description_cut",)},
    }


def action_unspecified(dest: Optional[str]) -> Tuple[str, Optional[str]]:
    """``(reason, suggested_template)`` for a use-case ending in ``dest`` whose action CoPilot won't infer: the starter
    template that does it with approval (``domain.ACTION_STARTERS``) named by its own fixed name and linked as
    ``template:<slug>``, or the generic reason and ``None`` when there is none (or it is gone)."""
    slug = U.ACTION_STARTERS.get(dest or "")
    starter = next((t for t in library.STARTER_TEMPLATES if t["slug"] == slug), None) if slug else None
    if starter is None:
        return U.action_unspecified_reason(dest or ""), None
    return U.action_unspecified_reason(dest or "", starter["name"]), f"template:{slug}"


def fixed_reasons() -> Tuple[str, ...]:
    """Every reason a not-offered row can carry: the domain's fixed texts and the ones naming a starter template."""
    return U.FIXED_TEXTS + tuple(action_unspecified(dest)[0] for dest in U.ACTION_STARTERS)


def build(projected: Dict[str, Any]) -> Dict[str, Any]:
    """The projected use-cases (``domain.shuffle_usecases.project_usecases``) as ``{templates, not_offered, listed,
    dropped, duplicates, truncated}``: **one template per recipe** in the order its first use-case came (ready for
    ``ShuffleUsecaseTemplateOut``, its own deep-copied graph, ``usecases`` the use-cases it covers), each other use-case
    ``{name, group, type, last, *_cut, code, reason, suggested_template}`` with a fixed reason."""
    by_recipe: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    failed: set = set()
    not_offered: List[Dict[str, Any]] = []
    for item in projected.get("items") or []:
        recipe_key, code, reason = U.usecase_recipe(item.get("type"), item.get("last"))
        suggested: Optional[str] = None
        if recipe_key is not None and recipe_key not in by_recipe and recipe_key not in failed:
            made = _template_for(recipe_key)
            if made is None:
                failed.add(recipe_key)
            else:
                graph, meta = made
                by_recipe[recipe_key] = {
                    "id": U.USECASE_ID_PREFIX + recipe_key,
                    "name": meta["name"],
                    "description": meta["description"],
                    "tags": list(dict.fromkeys(["shuffle", "usecase", *meta["tags"]])),
                    "customer_code": None,
                    "enabled": True,
                    "is_template": True,
                    "node_count": library._node_count(graph),
                    "requires_shuffle": meta["requires_shuffle"],
                    "requires_shuffle_apps": [],
                    "requires_shuffle_categories": library._template_categories(graph),
                    "graph": graph,
                    "source": U.USECASE_SOURCE,
                    "based_on": meta["based_on"],
                    "usecases": [],
                }
        if recipe_key is not None and recipe_key in by_recipe:
            by_recipe[recipe_key]["usecases"].append(_usecase_ref(item))
            continue
        if recipe_key is not None:
            code, reason = U.CODE_TEMPLATE_INVALID, U.USECASE_TEMPLATE_INVALID
        elif code == U.CODE_ACTION_UNSPECIFIED:
            reason, suggested = action_unspecified(item.get("last"))
        not_offered.append(
            {
                "name": item["name"],
                "group": item["group"],
                "type": item.get("type"),
                "last": item.get("last"),
                **{flag: bool(item.get(flag)) for flag in _CUT_FIELDS},
                "code": code,
                "reason": reason,
                "suggested_template": suggested,
            },
        )
    return {
        "templates": list(by_recipe.values()),
        "not_offered": not_offered,
        "listed": int(projected.get("listed") or 0),
        "dropped": int(projected.get("dropped") or 0),
        "duplicates": int(projected.get("duplicates") or 0),
        "truncated": bool(projected.get("truncated")),
    }


def _missing_categories(template: Dict[str, Any], usable: Optional[set]) -> Optional[List[str]]:
    if usable is None or not template.get("requires_shuffle"):
        return None
    return [name for name in template.get("requires_shuffle_categories") or [] if S.category_key(name) not in usable]


async def _read(target: ShuffleTarget) -> Dict[str, Any]:
    """One read of Shuffle's list, projected, mapped and cached. Raises ``ShuffleError`` / ``BrowseRefusal``."""
    async with ShuffleClient(target) as client:
        raw = await client.list_usecases()
    try:
        projected = U.project_usecases(raw, S.target_secrets(target))
    except ValueError:
        raise ShuffleError("bad_answer") from None
    return build(projected)


async def read_usecases(target: ShuffleTarget) -> Dict[str, Any]:
    """The use-cases CoPilot offers for ``target``'s customer: ``{templates, not_offered, listed, dropped, duplicates,
    truncated, cached, note, checked_at, text_limits}``, each template with ``shuffle_missing_categories`` from CoPilot's
    own cache. Raises ``BrowseRefusal`` (429: 503; over the cap: 502; no use-case list: 502) or ``ShuffleError``. Order:
    SB-1's shared org (always first), the cached list, a failure remembered for this org, then, one read per org at a
    time, the same two checks again and the read; a failed read is remembered (``_refusal``) before it is raised, so the
    requests that waited for the lock get it without asking Shuffle. A deadline that passes while waiting for the lock is
    this request's own and is not remembered; one that passes during the read is."""
    require_unshared(target, "data")
    key = shuffle_catalogue.cache_key(target)
    cached = True
    mapped = shuffle_catalogue._get(_USECASES, key)
    if mapped is None:
        _raise_remembered(key)
        reading = False
        try:
            async with asyncio.timeout(U.USECASES_DEADLINE_SECONDS):
                async with shuffle_catalogue._lock("usecases", key):
                    mapped = shuffle_catalogue._get(_USECASES, key)
                    if mapped is None:
                        _raise_remembered(key)
                        cached = False
                        reading = True
                        try:
                            mapped = await _read(target)
                        except ShuffleError as exc:
                            if exc.kind in _NOT_REMEMBERED:
                                raise
                            make, ttl = _refusal(exc)
                            _remember(key, make, ttl)
                            raise make(ttl) from None
                        shuffle_catalogue._put(_USECASES, key, mapped, U.USECASES_CACHE_SECONDS)
                        _FAILED.pop(key, None)
        except TimeoutError:
            logger.warning("Response Builder Shuffle use-cases timed out")
            if reading:
                _remember(key, lambda left: ShuffleError("timeout"), shuffle_catalogue.FAILURE_TTL_SECONDS)
            raise ShuffleError("timeout") from None
    answer = copy.deepcopy(mapped)
    usable = shuffle_catalogue.cached_usable_categories(target)
    for template in answer["templates"]:
        template["shuffle_missing_categories"] = _missing_categories(template, usable)
    return {
        **answer,
        "cached": cached,
        "note": U.USECASES_NOTE,
        "checked_at": now_utc().isoformat(),
        "text_limits": dict(U.USECASE_TEXT_LIMITS),
    }
