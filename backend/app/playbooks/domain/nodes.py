"""The response-playbook node registry — the *vetted library* of things a playbook may do.

A playbook composes these nodes and nothing else: there is no arbitrary-code node, so a graph (even
one loaded from a shared repo later) can only ever run building blocks reviewed here. Each node's
``run`` is a thin wrapper over an existing CoPilot service, called **as the signed-in analyst**
(the executor passes the ``User`` in ``NodeContext`` and the node re-applies any customer/tenant
check the service's route would), so a node never grants a privilege the analyst doesn't already have.

v1 is read-only enrichment only. Endpoint-action nodes (Velociraptor collect/command/quarantine)
are a later phase and will reuse the ``start_collection_as`` / ``start_command_as`` seam.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import math
import os
import re
from dataclasses import dataclass
from dataclasses import field
from dataclasses import replace
from typing import TYPE_CHECKING
from typing import Any
from typing import Awaitable
from typing import Callable
from typing import Dict
from typing import FrozenSet
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Tuple
from typing import Union
from urllib.parse import urlsplit

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.users import User
from app.playbooks.domain.errors import ActionNotStarted
from app.playbooks.domain.errors import classify_message
from app.playbooks.domain.errors import exception_chain_names
from app.playbooks.domain.errors import failure_for_text
from app.playbooks.domain.errors import failure_location
from app.playbooks.domain.errors import http_status
from app.playbooks.domain.errors import is_flow_id
from app.playbooks.domain.errors import node_failure
from app.playbooks.domain.errors import unconfirmed_text
from app.playbooks.domain.outputs import check_output_schema
from app.playbooks.domain.outputs import truncation
from app.playbooks.domain.sanitize import normalize_tag
from app.playbooks.domain.sanitize import sanitize_comment_body
from app.playbooks.domain.shuffle import BLOCK_TYPE as SHUFFLE_BLOCK_TYPE
from app.playbooks.domain.shuffle import DATASTORE_BLOCK_TIMEOUT
from app.playbooks.domain.shuffle import DATASTORE_MODES
from app.playbooks.domain.shuffle import FILE_BLOCK_TIMEOUT
from app.playbooks.domain.shuffle import RISKS as SHUFFLE_RISKS
from app.playbooks.domain.shuffle import RUNS_BLOCK_TIMEOUT
from app.playbooks.domain.shuffle import RUNS_LIMIT_OPTIONS
from app.playbooks.domain.shuffle import SHUFFLE_BLOCK_TIMEOUT
from app.playbooks.domain.shuffle import SHUFFLE_DATASTORE_TYPES
from app.playbooks.domain.shuffle import SHUFFLE_FILE_TYPE
from app.playbooks.domain.shuffle import SHUFFLE_RUNS_TYPE
from app.playbooks.domain.shuffle import SHUFFLE_TYPES as SHUFFLE_BLOCK_TYPES

if TYPE_CHECKING:
    from app.db.universal_models import Agents


@dataclass
class NodeContext:
    """What a node needs to run: who's running it, a db session, the scoped customer, and the alert
    the run was launched from (write-back nodes act on it).

    ``untrusted_inputs``: the input names bound to untrusted upstream data per ``domain.taint``, set by the
    engine; ``None`` = provenance unknown, so free-text write-backs escape (fail safe).

    ``run_case_ids`` (R16): the cases this run opened itself with 'Create case from alert' (for-each items
    included), filled by the engine. A case write may name one of these, or a case linked to ``alert_id``."""

    user: User
    session: AsyncSession
    customer_code: Optional[str] = None
    alert_id: Optional[int] = None
    untrusted_inputs: Optional[FrozenSet[str]] = None
    run_case_ids: FrozenSet[int] = frozenset()
    #: SH3: what an approved Shuffle change block was approved against (``services.shuffle_approval``); the runner
    #: refuses to send it if the runner, credential or workflow it would use now differs. ``None`` everywhere else.
    approved_snapshot: Optional[Dict[str, Any]] = None
    #: SB-3: ``(run_uuid, node_id)`` of the node row a block runs as, so a Shuffle block can record its run on that row
    #: the moment it starts. SB-7: a Shuffle read block's for-each item carries it too, with ``item_index``, and records
    #: its run under that index. ``None`` for any other for-each item, a dry run and a call from outside the engine.
    node_ref: Optional[Tuple[str, str]] = None
    #: SB-7: the index of the for-each item a Shuffle read block runs for (0-based), else ``None``.
    item_index: Optional[int] = None
    #: SB-26B: the Shuffle block of this run whose output gave a "Read a Shuffle file" block its file id, set by the engine
    #: (``domain.taint.file_id_source``); ``None`` when the id was chosen while building the playbook, and everywhere else.
    file_id_from: Optional[str] = None
    #: #1473: ``(kept, total)`` when a Filter's list source reaches it cut to ``kept`` of ``total`` items and its whole
    #: list is gone (a resumed run, or a block that never had it): the Filter says it searched only part. ``None`` when it
    #: searches the whole list, and for every other block.
    source_cut: Optional[Tuple[int, int]] = None


def _body_untrusted(ctx: "NodeContext", name: str = "body") -> bool:
    """Whether a write-back's free-text input must be escaped: bound to untrusted data, or unknown."""
    return ctx.untrusted_inputs is None or name in ctx.untrusted_inputs


def _redaction_note(n: int) -> str:
    return f" ({n} secret-looking value(s) redacted)" if n else ""


async def comment_target_customer(session: AsyncSession, user: User, kind: str, target_id: int) -> Optional[str]:
    """The customer of the alert (``kind="alert"``) or case a comment would land on, read as the user (an
    alert read applies their tag access too). Raises the incidents service's ``HTTPException`` when the
    target doesn't exist."""
    if kind == "alert":
        from app.incidents.services.db_operations import get_alert_by_id

        return (await get_alert_by_id(target_id, session, user=user)).customer_code
    from app.incidents.services.db_operations import get_case_by_id

    return (await get_case_by_id(target_id, session)).customer_code


async def _comment_scope_refusal(ctx: "NodeContext", kind: str, target_id: int) -> Optional[str]:
    """Why a free-text comment can't be posted on this alert/case from this run, or ``None`` when it can.

    A comment is customer-visible and its body can carry what this run read, so it may only land on an
    alert or case of the run's own customer: never another tenant's portal (a run with no customer has
    nothing to tie its data to, so it can't comment at all)."""
    if not ctx.customer_code:
        return "Launch from an alert (or with a customer) to post a comment"
    owner = await comment_target_customer(ctx.session, ctx.user, kind, target_id)
    if owner != ctx.customer_code:
        return f"Refused: this {kind} belongs to another customer than this run's ({ctx.customer_code})"
    return None


@dataclass
class NodeResult:
    """One node's outcome. ``node_id``/``type`` are stamped by the executor from the graph node."""

    node_id: str
    type: str
    status: str  # "ok" | "empty" | "error"
    summary: str = ""
    data: Any = None
    error: Optional[str] = None
    #: #1473: a list the block cut to its ``LIST_CAPS`` bound, whole (field name -> every item, at most
    #: ``FULL_LIST_MAX``), for the run in progress only: never saved, never shown. A Filter that reads that field searches
    #: all of it (``executor._full_list_source``), so its ``count`` is the true one; a run resumed from the database has
    #: only the stored cut list, and the Filter then says how much it searched.
    full_lists: Optional[Dict[str, List[Any]]] = None


@dataclass(frozen=True)
class NodeInput:
    name: str
    label: str
    kind: str  # entity | literal | select
    entity_type: Optional[str] = None
    required: bool = True
    options: Optional[List[str]] = None
    placeholder: Optional[str] = None
    help: Optional[str] = None
    #: For a ``select``: option id -> readable label (display only; the id is what runs). Set centrally
    #: from ``OPTION_LABELS`` below.
    option_labels: Optional[Dict[str, str]] = None
    #: The pick list (GET /pickers) the builder offers for a typed (literal) value. A hint: the block still
    #: checks the value where it runs. Set centrally from ``PICKER_OF_INPUT`` below.
    picker: Optional[str] = None


@dataclass(frozen=True)
class NodeType:
    type: str
    label: str
    category: str  # enrichment | endpoint | output
    description: str
    run: Callable[[NodeContext, Dict[str, Any]], Awaitable[NodeResult]]
    inputs: List[NodeInput] = field(default_factory=list)
    required_scopes: List[str] = field(default_factory=lambda: ["admin", "analyst"])
    output_kind: str = "table"
    icon: Optional[str] = None
    #: ``read`` (enrichment, read-only collect) or ``change`` (modifies an endpoint — approval phase).
    risk: str = "read"
    #: The datapaths this node's output exposes (``"last_analysis_stats.malicious"``), for the SOAR
    #: datapath picker — the UI offers these when binding another node's input to this node's output.
    output_fields: List[str] = field(default_factory=list)
    #: How this node's output affects taint (command-injection safety; see ``domain.taint``):
    #: ``untrusted`` — the output is attacker-influenceable (fetched/external/stored data);
    #: ``propagate`` — the output is untrusted iff any input is untrusted (format/merge/filter/extract, the
    #: write-backs, decision/prompt). Declared **inline** on every block; an empty ``""`` (undeclared) is
    #: resolved at ``_register`` by category — a fetch block (enrichment/endpoint) → ``untrusted``, anything
    #: else → ``propagate``. Nothing is trusted by default (fail closed).
    taint: str = ""
    #: The output datapaths a ``propagate`` block exposes that are *not* untrusted even when the block's body is
    #: (``decision``'s ``result``, ``prompt``'s ``answer``): a NodeRef reading one of these cleanses the chain. A
    #: whole-output ref (no path) is never trusted. Empty = the whole output carries the block's taint.
    trusted_paths: Tuple[str, ...] = ()
    #: What leaves CoPilot when this block runs: ``"indicator"`` (an IOC value is sent to a third party),
    #: ``"content"`` or ``None`` (nothing leaves). For the egress chip (D23).
    egress: Optional[str] = None
    #: The third parties this block sends to (``("VirusTotal",)``); empty when ``egress`` is ``None``.
    egress_to: Tuple[str, ...] = ()
    #: The ``APPS`` id this block belongs to (the Apps browser groups by it). Set from ``APP_OF_TYPE``.
    app: str = ""
    #: The configuration this block's runner reads first (requirement ids ``services.apps`` checks).
    #: Internal: never sent to the browser. Set from ``REQUIRES_OF_TYPE``.
    requires: Tuple[str, ...] = ()
    #: R17: how long the engine lets this block run before it stops it (seconds). None = the default
    #: (``node_timeout_seconds``). A timeout reads ``error`` for a read block and ``interrupted`` (with
    #: ``data.may_have_run``) for a write or change block, whose side effect may have happened. Last, because
    #: tests build ``NodeType`` positionally.
    timeout_seconds: Optional[float] = None


#: R17: the engine's per-block time limit when a block declares none.
DEFAULT_NODE_TIMEOUT_SECONDS = 60
#: R17: an event search's own limit (a 30-day window over a busy source can take a while).
EVENT_SEARCH_TIMEOUT_SECONDS = 90
#: R17: what a block that waits on a Velociraptor flow gets beyond the route's own deadlines.
FLOW_TIMEOUT_MARGIN_SECONDS = 30
#: R17: the plain Velociraptor queries a flow-bound route makes around its flow (the artifact listing, the flow
#: start and the result read), each up to ``VELOCIRAPTOR_QUERY_TIMEOUT``, plus PB-13's two (the flow's state, then its
#: named sources, read together).
FLOW_ROUTE_QUERIES = 5
#: R17: the blocks that wait on a Velociraptor flow (up to ``VELOCIRAPTOR_FLOW_TIMEOUT``). The change blocks are
#: here too: a healthy 2-minute containment must never read as interrupted because of a 60 s default.
FLOW_BOUND_TYPES = frozenset({"velociraptor_collect", "velociraptor_command", "velociraptor_quarantine", "copilot_action"})


def flow_timeout_seconds() -> int:
    """The Velociraptor flow timeout (300 s by default). Read at call time on purpose: importing the connector
    module needs a running event loop (anyio's CapacityLimiter), so it must never run when this module is imported."""
    try:
        from app.connectors.velociraptor.utils.universal import FLOW_TIMEOUT_SECONDS

        return int(FLOW_TIMEOUT_SECONDS)
    except Exception:
        return 300


def query_timeout_seconds() -> int:
    """The Velociraptor query timeout (30 s by default), read at call time like ``flow_timeout_seconds``."""
    try:
        from app.connectors.velociraptor.utils.universal import QUERY_TIMEOUT_SECONDS

        return int(QUERY_TIMEOUT_SECONDS)
    except Exception:
        return 30


def flow_bound_timeout_seconds() -> int:
    """The engine's limit for a block that waits on a Velociraptor flow (R17): the route's combined deadlines (the flow
    timeout plus its ``FLOW_ROUTE_QUERIES`` plain queries) and a margin, 420 s by default. A healthy route always ends
    before the engine stops waiting; the per-host lock (``executor.host_lock_ttl``) outlives it."""
    return flow_timeout_seconds() + FLOW_ROUTE_QUERIES * query_timeout_seconds() + FLOW_TIMEOUT_MARGIN_SECONDS


def node_timeout_seconds(node_type: Any) -> float:
    """How long the engine lets ``node_type`` run (R17). A declared finite positive number wins (never a bool);
    otherwise a block that waits on a Velociraptor flow gets ``flow_bound_timeout_seconds``, and every other block
    ``DEFAULT_NODE_TIMEOUT_SECONDS``. Never raises."""
    value = getattr(node_type, "timeout_seconds", None)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0:
        return float(value)
    if getattr(node_type, "type", "") in FLOW_BOUND_TYPES:
        return float(flow_bound_timeout_seconds())
    return float(DEFAULT_NODE_TIMEOUT_SECONDS)


#: Every value ``NodeType.taint`` may take.
TAINTS = ("trusted", "untrusted", "propagate")
#: The categories whose blocks fetch external/endpoint-reported data — untrusted by default (fail closed).
FETCH_CATEGORIES = frozenset({"enrichment", "endpoint"})
#: Every value ``action_type_of`` may answer.
ACTION_TYPES = ("investigate", "write", "contain", "logic", "prompt")


def _default_taint(category: str, risk: str = "") -> str:
    """The taint a block with no inline declaration falls to: a fetch block (enrichment/endpoint) *or* a change
    action (``risk == "change"`` / ``category == "response"``, the same test ``action_type_of`` uses) is
    ``untrusted``; anything else ``propagate``. Nothing is trusted by default, and the category where silent
    trust is most dangerous — a change action whose output is endpoint-reported — fails closed too."""
    if category in FETCH_CATEGORIES or risk == "change" or category == "response":
        return "untrusted"
    return "propagate"


def effective_taint(node_type: "NodeType") -> str:
    """The taint class the engine and the API both use for a block: its declared ``taint`` when that is one of
    ``TAINTS``, else the category default (``_default_taint``) — fail closed. ``_register`` resolves an empty
    inline taint the same way, so only a block registered without going through it (a test's) reaches the fallback
    on a stray value; the engine (``domain.taint``) and ``/node-types`` agree on it."""
    taint = getattr(node_type, "taint", "")
    return taint if taint in TAINTS else _default_taint(getattr(node_type, "category", ""), getattr(node_type, "risk", ""))


def action_type_of(node_type: "NodeType") -> str:
    """What kind of action a block is, for the Apps browser. Mirrors the frontend's ``blockView.categoryOf``
    (risk is checked before category), so a change node can never read as anything milder."""
    if node_type.risk == "change" or node_type.category == "response":
        return "contain"
    if node_type.risk == "write" or node_type.category == "action":
        return "write"
    if node_type.risk == "prompt" or node_type.category == "prompt":
        return "prompt"
    if node_type.category == "logic":
        return "logic"
    return "investigate"


@dataclass(frozen=True)
class App:
    """An app in the Apps browser: a group of blocks that share a service. An app has no requirements of its
    own: its status is derived from its blocks' (``services.apps.AppStatusReport.app``), so the app header and
    its blocks can never disagree."""

    id: str
    label: str
    icon: str
    description: str


REGISTRY: Dict[str, NodeType] = {}

#: type -> (the list it cuts, how many items it keeps): the one source of each list block's cap (R46). A runner that
#: cuts its list says so with ``outputs.truncation`` (``truncated: {field, kept, total}``).
LIST_CAPS: Dict[str, Tuple[str, int]] = {
    "event_search": ("events", 25),
    "agent_vulnerabilities": ("vulnerabilities", 50),
    "agent_sca": ("policies", 50),
    "agent_packages": ("packages", 100),
    "host_cases": ("cases", 50),
    "alert_comments": ("comments", 50),
    "velociraptor_collect": ("results", 100),
    "velociraptor_command": ("results", 100),
    "filter": ("items", 200),
    "merge": ("items", 200),
}


#: alert_details carries two entity lists (ioc_list, asset_list) rather than one, so it can't use the single-field
#: LIST_CAPS/truncation note; both are sliced to this bound so a pathological alert can't persist an unbounded list.
ALERT_DETAILS_LIST_CAP = 200


def _cap(type_name: str) -> int:
    return LIST_CAPS[type_name][1]


#: #1473: the most items of one list a block keeps in memory for a Filter to search (``NodeResult.full_lists``). The
#: Velociraptor seam already holds every row of a flow it read; past this the Filter says it searched only part.
FULL_LIST_MAX = 100_000


def whole_list(rows: Any, kept: Any) -> Optional[Dict[str, List[Any]]]:
    """``{"results": rows}`` (at most ``FULL_LIST_MAX`` rows) when ``kept`` is a cut of ``rows``, else ``None``."""
    if not isinstance(rows, list) or not isinstance(kept, list) or len(rows) <= len(kept):
        return None
    return {"results": rows[:FULL_LIST_MAX]}


def _whole(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def dump(obj: Any) -> Dict[str, Any]:
    """A response's fields as a plain dict: a Pydantic model's ``model_dump``, a dict as itself, anything else ``{}``."""
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    return dict(obj) if isinstance(obj, dict) else {}


def _comment_time(comment: Any) -> Any:
    """A comment's created_at as text: ``isoformat`` on a datetime, a string (AlertOut already stringifies it) passes through."""
    value = getattr(comment, "created_at", None)
    return value.isoformat() if hasattr(value, "isoformat") else value


def _register(node_type: NodeType) -> None:
    # Fail closed: a block registered without an inline taint ("") is resolved by category here, so nothing is
    # trusted by default. A non-empty stray value is left raw for ``check_taints`` to catch at import.
    REGISTRY[node_type.type] = replace(node_type, taint=(node_type.taint or _default_taint(node_type.category, node_type.risk)))


# --- node implementations (lazy imports keep this module light and dodge import cycles) -------


async def release_session(ctx: NodeContext, label: str) -> None:
    """RB-8: close a block's database session once its reads are done, so its pooled connection is not held through a
    slow upstream call (copied from SB-12's Shuffle ``_tenant``). The engine's own ``async with`` closes it again,
    harmlessly. ``close()``, never ``rollback()``: a rollback expires the rows already loaded, and a lazy load under
    AsyncSession then raises MissingGreenlet. Nothing in the block may touch ``ctx.session``, or an ORM row's attributes
    it hasn't read yet, after this. A close that fails is logged by class name only and never fails the block."""
    if ctx.session is None:
        return
    try:
        await ctx.session.close()
    except Exception as exc:
        logger.warning(f"Response Builder could not close a {label} block's session early ({exception_chain_names(exc)})")


async def _run_virustotal(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    ioc = str(inputs.get("ioc") or "").strip()
    if not ioc:
        return NodeResult("", "", "error", error="No IOC provided")
    from app.threat_intel.schema.socfortress import VirusTotalThreatIntelRequest
    from app.threat_intel.services.socfortress import invoke_virustotal_api
    from app.utils import get_connector_attribute

    if not await get_connector_attribute(connector_name="VirusTotal", column_name="connector_verified", session=ctx.session):
        return NodeResult("", "", "error", error=node_failure("not_configured", upstream_label("virustotal_ioc")))
    url = await get_connector_attribute(connector_name="VirusTotal", column_name="connector_url", session=ctx.session)
    api_key = await get_connector_attribute(connector_name="VirusTotal", column_name="connector_api_key", session=ctx.session)
    # RB-8: the connector reads are done; nothing below touches the session.
    await release_session(ctx, "virustotal_ioc")
    try:
        resp = await invoke_virustotal_api(url=url, api_key=api_key, request=VirusTotalThreatIntelRequest(ioc_value=ioc))
    except Exception as exc:
        # VirusTotal answering 404 is "no record of this IOC": a clean empty result, not a failure. Read from the
        # upstream's own status, never from the text (a dump can carry "404" in any value).
        if http_status(exc) == 404:
            return NodeResult("", "", "empty", summary=f"{ioc} not found in VirusTotal", data={"ioc": ioc})
        raise

    dump = resp.model_dump() if hasattr(resp, "model_dump") else dict(resp)
    attrs = (((dump or {}).get("data") or {}).get("attributes")) or {}
    stats = attrs.get("last_analysis_stats") or {}
    malicious = int(stats.get("malicious", 0) or 0)
    suspicious = int(stats.get("suspicious", 0) or 0)
    total = sum(int(v) for v in stats.values() if isinstance(v, int))
    summary = f"{malicious} malicious / {suspicious} suspicious of {total} engines" if total else "No analysis stats"
    data = {
        "ioc": ioc,
        "last_analysis_stats": stats,
        "reputation": attrs.get("reputation"),
        "as_owner": attrs.get("as_owner"),
        "country": attrs.get("country"),
        "tags": attrs.get("tags"),
    }
    return NodeResult("", "", "ok" if total else "empty", summary=summary, data=data)


async def _run_opencti(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    value = str(inputs.get("ioc") or "").strip()
    if not value:
        return NodeResult("", "", "error", error="No observable provided")
    from app.connectors.opencti.services.opencti import lookup_observable

    resp = await lookup_observable(value)
    d = dump(resp)
    # ``OpenCTIObservableLookupResponse``: ``found`` and a list ``observables`` (one value can match several, a
    # Domain-Name and a Hostname say). The data is the highest-scored one, plus ``total`` and the counts summed
    # across every match (so the data and the summary never disagree with a match carrying its own stale count).
    found = [o for o in (d.get("observables") or []) if isinstance(o, dict)] if d.get("found") is not False else []
    if not found:
        return NodeResult("", "", "empty", summary="Not found in OpenCTI", data={"value": value})
    obs = max(found, key=lambda o: _whole(o.get("score")) if _whole(o.get("score")) is not None else -1)
    indicators = sum(_whole(o.get("indicators_count")) or 0 for o in found)
    reports = sum(_whole(o.get("reports_count")) or 0 for o in found)
    others = f" (highest score of {len(found)} matches)" if len(found) > 1 else ""
    score = obs.get("score")  # Optional[int]: an unscored observable must not render a literal "score None".
    data = {
        **obs,
        "indicators_count": indicators,
        "reports_count": reports,
        "total": _whole(d.get("total")) or 0,
        "observables_count": len(found),
    }
    return NodeResult(
        "",
        "",
        "ok",
        summary=f"{indicators} indicator(s), {reports} report(s), score {score if score is not None else 'n/a'}{others}",
        data=data,
    )


#: Relative windows the event-search node offers; the analyst picks one instead of the old fixed 24h.
EVENT_SEARCH_RANGES = ["15m", "1h", "6h", "12h", "24h", "3d", "7d", "14d", "30d"]
#: R17 server-side bounds on every event search, whatever its inputs say: the widest window, the most results a
#: search may ask the indexer for, and the longest query.
EVENT_SEARCH_MAX_RANGE = "30d"
EVENT_SEARCH_MAX_RESULTS = 500
EVENT_SEARCH_MAX_QUERY_CHARS = 2000
_RANGE_UNIT_SECONDS = {"m": 60, "h": 3600, "d": 86400, "w": 604800}
_MAX_RANGE_SECONDS = 30 * 86400


def event_search_timerange(value: Any) -> Tuple[str, bool]:
    """The window an event search runs over, and whether it was cut to the 30-day maximum (R17). A listed range is
    kept; a readable range over 30 days (``365d``, ``8w``) becomes ``30d``; anything else (blank, unreadable, an
    unlisted range under 30 days) is ``24h``, as before. Pure."""
    text = str(value or "").strip()
    if text in EVENT_SEARCH_RANGES:
        return text, False
    match = re.fullmatch(r"(\d{1,6})([mhdw])", text)
    if match and int(match.group(1)) * _RANGE_UNIT_SECONDS[match.group(2)] > _MAX_RANGE_SECONDS:
        return EVENT_SEARCH_MAX_RANGE, True
    return "24h", False


def lucene_phrase(value: str) -> str:
    """PB-1: ``value`` as one Lucene ``query_string`` phrase: in double quotes, with its backslashes and double quotes
    escaped. Inside a phrase ``*``, ``?``, ``/``, ``:``, brackets and the words AND / OR / NOT are only text, so whatever
    the value holds (an attacker-written user name, ``CORP\\jdoe``) it is searched as itself and can't change the
    query around it. Pure."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def event_search_query(query: Any, phrase: Any) -> str:
    """PB-1: the query an event search sends. ``phrase`` (the block's "Exact value") becomes one escaped phrase
    (``lucene_phrase``), ANDed before the analyst's query when there is one; with neither, every event (``*``). Pure."""
    text = str(query or "").strip()
    value = str(phrase or "").strip()
    if not value:
        return text or "*"
    return f"{lucene_phrase(value)} AND ({text})" if text else lucene_phrase(value)


async def _run_event_search(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    source = str(inputs.get("source_name") or "").strip()
    query = event_search_query(inputs.get("query"), inputs.get("phrase"))
    if len(query) > EVENT_SEARCH_MAX_QUERY_CHARS:
        # Refused before any lookup, and the query is never echoed.
        return NodeResult("", "", "error", error="The query is longer than 2,000 characters; shorten it")
    timerange, clamped = event_search_timerange(inputs.get("timerange"))
    if not ctx.customer_code:
        return NodeResult("", "", "error", error="No customer selected for the event search")
    if not source:
        return NodeResult("", "", "error", error="No event source specified")
    from app.middleware.customer_access import customer_access_handler

    if not await customer_access_handler.check_customer_access(ctx.user, ctx.customer_code, ctx.session):
        return NodeResult("", "", "error", error="You do not have access to this customer")
    from app.siem.schema.events import EventsQueryParams
    from app.siem.services.events import query_events

    # The page size is never read from the inputs, and time_from, time_to and scroll_id are never passed, so no
    # input can widen the window or page past the cap (R17).
    cap = min(_cap("event_search"), EVENT_SEARCH_MAX_RESULTS)
    resp = await query_events(ctx.customer_code, source, EventsQueryParams(query=query, timerange=timerange, page_size=cap), ctx.session)
    dump = resp.model_dump() if hasattr(resp, "model_dump") else dict(resp)
    total = int(dump.get("total", 0) or 0)
    found = dump.get("events") or []
    found = found if isinstance(found, list) else []
    events = found[:cap]
    summary = f"{total} event(s) in the last {timerange}"
    if clamped:
        summary += " (a search covers at most 30 days)"
    return NodeResult(
        "",
        "",
        "ok" if total else "empty",
        summary=summary,
        data={"total": total, "events": events, "timerange": timerange, **truncation("events", len(events), max(total, len(found)))},
    )


async def _fetch_epss(url: str, request: Any) -> Any:
    """FIRST's answer for one CVE. Unlike ``invoke_epss_api`` it waits ``EPSS_TIMEOUT_SECONDS`` (not httpx's 5 s) and
    raises on an HTTP error status, so a 429 or a 5xx reads as what it is, not as an unreadable body."""
    import httpx

    from app.threat_intel.services.epss import EPSS_TIMEOUT_SECONDS

    async with httpx.AsyncClient(timeout=EPSS_TIMEOUT_SECONDS) as client:
        response = await client.get(url, headers={"accept": "application/json"}, params={"cve": f"{request.cve}"})
        response.raise_for_status()
        return response.json()


async def _run_epss(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    cve = str(inputs.get("cve") or "").strip()
    if not cve:
        return NodeResult("", "", "error", error="No CVE provided")
    from app.threat_intel.schema.epss import EpssThreatIntelRequest
    from app.threat_intel.services.epss import EPSS_URL

    # Not collect_epss_scores: it swallows every failure (for reports), so an outage would read "no score found".
    # A failure raised here (unreachable, timeout, an HTTP error status, unreadable JSON) gets its fixed text from the
    # engine.
    label = upstream_label("epss_cve")
    body = await _fetch_epss(EPSS_URL, EpssThreatIntelRequest(cve=cve))
    if not isinstance(body, dict):
        return NodeResult("", "", "error", error=node_failure("bad_response", label))
    status = _whole(body.get("status-code"))
    if status == 429:
        return NodeResult("", "", "error", error=node_failure("rate_limited", label))
    if status != 200:
        return NodeResult("", "", "error", error=node_failure("upstream_error" if status is not None else "bad_response", label))
    rows = body.get("data")
    if not isinstance(rows, list):
        return NodeResult("", "", "error", error=node_failure("bad_response", label))
    row = next(
        (r for r in rows if isinstance(r, dict) and str(r.get("cve") or "").upper() == cve.upper() and r.get("epss") is not None),
        None,
    )
    if row is None:
        return NodeResult("", "", "empty", summary="No EPSS score found", data={"cve": cve})
    score = str(row["epss"])
    return NodeResult("", "", "ok", summary=f"EPSS {score}", data={"cve": cve, "epss": score})


#: SOCFortress Threat Intel's own refusal when CoPilot holds no license key (its fixed text, unchanged).
SOCFORTRESS_NO_LICENSE = "No license key configured for SOCFortress Threat Intel"
#: RB-7: block-owned fixed texts that mean what a loop-stop kind (``errors.LOOP_STOP_KINDS``) means, by the block type
#: that words them: every later item of that block's for-each would get it too, so the loop stops there. Keyed by type,
#: so another block relaying the same words (a CoPilot read, a Shuffle app's output) never stops its loop with them. A
#: block that words its own not-configured or 429 text must add it here, or use ``node_failure``.
LOOP_STOP_TEXTS: Dict[str, Dict[str, str]] = {"socfortress_intel": {SOCFORTRESS_NO_LICENSE: "not_configured"}}


def loop_stop_text_kind(type_name: Any, error: Any) -> Optional[str]:
    """RB-7: the loop-stop kind of ``error`` when it is one of ``type_name``'s own ``LOOP_STOP_TEXTS``, else ``None``.
    Pure; never raises."""
    try:
        texts = LOOP_STOP_TEXTS.get(type_name) if isinstance(type_name, str) else None
        return texts.get(error) if isinstance(texts, dict) and isinstance(error, str) else None
    except Exception:
        return None


#: RB-7: the fixed texts an indicator-lookup block returns before it sends anything (no input, CoPilot not configured
#: for it), by block type. A resumed run never charges a settled inline lookup whose error is one of these to its lookup
#: budget. Only texts the block's own runner returns before its call belong here (never one an answer can produce).
LOOKUP_PRE_EGRESS_ERRORS: Dict[str, FrozenSet[str]] = {
    "virustotal_ioc": frozenset({"No IOC provided", node_failure("not_configured", "VirusTotal")}),
    "opencti_ioc": frozenset({"No observable provided"}),
    "epss_cve": frozenset({"No CVE provided"}),
    "socfortress_intel": frozenset({"No IOC provided", SOCFORTRESS_NO_LICENSE}),
}


async def _run_socfortress_intel(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    ioc = str(inputs.get("ioc") or "").strip()
    if not ioc:
        return NodeResult("", "", "error", error="No IOC provided")
    from app.middleware.license import get_license
    from app.threat_intel.schema.socfortress import SocfortressThreatIntelRequest
    from app.threat_intel.services.socfortress import socfortress_threat_intel_lookup

    lic = await get_license(ctx.session)
    key = getattr(lic, "license_key", None)
    if not key:
        return NodeResult("", "", "error", error=SOCFORTRESS_NO_LICENSE)
    resp = await socfortress_threat_intel_lookup(
        key,
        SocfortressThreatIntelRequest(ioc_value=ioc, customer_code=ctx.customer_code or "socfortress_copilot"),
        ctx.session,
    )
    dump = resp.model_dump() if hasattr(resp, "model_dump") else dict(resp)
    data = dump.get("data") if isinstance(dump, dict) else None
    success = dump.get("success") if isinstance(dump, dict) else None
    # The service always builds a record (ioc_source is a default), so "found" means it says success and carries
    # something besides its source.
    found = success is True and isinstance(data, dict) and any(v not in (None, "") for k, v in data.items() if k != "ioc_source")
    if found:
        return NodeResult("", "", "ok", summary=f"SOCFortress intel for {ioc}", data=dump)
    if success is not True:
        message = dump.get("message") if isinstance(dump, dict) else None
        kind = classify_message(message)
        if kind:  # a refusal or an outage it describes (Forbidden, a rate limit...): a fixed text, never its message
            return NodeResult("", "", "error", error=node_failure(kind, upstream_label("socfortress_intel")))
    return NodeResult("", "", "empty", summary=f"No SOCFortress intel for {ioc}", data=dump)


#: The Wazuh manager's own agent id. On Office 365, syslog and other forwarded alerts the asset is the manager that
#: received the event (the collector), never the endpoint the event is about: it is never a host entity, and a playbook
#: never runs a change action on it.
WAZUH_MANAGER_AGENT_ID = "000"


def is_collector_agent(agent_id: Any) -> bool:
    """Whether ``agent_id`` is the Wazuh manager's (``"000"``). Only a string counts; ``None``, ``""`` and ``"001"`` do not."""
    return isinstance(agent_id, str) and agent_id.strip() == WAZUH_MANAGER_AGENT_ID


async def require_host(ctx: NodeContext, hostname: str) -> Union["Agents", NodeResult]:
    """Resolve a hostname to the one enrolled agent a host node may act on, or a ``NodeResult`` saying why not.

    A hostname is no tenant key (two customers can each have a ``web-01``), so when the run has a customer
    only that customer's agents are considered: a run on one customer's alert never reads, summarizes, or
    picks the OS of another customer's host of the same name, and a scoped analyst is never refused on their
    own host because another tenant's same-named row sorted first. The match is case-insensitive (the
    functional ``ix_agents_lower_hostname`` index). Returns the agent on success; otherwise a ``NodeResult``:
    ``error`` for a blank host; ``empty`` when nothing matches in scope (worded per scope); ``error`` when
    the name is ambiguous — several same-customer rows on a scoped run, or hosts of several customers on an
    unscoped run (the caller narrows it by launching from the alert or setting the customer); and ``error``
    when the caller lacks access to the resolved host's customer. Access fails **closed** like
    ``enforce_owned_object_access``: a wildcard (admin) caller passes, a scoped caller passes only for a host
    of a customer they hold, and an orphaned host (null ``customer_code``, reachable only on an unscoped run)
    is denied, because an unattributable host may belong to anyone. Callers branch with
    ``isinstance(result, NodeResult)``."""
    name = (hostname or "").strip()
    if not name:
        return NodeResult("", "", "error", error="No host provided")
    from sqlalchemy import func
    from sqlalchemy import select as _select

    from app.db.universal_models import Agents
    from app.middleware.customer_access import customer_access_handler

    query = _select(Agents).where(func.lower(Agents.hostname) == name.lower())
    if ctx.customer_code:
        query = query.where(Agents.customer_code == ctx.customer_code)
    agents = (await ctx.session.execute(query)).scalars().all()
    problem = host_rows_problem(name, ctx.customer_code, agents)
    if problem is not None:
        return problem
    accessible = await customer_access_handler.get_user_accessible_customers(ctx.user, ctx.session)
    return host_access_result(agents[0], accessible)


def host_rows_problem(name: str, customer_code: Optional[str], agents: Any) -> Optional[NodeResult]:
    """``require_host``'s verdict on the agents rows matching ``name`` (scoped to ``customer_code`` when set): a
    ``NodeResult`` when there is none (``empty``) or several (``error``), None when exactly one. Pure: the single
    definition the batched ``resolve_host_pairs`` shares, so the approvals queue (R22) never disagrees with approval."""
    if not agents:
        summary = f"{name} is not enrolled for this customer" if customer_code else f"{name} is not enrolled"
        return NodeResult("", "", "empty", summary=summary, data={"hostname": name})
    if len(agents) > 1:
        # Scoped: every row is this one customer's, so the collision is a same-customer duplicate; unscoped:
        # the collision is across tenants and the caller narrows it by launching from the alert.
        if customer_code:
            error = f"Several hosts named '{name}' are enrolled for this customer; resolve the duplicate in the agents inventory"
        else:
            error = f"'{name}' matches hosts of several customers; launch from the alert or set the customer"
        return NodeResult("", "", "error", error=error)
    return None


#: ``host_access_result``'s refusal: the caller doesn't hold the resolved host's customer. Fixed (it names no host and
#: no tenant); PB-10's launch check refuses on exactly this text.
HOST_ACCESS_REFUSED = "You do not have access to this host's customer"


def host_access_result(agent: Any, accessible: Any) -> Any:
    """``require_host``'s access verdict on the one resolved agent: the agent, or a ``NodeResult`` refusing it. Fails
    closed, exactly like enforce_owned_object_access: a wildcard (admin) caller passes; a scoped caller passes only for a
    host of a customer they hold; an orphaned host (null customer_code) is denied. Pure."""
    accessible = accessible or ()
    if "*" in accessible:
        return agent
    if agent.customer_code and agent.customer_code in accessible:
        return agent
    return NodeResult("", "", "error", error=HOST_ACCESS_REFUSED)


#: How many (customer, host) pairs one statement of ``resolve_host_pairs`` resolves (a UNION ALL of that many lookups).
HOST_PAIRS_PER_STATEMENT = 100


async def resolve_host_pairs(user: User, session: Any, pairs: Any) -> Dict[Tuple[str, str], Any]:
    """``require_host`` for many runs at once (R22's approvals queue): each ``(customer_code, hostname)`` pair, scoped to
    that customer, → the agent it resolves to or the ``NodeResult`` saying why not, with ``require_host``'s own rules
    (``host_rows_problem``, ``host_access_result``) and its own lookup per pair (``lower(hostname) = name`` and the
    customer, so the database's collation decides a match exactly as it does for one host). One statement per
    ``HOST_PAIRS_PER_STATEMENT`` pairs (each lookup tagged with its pair's index) and one customer-access read, however
    many runs name them. A pair with no customer or no host is answered as ``require_host`` would (one lookup each:
    unscoped lookups are never batched)."""
    from sqlalchemy import func
    from sqlalchemy import literal
    from sqlalchemy import select as _select
    from sqlalchemy import union_all

    from app.db.universal_models import Agents
    from app.middleware.customer_access import customer_access_handler

    wanted: List[Tuple[str, str]] = []
    seen = set()
    for code, host in pairs or ():
        key = (code, (host or "").strip())
        if key not in seen:
            seen.add(key)
            wanted.append(key)
    out: Dict[Tuple[str, str], Any] = {}
    scoped = []
    for code, name in wanted:
        if not name:
            out[(code, name)] = NodeResult("", "", "error", error="No host provided")
        elif not code:
            out[(code, name)] = await require_host(NodeContext(user=user, session=session, customer_code=code), name)
        else:
            scoped.append((code, name))
    rows_by_pair: Dict[int, List[Any]] = {i: [] for i in range(len(scoped))}
    for start in range(0, len(scoped), HOST_PAIRS_PER_STATEMENT):
        chunk = [(i, scoped[i]) for i in range(start, min(start + HOST_PAIRS_PER_STATEMENT, len(scoped)))]
        selects = [
            _select(
                literal(i).label("pair"),
                Agents.id.label("agent_row"),
                Agents.customer_code.label("customer_code"),
                Agents.agent_id.label("agent_id"),  # PB-4: the approvals queue never offers a change on the Wazuh manager
            ).where(
                func.lower(Agents.hostname) == name.lower(),
                Agents.customer_code == code,
            )
            for i, (code, name) in chunk
        ]
        stmt = selects[0] if len(selects) == 1 else union_all(*selects)
        for row in (await session.execute(stmt)).all():
            rows_by_pair.setdefault(int(row.pair), []).append(row)
    accessible = None
    for i, (code, name) in enumerate(scoped):
        problem = host_rows_problem(name, code, rows_by_pair.get(i) or [])
        if problem is not None:
            out[(code, name)] = problem
            continue
        if accessible is None:
            accessible = await customer_access_handler.get_user_accessible_customers(user, session)
        out[(code, name)] = host_access_result(rows_by_pair[i][0], accessible)
    return out


async def _run_agent_info(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    hostname = str(inputs.get("hostname") or "").strip()
    if not hostname:
        return NodeResult("", "", "error", error="No host provided")
    result = await require_host(ctx, hostname)
    if isinstance(result, NodeResult):
        return result
    agent = result
    data = {
        "hostname": agent.hostname,
        "agent_id": agent.agent_id,
        "ip_address": agent.ip_address,
        "os": agent.os,
        "customer_code": agent.customer_code,
        "quarantined": agent.quarantined,
        "critical_asset": agent.critical_asset,
        "wazuh_last_seen": str(agent.wazuh_last_seen),
        "velociraptor_last_seen": str(agent.velociraptor_last_seen),
        "velociraptor_id": agent.velociraptor_id,
        "wazuh_agent_version": agent.wazuh_agent_version,
        "wazuh_agent_status": agent.wazuh_agent_status,
    }
    flags = []
    if agent.quarantined:
        flags.append("quarantined")
    if agent.critical_asset:
        flags.append("critical")
    tail = f" · {', '.join(flags)}" if flags else ""
    return NodeResult("", "", "ok", summary=f"{agent.hostname} · {agent.os} · {agent.customer_code}{tail}", data=data)


async def _run_agent_vulns(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    hostname = str(inputs.get("hostname") or "").strip()
    severity = str(inputs.get("severity") or "Critical").strip() or "Critical"
    if not hostname:
        return NodeResult("", "", "error", error="No host provided")
    result = await require_host(ctx, hostname)
    if isinstance(result, NodeResult):
        return result
    agent = result
    if not agent.agent_id:
        return NodeResult("", "", "empty", summary=f"{hostname} is not enrolled", data={"hostname": hostname})
    agent_id = agent.agent_id
    # RB-8: the host's row is read; nothing below touches the session or the row.
    await release_session(ctx, "agent_vulnerabilities")
    from app.agents.wazuh.services.vulnerabilities import (
        collect_agent_vulnerabilities_new,
    )

    resp = await collect_agent_vulnerabilities_new(agent_id, severity)
    dump = resp.model_dump() if hasattr(resp, "model_dump") else dict(resp)
    vulns = (dump.get("vulnerabilities") if isinstance(dump, dict) else None) or []
    count = len(vulns) if isinstance(vulns, list) else 0
    kept = vulns[: _cap("agent_vulnerabilities")] if isinstance(vulns, list) else vulns
    return NodeResult(
        "",
        "",
        "ok" if count else "empty",
        summary=f"{count} {severity} vuln(s) on {hostname}",
        data={
            "hostname": hostname,
            "severity": severity,
            "count": count,
            "vulnerabilities": kept,
            **(truncation("vulnerabilities", len(kept), count) if isinstance(kept, list) else {}),
        },
    )


async def _run_agent_sca(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """A host's security-configuration-assessment (CIS) posture from Wazuh — read-only, as the analyst.

    Wraps ``collect_agent_sca`` (the same service the host SCA tab uses), re-applying the host's
    customer check. Surfaces each policy's pass/fail/score so an analyst can see, during triage,
    whether the alerting host is hardened or wide open.
    """
    hostname = str(inputs.get("hostname") or "").strip()
    if not hostname:
        return NodeResult("", "", "error", error="No host provided")
    result = await require_host(ctx, hostname)
    if isinstance(result, NodeResult):
        return result
    agent = result
    if not agent.agent_id:
        return NodeResult("", "", "empty", summary=f"{hostname} is not enrolled", data={"hostname": hostname})
    agent_id = agent.agent_id
    # RB-8: the host's row is read; nothing below touches the session or the row.
    await release_session(ctx, "agent_sca")
    from app.agents.wazuh.services.sca import collect_agent_sca

    resp = await collect_agent_sca(agent_id)
    dump = resp.model_dump() if hasattr(resp, "model_dump") else dict(resp)
    policies = (dump.get("sca") if isinstance(dump, dict) else None) or []
    count = len(policies) if isinstance(policies, list) else 0
    if not count:
        return NodeResult("", "", "empty", summary=f"No SCA results for {hostname}", data={"hostname": hostname})
    worst = min(policies, key=lambda p: p.get("score", 100) if isinstance(p, dict) else 100)
    worst_name = (worst.get("name") or worst.get("policy_id") or "policy") if isinstance(worst, dict) else "policy"
    worst_score = worst.get("score", 0) if isinstance(worst, dict) else 0
    worst_fail = worst.get("fail", 0) if isinstance(worst, dict) else 0
    kept = policies[: _cap("agent_sca")]
    return NodeResult(
        "",
        "",
        "ok",
        summary=f"{count} SCA policy(ies) on {hostname} · worst {worst_score}% ({worst_name}, {worst_fail} failed)",
        data={"hostname": hostname, "count": count, "policies": kept, **truncation("policies", len(kept), count)},
    )


async def _run_agent_packages(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """A host's installed software (Wazuh syscollector) — read-only, as the analyst.

    Wraps ``collect_agent_packages``, re-applying the host's customer check, with an optional name
    filter. During triage of a suspicious binary this answers "is that from a known package, and
    what version?" without leaving the builder.
    """
    hostname = str(inputs.get("hostname") or "").strip()
    search = str(inputs.get("search") or "").strip()
    if not hostname:
        return NodeResult("", "", "error", error="No host provided")
    result = await require_host(ctx, hostname)
    if isinstance(result, NodeResult):
        return result
    agent = result
    if not agent.agent_id:
        return NodeResult("", "", "empty", summary=f"{hostname} is not enrolled", data={"hostname": hostname})
    agent_id = agent.agent_id
    # RB-8: the host's row is read; nothing below touches the session or the row.
    await release_session(ctx, "agent_packages")
    from app.agents.wazuh.syscollector.services.packages import collect_agent_packages

    resp = await collect_agent_packages(agent_id, limit=500, search=search or None)
    dump = resp.model_dump() if hasattr(resp, "model_dump") else dict(resp)
    packages = (dump.get("packages") if isinstance(dump, dict) else None) or []
    count = len(packages) if isinstance(packages, list) else 0
    total = dump.get("total_affected_items", count) if isinstance(dump, dict) else count
    tail = f" matching '{search}'" if search else ""
    if not count:
        return NodeResult(
            "",
            "",
            "empty",
            summary=f"No installed software{tail} on {hostname}",
            data={"hostname": hostname, "search": search},
        )
    slim = [
        {"name": p.get("name"), "version": p.get("version"), "vendor": p.get("vendor")}
        for p in packages[: _cap("agent_packages")]
        if isinstance(p, dict)
    ]
    # Wazuh's count of every match (the service asks for at most 500), never fewer than the list it gave.
    counted = max(_whole(total) or 0, count)
    return NodeResult(
        "",
        "",
        "ok",
        summary=f"{total} installed package(s){tail} on {hostname}",
        data={"hostname": hostname, "search": search, "total": total, "packages": slim, **truncation("packages", len(slim), counted)},
    )


def _is_runs_own_case(ctx: NodeContext, case_out: Any) -> bool:
    """PB-12: whether a case is this run's own: opened by the run (``run_case_ids``), or linked to the run's alert. Pure."""
    d = case_out.model_dump() if hasattr(case_out, "model_dump") else (case_out if isinstance(case_out, dict) else {})
    if d.get("id") in ctx.run_case_ids:
        return True
    if ctx.alert_id is None:
        return False
    for linked in d.get("alerts") or []:
        linked_id = linked.get("id") if isinstance(linked, dict) else getattr(linked, "id", None)
        if linked_id == ctx.alert_id:
            return True
    return False


async def _run_host_cases(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """Prior SOC cases involving this host — "has it been in incidents before?".

    Wraps ``list_cases_by_asset_name`` **scoped to the host's own customer**. Asset names are not
    unique across tenants (two customers can each have a ``web-01``), so the scope is the resolved
    agent's customer, never a cross-tenant match — after re-applying the host's customer check.
    """
    hostname = str(inputs.get("hostname") or "").strip()
    if not hostname:
        return NodeResult("", "", "error", error="No host provided")
    result = await require_host(ctx, hostname)
    if isinstance(result, NodeResult):
        return result
    agent = result
    if not agent.customer_code:
        return NodeResult("", "", "empty", summary=f"{hostname} has no customer scope", data={"hostname": hostname})
    from app.incidents.services.db_operations import list_cases_by_asset_name

    cases = await list_cases_by_asset_name(hostname, ctx.session, customer_codes=[agent.customer_code])
    items = []
    for cs in (cases or [])[: _cap("host_cases")]:
        d = cs.model_dump() if hasattr(cs, "model_dump") else dict(cs)
        items.append(
            {
                "id": d.get("id"),
                "case": d.get("case_name"),
                "status": d.get("case_status"),
                "severity": d.get("severity"),
                "created": str(d.get("case_creation_time") or ""),
                "assigned_to": d.get("assigned_to"),
            },
        )
    count = len(cases or [])
    # PB-12: the cases neither this run's alert nor this run is linked to. The alert's own case (escalated before the
    # run, or opened by it) is never an "earlier" one, so a repeat-offender check reads ``other_count``.
    other_count = sum(1 for cs in (cases or []) if not _is_runs_own_case(ctx, cs))
    return NodeResult(
        "",
        "",
        "ok" if count else "empty",
        summary=f"{count} prior case(s) involving {hostname}",
        data={
            "hostname": hostname,
            "count": count,
            "other_count": other_count,
            "cases": items,
            **truncation("cases", len(items), count),
        },
    )


#: PB-12: a Collect block's ``parameters`` that parse to anything but a JSON object.
COLLECT_PARAMETERS_NOT_OBJECT = 'Parameters must be a JSON object, such as {"env": [{"key": "...", "value": "..."}]}'
#: PB-12: a CoPilot Action block's ``parameters`` that parse to anything but a JSON object.
ACTION_PARAMETERS_NOT_OBJECT = 'Parameters must be a JSON object of the action\'s parameters, such as {"ProcessName": "evil.exe"}'


def simulate_endpoints() -> bool:
    """Lab/demo switch: simulate Velociraptor endpoint actions (collect / command / quarantine)
    instead of calling the live server, so the whole flow is testable without a reachable
    Velociraptor. **Explicit and opt-in** (``PLAYBOOKS_SIMULATE_ENDPOINTS``); never auto-enabled, so a
    real outage can never silently fake a containment action. Simulated results are clearly labelled.
    """
    return os.environ.get("PLAYBOOKS_SIMULATE_ENDPOINTS", "").strip().lower() in ("1", "true", "yes", "on")


async def _enforce_host(ctx: NodeContext, hostname: str) -> None:
    """Re-apply the host-access guard even when simulating, so the tenant check is still exercised."""
    from app.middleware.customer_access import enforce_hostname_access

    await enforce_hostname_access(ctx.user, hostname, ctx.session)


def _demo_rows() -> List[Dict[str, Any]]:
    return [
        {"Name": "explorer.exe", "Pid": 4321, "Ppid": 1000, "User": "LAB\\Administrator"},
        {"Name": "svchost.exe", "Pid": 880, "Ppid": 640, "User": "NT AUTHORITY\\SYSTEM"},
        {"Name": "powershell.exe", "Pid": 6072, "Ppid": 4321, "User": "LAB\\Administrator"},
    ]


async def _literal_collect_parameters(
    ctx: NodeContext,
    artifact: str,
    parameters: Optional[Dict[str, Any]],
    resolved: Any,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """PB-12: the collect block's parameters for a literal start, and a refusal or ``None``
    (``collect_policy.literal_parameter_plan``). The artifact's defaults are read (from the host's org, as core reads
    them) only when a held caller sets a parameter outside the artifact's free ones to a value holding an escape; a read
    that fails, or a host with no org, gives no defaults, which refuses. When nothing is dropped the parameters are sent
    as they came."""
    from app.connectors.velociraptor.services.artifacts import (
        requested_artifact_parameters,
    )
    from app.connectors.velociraptor.services.collection_policy import is_response_role
    from app.playbooks.domain.collect_policy import literal_parameter_plan
    from app.playbooks.domain.collect_policy import needs_defaults

    requested = requested_artifact_parameters(parameters) if parameters else None
    if not requested:
        return parameters, None
    held = not is_response_role(ctx.user)
    if not needs_defaults(artifact, requested, held):
        return parameters, None
    defaults: Optional[Dict[str, Optional[str]]] = None
    org = getattr(resolved, "velociraptor_org", None)
    if org:
        try:
            from app.connectors.velociraptor.services.artifacts import (
                get_artifact_policy_definitions,
            )

            definitions = await get_artifact_policy_definitions(artifact, org)
            definition = next((d for d in definitions if isinstance(d, dict) and d.get("name") == artifact), None)
            if definition is not None:
                defaults = {
                    str(p.get("name")): p.get("default")
                    for p in (definition.get("parameters") or [])
                    if isinstance(p, dict) and p.get("name") is not None
                }
        except Exception as exc:  # fails closed: no defaults, so the escaped value is refused
            logger.warning(
                f"Response Builder block velociraptor_collect: the artifact's defaults were not read: {exception_chain_names(exc)}",
            )
            defaults = None
    kept, refusal = literal_parameter_plan(artifact, requested, held, defaults)
    if refusal:
        return None, refusal
    if len(kept) == len(requested):
        return parameters, None
    return ({"env": [{"key": k, "value": v} for k, v in kept.items()]} if kept else None), None


# PB-13: how a finished flow ended, read after core's own wait. Core's collect and command seams answer from the flow's
# rows only, so a flow Velociraptor ended in ERROR read as a success, and an artifact whose sources are all named
# (``Windows.Forensics.SAM``: ``/Parsed``, ``/CreateTimes``) read 0 rows, because its rows sit under ``Artifact/Source``.
VQL_FLOW_OUTCOME = "SELECT state AS State, artifacts_with_results AS Sources FROM flows(client_id=ClientId, flow_id=FlowId)"
# At most this many named sources are read for one collection (one plain query each, all at once).
MAX_NAMED_SOURCES = 8
VQL_SOURCE_ROWS = "SELECT * FROM source(client_id=ClientId, flow_id=FlowId, artifact=ArtifactName)"
# A Velociraptor client id, with the org suffix it carries outside the root org (``validation._CLIENT_ID_PATTERN``).
_CLIENT_ID = re.compile(r"C\.[0-9A-Fa-f]+(-[A-Za-z0-9._-]+)?")
_SOURCE_NAME_UNSAFE = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True)
class FlowOutcome:
    """A finished flow's state (``FINISHED``, ``ERROR`` …) and the result sets it wrote (``Artifact`` or
    ``Artifact/Source``)."""

    state: str
    sources: Tuple[str, ...]

    @property
    def errored(self) -> bool:
        return self.state == "ERROR"


async def read_flow_outcome(client_id: Optional[str], org_id: Optional[str], flow_id: Optional[str]) -> Optional[FlowOutcome]:
    """PB-13: the flow's state and result sets, or ``None`` when they cannot be read. Best effort and read only: ``None``
    leaves the block's answer exactly as core gave it. Values travel as query variables, never in the query text."""
    if not (isinstance(client_id, str) and _CLIENT_ID.fullmatch(client_id) and is_flow_id(flow_id)):
        return None
    try:
        from app.connectors.velociraptor.utils.universal import UniversalService

        service = await UniversalService.create("Velociraptor")
        answer = await service.execute_query_async(
            VQL_FLOW_OUTCOME,
            org_id=org_id or "root",
            env={"ClientId": client_id, "FlowId": flow_id},
        )
    except Exception as exc:
        logger.warning(f"Response Builder: the state of flow {flow_id} was not read: {exception_chain_names(exc)}")
        return None
    rows = answer.get("results") if isinstance(answer, dict) and answer.get("success") else None
    row = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else None
    if row is None:
        return None
    sources = row.get("Sources")
    names = tuple(s for s in sources if isinstance(s, str)) if isinstance(sources, list) else ()
    return FlowOutcome(state=str(row.get("State") or "").strip().upper(), sources=names)


def named_sources(artifact: str, outcome: Optional[FlowOutcome]) -> List[str]:
    """The ``Artifact/Source`` result sets this artifact's flow wrote, at most ``MAX_NAMED_SOURCES``. A source name may
    hold spaces (``All File Metadata``); one with a control character, or over 512 characters, is left out. Pure."""
    if outcome is None:
        return []
    prefix = artifact + "/"
    return [s for s in outcome.sources if s.startswith(prefix) and len(prefix) < len(s) <= 512 and not _SOURCE_NAME_UNSAFE.search(s)][
        :MAX_NAMED_SOURCES
    ]


@dataclass(frozen=True)
class SourceRows:
    """What ``read_named_source_rows`` read: every row (tagged ``_Source``), and the sources read and not read."""

    rows: List[Dict[str, Any]]
    read: List[str]
    unread: List[str]


async def read_named_source_rows(client_id: str, org_id: Optional[str], flow_id: str, sources: List[str]) -> SourceRows:
    """PB-13: the rows of each named source, read together (one query's time), each row tagged ``_Source`` with its
    source name. The name travels as a query variable, so a source whose name holds a space reads like any other. A
    source that cannot be read is listed in ``unread`` (logged); nothing here raises."""
    try:
        from app.connectors.velociraptor.utils.universal import UniversalService

        service = await UniversalService.create("Velociraptor")
    except Exception as exc:
        logger.warning(f"Response Builder: the sources of flow {flow_id} were not read: {exception_chain_names(exc)}")
        return SourceRows([], [], list(sources))

    async def one(source: str) -> Optional[List[Any]]:
        try:
            env = {"ClientId": client_id, "FlowId": flow_id, "ArtifactName": source}
            answer = await service.execute_query_async(VQL_SOURCE_ROWS, org_id=org_id or "root", env=env)
        except Exception as exc:
            logger.warning(f"Response Builder: a source of flow {flow_id} was not read: {exception_chain_names(exc)}")
            return None
        found = answer.get("results") if isinstance(answer, dict) and answer.get("success") else None
        return found if isinstance(found, list) else None

    answers = await asyncio.gather(*(one(source) for source in sources))
    out = SourceRows([], [], [])
    for source, found in zip(sources, answers):
        if found is None:
            out.unread.append(source)
            continue
        out.read.append(source)
        name = source.split("/", 1)[1]
        out.rows.extend({**row, "_Source": name} for row in found if isinstance(row, dict))
    return out


async def _run_velociraptor_collect(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """Collect a read-only Velociraptor artifact from a host — **as the signed-in analyst**.

    This is the exact ``/collect`` seam (``start_collection_as`` then ``finish_artifact_collection``,
    one body), so the analyst's own host-access check, the analyst collect allowlist
    (``ANALYST_ARTIFACTS``) and the audit event all apply. That seam exempts admins and responders from
    the allowlist, and this block runs inline with no approval, so it first refuses any artifact that
    changes an endpoint or its agent (``collect_policy.collect_refusal``), whoever launched it and in
    simulate mode too. ``start_collection_as`` resolves the host to its Velociraptor client itself, so
    the node only needs the hostname and the artifact name.

    PB-12: parameter values are sent exactly as written (``literal_values``); the manual /collect UI's backslash
    doubling does not apply. ``parameters`` must be a JSON object (anything else is an error, never dropped).
    """
    from app.playbooks.domain.collect_policy import collect_refusal

    hostname = str(inputs.get("hostname") or "").strip()
    artifact = str(inputs.get("artifact_name") or "").strip()
    params_raw = str(inputs.get("parameters") or "").strip()
    if not hostname:
        return NodeResult("", "", "error", error="No host selected to collect from")
    if not artifact:
        return NodeResult("", "", "error", error="No artifact selected")
    refusal = collect_refusal(artifact)
    if refusal:
        return NodeResult("", "", "error", error=refusal)

    parameters: Optional[Dict[str, Any]] = None
    if params_raw:
        try:
            parsed = json.loads(params_raw)
        except (ValueError, TypeError):
            return NodeResult("", "", "error", error="Parameters must be valid JSON")
        # PB-12: a list, a string or a number is an error, never dropped (the artifact would run with its defaults).
        if not isinstance(parsed, dict):
            return NodeResult("", "", "error", error=COLLECT_PARAMETERS_NOT_OBJECT)
        parameters = parsed

    if simulate_endpoints():
        await _enforce_host(ctx, hostname)  # the host-access guard still applies
        rows = _demo_rows()
        return NodeResult(
            "",
            "",
            "ok",
            summary=f"Collected {artifact} from {hostname} — {len(rows)} rows (SIMULATED)",
            data={"simulated": True, "artifact": artifact, "hostname": hostname, "results": rows},
        )

    # Pin the collection to the run's customer. This is the only read host node with no approval and no
    # change-target re-check, so without this a scoped run could collect from another tenant's uniquely
    # named host (``start_collection_as`` re-resolves the host across every customer for its own access
    # check). ``require_host`` refuses first (empty/ambiguous/access) when the host is not the run's.
    resolved = await require_host(ctx, hostname)
    if isinstance(resolved, NodeResult):
        return resolved

    from app.connectors.velociraptor.routes.artifacts import start_collection_as
    from app.connectors.velociraptor.schema.artifacts import CollectArtifactBody
    from app.connectors.velociraptor.services.artifacts import (
        finish_artifact_collection,
    )

    parameters, refusal = await _literal_collect_parameters(ctx, artifact, parameters, resolved)
    if refusal:
        return NodeResult("", "", "error", error=refusal)

    # One body object: start_collection_as stamps the resolved client id/org onto it, which
    # finish_artifact_collection then reads — exactly how the manual /collect route pairs them.
    body = CollectArtifactBody(hostname=hostname, artifact_name=artifact, parameters=parameters)
    # PB-12: the values go exactly as written in the block (``literal_values``): the manual /collect UI doubles a
    # backslash for core's VQL unescaping, the builder never did, so ``C:\Windows`` reached Velociraptor as ``C:Windows``.
    started = await start_collection_as(ctx.user, body, None, ctx.session, literal_values=True)
    resp = await finish_artifact_collection(body, started.flow_id, ctx.session)

    dump = resp.model_dump() if hasattr(resp, "model_dump") else dict(resp)
    rows = dump.get("results") or []
    row_count = len(rows) if isinstance(rows, list) else 0
    # PB-13: how the flow ended, and its named sources when the plain read found nothing. Best effort: without an
    # answer the block reads exactly as before.
    outcome = await read_flow_outcome(body.velociraptor_id, body.velociraptor_org, started.flow_id)
    sources = named_sources(artifact, outcome) if not row_count else []
    unread: List[str] = []
    if sources:
        got = await read_named_source_rows(body.velociraptor_id, body.velociraptor_org, started.flow_id, sources)
        rows, sources, unread = got.rows, got.read, got.unread
        row_count = len(rows)
    stored = bool(dump.get("file_info"))
    kept = rows[: _cap("velociraptor_collect")] if isinstance(rows, list) else rows
    errored = outcome is not None and outcome.errored
    summary = f"Collected {artifact} from {hostname} — {row_count} row(s)" + (", file stored" if stored else "")
    data = {
        "artifact": artifact,
        "hostname": hostname,
        "flow_id": started.flow_id,
        "results": kept,
        "file_stored": stored,
        **({"sources": [s.split("/", 1)[1] for s in sources]} if sources else {}),
        **({"sources_unread": [s.split("/", 1)[1] for s in unread]} if unread else {}),
        **({"flow_state": outcome.state} if outcome is not None and outcome.state else {}),
        **(truncation("results", len(kept), row_count) if isinstance(kept, list) else {}),
    }
    if errored and not row_count:
        # Nothing came back and Velociraptor says the flow failed: a failure, never "nothing found".
        return NodeResult("", "", "error", error=f"The {artifact} collection ended in ERROR on {hostname}", data=data)
    if unread and not row_count:
        # The flow wrote rows CoPilot could not read: a failure, never "nothing found".
        return NodeResult("", "", "error", error=f"{len(unread)} result set(s) of the {artifact} collection could not be read", data=data)
    if unread:
        summary += f" ({len(unread)} result set(s) could not be read: results may be partial)"
    if errored:
        # Rows came back: an artifact that could not read one file also ends in ERROR, so the rows are kept and flagged.
        summary += " (the flow ended in ERROR: results may be partial)"
    res = NodeResult("", "", "ok" if (row_count or stored) else "empty", summary=summary, data=data)
    res.full_lists = whole_list(rows, kept)
    return res


# --- logic: a safe, fixed-operator evaluator (never eval) -------------------------------------

DECISION_OPS = ["is_present", "is_empty", "equals", "not_equals", "contains", "not_contains", "greater_than", "less_than"]


#: A bound list or object reaches a block as compact JSON (``executor._scalar_str``), so an empty one arrives as ``[]``
#: or ``{}``: text, but nothing in it. Issue #1473: "is present" was true for an empty list (a Pslist that found no
#: process asked to quarantine it) and Format wrote ``[]`` in place of its empty-value text.
_EMPTY_JSON = frozenset({"[]", "{}"})


def is_empty_value(value: Any) -> bool:
    """Whether a bound value holds nothing: blank text, or an empty JSON list or object."""
    text = ("" if value is None else str(value)).strip()
    return not text or text in _EMPTY_JSON


def _evaluate(value: str, operator: str, compare: str) -> bool:
    v = (value or "").strip()
    c = (compare or "").strip()
    if operator == "is_present":
        return not is_empty_value(v)
    if operator == "is_empty":
        return is_empty_value(v)
    if operator == "equals":
        return v == c
    if operator == "not_equals":
        return v != c
    # A contains phrase is matched as written: its spaces are part of it (' nc ' is netcat, not 'rsync'; ' -s' a
    # switch, not any hyphen-s). Only an all-space phrase is read as empty, as before.
    phrase = compare if (compare or "").strip() else c
    if operator == "contains":
        return phrase.lower() in v.lower()
    if operator == "not_contains":
        return phrase.lower() not in v.lower()
    if operator in ("greater_than", "less_than"):
        try:
            fv, fc = float(v), float(c)
        except ValueError:
            return False
        return fv > fc if operator == "greater_than" else fv < fc
    return False


async def _run_decision(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    value = str(inputs.get("value") or "")
    operator = str(inputs.get("operator") or "is_present").strip()
    compare = str(inputs.get("compare") or "")
    if operator not in DECISION_OPS:
        return NodeResult("", "", "error", error=f"Unknown operator '{operator}'")
    result = _evaluate(value, operator, compare)
    # A false decision "blocks": nodes wired downstream of it are skipped (the branch is closed).
    return NodeResult(
        "",
        "",
        "ok" if result else "blocked",
        summary="✓ condition met" if result else "✗ condition not met — downstream skipped",
        data={"result": result, "value": value, "operator": operator, "compare": compare},
    )


# A vetted set of indicator extractors — no analyst-supplied regex (so no catastrophic backtracking).
# Each pattern is linear/bounded; the source text is capped before scanning. Pull the first match out
# of an upstream node's output (a command result, an event) to feed another node.
_EXTRACTORS = {
    "ipv4": r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b",
    # PB-1: the first IPv4 address outside ``INTERNAL_IPV4_NETWORKS`` (``is_external_ipv4``), the one a firewall block
    # may take; the pattern finds the candidates.
    "external_ipv4": r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b",
    "url": r"https?://[^\s\"'<>]+",
    # PB-12: the URLs the text holds (case-insensitive scheme); ``extract_value`` keeps the first whose host is a domain
    # name (``url_host_domain``), never an IP address, and answers that host.
    "url_domain": r"https?://[^\s\"'<>]+",
    "domain": r"\b(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}\b",
    "sha256": r"\b[a-fA-F0-9]{64}\b",
    "sha1": r"\b[a-fA-F0-9]{40}\b",
    "md5": r"\b[a-fA-F0-9]{32}\b",
    "email": r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b",
    "cve": r"\bCVE-\d{4}-\d{4,7}\b",
}
_EXTRACT_MAX = 100_000

#: PB-1: the IPv4 networks an "external" address is never in: "this network", private (RFC 1918), shared address space
#: (CGNAT), loopback, link-local, IETF protocol assignments, benchmarking, multicast, and reserved with the broadcast
#: address. An address in one of them is the customer's own or no one's, never an attacker's to block on a firewall. The
#: documentation ranges (TEST-NET) are not listed: no real traffic carries them.
INTERNAL_IPV4_NETWORKS = tuple(
    ipaddress.IPv4Network(n)
    for n in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "224.0.0.0/4",
        "240.0.0.0/4",
    )
)


def is_external_ipv4(text: Any) -> bool:
    """PB-1: whether ``text`` is an IPv4 address outside ``INTERNAL_IPV4_NETWORKS``. Pure."""
    try:
        address = ipaddress.IPv4Address(str(text).strip())
    except ValueError:
        return False
    return not any(address in network for network in INTERNAL_IPV4_NETWORKS)


#: PB-12: the longest host name DNS allows.
_HOST_NAME_MAX = 253
#: PB-12: names that only exist inside a network: a URL's host under one of them is the customer's own and is never
#: handed to VirusTotal. The customer portal's ``ioc_enrichment_sources.INTERNAL_TLDS`` (kept equal by a test) but for
#: ``example``: RFC 2606's documentation names, which no network uses for its hosts, so naming one tells a third party
#: nothing about the customer.
INTERNAL_HOST_TLDS: FrozenSet[str] = frozenset(
    {"local", "localdomain", "localhost", "internal", "intranet", "lan", "corp", "home", "private", "arpa", "test", "invalid"},
)
#: PB-12: a file name's last part that is no TLD (the portal's ``FILE_EXTENSIONS``, kept equal by a test): a URL typed
#: without a scheme that reads ``invoice.pdf`` is a file name, not a host.
FILE_NAME_EXTENSIONS: FrozenSet[str] = frozenset(
    {
        "exe",
        "dll",
        "sys",
        "scr",
        "msi",
        "bat",
        "cmd",
        "vbs",
        "vbe",
        "jse",
        "wsf",
        "hta",
        "lnk",
        "js",
        "jar",
        "pdf",
        "doc",
        "docx",
        "docm",
        "xls",
        "xlsx",
        "xlsm",
        "ppt",
        "pptx",
        "rtf",
        "txt",
        "csv",
        "log",
        "json",
        "xml",
        "tmp",
        "dat",
        "bin",
        "iso",
        "img",
        "rar",
        "gz",
        "tar",
        "tgz",
    },
)


def url_host_domain(url: Any) -> Optional[str]:
    """PB-12: the host of ``url`` when it is a public domain name, lowercased, IDNA-encoded, without its trailing dot;
    ``None`` for an IP address (any form: ``1.2.3.4``, ``[2001:db8::1]``, ``2130706433``, ``0x7f000001``), a host that
    isn't a plain domain name (percent-encoded, underscored, over 253 characters), a name under an internal TLD
    (``INTERNAL_HOST_TLDS``: ``fileserver.corp``, ``intranet.local``) and a URL that doesn't parse. A backslash is read
    as ``/``, as browsers do, so ``https://evil.com\\@good.example/`` names ``evil.com``. Pure."""
    text = str(url or "").replace("\\", "/")
    try:
        host = urlsplit(text).hostname
    except ValueError:
        return None
    host = (host or "")[:-1] if (host or "").endswith(".") else (host or "")
    if not host:
        return None
    try:
        ipaddress.ip_address(host)
        return None
    except ValueError:
        pass
    try:
        host = host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None
    if len(host) > _HOST_NAME_MAX or not re.fullmatch(_EXTRACTORS["domain"], host):
        return None
    if host.rsplit(".", 1)[-1] in INTERNAL_HOST_TLDS:
        return None
    return host


#: PB-12: what ends the host of a URL typed without a scheme (``evil.com/login.php``, ``evil.com?x``, ``evil.com#a``).
_HOST_END = re.compile(r"[/\\?#]")


def schemeless_url_domain(text: Any) -> Optional[str]:
    """PB-12: the domain a URL typed without a scheme names (``evil.com/login.php``): its first word read as
    ``http://`` + that word, with ``url_host_domain``'s rules (never an IP address, never an internal name). ``None``
    for text holding ``://`` (a URL with a scheme is read as one), a first word starting with ``/`` or a backslash (a
    path) and a host whose last part is a file extension (``invoice.pdf`` is a file name). Pure."""
    raw = str(text or "")
    if "://" in raw:
        return None
    words = raw.split()
    word = words[0] if words else ""
    if not word or word[0] in "/\\":
        return None
    host = _HOST_END.split(word, 1)[0].rstrip(".")
    if host.rsplit(".", 1)[-1].lower() in FILE_NAME_EXTENSIONS:
        return None
    return url_host_domain("http://" + word)


def extract_value(kind: str, text: str) -> Optional[str]:
    """What an Extract block of this ``kind`` takes from ``text``: the first match of its pattern, except for
    ``external_ipv4`` (the first address outside ``INTERNAL_IPV4_NETWORKS``) and ``url_domain`` (the host of the first URL
    whose host is a public domain name, ``url_host_domain``, else the host of a URL typed without a scheme,
    ``schemeless_url_domain``). ``None`` when nothing matches or the kind is unknown. Pure."""
    pattern = _EXTRACTORS.get(kind)
    if not pattern:
        return None
    if kind == "external_ipv4":
        return next((m.group(0) for m in re.finditer(pattern, text) if is_external_ipv4(m.group(0))), None)
    if kind == "url_domain":
        found = next((d for d in (url_host_domain(m.group(0)) for m in re.finditer(pattern, text, re.IGNORECASE)) if d), None)
        return found if found is not None else schemeless_url_domain(text)
    match = re.search(pattern, text)
    return match.group(0) if match else None


async def _run_extract(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    value = str(inputs.get("value") or "")[:_EXTRACT_MAX]
    kind = str(inputs.get("kind") or "").strip()
    if not _EXTRACTORS.get(kind):
        return NodeResult("", "", "error", error=f"Unknown extractor '{kind}'")
    found = extract_value(kind, value)
    if found is None:
        return NodeResult("", "", "empty", summary=f"No {kind} found", data={"kind": kind, "match": None})
    return NodeResult("", "", "ok", summary=f"{kind}: {found}", data={"kind": kind, "match": found})


#: How many value slots the format node exposes (the SOAR "parameters" of a Format block).
_FORMAT_SLOTS = 6
#: SH5: the Format block's modes. ``text`` fills placeholders anywhere in the text (as it always has); ``json`` reads the
#: template as JSON and fills placeholders only inside its string values, so a value can never add, close or override a
#: key (it is data in one string, whatever quotes or braces it holds).
FORMAT_MODES = ("text", "json")
#: A ``{{N}}`` (or ``{N}``) placeholder of a Format template, for N = 1..``_FORMAT_SLOTS``.
FORMAT_PLACEHOLDER = re.compile(r"\{\{([1-6])\}\}|\{([1-6])\}")
#: How deep a JSON-mode template may nest.
_FORMAT_JSON_DEPTH = 32


def format_placeholders(template: Any) -> List[int]:
    """The slot numbers a Format template uses, sorted, each once. Pure."""
    if not isinstance(template, str):
        return []
    return sorted({int(m.group(1) or m.group(2)) for m in FORMAT_PLACEHOLDER.finditer(template)})


def _format_fill(text: str, values: Dict[int, str]) -> str:
    return FORMAT_PLACEHOLDER.sub(lambda m: values.get(int(m.group(1) or m.group(2)), ""), text)


class _FormatJsonError(ValueError):
    pass


def _format_json_fill(value: Any, values: Dict[int, str], depth: int = 0) -> Any:
    if depth > _FORMAT_JSON_DEPTH:
        raise _FormatJsonError("The JSON template nests too deeply")
    if isinstance(value, str):
        return _format_fill(value, values)
    if isinstance(value, list):
        return [_format_json_fill(v, values, depth + 1) for v in value]
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for key, v in value.items():
            if FORMAT_PLACEHOLDER.search(key):
                raise _FormatJsonError("A JSON template may use {{N}} only inside string values, not in a key")
            out[key] = _format_json_fill(v, values, depth + 1)
        return out
    return value


def format_json_text(value: Any) -> str:
    """JSON text for ``value`` that never holds ``{{`` or ``}}`` outside a string (Shuffle reads those as template
    syntax): ``{ "a": { "b": 1 } }``. Strings and scalars as ``json.dumps`` writes them. Pure."""
    if isinstance(value, dict):
        if not value:
            return "{}"
        return "{ " + ", ".join(f"{json.dumps(str(k), ensure_ascii=False)}: {format_json_text(v)}" for k, v in value.items()) + " }"
    if isinstance(value, list):
        return "[" + ", ".join(format_json_text(v) for v in value) + "]"
    return json.dumps(value, ensure_ascii=False)


def format_json(template: str, values: Dict[int, str]) -> Tuple[Optional[str], Optional[str]]:
    """``(text, None)`` or ``(None, error)``: a JSON-mode Format. The template is parsed as JSON first (with its
    placeholders still in it), then each placeholder inside a string value is replaced by its value as plain text, and
    the object is written out again: a value's quotes, backslashes and braces are escaped as JSON, so it stays inside its
    one string. A placeholder outside a string makes the template invalid JSON; one in a key is refused. Pure."""
    try:
        parsed = json.loads(template)
    except (ValueError, RecursionError):
        return None, "The template is not valid JSON (Format mode JSON)"
    try:
        return format_json_text(_format_json_fill(parsed, values)), None
    except _FormatJsonError as exc:
        return None, str(exc)
    except RecursionError:
        return None, "The JSON template nests too deeply"


async def _run_format(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """Build a message from a template with ``{{1}}``…``{{N}}`` placeholders filled from upstream node
    outputs — the SOAR "Format" block. Bind each value slot to an upstream node's output (or an entity),
    then feed the formatted text to a comment / tag / IOC node. ``{N}`` (single brace) also works.

    SH5: ``mode`` ``json`` builds a JSON body (a Shuffle action's ``body``): placeholders are filled only inside the
    template's string values, each value escaped as JSON (``format_json``), so an alert's data can't change its shape.
    """
    template = str(inputs.get("template") or "")
    if not template:
        return NodeResult("", "", "error", error="No template")
    mode = str(inputs.get("mode") or "text").strip() or "text"
    if mode not in FORMAT_MODES:
        return NodeResult("", "", "error", error=f"Unknown mode '{mode}'")
    # PB-1: ``blank`` stands in for a value that is empty (a lookup that found nothing, or failed), so a sentence never
    # reads "scores it ." Unset, an empty value stays empty, as before.
    blank = inputs.get("blank")
    blank = "" if blank is None else str(blank)
    used = {}
    values: Dict[int, str] = {}
    for i in range(1, _FORMAT_SLOTS + 1):
        val = inputs.get(f"value{i}")
        val = "" if val is None else str(val)
        used[f"value{i}"] = val
        # An empty list or object counts as empty too (#1473): it takes the empty-value text, never a bare "[]".
        values[i] = blank if is_empty_value(val) else val
    if mode == "json":
        out, problem = format_json(template, values)
        if problem is not None:
            return NodeResult("", "", "error", error=problem)
    else:
        out = template
        for i in range(1, _FORMAT_SLOTS + 1):
            out = out.replace("{{" + str(i) + "}}", values[i]).replace("{" + str(i) + "}", values[i])
    # The whole text: the builder shows a summary in full (long ones behind "Show more"), never cut.
    return NodeResult("", "", "ok", summary=out, data={"text": out, "values": used})


def _item_field(item: Any, field: str) -> Any:
    """A dotted field within a list item (``item`` itself when ``field`` is blank or it's a scalar)."""
    if not field or not isinstance(item, dict):
        return item
    cur: Any = item
    for part in field.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return ""
    return cur


class ListPick(NamedTuple):
    """What a Filter or Merge block keeps of its inputs (``filter_items`` / ``merge_items``), before its list cap: every
    item kept, how many the source held, the block's error (its fixed text) or that the source was empty, and whether a
    Merge de-duplicated."""

    items: List[Any]
    total: int
    error: Optional[str] = None
    empty_source: bool = False
    dedup: bool = False


_NOT_A_LIST = "Source is not a list (bind it to an upstream node's list output)"


def filter_items(inputs: Dict[str, Any]) -> ListPick:
    """The items a Filter block keeps (``_run_filter``), uncapped. Pure: SB-7's launch check counts a literal list with
    it, so the count is exactly what the run iterates."""
    raw = inputs.get("source")
    field = str(inputs.get("field") or "").strip()
    operator = str(inputs.get("operator") or "is_present").strip()
    compare = str(inputs.get("compare") or "")
    if operator not in DECISION_OPS:
        return ListPick([], 0, error=f"Unknown operator '{operator}'")
    items: Any = raw
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return ListPick([], 0, empty_source=True)
        try:
            items = json.loads(s)
        except (ValueError, TypeError):
            return ListPick([], 0, error=_NOT_A_LIST)
    if not isinstance(items, list):
        return ListPick([], 0, error=_NOT_A_LIST)
    matched = []
    for item in items:
        val = _item_field(item, field)
        sval = json.dumps(val) if isinstance(val, (dict, list)) else ("" if val is None else str(val))
        if _evaluate(sval, operator, compare):
            matched.append(item)
    return ListPick(matched, len(items))


async def _run_filter(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """Keep only the items of an upstream list that match a field/operator/value — the SOAR Filter
    block. ``source`` binds (NodeRef) to an upstream list output; the engine JSON-encodes that list,
    so ``source`` arrives as a JSON string (a real list is also accepted). Outputs ``{items, count}``.
    """
    pick = filter_items(inputs)
    if pick.error is not None:
        return NodeResult("", "", "error", error=pick.error)
    if pick.empty_source:
        return NodeResult("", "", "empty", summary="Empty list", data={"items": [], "count": 0})
    matched = pick.items
    kept = matched[: _cap("filter")]
    summary = f"{len(matched)} of {pick.total} item(s) matched"
    data: Dict[str, Any] = {"items": kept, "count": len(matched), **truncation("items", len(kept), len(matched))}
    cut = getattr(ctx, "source_cut", None)  # a launch check calls the runner with no context
    if cut is not None:
        # #1473: the list reached this block cut and its whole is gone (a resumed run): say so, never a bare "0 matched"
        # that reads as "none in the results" (an LSASS alert was commented "0 accesses to lsass.exe" from 100 of 10,490).
        searched, total = cut
        summary += f" (searched only the first {searched} of {total}: the count may be too low)"
        data["source_truncated"] = {"searched": searched, "total": total}
    res = NodeResult("", "", "ok" if matched else "empty", summary=summary, data=data)
    if len(matched) > len(kept):
        # #1473: a Filter reading this one searches every match, not the first 200 (Filter -> Filter chains: "4624" then
        # "Kerberos" then "type 3" missed a forged logon past the 200th 4624 on a busy server).
        res.full_lists = {"items": matched[:FULL_LIST_MAX]}
    return res


_MERGE_SOURCES = 4


def merge_items(inputs: Dict[str, Any]) -> ListPick:
    """The items a Merge block keeps (``_run_merge``), uncapped. Pure: SB-7's launch check counts a literal list with
    it, so the count is exactly what the run iterates."""
    merged: List[Any] = []
    for i in range(1, _MERGE_SOURCES + 1):
        raw = inputs.get(f"source{i}")
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        items = raw
        if isinstance(raw, str):
            try:
                items = json.loads(raw.strip())
            except (ValueError, TypeError):
                return ListPick([], 0, error=f"source{i} is not a list (bind it to an upstream node's list output)")
        if not isinstance(items, list):
            return ListPick([], 0, error=f"source{i} is not a list (bind it to an upstream node's list output)")
        merged.extend(items)
    dedup = str(inputs.get("dedup") or "off").strip().lower() in ("on", "true", "yes", "1")
    if dedup:
        seen: set = set()
        out: List[Any] = []
        for item in merged:
            key = json.dumps(item, sort_keys=True) if isinstance(item, (dict, list)) else repr(item)
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
        merged = out
    return ListPick(merged, len(merged), dedup=dedup)


async def _run_merge(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """Concatenate several upstream lists into one — the SOAR "merge" utility. Each ``sourceN`` binds
    (NodeRef) to an upstream list output; the engine JSON-encodes that list, so a source arrives as a
    JSON string (a real list is also accepted). ``dedup`` (on/off) drops exact-duplicate items by their
    JSON identity. Outputs ``{items, count}`` (capped at 200), to feed a for-each or another block."""
    pick = merge_items(inputs)
    if pick.error is not None:
        return NodeResult("", "", "error", error=pick.error)
    merged = pick.items
    kept = merged[: _cap("merge")]
    res = NodeResult(
        "",
        "",
        "ok" if merged else "empty",
        summary=f"Merged {len(merged)} item(s)" + (" (deduped)" if pick.dedup else ""),
        data={"items": kept, "count": len(merged), **truncation("items", len(kept), len(merged))},
    )
    if len(merged) > len(kept):
        # #1473: a Filter reading this Merge searches every merged item, not the first 200.
        res.full_lists = {"items": merged[:FULL_LIST_MAX]}
    return res


async def _run_join(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """A Join block — a merge point where branches reconverge. It performs no action; its value is the
    reconvergence itself. The executor runs it when *at least one* incoming branch reached it (OR-merge),
    so a Decision's true/false paths can rejoin and a shared downstream runs exactly once. RB-1: only once every
    incoming branch has settled (a branch still awaiting an approval or an answer holds it)."""
    return NodeResult("", "", "ok", summary="Branches joined")


async def _run_subplaybook(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """A sub-playbook block runs a saved playbook as one node. It is *inlined* into the run at launch
    (``services.expand.expand_graph`` replaces it with the referenced playbook's own nodes), so by the
    time the engine runs there is no ``subplaybook`` node left. If one is ever executed directly — an
    un-expanded graph fed straight to ``run_playbook`` — that is a bug, so it errors rather than no-ops."""
    return NodeResult("", "", "error", error="Sub-playbook was not expanded before running")


def prompt_options(raw: str) -> List[str]:
    """Parse a Prompt block's comma-separated options into a de-duplicated list (default Yes/No)."""
    seen: set = set()
    out: List[str] = []
    for opt in (raw or "").split(","):
        o = opt.strip()
        if o and o.lower() not in seen:
            seen.add(o.lower())
            out.append(o)
    return out or ["Yes", "No"]


async def _run_prompt(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """A Prompt block is answered interactively by the analyst — the engine records it
    ``awaiting_prompt`` and never calls this inline. (Defined because every node needs a ``run``.)"""
    return NodeResult("", "", "error", error="A Prompt block is answered by the analyst, not executed")


# --- action: write back to CoPilot through the incident route handlers (as the analyst) --------
# Calling the *route* handlers (not the bare services) keeps the audit trail, SLA clocks and
# notifications the manual UI fires. Every one acts on the alert the run was launched from.


async def _run_alert_comment(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    raw = str(inputs.get("body") or "")
    if ctx.alert_id is None:
        return NodeResult("", "", "error", error="Launch from an alert to comment on it")
    # Alert comments are customer-visible: secrets are always redacted, and a body bound to untrusted
    # (fetched/endpoint) data is escaped so it renders literally (roadmap §1.5).
    clean = sanitize_comment_body(raw, untrusted=_body_untrusted(ctx))
    if not clean.text.strip():
        return NodeResult("", "", "error", error="No comment text")
    refusal = await _comment_scope_refusal(ctx, "alert", ctx.alert_id)
    if refusal:
        return NodeResult("", "", "error", error=refusal)
    from app.incidents.routes.db_operations import create_comment_endpoint
    from app.incidents.schema.db_operations import CommentCreate
    from app.playbooks.services.question_guard import keep_customer_questions_open

    payload = CommentCreate(alert_id=ctx.alert_id, comment=clean.text, user_name=ctx.user.username)
    # A playbook comment doesn't answer the customer's open "Ask the SOC" questions on this alert.
    async with keep_customer_questions_open(ctx.session, "alert", ctx.alert_id, ctx.user.username):
        await create_comment_endpoint(payload, ctx.user, ctx.session)
    return NodeResult(
        "",
        "",
        "ok",
        summary=f"Commented on alert #{ctx.alert_id}{_redaction_note(clean.redactions)}",
        data={
            "alert_id": ctx.alert_id,
            "comment": clean.text,
            "redactions": clean.redactions,
            "escaped": clean.escaped,
            "truncated": clean.truncated,
        },
    )


async def _run_alert_status(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    status = str(inputs.get("status") or "").strip().upper()
    if ctx.alert_id is None:
        return NodeResult("", "", "error", error="Launch from an alert to change its status")
    from app.incidents.routes.db_operations import update_alert_status_endpoint
    from app.incidents.schema.db_operations import AlertStatus
    from app.incidents.schema.db_operations import UpdateAlertStatus

    try:
        st = AlertStatus(status)
    except ValueError:
        return NodeResult("", "", "error", error=f"Unknown status '{status}'")
    await update_alert_status_endpoint(UpdateAlertStatus(alert_id=ctx.alert_id, status=st), ctx.user, ctx.session)
    return NodeResult("", "", "ok", summary=f"Alert #{ctx.alert_id} → {st.value}", data={"alert_id": ctx.alert_id, "status": st.value})


async def _run_alert_tag(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    raw = str(inputs.get("tag") or "")
    if ctx.alert_id is None:
        return NodeResult("", "", "error", error="Launch from an alert to tag it")
    # Tags are shared across the whole deployment (incident_management_alerttag has no customer), so a
    # secret-looking tag is refused rather than posted as a "token=[REDACTED]" tag every tenant would see.
    # The pick list (services.pickers) offers only tags this normalisation keeps unchanged.
    tag, refusal = normalize_tag(raw)
    if refusal:
        return NodeResult("", "", "error", error=refusal)
    from app.incidents.routes.db_operations import create_alert_tag_endpoint
    from app.incidents.schema.db_operations import AlertTagCreate

    await create_alert_tag_endpoint(AlertTagCreate(alert_id=ctx.alert_id, tag=tag), ctx.user, ctx.session)
    return NodeResult("", "", "ok", summary=f"Tagged alert #{ctx.alert_id} '{tag}'", data={"alert_id": ctx.alert_id, "tag": tag})


async def _run_case_from_alert(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    if ctx.alert_id is None:
        return NodeResult("", "", "error", error="Launch from an alert to open a case from it")
    from app.incidents.routes.db_operations import create_case_from_alert_endpoint
    from app.incidents.schema.db_operations import CaseCreateFromAlert

    resp = await create_case_from_alert_endpoint(CaseCreateFromAlert(alert_id=ctx.alert_id), None, ctx.user, ctx.session)
    d = dump(resp)
    # On failure the handler returns a CaseResponse(case=None, success=False): surface its safe message, not a null case.
    if d.get("success") is False:
        return _response_failure(d, upstream_label("case_from_alert"), alert_id=ctx.alert_id)
    link = d.get("case_alert_link")
    case_id = link.get("case_id") if isinstance(link, dict) else None
    return NodeResult(
        "",
        "",
        "ok",
        summary=f"Opened a case from alert #{ctx.alert_id}",
        data={"alert_id": ctx.alert_id, "case_id": case_id},
    )


#: A case id input that is not a number. The bound value is never echoed: it may be a whole upstream output.
CASE_ID_NOT_A_NUMBER = "The case id must be a whole number; check what this input is bound to"

# --- R16: write-tier limits (what a run may write to) -------------------------------------------------------------
#: The write-backs that act only on the alert the run was launched from (``ctx.alert_id``). None of them declares an
#: alert input, so a bound alert id never reaches them: R07's validator refuses one at launch as ``unknown_input``.
ALERT_WRITE_TYPES = frozenset({"alert_comment", "alert_status", "alert_tag", "alert_assign", "alert_add_ioc", "case_from_alert"})
#: The write-backs that take a bound case id: gated by ``case_write_refusal`` (only the run's own alert's cases).
#: A future "link alert to case" block must NOT join this set (its case is not linked yet by definition): it needs
#: a rule of its own.
CASE_WRITE_TYPES = frozenset({"case_comment", "case_status"})
#: Every write-tier block (they run inline, without approval). The engine counts them against its per-run budget.
WRITE_NODE_TYPES = ALERT_WRITE_TYPES | CASE_WRITE_TYPES
#: The blocks whose ``case_id`` output names a case this run opened (``NodeContext.run_case_ids``).
CASE_CREATING_TYPES = frozenset({"case_from_alert"})
#: Fixed refusal for a case write outside the run's own alert's cases. The same text for an unlinked case, another
#: tenant's case and a case that doesn't exist, so a run can't probe either; the case id is never echoed.
CASE_WRITE_REFUSED = "This run may only write to its own alert and the cases linked to it"


async def case_linked_to_alert(session: AsyncSession, case_id: int, alert_id: int) -> bool:
    """Whether ``incident_management_casealertlink`` links this case to this alert (a read, nothing else)."""
    from app.incidents.services.case_tasks import is_alert_linked_to_case

    return await is_alert_linked_to_case(case_id, alert_id, session)


async def case_write_refusal(ctx: "NodeContext", case_id: int) -> Optional[str]:
    """Why a case write can't land on ``case_id`` from this run, or ``None`` when it can (R16).

    Allowed: a case this run opened itself, or one linked to the run's alert. A run with no alert has no cases of
    its own, so it can write to none. A failed read raises, and the engine turns that into a fixed error (fail closed)."""
    if case_id in ctx.run_case_ids:
        return None
    if ctx.alert_id is None:
        return CASE_WRITE_REFUSED
    if await case_linked_to_alert(ctx.session, case_id, ctx.alert_id):
        return None
    return CASE_WRITE_REFUSED


async def _run_case_comment(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """Add a comment to a case (posted as you), through the `/case/comment` route handler so the case's
    customer check applies. Bind ``case_id`` to the "Create case from alert" node's output (path
    ``case_id``) to document the case a playbook just opened, or type a case id."""
    case_raw = str(inputs.get("case_id") or "").strip()
    if not case_raw:
        return NodeResult("", "", "error", error="No case id (bind the 'Create case from alert' output, or type one)")
    # Same rule as the alert comment: always redact, escape a body bound to untrusted data (§1.5).
    clean = sanitize_comment_body(str(inputs.get("body") or ""), untrusted=_body_untrusted(ctx))
    if not clean.text.strip():
        return NodeResult("", "", "error", error="No comment text")
    try:
        case_id = int(case_raw)
    except (TypeError, ValueError):
        return NodeResult("", "", "error", error=CASE_ID_NOT_A_NUMBER)
    # R16: only a case linked to this run's alert, or one this run opened (checked before any case read).
    refusal = await case_write_refusal(ctx, case_id)
    if refusal:
        return NodeResult("", "", "error", error=refusal)
    # The case id is typed or bound, so it may name another customer's case: refuse that (customer-visible).
    refusal = await _comment_scope_refusal(ctx, "case", case_id)
    if refusal:
        return NodeResult("", "", "error", error=refusal)
    from app.incidents.routes.db_operations import create_case_comment_endpoint
    from app.incidents.schema.db_operations import CaseCommentCreate
    from app.playbooks.services.question_guard import keep_customer_questions_open

    payload = CaseCommentCreate(case_id=case_id, comment=clean.text, user_name=ctx.user.username)
    async with keep_customer_questions_open(ctx.session, "case", case_id, ctx.user.username):
        await create_case_comment_endpoint(payload, ctx.user, ctx.session)
    return NodeResult(
        "",
        "",
        "ok",
        summary=f"Commented on case #{case_id}{_redaction_note(clean.redactions)}",
        data={
            "case_id": case_id,
            "comment": clean.text,
            "redactions": clean.redactions,
            "escaped": clean.escaped,
            "truncated": clean.truncated,
        },
    )


async def _run_case_status(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """Change a case's status, through the `/case/status` route handler (case customer check applies).

    Does **not** force-close: if closing is blocked by incomplete mandatory tasks the case stays open
    and the node reports that, rather than overriding the SOC's close gate. Bind ``case_id`` to the
    "Create case from alert" node's output, or type a case id.
    """
    case_raw = str(inputs.get("case_id") or "").strip()
    status = str(inputs.get("status") or "").strip().upper()
    if not case_raw:
        return NodeResult("", "", "error", error="No case id (bind the 'Create case from alert' output, or type one)")
    try:
        case_id = int(case_raw)
    except (TypeError, ValueError):
        return NodeResult("", "", "error", error=CASE_ID_NOT_A_NUMBER)
    from app.incidents.routes.db_operations import update_case_status_endpoint
    from app.incidents.schema.db_operations import AlertStatus
    from app.incidents.schema.db_operations import UpdateCaseStatus

    try:
        st = AlertStatus(status)
    except ValueError:
        return NodeResult("", "", "error", error=f"Unknown status '{status}'")
    # R16: only a case linked to this run's alert, or one this run opened.
    refusal = await case_write_refusal(ctx, case_id)
    if refusal:
        return NodeResult("", "", "error", error=refusal)
    resp = await update_case_status_endpoint(UpdateCaseStatus(case_id=case_id, status=st), False, ctx.user, ctx.session)
    dump = resp.model_dump() if hasattr(resp, "model_dump") else {}
    # Closing a case with incomplete mandatory tasks returns a soft warning and does NOT change the status.
    if dump.get("requires_confirmation") is True:
        pending = len(dump.get("incomplete_mandatory_tasks") or [])
        return NodeResult(
            "",
            "",
            "empty",
            summary=f"Case #{case_id} not closed — {pending} mandatory task(s) incomplete",
            data={"case_id": case_id, "status": st.value, "requires_confirmation": True, "message": dump.get("message")},
        )
    return NodeResult("", "", "ok", summary=f"Case #{case_id} → {st.value}", data={"case_id": case_id, "status": st.value})


#: Fixed refusal: the assignee is not one of the SOC users who can see the alert's customer (never echoed).
ASSIGNEE_REFUSED = "Refused: the assignee is not a SOC user who can see this alert's customer"


async def assignable_usernames(session: AsyncSession, customer_code: str) -> FrozenSet[str]:
    """The usernames ``services.pickers.assignable_users`` gives for ``customer_code`` (exact case): the one
    rule for the assignee pick list and for what Assign alert accepts."""
    from app.playbooks.services.pickers import assignable_users

    return frozenset(username for username, _role in await assignable_users(session, customer_code))


# Not sanitized: the assignee must be one of the usernames the pick list offers (exact case), not free text.
async def _run_alert_assign(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """Assign the launched alert to an analyst (blank = the analyst running the playbook).

    The assignee, typed, bound or blank, must be a SOC user who can see the alert's customer (the assignee
    pick list's rule, ``assignable_usernames``): never a portal user, a scheduler, a disabled account or an
    analyst of another customer. Then calls the `/alert/assigned-to` route handler as the analyst, so the
    host/tenant access check, the SLA acknowledgement and the assignment notification all fire exactly as
    they do from the alert page.
    """
    if ctx.alert_id is None:
        return NodeResult("", "", "error", error="Launch from an alert to assign it")
    assignee = str(inputs.get("assigned_to") or "").strip() or ctx.user.username
    # The alert's own customer, read as the analyst (their tag access applies; a missing alert raises).
    customer = await comment_target_customer(ctx.session, ctx.user, "alert", ctx.alert_id)
    if not customer or assignee not in await assignable_usernames(ctx.session, customer):
        return NodeResult("", "", "error", error=ASSIGNEE_REFUSED)
    from app.incidents.routes.db_operations import update_assigned_to_endpoint
    from app.incidents.schema.db_operations import AssignedToAlert

    await update_assigned_to_endpoint(AssignedToAlert(alert_id=ctx.alert_id, assigned_to=assignee), ctx.user, ctx.session)
    return NodeResult(
        "",
        "",
        "ok",
        summary=f"Assigned alert #{ctx.alert_id} to {assignee}",
        data={"alert_id": ctx.alert_id, "assigned_to": assignee},
    )


async def _run_alert_details(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """Read the launched alert's own fields — so a Decision can branch on them.

    Returns the access-checked alert's scalar fields (severity resolved the way the SLA engine
    resolves it, status, source, assignee, asset/IOC counts). Bind a Decision's ``value`` to this
    node's output (e.g. path ``severity``) to gate a branch on the alert itself.
    """
    if ctx.alert_id is None:
        return NodeResult("", "", "error", error="Launch from an alert to read its details")
    from app.incidents.services.alert_severity import normalize_severity
    from app.incidents.services.alert_severity import severity_of
    from app.incidents.services.db_operations import get_alert_by_id
    from app.middleware.customer_access import customer_access_handler

    alert = await get_alert_by_id(ctx.alert_id, ctx.session, user=ctx.user)
    if not await customer_access_handler.check_customer_access(ctx.user, alert.customer_code, ctx.session):
        return NodeResult("", "", "error", error="You do not have access to this alert's customer")
    severity = severity_of(alert)
    data = {
        "alert_id": alert.id,
        "alert_name": alert.alert_name,
        "severity": severity,
        # False when the source gave no (recognised) severity and ``severity`` is the deployment's default.
        "severity_known": normalize_severity(getattr(alert, "severity", None)) is not None,
        "source": alert.source,
        "status": alert.status,
        "customer_code": alert.customer_code,
        "created": alert.alert_creation_time.isoformat() if hasattr(alert.alert_creation_time, "isoformat") else alert.alert_creation_time,
        "assigned_to": getattr(alert, "assigned_to", None),
        "assets": len(alert.assets or []),
        "iocs": len(alert.iocs or []),
        # The counts stay (a Decision branches on them); the lists let a Merge/for-each read the entities themselves.
        # Both are capped (R46's list-cap convention) so a pathological alert can't persist an unbounded list into the
        # run row. The single ``outputs.truncation`` note describes one cut list, not two, so these two carry no note and
        # the full count stays in ``assets``/``iocs`` above; an alert's own entity count is the practical bound anyway.
        "ioc_list": [
            {"value": getattr(i, "value", None), "type": getattr(getattr(i, "type", None), "value", getattr(i, "type", None))}
            for i in (alert.iocs or [])[:ALERT_DETAILS_LIST_CAP]
        ],
        "asset_list": [
            {"asset_name": getattr(a, "asset_name", None), "agent_id": getattr(a, "agent_id", None)}
            for a in (alert.assets or [])[:ALERT_DETAILS_LIST_CAP]
        ],
    }
    return NodeResult("", "", "ok", summary=f"{alert.alert_name} · {severity} · {alert.status} · {alert.source}", data=data)


async def _run_alert_comments(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """Read the launched alert's comments — so a Decision or Format can act on what analysts already
    noted. Returns the newest comments (author, text, time) and a count, capped at 50; access-checked
    like reading the alert itself."""
    if ctx.alert_id is None:
        return NodeResult("", "", "error", error="Launch from an alert to read its comments")
    from app.incidents.services.db_operations import get_alert_by_id
    from app.middleware.customer_access import customer_access_handler

    alert = await get_alert_by_id(ctx.alert_id, ctx.session, user=ctx.user)
    if not await customer_access_handler.check_customer_access(ctx.user, alert.customer_code, ctx.session):
        return NodeResult("", "", "error", error="You do not have access to this alert's customer")
    rows = sorted(alert.comments or [], key=lambda c: (getattr(c, "id", 0) or 0), reverse=True)  # newest first
    comments = [
        {
            "user_name": c.user_name,
            "comment": c.comment,
            "created_at": _comment_time(c),
        }
        for c in rows[: _cap("alert_comments")]
    ]
    return NodeResult(
        "",
        "",
        "ok" if comments else "empty",
        summary=f"{len(rows)} comment(s)" + (f" · latest by {comments[0]['user_name']}" if comments else ""),
        data={"count": len(rows), "comments": comments, **truncation("comments", len(comments), len(rows))},
    )


# Not sanitized on purpose: an IOC value is evidence and must stay byte-exact (the route validates its type).
async def _run_alert_add_ioc(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """Record a discovered indicator on the launched alert, through the `/alert/ioc` route handler
    (its alert-access check applies). Bind ``ioc_value`` to an upstream node's output (e.g. the
    'Extract indicator' node) to add an indicator a playbook found during enrichment."""
    if ctx.alert_id is None:
        return NodeResult("", "", "error", error="Launch from an alert to add an IOC to it")
    value = str(inputs.get("ioc_value") or "").strip()
    ioc_type = str(inputs.get("ioc_type") or "").strip().upper()
    if not value:
        return NodeResult("", "", "error", error="No IOC value")
    from app.incidents.routes.db_operations import create_alert_ioc_endpoint
    from app.incidents.schema.db_operations import AlertIoCCreate
    from app.incidents.schema.db_operations import AlertIocValue

    try:
        it = AlertIocValue(ioc_type)
    except ValueError:
        return NodeResult("", "", "error", error=f"Unknown IOC type '{ioc_type}' (IP / DOMAIN / HASH / URL)")
    await create_alert_ioc_endpoint(
        AlertIoCCreate(alert_id=ctx.alert_id, ioc_value=value, ioc_type=it, ioc_description="Added by a playbook"),
        ctx.user,
        ctx.session,
    )
    return NodeResult(
        "",
        "",
        "ok",
        summary=f"Added {it.value} IOC {value} to alert #{ctx.alert_id}",
        data={"alert_id": ctx.alert_id, "ioc_value": value, "ioc_type": it.value},
    )


# --- response: change actions on an endpoint (executed only after approval) --------------------
# These never run inline — the engine records them awaiting approval and an approver (admin/responder)
# runs them. Each still re-applies its route's host-access check, so the approver can only act on a
# host they own.


def _response_failure(dump: Any, label: Optional[str], **keep: Any) -> NodeResult:
    """A response route answered ``success: false``. Pure. Its message is kept when it is a fixed, safe text
    (CoPilot's own "Failed to invoke action on all 1 agent(s)"), else read as the class it describes; an empty one is
    "<App> answered with an error". Only ``keep`` stays in the data: the route's per-agent rows carry exception texts
    (gRPC targets, URLs). No summary: the run-summary comment is customer-visible, and reads its fixed "failed" line."""
    message = dump.get("message") if isinstance(dump, dict) else None
    if isinstance(message, str) and message.strip():
        text = failure_for_text(message, label)
    else:
        text = node_failure("upstream_error", label)
    return NodeResult("", "", "error", summary="", data=dict(keep), error=text)


async def _run_velociraptor_quarantine(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    hostname = str(inputs.get("hostname") or "").strip()
    action = str(inputs.get("action") or "quarantine").strip()
    if not hostname:
        return NodeResult("", "", "error", error="No host to quarantine")
    from app.connectors.velociraptor.routes.artifacts import quarantine
    from app.connectors.velociraptor.schema.artifacts import ActionEnum
    from app.connectors.velociraptor.schema.artifacts import QuarantineArtifactsEnum
    from app.connectors.velociraptor.schema.artifacts import QuarantineBody

    try:
        act = ActionEnum(action)
    except ValueError:
        return NodeResult("", "", "error", error=f"Unknown action '{action}'")

    if simulate_endpoints():
        await _enforce_host(ctx, hostname)
        verb = "Released" if act is ActionEnum.remove_quarantine else "Quarantined"
        return NodeResult(
            "",
            "",
            "ok",
            summary=f"{verb} {hostname} (SIMULATED)",
            data={"simulated": True, "hostname": hostname, "action": act.value},
        )

    resolved = await require_host(ctx, hostname)
    if isinstance(resolved, NodeResult):
        return resolved
    os_name = (resolved.os or "").lower()
    if "windows" in os_name:
        artifact = QuarantineArtifactsEnum.windows_quarantine
    elif any(k in os_name for k in ("linux", "debian", "ubuntu", "centos", "red hat")):
        artifact = QuarantineArtifactsEnum.linux_quarantine
    else:
        return NodeResult("", "", "error", error=f"No quarantine artifact for this host's OS ({os_name or 'unknown'})")

    body = QuarantineBody(hostname=hostname, action=act, artifact_name=artifact)
    from app.connectors.velociraptor.services.artifacts import FAIL_ON_FLOW_ERROR

    # PB-13: a flow Velociraptor ended in ERROR is a failure here (core raises, so the route never marks the host
    # quarantined); the engine then reads the block as unknown, may have run. Opt-in, reset after the call: every other
    # caller of the route keeps core's answer.
    token = FAIL_ON_FLOW_ERROR.set(True)
    try:
        resp = await quarantine(body, None, ctx.user, ctx.session)
    except Exception as exc:
        detail = str(getattr(exc, "detail", "") or "")
        if "ended in ERROR on the endpoint" not in detail:
            raise
        # Read as unknown here, by name, so the engine's text classes (which read the whole detail, hostname included)
        # can never make it a plain failure: the flow was sent, so it may have run.
        flow = next(iter(re.findall(r"F\.[A-Za-z0-9]{1,64}", detail)), None)
        logger.warning(f"Response Builder block velociraptor_quarantine: the flow ended in ERROR on {hostname}")
        return NodeResult(
            "",
            "",
            "error",
            error=unconfirmed_text(upstream_label("velociraptor_quarantine"), flow),
            data={"hostname": hostname, "action": act.value, "flow_state": "ERROR", "may_have_run": True},
        )
    finally:
        FAIL_ON_FLOW_ERROR.reset(token)
    dump = resp.model_dump() if hasattr(resp, "model_dump") else {}
    verb = "Released" if act is ActionEnum.remove_quarantine else "Quarantined"
    if not dump.get("success", True):
        return _response_failure(dump, upstream_label("velociraptor_quarantine"), hostname=hostname, action=act.value)
    return NodeResult(
        "",
        "",
        "ok",
        summary=f"{verb} {hostname}",
        data={"hostname": hostname, "action": act.value, "result": dump.get("results")},
    )


async def _run_velociraptor_command(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    hostname = str(inputs.get("hostname") or "").strip()
    shell = str(inputs.get("shell") or "").strip()
    command = str(inputs.get("command") or "").strip()
    if not hostname:
        return NodeResult("", "", "error", error="No host to run the command on")
    if not command:
        return NodeResult("", "", "error", error="No command given")
    from app.connectors.velociraptor.routes.artifacts import start_command_as
    from app.connectors.velociraptor.schema.artifacts import CommandArtifactsEnum
    from app.connectors.velociraptor.schema.artifacts import RunCommandBody
    from app.connectors.velociraptor.services.artifacts import finish_remote_command

    try:
        art = CommandArtifactsEnum(shell)
    except ValueError:
        return NodeResult("", "", "error", error=f"Unknown shell '{shell}'")

    if simulate_endpoints():
        await _enforce_host(ctx, hostname)
        return NodeResult(
            "",
            "",
            "ok",
            summary=f"Ran a {art.value} command on {hostname} (SIMULATED)",
            data={
                "simulated": True,
                "hostname": hostname,
                "shell": art.value,
                "command": command,
                "output": "simulated — the command was not run on a live endpoint",
            },
        )

    body = RunCommandBody(hostname=hostname, command=command, artifact_name=art)
    try:
        # PB-12: the command goes exactly as stored and shown on the approval card (``literal_values``), as Talon's approved
        # commands do (``talon_action_execution``): the manual route's VQL unescaping would run ``C:\Users`` as ``C:Users``.
        started = await start_command_as(ctx.user, body, None, ctx.session, literal_values=True)
    except Exception as exc:  # nothing reached the endpoint: its class (or CoPilot's refusal) reads as it is
        raise ActionNotStarted() from exc
    try:
        resp = await finish_remote_command(body, started.flow_id)
    except Exception as exc:
        # The flow started: the command may have run. Say so, and name the flow to check, never "could not be reached".
        logger.warning(
            f"Response Builder block velociraptor_command: the flow started but its result was not confirmed: "
            f"{exception_chain_names(exc)} at {failure_location(exc)}",
        )
        return NodeResult(
            "",
            "",
            "error",
            error=unconfirmed_text(upstream_label("velociraptor_command"), started.flow_id),
            # CF-7: the outcome is unknown (never a failure), so neither the block's normal nor its failure path runs.
            data={
                "hostname": hostname,
                "shell": art.value,
                "flow_id": started.flow_id if is_flow_id(started.flow_id) else None,
                "may_have_run": True,
            },
        )
    dump = resp.model_dump() if hasattr(resp, "model_dump") else {}
    rows = dump.get("results") or []
    rows = rows if isinstance(rows, list) else []
    kept = rows[: _cap("velociraptor_command")]
    # PB-13: how Velociraptor ended the flow. Best effort: without an answer the block reads exactly as before.
    outcome = await read_flow_outcome(body.velociraptor_id, body.velociraptor_org, started.flow_id)
    data = {
        "hostname": hostname,
        "shell": art.value,
        "flow_id": started.flow_id,
        "results": kept,
        **({"flow_state": outcome.state} if outcome is not None and outcome.state else {}),
        **truncation("results", len(kept), len(rows)),
    }
    if outcome is not None and outcome.errored and not rows:
        # The command started and Velociraptor ended its flow in ERROR with no output: it may have run in part, so the
        # outcome is unknown (CF-7), never a success.
        return NodeResult(
            "",
            "",
            "error",
            error=f"The {art.value} command's flow ended in ERROR on {hostname} with no output; it may have run in part",
            data={**data, "may_have_run": True},
        )
    summary = f"Ran a {art.value} command on {hostname}"
    if outcome is not None and outcome.errored:
        summary += " (the flow ended in ERROR: the output may be partial)"
    res = NodeResult("", "", "ok", summary=summary, data=data)
    res.full_lists = whole_list(rows, kept)
    return res


async def _copilot_action_target(ctx: NodeContext, hostname: str) -> Union[str, NodeResult]:
    """The one host a CoPilot Action may run on, as the name to send, or a ``NodeResult`` saying why not.

    ``invoke_action`` takes host *names* and runs on every agents row with that name, in every customer, while
    its access check reads only the first row's customer. So the host is resolved through ``require_host``
    (scoped to the run's customer, access checked) and the action runs only when that name matches exactly one
    agents row anywhere: a same-named host in another customer, or a second enrolment of it, would be acted on
    too. The refusal names no other customer."""
    resolved = await require_host(ctx, hostname)
    if isinstance(resolved, NodeResult):
        return resolved
    from sqlalchemy import func
    from sqlalchemy import select as _select

    from app.db.universal_models import Agents

    name = (resolved.hostname or hostname).strip()
    rows = (await ctx.session.execute(_select(Agents.id).where(func.lower(Agents.hostname) == name.lower()).limit(2))).all()
    if len(rows) != 1:
        return NodeResult(
            "",
            "",
            "error",
            error=(
                f"'{name}' matches more than one enrolled host. A CoPilot Action runs on every host with that name, "
                f"so it can't run here; resolve the duplicate in the agents inventory"
            ),
            data={"hostname": name},
        )
    return name


def vql_escaped_parameters(parameters: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """PB-12: a CoPilot Action's parameters as ``invoke_action`` must receive them for the action to run with exactly
    the values the approver read. Core turns each value into text (``str``) and then applies VQL's backslash escapes to
    it (``build_parameter_env`` without ``literal``: ``\\n`` would become a newline, a trailing backslash would be
    dropped), so each value is sent as its text with every backslash doubled, which that unescaping turns back into the
    text exactly. The keys are unchanged (the action's schema check reads them). Pure."""
    if parameters is None:
        return None
    return {key: str(value).replace("\\", "\\\\") for key, value in parameters.items()}


async def _run_copilot_action(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    """Invoke a CoPilot Action (a vetted remediation/response script) on a host — **as the analyst**.

    This is the exact ``/copilot_action/invoke`` seam (``invoke_action``), so the per-host access
    check (``enforce_hostname_access``), the parameter validation against the action's own schema, the
    ``ScriptURL`` injection and the audit event all apply. The action the builder offers comes from the
    SOCFortress CoPilot Action inventory; nothing arbitrary can be run. A change action — the engine
    records it awaiting approval, and an approver (admin/responder) runs it, which is who reaches here.

    ``parameters`` is a flat JSON object of the action's own parameters (``{"ProcessName": "evil.exe"}``);
    the invoke route adds ``ScriptURL`` and validates the set before anything executes.
    """
    hostname = str(inputs.get("hostname") or "").strip()
    action = str(inputs.get("action_name") or "").strip()
    params_raw = str(inputs.get("parameters") or "").strip()
    if not hostname:
        return NodeResult("", "", "error", error="No host selected to run the action on")
    if not action:
        return NodeResult("", "", "error", error="No CoPilot Action selected")

    parameters: Optional[Dict[str, Any]] = None
    if params_raw:
        try:
            parsed = json.loads(params_raw)
        except (ValueError, TypeError):
            return NodeResult("", "", "error", error="Parameters must be valid JSON")
        # PB-12: a list, a string or a number is an error, never dropped (the action would be invoked with none).
        if not isinstance(parsed, dict):
            return NodeResult("", "", "error", error=ACTION_PARAMETERS_NOT_OBJECT)
        parameters = parsed

    if simulate_endpoints():
        await _enforce_host(ctx, hostname)  # the host-access guard still applies
        return NodeResult(
            "",
            "",
            "ok",
            summary=f"Invoked CoPilot Action '{action}' on {hostname} (SIMULATED)",
            data={
                "simulated": True,
                "action": action,
                "hostname": hostname,
                "parameters": parameters,
                "output": "simulated — the action was not run on a live endpoint",
            },
        )

    from app.connectors.velociraptor.schema.artifacts import InvokeCopilotActionBody
    from app.integrations.copilot_action.routes.copilot_action import invoke_action

    # Only ever the one resolved host: the invoke route would act on every agents row of the name.
    target = await _copilot_action_target(ctx, hostname)
    if isinstance(target, NodeResult):
        return target
    hostname = target
    body = InvokeCopilotActionBody(copilot_action_name=action, agent_names=[hostname], parameters=vql_escaped_parameters(parameters))
    # request=None: the invoke route only uses it for the audit event, which tolerates a null request.
    resp = await invoke_action(body, None, ctx.user, ctx.session)
    dump = resp.model_dump() if hasattr(resp, "model_dump") else {}
    if not bool(dump.get("success", True)):
        # PB-12 (CF-7): ``invoke_action`` swallows every per-agent exception, a flow wait that timed out after the flow
        # started included, so a ``success: false`` does not say the action did not run: its outcome is unknown, neither
        # the block's normal nor its failure path runs, and the approver is never steered into a second action. The
        # responses carry the route's own failure texts (an exception's, with the server's address): dropped (R46).
        return NodeResult(
            "",
            "",
            "error",
            summary="",
            error=unconfirmed_text(upstream_label("copilot_action")),
            data={"action": action, "hostname": hostname, "may_have_run": True},
        )
    return NodeResult(
        "",
        "",
        "ok",
        summary=dump.get("message") or f"Invoked '{action}' on {hostname}",
        data={"action": action, "hostname": hostname, "responses": dump.get("responses")},
    )


_register(
    NodeType(
        type="virustotal_ioc",
        label="VirusTotal reputation",
        category="enrichment",
        description="Look up an IP address, domain, or file hash in VirusTotal.",
        icon="carbon:scan-alt",
        run=_run_virustotal,
        taint="untrusted",
        egress="indicator",
        egress_to=("VirusTotal",),
        output_fields=["ioc", "reputation", "as_owner", "country", "last_analysis_stats.malicious", "last_analysis_stats.suspicious"],
        inputs=[
            NodeInput(
                "ioc",
                "IOC (IP / domain / hash)",
                "entity",
                help="A URL is not supported by VirusTotal — use OpenCTI or event search for URLs.",
            ),
        ],
    ),
)
_register(
    NodeType(
        type="opencti_ioc",
        label="OpenCTI lookup",
        category="enrichment",
        description="Look up an observable (IP, domain, URL, hash) in OpenCTI.",
        icon="carbon:security",
        run=_run_opencti,
        taint="untrusted",
        egress="indicator",
        egress_to=("OpenCTI",),
        output_fields=["score", "indicators_count", "reports_count"],
        inputs=[NodeInput("ioc", "Observable value", "entity")],
    ),
)
_register(
    NodeType(
        type="event_search",
        label="Event search",
        category="enrichment",
        description="Run a Lucene query against a customer's event source, over a window of up to 30 days.",
        icon="carbon:search",
        run=_run_event_search,
        timeout_seconds=EVENT_SEARCH_TIMEOUT_SECONDS,
        taint="untrusted",
        output_fields=["total", "timerange", "truncated"],
        inputs=[
            NodeInput("source_name", "Event source", "literal", placeholder="e.g. Wazuh"),
            NodeInput("query", "Lucene query", "literal", placeholder='agent_name:"host01"'),
            NodeInput(
                "timerange",
                "Time range",
                "select",
                options=EVENT_SEARCH_RANGES,
                required=False,
                help="How far back to search (default 24h).",
            ),
            NodeInput(
                "phrase",
                "Exact value",
                "entity",
                required=False,
                help=(
                    "Optional: a value searched as one exact phrase and ANDed with the query (a user, a host, an IP). Its "
                    "quotes, backslashes and wildcards are only text, so the value can't change the query."
                ),
            ),
        ],
    ),
)
_register(
    NodeType(
        type="epss_cve",
        label="EPSS score",
        category="enrichment",
        description="Exploit-probability (EPSS) score for a CVE.",
        icon="carbon:meter",
        run=_run_epss,
        taint="untrusted",
        egress="indicator",
        egress_to=("FIRST.org (EPSS)",),
        output_fields=["cve", "epss"],
        inputs=[NodeInput("cve", "CVE", "entity", entity_type="cve")],
    ),
)
_register(
    NodeType(
        type="socfortress_intel",
        label="SOCFortress Threat Intel",
        category="enrichment",
        description="Look up an IP, domain, hash or URL in SOCFortress Threat Intel.",
        icon="carbon:security",
        run=_run_socfortress_intel,
        taint="untrusted",
        egress="indicator",
        egress_to=("SOCFortress",),
        output_fields=["data"],
        inputs=[NodeInput("ioc", "IOC", "entity")],
    ),
)
_register(
    NodeType(
        type="agent_info",
        label="Host details",
        category="enrichment",
        description="Look up an enrolled host's details — OS, IP, versions, last seen, quarantine status.",
        icon="carbon:bare-metal-server",
        run=_run_agent_info,
        taint="untrusted",
        output_fields=["hostname", "ip_address", "os", "customer_code", "agent_id", "velociraptor_id", "quarantined", "critical_asset"],
        inputs=[NodeInput("hostname", "Host", "entity", entity_type="host")],
    ),
)
_register(
    NodeType(
        type="agent_vulnerabilities",
        label="Host vulnerabilities",
        category="enrichment",
        description="List a host's vulnerabilities from Wazuh at a chosen severity.",
        icon="carbon:debug",
        run=_run_agent_vulns,
        taint="untrusted",
        output_fields=["count", "severity", "truncated"],
        inputs=[
            NodeInput("hostname", "Host", "entity", entity_type="host"),
            NodeInput("severity", "Severity", "select", options=["Critical", "High", "Medium", "Low", "All"]),
        ],
    ),
)
_register(
    NodeType(
        type="agent_sca",
        label="Host SCA posture",
        category="enrichment",
        description="Security-configuration-assessment (CIS) scores for an enrolled host from Wazuh — how hardened it is.",
        icon="carbon:rule",
        run=_run_agent_sca,
        taint="untrusted",
        output_fields=["count", "truncated"],
        inputs=[NodeInput("hostname", "Host", "entity", entity_type="host")],
    ),
)
_register(
    NodeType(
        type="agent_packages",
        label="Host installed software",
        category="enrichment",
        description="List the software installed on an enrolled host (Wazuh syscollector), optionally filtered by name.",
        icon="carbon:box",
        run=_run_agent_packages,
        taint="untrusted",
        output_fields=["total", "truncated"],
        inputs=[
            NodeInput("hostname", "Host", "entity", entity_type="host"),
            NodeInput("search", "Filter by name (optional)", "literal", required=False, placeholder="e.g. openssl"),
        ],
    ),
)
_register(
    NodeType(
        type="alert_details",
        label="Alert details",
        category="enrichment",
        description="Read the launched alert's own fields (severity, source, status, assignee, counts) — branch on them with a Decision.",
        icon="carbon:information",
        run=_run_alert_details,
        taint="untrusted",
        output_fields=[
            "alert_id",
            "severity",
            "severity_known",
            "source",
            "status",
            "alert_name",
            "assigned_to",
            "customer_code",
            "assets",
            "iocs",
            "ioc_list",
            "asset_list",
        ],
        inputs=[],
    ),
)
_register(
    NodeType(
        type="alert_comments",
        label="Read alert comments",
        category="enrichment",
        description="Read the launched alert's analyst comments (author, text, time) — branch a Decision on them, or fold prior notes into a Format.",
        icon="carbon:notebook",
        run=_run_alert_comments,
        taint="untrusted",
        output_fields=["count", "comments", "truncated"],
        inputs=[],
    ),
)
_register(
    NodeType(
        type="host_cases",
        label="Host case history",
        category="enrichment",
        description="Prior SOC cases involving this host (scoped to its customer) — has it been in incidents before?",
        icon="carbon:folder-details",
        run=_run_host_cases,
        taint="untrusted",
        output_fields=["count", "other_count", "truncated"],
        inputs=[NodeInput("hostname", "Host", "entity", entity_type="host")],
    ),
)
_register(
    NodeType(
        type="velociraptor_collect",
        label="Velociraptor: collect artifact",
        category="endpoint",
        description="Collect a read-only forensic artifact from a host (runs as you, through the analyst collect allowlist).",
        icon="carbon:data-collection",
        run=_run_velociraptor_collect,
        taint="untrusted",
        output_fields=["flow_id", "file_stored", "truncated"],
        # Collect is admin/analyst exactly like the manual /collect route; the analyst allowlist is the gate.
        required_scopes=["admin", "analyst"],
        inputs=[
            NodeInput("hostname", "Host", "entity", entity_type="host"),
            # Options are the analyst-collectable catalogue, loaded by the builder from /velociraptor/artifacts.
            NodeInput("artifact_name", "Artifact", "select", help="Pick a read-only artifact to collect."),
            NodeInput("parameters", "Parameters (advanced)", "literal", required=False, placeholder='{"env":[{"key":"…","value":"…"}]}'),
        ],
    ),
)
_register(
    NodeType(
        type="decision",
        label="Decision",
        category="logic",
        risk="read",
        description="Evaluate a condition on a value — a safe fixed-operator comparison, never code.",
        icon="carbon:branch",
        run=_run_decision,
        taint="propagate",
        # ``result`` is the computed boolean, never the echoed input, so a NodeRef reading it is trusted; ``value``
        # echoes the input, so it is not (and ``compare`` is a separate, non-trusted path that may be a NodeRef).
        trusted_paths=("result",),
        output_fields=["result"],
        inputs=[
            NodeInput("value", "Value", "entity", help="Bind a field, an upstream node's output, or type a value."),
            NodeInput("operator", "Condition", "select", options=DECISION_OPS),
            NodeInput("compare", "Compare to", "literal", required=False, placeholder="value to compare (when the condition needs one)"),
        ],
    ),
)
_register(
    NodeType(
        type="extract",
        label="Extract indicator",
        category="logic",
        risk="read",
        description="Pull the first IP, URL, domain, hash, email or CVE out of an upstream node's output — then feed it to another node.",
        icon="carbon:string-text",
        run=_run_extract,
        taint="propagate",
        output_fields=["match", "kind"],
        inputs=[
            NodeInput("value", "Source", "entity", help="Bind an upstream node's output (or a field) to extract from."),
            NodeInput("kind", "Extract", "select", options=list(_EXTRACTORS.keys())),
        ],
    ),
)
_register(
    NodeType(
        type="format",
        label="Format text",
        category="logic",
        risk="read",
        description="Build a message from a template with {{1}}…{{6}} placeholders filled from upstream node outputs — then feed it to a comment, tag or IOC node.",
        icon="carbon:string-integer",
        run=_run_format,
        taint="propagate",
        output_fields=["text"],
        inputs=[
            NodeInput("template", "Template", "literal", placeholder="VirusTotal: {{1}} · SOCFortress: {{2}}"),
            NodeInput(
                "mode",
                "Mode",
                "select",
                required=False,
                options=list(FORMAT_MODES),
                help="JSON: the template is JSON and each value goes inside its string as text, never changing its keys.",
            ),
            *[
                NodeInput(
                    f"value{i}",
                    f"{{{{{i}}}}}",
                    "entity",
                    required=False,
                    help="Bind an upstream node's output, or an entity." if i == 1 else None,
                )
                for i in range(1, _FORMAT_SLOTS + 1)
            ],
            NodeInput(
                "blank",
                "Empty value text",
                "literal",
                required=False,
                placeholder="e.g. not available",
                help="Optional: written in place of a value that is empty (a lookup that found nothing or failed).",
            ),
        ],
    ),
)
_register(
    NodeType(
        type="filter",
        label="Filter list",
        category="logic",
        risk="read",
        description="Keep only the items of an upstream list (events, packages, cases…) that match a field/operator/value — outputs the subset + count.",
        icon="carbon:filter",
        run=_run_filter,
        taint="propagate",
        output_fields=["count", "items", "truncated"],
        inputs=[
            NodeInput("source", "List source", "entity", help="Bind an upstream node's list output (e.g. Event search → events)."),
            NodeInput("field", "Item field", "literal", required=False, placeholder="field in each item (blank = the item itself)"),
            NodeInput("operator", "Keep where", "select", options=DECISION_OPS),
            NodeInput("compare", "Compare to", "literal", required=False, placeholder="value"),
        ],
    ),
)
_register(
    NodeType(
        type="prompt",
        label="Prompt analyst",
        category="prompt",
        risk="prompt",
        description="Pause and ask the analyst a question with options; the chosen answer routes downstream (bind a Decision to its answer).",
        icon="carbon:help",
        run=_run_prompt,
        taint="propagate",
        # ``answer`` is the analyst's choice among the prompt's offered options (R07 keeps ``options`` literal-or-entity
        # — never a NodeRef — so the option set is trusted), so reading it is trusted; ``question`` echoes its
        # (possibly bound) input, so it is not.
        trusted_paths=("answer",),
        output_fields=["answer"],
        inputs=[
            NodeInput("question", "Question", "literal", placeholder="Proceed with containment?"),
            NodeInput("options", "Options (comma-separated)", "literal", required=False, placeholder="Yes, No"),
        ],
    ),
)
_register(
    NodeType(
        type="alert_comment",
        label="Comment on alert",
        category="action",
        risk="write",
        description=(
            "Add a comment to the alert this run was launched from (posted as you). Visible to the customer in their "
            "portal; secret-looking values are redacted and fetched text is escaped. At most "
            "10 comments per run; open customer questions on the alert stay open."
        ),
        icon="carbon:chat",
        run=_run_alert_comment,
        taint="propagate",
        output_fields=["comment"],
        inputs=[
            NodeInput(
                "body",
                "Comment",
                "entity",
                help="Type a note, or bind an upstream node's output to record its finding (any value is written as text).",
            ),
        ],
    ),
)
_register(
    NodeType(
        type="alert_status",
        label="Set alert status",
        category="action",
        risk="write",
        description="Change the status of the alert this run was launched from.",
        icon="carbon:flag",
        run=_run_alert_status,
        taint="propagate",
        output_fields=["status"],
        inputs=[NodeInput("status", "Status", "select", options=["OPEN", "IN_PROGRESS", "CLOSED"])],
    ),
)
_register(
    NodeType(
        type="alert_tag",
        label="Tag alert",
        category="action",
        risk="write",
        description="Add a tag to the alert this run was launched from.",
        icon="carbon:tag",
        run=_run_alert_tag,
        taint="propagate",
        output_fields=["tag"],
        inputs=[NodeInput("tag", "Tag", "literal", placeholder="e.g. triaged")],
    ),
)
_register(
    NodeType(
        type="case_from_alert",
        label="Create case from alert",
        category="action",
        risk="write",
        description="Escalate the alert this run was launched from into a case.",
        icon="carbon:folder-add",
        run=_run_case_from_alert,
        taint="propagate",
        output_fields=["case_id"],
        inputs=[],
    ),
)
_register(
    NodeType(
        type="alert_assign",
        label="Assign alert",
        category="action",
        risk="write",
        description="Assign the alert this run was launched from to an analyst (blank = you). Acknowledges the SLA.",
        icon="carbon:user-follow",
        run=_run_alert_assign,
        taint="propagate",
        output_fields=["assigned_to"],
        inputs=[NodeInput("assigned_to", "Assign to", "literal", required=False, placeholder="username (blank = you)")],
    ),
)
_register(
    NodeType(
        type="case_comment",
        label="Comment on case",
        category="action",
        risk="write",
        description=(
            "Add a comment to a case — bind the 'Create case from alert' output (path case_id) to document the case it opened. "
            "Visible to the customer in their portal; secret-looking values are redacted and fetched text is escaped. "
            "Only a case linked to this run's alert, or one this run opened; at most 10 comments per run; "
            "open customer questions stay open."
        ),
        icon="carbon:chat",
        run=_run_case_comment,
        taint="propagate",
        output_fields=["comment"],
        inputs=[
            NodeInput("case_id", "Case", "entity", help="Bind the 'Create case from alert' output (path case_id), or type a case id."),
            NodeInput(
                "body",
                "Comment",
                "entity",
                help="Type a note, or bind an upstream node's output to record its finding (any value is written as text).",
            ),
        ],
    ),
)
_register(
    NodeType(
        type="case_status",
        label="Set case status",
        category="action",
        risk="write",
        description=(
            "Change a case's status — bind the 'Create case from alert' output (path case_id), or type a case id. "
            "Only a case linked to this run's alert, or one this run opened. Won't force-close over incomplete mandatory tasks."
        ),
        icon="carbon:flag",
        run=_run_case_status,
        taint="propagate",
        output_fields=["status"],
        inputs=[
            NodeInput("case_id", "Case", "entity", help="Bind the 'Create case from alert' output (path case_id), or type a case id."),
            NodeInput("status", "Status", "select", options=["OPEN", "IN_PROGRESS", "CLOSED"]),
        ],
    ),
)
_register(
    NodeType(
        type="alert_add_ioc",
        label="Add IOC to alert",
        category="action",
        risk="write",
        description="Record a discovered indicator on the alert — bind an upstream node's output (e.g. Extract indicator) as the value.",
        icon="carbon:fingerprint-recognition",
        run=_run_alert_add_ioc,
        taint="propagate",
        output_fields=["ioc_value", "ioc_type"],
        inputs=[
            NodeInput("ioc_value", "IOC value", "entity", help="Bind an upstream node's output (e.g. Extract indicator), or type a value."),
            NodeInput("ioc_type", "IOC type", "select", options=["IP", "DOMAIN", "HASH", "URL"]),
        ],
    ),
)
_register(
    NodeType(
        type="velociraptor_quarantine",
        label="Quarantine host",
        category="response",
        risk="change",
        description="Isolate a host from the network via Velociraptor (or release it). Needs approval.",
        icon="carbon:security",
        run=_run_velociraptor_quarantine,
        taint="untrusted",
        output_fields=["action"],
        required_scopes=["admin", "responder"],
        inputs=[
            NodeInput("hostname", "Host", "entity", entity_type="host"),
            NodeInput("action", "Action", "select", options=["quarantine", "remove_quarantine"]),
        ],
    ),
)
_register(
    NodeType(
        type="velociraptor_command",
        label="Run command on host",
        category="response",
        risk="change",
        description="Run a shell command on a host via Velociraptor. Needs approval.",
        icon="carbon:terminal",
        run=_run_velociraptor_command,
        taint="untrusted",
        output_fields=["flow_id", "truncated"],
        required_scopes=["admin", "responder"],
        inputs=[
            NodeInput("hostname", "Host", "entity", entity_type="host"),
            NodeInput("shell", "Shell", "select", options=["Windows.System.PowerShell", "Windows.System.CmdShell", "Linux.Sys.BashShell"]),
            NodeInput("command", "Command", "literal", placeholder="the command to run"),
        ],
    ),
)
_register(
    NodeType(
        type="copilot_action",
        label="CoPilot Action (remediation)",
        category="response",
        risk="change",
        description="Run a vetted CoPilot Action on a host — kill a process, block an IP, isolate, collect triage. Needs approval.",
        icon="carbon:play-filled-alt",
        run=_run_copilot_action,
        taint="untrusted",
        output_fields=["action"],
        required_scopes=["admin", "responder"],
        inputs=[
            NodeInput("hostname", "Host", "entity", entity_type="host"),
            # Options are the SOCFortress CoPilot Action inventory, loaded by the builder from /copilot-actions.
            NodeInput("action_name", "CoPilot Action", "select", help="Pick a remediation/response action from the catalogue."),
            NodeInput("parameters", "Parameters (advanced)", "literal", required=False, placeholder='{"ProcessName":"…"}'),
        ],
    ),
)
_register(
    NodeType(
        type="join",
        label="Join (merge branches)",
        category="logic",
        description=(
            "A merge point, so a Decision's branches can reconverge into one shared downstream that runs exactly once. "
            "It waits until every incoming branch has settled (a branch waiting for an approval or an answer holds it), "
            "then runs if at least one branch reached it, even when a change action on another branch was denied."
        ),
        icon="carbon:join-inner",
        run=_run_join,
        # No inputs and no output data, so its taint is moot; declared ``propagate`` so every block self-documents.
        taint="propagate",
        output_fields=[],
        inputs=[],
    ),
)
_register(
    NodeType(
        type="merge",
        label="Merge lists",
        category="logic",
        description="Combine several upstream lists into one (optionally de-duplicated) — then Filter or for-each over the result.",
        icon="carbon:collapse-all",
        run=_run_merge,
        taint="propagate",
        output_fields=["items", "count", "truncated"],
        inputs=[
            NodeInput("source1", "List 1", "entity", help="Bind an upstream node's list output."),
            NodeInput("source2", "List 2", "entity", required=False, help="Another upstream list (optional)."),
            NodeInput("source3", "List 3", "entity", required=False),
            NodeInput("source4", "List 4", "entity", required=False),
            NodeInput("dedup", "De-duplicate", "select", required=False, options=["off", "on"], help="Drop exact-duplicate items."),
        ],
    ),
)
_register(
    NodeType(
        type="subplaybook",
        label="Run sub-playbook",
        category="logic",
        description="Run a saved playbook as one block — its nodes are inlined into this run at launch, sharing this run's entities. Pick a saved playbook or a starter template.",
        icon="carbon:flow",
        run=_run_subplaybook,
        # ``expand_graph`` inlines this before the engine computes taint, re-pointing a reference to it at the
        # sub-graph's last block (often a fetching one): the one every other block leads to, by link or reference.
        # A reference to a sub-playbook that can end in several blocks is refused (RB-35). Its provenance is unknown
        # until launch, so the builder must treat its output as untrusted.
        taint="untrusted",
        output_fields=[],
        inputs=[
            NodeInput(
                "playbook",
                "Playbook",
                "literal",
                placeholder="a saved playbook, or template:<slug>",
                help="The saved playbook (or starter template) to run here. Its blocks run inline on this run's entities; wire flow edges in/out as usual.",
            ),
        ],
    ),
)


# --- Shuffle (SH1): an app action of the run's customer's Shuffle org, or one of its workflows ----------------------
# One static type per risk (read / write / change), so the approval gate, the write budget, the change cap and restart
# recovery apply exactly as to every other block of that risk. The risk is Shuffle's own hint for the action (or the
# riskiest of a workflow's actions), recomputed from Shuffle at launch and again when the block runs: a block whose
# type is weaker than Shuffle's current hint is refused (``services.shuffle_catalogue`` / ``services.shuffle_blocks``).
# Per-value bindings: any ``arg.<input>`` input (``domain.validate`` accepts them on these types only).
_SHUFFLE_CATEGORY = {"read": "enrichment", "write": "action", "change": "response"}
_SHUFFLE_LABEL = {"read": "read-only", "write": "write", "change": "destructive"}


def _shuffle_action_runner(risk: str) -> Callable[[NodeContext, Dict[str, Any]], Awaitable[NodeResult]]:
    async def run(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
        from app.playbooks.services.shuffle_blocks import run_action

        return await run_action(ctx, inputs, risk)

    run.__name__ = f"_run_shuffle_action_{risk}"
    return run


def _shuffle_workflow_runner(risk: str) -> Callable[[NodeContext, Dict[str, Any]], Awaitable[NodeResult]]:
    async def run(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
        from app.playbooks.services.shuffle_blocks import run_workflow

        return await run_workflow(ctx, inputs, risk)

    run.__name__ = f"_run_shuffle_workflow_{risk}"
    return run


for _risk in SHUFFLE_RISKS:
    _register(
        NodeType(
            type=SHUFFLE_BLOCK_TYPE[("action", _risk)],
            label=f"Shuffle action ({_SHUFFLE_LABEL[_risk]})",
            category=_SHUFFLE_CATEGORY[_risk],
            risk=_risk,
            description=(
                f"Run one action of a Shuffle app in this customer's Shuffle organization, with its saved credential. For actions "
                f"Shuffle marks {'read-only' if _risk == 'read' else ('destructive' if _risk == 'change' else 'as writing')}."
                + (" Needs approval." if _risk == "change" else "")
            ),
            icon="carbon:flow-connection",
            run=_shuffle_action_runner(_risk),
            taint="untrusted",
            egress="content",
            egress_to=("Shuffle",),
            timeout_seconds=SHUFFLE_BLOCK_TIMEOUT,
            output_fields=["status", "execution_id", "result", "steps"],
            required_scopes=["admin", "responder"] if _risk == "change" else ["admin", "analyst"],
            inputs=[
                NodeInput("app_id", "Shuffle app", "select", help="An app installed in this customer's Shuffle organization."),
                NodeInput("action", "Action", "select", help="One of the app's actions; its risk is Shuffle's own safety hint."),
                NodeInput("credential_id", "Credential", "select", required=False, help="Which saved Shuffle credential the action uses."),
                NodeInput(
                    "environment",
                    "Runner (environment)",
                    "select",
                    required=False,
                    help=(
                        "Where the action runs. Empty: the runner this organization's workflows use most for this app, else the "
                        "organization's default runner, else Cloud."
                    ),
                ),
                NodeInput(
                    "arguments",
                    "Arguments (JSON)",
                    "literal",
                    required=False,
                    placeholder='{"name":"value"}',
                    help="A JSON object of the action's inputs. Bind one input to another block's output with an arg.<input> binding.",
                ),
            ],
        ),
    )
    _register(
        NodeType(
            type=SHUFFLE_BLOCK_TYPE[("workflow", _risk)],
            label=f"Run a Shuffle workflow ({_SHUFFLE_LABEL[_risk]})",
            category=_SHUFFLE_CATEGORY[_risk],
            risk=_risk,
            description=(
                f"Run one of this customer's Shuffle workflows and wait for its result. For workflows whose riskiest action "
                f"is {'read-only' if _risk == 'read' else ('destructive' if _risk == 'change' else 'a write')}."
                + (" Needs approval." if _risk == "change" else "")
            ),
            icon="carbon:flow-connection",
            run=_shuffle_workflow_runner(_risk),
            taint="untrusted",
            egress="content",
            egress_to=("Shuffle",),
            timeout_seconds=SHUFFLE_BLOCK_TIMEOUT,
            output_fields=["status", "execution_id", "result", "steps"],
            required_scopes=["admin", "responder"] if _risk == "change" else ["admin", "analyst"],
            inputs=[
                NodeInput("workflow_id", "Shuffle workflow", "select", help="One of this customer's Shuffle workflows."),
                NodeInput(
                    "execution_argument",
                    "Execution argument (JSON)",
                    "literal",
                    required=False,
                    placeholder='{"name":"value"}',
                    help="A JSON object the workflow receives as its execution argument.",
                ),
            ],
        ),
    )


# --- Shuffle datastore (SB-5): one key of the run's customer's Shuffle organization's datastore -----------------------
# Shuffle's cache API, straight (``services.shuffle_datastore``): no app run, no helper workflow, so these work inside a
# for-each (SB-9: at most ``MAX_DATASTORE_FOREACH_ITEMS`` items, never a read in list mode; a write is charged to the
# run's write budget per item; a delete is a change and never runs in one). Writes
# and deletes stay in the ``copilot`` / ``copilot_<name>`` categories; the key and category are never fetched data
# (``domain.taint.DATASTORE_ID_INPUTS``); the org is always the run's customer's (``resolve_target``).


def _shuffle_datastore_runner(op: str) -> Callable[[NodeContext, Dict[str, Any]], Awaitable[NodeResult]]:
    async def run(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
        from app.playbooks.services import shuffle_datastore

        return await getattr(shuffle_datastore, f"run_{op}")(ctx, inputs)

    run.__name__ = f"_run_shuffle_datastore_{op}"
    return run


_DATASTORE_KEY_HELP = "1 to 128 letters, digits or . _ : @ -; a typed value or an alert entity, never fetched data."
_DATASTORE_WRITE_KEY_HELP = (
    "1 to 128 letters, digits or . : @ - (no _, which Shuffle could confuse with another key's name); a typed value or an "
    "alert entity, never fetched data."
)
#: SB-10: a write's key is never named like a secret (a delete's may be, so such an entry can still be cleaned up).
_DATASTORE_STORE_KEY_HELP = _DATASTORE_WRITE_KEY_HELP + " Never named like a secret (password, token, API key)."
_DATASTORE_WRITE_CATEGORY_HELP = (
    "copilot (the default) or copilot_ followed by 1 to 64 letters, digits or . _ - (stored in lower case, as Shuffle "
    "stores categories); never a Shuffle workflow's own."
)

_register(
    NodeType(
        type="shuffle_datastore_read",
        label="Read from the Shuffle datastore",
        category="enrichment",
        risk="read",
        description=(
            "Read one key of this customer's Shuffle datastore, or list the keys of a category. Uses no Shuffle app run, and "
            "works inside a for-each. A value stored under a key or category named like a secret (a password, token or API "
            "key) is hidden: only its size is returned."
        ),
        icon="carbon:search",
        run=_shuffle_datastore_runner("read"),
        taint="untrusted",
        egress="content",
        egress_to=("Shuffle",),
        timeout_seconds=DATASTORE_BLOCK_TIMEOUT,
        output_fields=["found", "key", "value", "category", "edited", "items", "count", "total", "more"],
        inputs=[
            NodeInput(
                "mode",
                "Read",
                "select",
                required=False,
                options=list(DATASTORE_MODES),
                help="One key, or every key of the category (then the key is not used).",
            ),
            NodeInput(
                "key",
                "Key",
                "entity",
                required=False,
                placeholder="isolated:WIN-01",
                help=_DATASTORE_KEY_HELP + " Needed to read one key; if it resolves to nothing, the block fails rather than list.",
            ),
            NodeInput(
                "category",
                "Category",
                "literal",
                required=False,
                placeholder="copilot",
                help=(
                    "Any category of this customer's datastore but Shuffle's protected and internal ones; empty means copilot "
                    "(to list it too), and default means Shuffle's uncategorised keys."
                ),
            ),
        ],
    ),
)
_register(
    NodeType(
        type="shuffle_datastore_write",
        label="Write to the Shuffle datastore",
        category="action",
        risk="write",
        description=(
            "Store a value under a key of this customer's Shuffle datastore, in a copilot category. Uses no Shuffle app run; "
            "counts toward the run's write limit."
        ),
        icon="carbon:save",
        run=_shuffle_datastore_runner("write"),
        taint="propagate",
        egress="content",
        egress_to=("Shuffle",),
        timeout_seconds=DATASTORE_BLOCK_TIMEOUT,
        output_fields=["key", "category", "value_bytes", "replaced"],
        inputs=[
            NodeInput("key", "Key", "entity", placeholder="isolated:WIN-01", help=_DATASTORE_STORE_KEY_HELP),
            NodeInput(
                "value",
                "Value",
                "entity",
                placeholder='{"by":"playbook"}',
                help="Text or JSON of at most 64 KB, stored as text; no control characters, Shuffle template syntax or secrets.",
            ),
            NodeInput("category", "Category", "literal", required=False, placeholder="copilot", help=_DATASTORE_WRITE_CATEGORY_HELP),
        ],
    ),
)
_register(
    NodeType(
        type="shuffle_datastore_delete",
        label="Delete from the Shuffle datastore",
        category="response",
        risk="change",
        description="Delete one key of this customer's Shuffle datastore, in a copilot category. Needs approval.",
        icon="carbon:trash-can",
        run=_shuffle_datastore_runner("delete"),
        taint="propagate",
        egress="content",
        egress_to=("Shuffle",),
        timeout_seconds=DATASTORE_BLOCK_TIMEOUT,
        output_fields=["key", "category", "deleted"],
        required_scopes=["admin", "responder"],
        inputs=[
            NodeInput("key", "Key", "entity", placeholder="isolated:WIN-01", help=_DATASTORE_WRITE_KEY_HELP),
            NodeInput("category", "Category", "literal", required=False, placeholder="copilot", help=_DATASTORE_WRITE_CATEGORY_HELP),
        ],
    ),
)


# --- Recent runs of a Shuffle workflow (SB-6): Shuffle's executions listing for one of the customer's workflows --------
# A GET of Shuffle's own record (``services.shuffle_runs``): nothing runs, so no app run, no approval and any workflow of
# the customer's listing whatever its risk. Its inputs are choices (never fetched data), so it never runs in a for-each.


async def _shuffle_runs_runner(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    from app.playbooks.services.shuffle_runs import run_recent

    return await run_recent(ctx, inputs)


_register(
    NodeType(
        type=SHUFFLE_RUNS_TYPE,
        label="Recent runs of a Shuffle workflow",
        category="enrichment",
        risk="read",
        description=(
            "List the last runs (at most 10) of one of this customer's Shuffle workflows, newest first, with each step's "
            "status and a scrubbed result. Runs nothing in Shuffle and uses no app run."
        ),
        icon="carbon:recently-viewed",
        run=_shuffle_runs_runner,
        taint="untrusted",
        egress=None,
        timeout_seconds=RUNS_BLOCK_TIMEOUT,
        output_fields=["workflow_name", "count", "runs", "more"],
        inputs=[
            NodeInput(
                "workflow_id",
                "Shuffle workflow",
                "select",
                help="One of this customer's Shuffle workflows, whatever its risk: nothing is run.",
            ),
            NodeInput(
                "limit",
                "How many runs",
                "select",
                required=False,
                options=list(RUNS_LIMIT_OPTIONS),
                placeholder="5",
                help="1 to 10, newest first (5 when empty).",
            ),
        ],
    ),
)


# --- Read a Shuffle file (SB-26): one of the customer's Shuffle files, read only ----------------------------------------
# GETs of Shuffle's files API (``services.shuffle_files``): its record, and its content when it is text. Shuffle doesn't
# scope file ids to an org, so the id is typed, or (SB-26B) read straight from a Shuffle block of the same run, never other
# fetched data (``domain.taint.FILE_ID_INPUTS``, ``file_id_source``), and the record is checked to be this org's own
# before the content is asked for. Its one input names one file, so it never runs in a for-each.


async def _shuffle_file_runner(ctx: NodeContext, inputs: Dict[str, Any]) -> NodeResult:
    from app.playbooks.services.shuffle_files import run_read

    return await run_read(ctx, inputs)


_register(
    NodeType(
        type="shuffle_file_read",
        label="Read a Shuffle file",
        category="enrichment",
        risk="read",
        description=(
            "Read one of this customer's Shuffle files (a report or an export a Shuffle workflow saved), chosen while "
            "building the playbook or given by a Shuffle block that runs earlier: its details, and its content when it is "
            "text, at most 256 KB with secrets removed. A "
            "file that is not text gives only its size and SHA-256. Runs no app in Shuffle, changes nothing there, and "
            "never runs inside a for-each."
        ),
        icon="carbon:download",
        run=_shuffle_file_runner,
        taint="untrusted",
        egress=None,
        timeout_seconds=FILE_BLOCK_TIMEOUT,
        output_fields=[
            "found",
            "file_id",
            "filename",
            "namespace",
            "size",
            "content_type",
            "created_at",
            "updated_at",
            "workflow_id",
            "workflow_name",
            "description",
            "is_text",
            "content",
            "content_truncated",
            "sha256",
            "hash_complete",
            "sha256_matches",
        ],
        inputs=[
            NodeInput(
                "file_id",
                "Shuffle file",
                "entity",
                placeholder="file_",
                help=(
                    "One of this customer's Shuffle files, chosen while building the playbook (pick it from the files list "
                    "or type its id), or the output of a Shuffle block that runs earlier in this playbook. Other fetched "
                    "data, such as a VirusTotal or event search result, can't choose it."
                ),
            ),
        ],
    ),
)

SHUFFLE_TYPES = SHUFFLE_BLOCK_TYPES


# --- SOAR datapath picker and taint classification ------------------------------------------
# ``output_fields`` (the datapath picker's short list — the Splunk-SOAR "datapath" experience) and ``taint``
# (command-injection safety; see ``domain.taint``) are declared **inline** on each ``NodeType`` above, so a new
# block can't forget either: an undeclared taint fails closed by category at ``_register`` (fetch → untrusted,
# else propagate; nothing is trusted). ``output_fields`` is typed, with list item fields and what each input
# accepts, in ``domain.outputs.OUTPUT_SCHEMA``; every path there must be declared (checked at import).


# --- Apps: which service each block belongs to, and the configuration its runner reads first ------
# Requirement ids, checked by ``services.apps`` (configuration only, never reachability: no network call).
REQ_VIRUSTOTAL = "connector:VirusTotal"
REQ_OPENCTI = "connector:OpenCTI"
REQ_VELOCIRAPTOR = "connector:Velociraptor"
REQ_WAZUH_MANAGER = "connector:Wazuh-Manager"
REQ_WAZUH_INDEXER = "connector:Wazuh-Indexer"
REQ_SOCFORTRESS_LICENSE = "license:socfortress"
REQ_COPILOT_API_KEY = "env:COPILOT_API_KEY"
REQ_SHUFFLE = "connector:Shuffle"

#: The Apps browser's apps, in display order. Descriptions are plain text (no links).
APPS: Dict[str, App] = {
    a.id: a
    for a in (
        App(
            "copilot_actions",
            "CoPilot Actions",
            "carbon:play-filled-alt",
            "Vetted SOCFortress response scripts (kill a process, block an IP, isolate a host…) run on a host through "
            "Velociraptor. Every one needs approval.",
        ),
        App(
            "velociraptor",
            "Velociraptor",
            "carbon:data-collection",
            "Collect read-only forensic artifacts from a host, run a command on it, or quarantine it. Commands and "
            "quarantine need approval.",
        ),
        App(
            "virustotal",
            "VirusTotal",
            "carbon:scan-alt",
            "Reputation of an IP address, domain or file hash from VirusTotal (the value is sent to VirusTotal).",
        ),
        App(
            "opencti",
            "OpenCTI",
            "carbon:network-3",
            "Look up an observable in this deployment's OpenCTI threat-intelligence platform.",
        ),
        App(
            "socfortress_ti",
            "SOCFortress Threat Intel",
            "carbon:security",
            "SOCFortress Threat Intel lookups for IPs, domains, hashes and URLs (needs a SOCFortress license).",
        ),
        App(
            "epss",
            "FIRST EPSS",
            "carbon:meter",
            "Exploit Prediction Scoring System scores for CVEs, published by FIRST (the CVE id is sent to FIRST).",
        ),
        App(
            "wazuh",
            "Wazuh",
            "carbon:web-services-cluster",
            "Host vulnerabilities, configuration assessment (SCA) and installed software from Wazuh.",
        ),
        App(
            "copilot",
            "CoPilot",
            "carbon:catalog",
            "Read and update CoPilot's alerts, cases, comments, tags and hosts, and search events in the Wazuh indexer.",
        ),
        App(
            "shuffle",
            "Shuffle",
            "carbon:flow-connection",
            "Run an action of an app in the customer's Shuffle organization, or one of its Shuffle workflows (what the block "
            "sends goes to Shuffle). Each action's risk is Shuffle's own safety hint; destructive ones need approval. It can "
            "also read and write the organization's datastore (deleting a key needs approval), list a workflow's recent "
            "runs and read the organization's files, none of which uses an app run.",
        ),
        App("playbooks", "Playbooks", "carbon:flow", "Run a saved playbook or a starter template as one block."),
        App(
            "utilities",
            "Utilities",
            "carbon:function",
            "Logic and data blocks: decide, filter, format, extract, merge, join and ask the analyst.",
        ),
    )
}

#: Every block's app (applied below, like ``OUTPUT_FIELDS``).
APP_OF_TYPE: Dict[str, str] = {
    "copilot_action": "copilot_actions",
    "velociraptor_collect": "velociraptor",
    "velociraptor_command": "velociraptor",
    "velociraptor_quarantine": "velociraptor",
    "virustotal_ioc": "virustotal",
    "opencti_ioc": "opencti",
    "socfortress_intel": "socfortress_ti",
    "epss_cve": "epss",
    "agent_vulnerabilities": "wazuh",
    "agent_sca": "wazuh",
    "agent_packages": "wazuh",
    "event_search": "copilot",
    "agent_info": "copilot",
    "alert_details": "copilot",
    "alert_comments": "copilot",
    "host_cases": "copilot",
    "alert_comment": "copilot",
    "alert_status": "copilot",
    "alert_tag": "copilot",
    "case_from_alert": "copilot",
    "alert_assign": "copilot",
    "case_comment": "copilot",
    "case_status": "copilot",
    "alert_add_ioc": "copilot",
    "subplaybook": "playbooks",
    "decision": "utilities",
    "extract": "utilities",
    "format": "utilities",
    "filter": "utilities",
    "merge": "utilities",
    "join": "utilities",
    "prompt": "utilities",
    **{t: "shuffle" for t in sorted(SHUFFLE_BLOCK_TYPES)},
    **{t: "shuffle" for t in sorted(SHUFFLE_DATASTORE_TYPES)},
    SHUFFLE_RUNS_TYPE: "shuffle",
    SHUFFLE_FILE_TYPE: "shuffle",
}

#: The configuration each block's runner reads first (a type not listed needs nothing): the connector its
#: service opens (Event search and Host vulnerabilities read the Wazuh indexer, SCA and installed software
#: the Wazuh manager), the SOCFortress license, or COPILOT_API_KEY (checked before Velociraptor, so its
#: reason is the one shown).
REQUIRES_OF_TYPE: Dict[str, Tuple[str, ...]] = {
    "virustotal_ioc": (REQ_VIRUSTOTAL,),
    "opencti_ioc": (REQ_OPENCTI,),
    "socfortress_intel": (REQ_SOCFORTRESS_LICENSE,),
    "agent_vulnerabilities": (REQ_WAZUH_INDEXER,),
    "event_search": (REQ_WAZUH_INDEXER,),
    "agent_sca": (REQ_WAZUH_MANAGER,),
    "agent_packages": (REQ_WAZUH_MANAGER,),
    "velociraptor_collect": (REQ_VELOCIRAPTOR,),
    "velociraptor_command": (REQ_VELOCIRAPTOR,),
    "velociraptor_quarantine": (REQ_VELOCIRAPTOR,),
    "copilot_action": (REQ_COPILOT_API_KEY, REQ_VELOCIRAPTOR),
    **{t: (REQ_SHUFFLE,) for t in sorted(SHUFFLE_BLOCK_TYPES)},
    **{t: (REQ_SHUFFLE,) for t in sorted(SHUFFLE_DATASTORE_TYPES)},
    SHUFFLE_RUNS_TYPE: (REQ_SHUFFLE,),
    SHUFFLE_FILE_TYPE: (REQ_SHUFFLE,),
}

#: The upstream app whose failures a block reports (R46): an exception or a leaky error text from it reads as
#: "<App label> could not be reached" and the like (``domain.errors``). A database or logic block (not listed) always
#: reads as an internal failure. Event search reads the Wazuh indexer (its app is CoPilot, its upstream Wazuh).
UPSTREAM_OF_TYPE: Dict[str, str] = {
    "virustotal_ioc": "virustotal",
    "opencti_ioc": "opencti",
    "socfortress_intel": "socfortress_ti",
    "epss_cve": "epss",
    "event_search": "wazuh",
    "agent_vulnerabilities": "wazuh",
    "agent_sca": "wazuh",
    "agent_packages": "wazuh",
    "velociraptor_collect": "velociraptor",
    "velociraptor_command": "velociraptor",
    "velociraptor_quarantine": "velociraptor",
    "copilot_action": "copilot_actions",
    **{t: "shuffle" for t in sorted(SHUFFLE_BLOCK_TYPES)},
    **{t: "shuffle" for t in sorted(SHUFFLE_DATASTORE_TYPES)},
    SHUFFLE_RUNS_TYPE: "shuffle",
    SHUFFLE_FILE_TYPE: "shuffle",
}


def upstream_label(type_name: str) -> Optional[str]:
    """The label of the app a block's failures name, or ``None`` (a database or logic block: internal)."""
    app_id = UPSTREAM_OF_TYPE.get(type_name)
    app = APPS.get(app_id) if app_id else None
    return app.label if app is not None else None


def check_upstreams(
    registry: Dict[str, NodeType],
    table: Optional[Dict[str, str]] = None,
    apps: Optional[Dict[str, App]] = None,
) -> None:
    """Raise if the upstream table names an unknown block or app, or leaves out a registered block that reads a
    connector, a license or a key (``requires``): its failures would read as internal instead of naming it."""
    table = UPSTREAM_OF_TYPE if table is None else table
    apps = APPS if apps is None else apps
    problems: List[str] = []
    for type_name, app_id in table.items():
        if type_name not in registry:
            problems.append(f"{type_name}: unknown block type")
        if app_id not in apps:
            problems.append(f"{type_name}: unknown app {app_id!r}")
    for type_name, node_type in registry.items():
        if getattr(node_type, "requires", ()) and type_name not in table:
            problems.append(f"{type_name}: reads {tuple(node_type.requires)} but names no upstream app")
    if problems:
        raise ValueError(f"Bad upstream declarations: {sorted(set(problems))}")


# --- Readable labels for fixed select options (display only: the option id is what runs) ----------
DECISION_OP_LABELS: Dict[str, str] = {
    "is_present": "is present",
    "is_empty": "is empty",
    "equals": "equals",
    "not_equals": "does not equal",
    "contains": "contains",
    "not_contains": "does not contain",
    "greater_than": "is greater than",
    "less_than": "is less than",
}
STATUS_LABELS: Dict[str, str] = {"OPEN": "Open", "IN_PROGRESS": "In progress", "CLOSED": "Closed"}

#: type -> input -> option -> label. Selects whose options load at runtime (``velociraptor_collect``'s
#: artifact, ``copilot_action``'s action) have none.
OPTION_LABELS: Dict[str, Dict[str, Dict[str, str]]] = {
    "decision": {"operator": DECISION_OP_LABELS},
    "filter": {"operator": DECISION_OP_LABELS},
    "extract": {
        "kind": {
            "ipv4": "IPv4 address",
            "external_ipv4": "External IPv4 address (not private, loopback, link-local or reserved)",
            "url": "URL",
            "url_domain": "Domain of a URL's host (never an IP address)",
            "domain": "Domain",
            "sha256": "SHA-256 hash",
            "sha1": "SHA-1 hash",
            "md5": "MD5 hash",
            "email": "Email address",
            "cve": "CVE id",
        },
    },
    "format": {"mode": {"text": "Text", "json": "JSON (values stay inside their strings)"}},
    "alert_status": {"status": STATUS_LABELS},
    "case_status": {"status": STATUS_LABELS},
    "event_search": {
        "timerange": {
            "15m": "Last 15 minutes",
            "1h": "Last hour",
            "6h": "Last 6 hours",
            "12h": "Last 12 hours",
            "24h": "Last 24 hours",
            "3d": "Last 3 days",
            "7d": "Last 7 days",
            "14d": "Last 14 days",
            "30d": "Last 30 days",
        },
    },
    "agent_vulnerabilities": {
        "severity": {"Critical": "Critical", "High": "High", "Medium": "Medium", "Low": "Low", "All": "All severities"},
    },
    "alert_add_ioc": {"ioc_type": {"IP": "IP address", "DOMAIN": "Domain", "HASH": "File hash", "URL": "URL"}},
    "velociraptor_quarantine": {"action": {"quarantine": "Quarantine (isolate)", "remove_quarantine": "Release from quarantine"}},
    "velociraptor_command": {
        "shell": {
            "Windows.System.PowerShell": "PowerShell (Windows)",
            "Windows.System.CmdShell": "cmd.exe (Windows)",
            "Linux.Sys.BashShell": "Bash (Linux)",
        },
    },
    "merge": {"dedup": {"off": "Keep duplicates", "on": "Drop exact duplicates"}},
    "shuffle_datastore_read": {"mode": {"key": "One key", "list": "Every key of the category"}},
    SHUFFLE_RUNS_TYPE: {"limit": {"1": "The last run", **{str(n): f"The last {n} runs" for n in range(2, 11)}}},
}

# --- Pick lists for typed values (D14): what GET /pickers offers beside a literal input ----------------------
#: Every value ``NodeInput.picker`` may take (``schema.PickerKind`` mirrors it).
PICKERS: Tuple[str, ...] = ("event_source", "assignee", "alert_tag")

#: type -> input -> picker. A hint only: the analyst may still type a value, and the block checks it where it runs.
PICKER_OF_INPUT: Dict[str, Dict[str, str]] = {
    "event_search": {"source_name": "event_source"},
    "alert_assign": {"assigned_to": "assignee"},
    "alert_tag": {"tag": "alert_tag"},
}


def check_pickers(registry: Dict[str, NodeType], table: Optional[Dict[str, Dict[str, str]]] = None) -> None:
    """Raise if the picker table names an unknown block, input or picker, marks a non-literal input, or if a
    registered input carries a picker the table doesn't give it."""
    table = PICKER_OF_INPUT if table is None else table
    problems: List[str] = []
    for type_name, by_input in table.items():
        node_type = registry.get(type_name)
        if node_type is None:
            problems.append(f"{type_name}: unknown block type")
            continue
        inputs = {getattr(i, "name", None): i for i in getattr(node_type, "inputs", ()) or ()}
        for input_name, kind in by_input.items():
            where = f"{type_name}.{input_name}"
            if input_name not in inputs:
                problems.append(f"{where}: unknown input")
                continue
            if kind not in PICKERS:
                problems.append(f"{where}: picker {kind!r} is not one of {PICKERS}")
            if getattr(inputs[input_name], "kind", None) != "literal":
                problems.append(f"{where}: a picker is only for a literal input")
    for type_name, node_type in registry.items():
        for node_input in getattr(node_type, "inputs", ()) or ():
            picker = getattr(node_input, "picker", None)
            if picker is None:
                continue
            where = f"{type_name}.{getattr(node_input, 'name', None)}"
            if picker not in PICKERS:
                problems.append(f"{where}: picker {picker!r} is not one of {PICKERS}")
            if getattr(node_input, "kind", None) != "literal":
                problems.append(f"{where}: a picker is only for a literal input")
            if table.get(type_name, {}).get(getattr(node_input, "name", None)) != picker:
                problems.append(f"{where}: picker {picker!r} is not the one the table gives")
    if problems:
        raise ValueError(f"Bad picker declarations: {sorted(set(problems))}")


from dataclasses import replace as _dc_replace  # noqa: E402


# A misdeclared taint is refused at import rather than guessed at: the builder and the approval gate must agree
# on every block (``effective_taint`` reads any stray value as its category default for both). ``_register`` fills
# only an empty inline taint, so a non-empty typo survives here to be caught.
def check_taints(registry: Dict[str, NodeType]) -> None:
    """Raise if any block declares a taint outside ``TAINTS``."""
    bad = sorted(t for t, nt in registry.items() if nt.taint not in TAINTS)
    if bad:
        raise ValueError(f"Node types with a taint outside {TAINTS}: {bad}")


check_taints(REGISTRY)

for _t, _app in APP_OF_TYPE.items():
    if _t in REGISTRY:
        REGISTRY[_t] = _dc_replace(REGISTRY[_t], app=_app)

for _t, _reqs in REQUIRES_OF_TYPE.items():
    if _t in REGISTRY:
        REGISTRY[_t] = _dc_replace(REGISTRY[_t], requires=tuple(_reqs))

# A block that reads a connector names the app its failures report (R46), refused at import like a taint.
check_upstreams(REGISTRY)

for _t, _by_input in OPTION_LABELS.items():
    if _t in REGISTRY:
        _nt = REGISTRY[_t]
        REGISTRY[_t] = _dc_replace(
            _nt,
            inputs=[_dc_replace(_i, option_labels=dict(_by_input[_i.name])) if _i.name in _by_input else _i for _i in _nt.inputs],
        )

for _t, _pickers in PICKER_OF_INPUT.items():
    if _t in REGISTRY:
        _nt = REGISTRY[_t]
        REGISTRY[_t] = _dc_replace(
            _nt,
            inputs=[_dc_replace(_i, picker=_pickers[_i.name]) if _i.name in _pickers else _i for _i in _nt.inputs],
        )

# A misdeclared picker is refused at import, like a taint.
check_pickers(REGISTRY)

# A misdeclared output or input is refused at import, like a taint (domain.outputs).
check_output_schema(REGISTRY)
