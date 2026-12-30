"""Request/response shapes for the response-playbook builder.

A *playbook* is a graph of vetted nodes. Each node's inputs are bound either to a literal value
the analyst typed, or to one of the incident's entities (host/user/ip/…) resolved at launch. The
engine runs the graph **as the signed-in analyst** and returns one result per node. See
``app.playbooks.domain.nodes`` for the node registry and ``services.executor`` for the run.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from typing import Dict
from typing import List
from typing import Literal
from typing import Optional
from typing import Union

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import field_validator
from pydantic import model_validator

from app.playbooks.domain.block_names import BLOCK_NAME_MAX
from app.playbooks.domain.block_names import BLOCK_NAME_PATTERN
from app.playbooks.domain.block_names import BLOCK_NOTES_MAX
from app.playbooks.domain.block_names import INVALID_BLOCK_NAME
from app.playbooks.domain.block_names import INVALID_BLOCK_NOTES
from app.playbooks.domain.block_names import is_block_name
from app.playbooks.domain.decision_reason import DECISION_REASON_MAX
from app.playbooks.domain.decision_reason import clean_decision_reason
from app.playbooks.domain.graph_limits import BOUND_TEXTS
from app.playbooks.domain.graph_limits import DESCRIPTION_TOO_LONG
from app.playbooks.domain.graph_limits import GRAPH_MAX_CHARS
from app.playbooks.domain.graph_limits import GRAPH_TOO_LARGE
from app.playbooks.domain.graph_limits import NAME_TOO_LONG_TEMPLATE
from app.playbooks.domain.graph_limits import NODES_PARSE_MAX
from app.playbooks.domain.graph_limits import PLAYBOOK_DESCRIPTION_MAX
from app.playbooks.domain.graph_limits import PLAYBOOK_LIMITS
from app.playbooks.domain.graph_limits import PLAYBOOK_TAG_MAX
from app.playbooks.domain.graph_limits import PLAYBOOK_TAGS_MAX
from app.playbooks.domain.graph_limits import entities_problem
from app.playbooks.domain.graph_limits import graph_bound_problem
from app.playbooks.domain.graph_limits import json_chars_exceed
from app.playbooks.domain.graph_limits import tags_problem

#: ``PlaybookGraph.meta`` bounds: its compact JSON, the saved playbook's id and its name.
GRAPH_META_MAX_BYTES = 16384
PLAYBOOK_ID_MAX_LENGTH = 80
PLAYBOOK_NAME_MAX_LENGTH = 255
#: CF-8: the longest default an optional binding may carry (characters; a number's or bool's text counts too).
BINDING_DEFAULT_MAX = 1000


#: An output datapath's value type (``domain.outputs.OUTPUT_TYPES``).
OutputType = Literal["string", "number", "boolean", "object", "list"]
#: A kind of value an output holds or an input accepts (``domain.outputs.CONTAINS``).
ContainsKind = Literal["ip", "host", "domain", "hash", "url", "user", "cve", "case_id", "text"]
#: The pick list an input offers (``domain.nodes.PICKERS``).
PickerKind = Literal["event_source", "assignee", "alert_tag"]


class OutputFieldOut(BaseModel):
    """One row of a block's output table (``DATA PATH | TYPE | CONTAINS``), for the datapath picker.

    ``path`` is dotted dict keys only; a list's items are reached as ``<list>.<n>.<item field>`` (``n`` may be
    negative), or by an ItemRef in a for-each. Never ``*``."""

    path: str
    type: OutputType
    contains: List[ContainsKind] = Field(default_factory=list)
    description: str = ""
    #: For a list: the fields each item carries (empty = the items vary).
    item_fields: List[str] = Field(default_factory=list)
    #: Absent from some ok results (a simulated versus a live run, a key only one outcome adds).
    optional: bool = False


class NodeInputDef(BaseModel):
    """One input a node declares — rendered as a field in the node's form."""

    name: str
    label: str
    #: ``entity`` binds to one of the run's entities; ``literal`` is typed by the analyst; ``select`` is a fixed choice.
    kind: Literal["entity", "literal", "select"]
    #: For ``entity`` inputs, the entity type it expects (``ip``/``host``/``user``/``hash``/``cve``…); ``None`` = any.
    entity_type: Optional[str] = None
    required: bool = True
    options: Optional[List[str]] = None
    placeholder: Optional[str] = None
    help: Optional[str] = None
    #: For a ``select``: option value -> readable label. The value is what runs; the label is display only.
    option_labels: Optional[Dict[str, str]] = None
    #: The kinds of value it accepts; empty = any value. A hint for the picker, never enforced.
    contains: List[ContainsKind] = Field(default_factory=list)
    #: The value type it needs (``list`` for a Filter or Merge source; the runner refuses anything else); ``None`` = any.
    accepts_type: Optional[OutputType] = None
    #: The pick list (GET /pickers) the builder offers for this typed value; None = free text only. A hint, never enforced.
    picker: Optional[PickerKind] = None
    #: CF-8: whether a block-output binding of this input may be optional (read a default when its source didn't run).
    #: False for every input of a change block, a choice input and an input that takes only a typed value or an entity.
    optional_allowed: bool = True
    #: RB-17: the run refuses fetched (untrusted) data bound to this input because it is a command or a free-text
    #: argument the run executes with (``refuses_untrusted_kind == "command"``): the builder's command-input warning.
    #: An input refused for another reason (a datastore key or category, a file id) reads false here, so the builder
    #: never shows it under the command heading; ``refuses_untrusted_kind`` names it.
    refuses_untrusted: bool = False
    #: RB-17: why the run refuses fetched data bound to this input, from ``domain/taint.py``'s own tables
    #: (``refused_untrusted_kind``): ``command``, ``datastore_id`` (picks a Shuffle datastore entry), ``file_id`` (picks a
    #: Shuffle file); ``null`` when it doesn't.
    refuses_untrusted_kind: Optional[Literal["command", "datastore_id", "file_id"]] = None


class NodeTypeOut(BaseModel):
    """A node type in the vetted library, as the palette renders it."""

    type: str
    label: str
    #: enrichment (read-only intel) · endpoint (Velociraptor collect) · logic (decision/format/filter) ·
    #: action (writes back to CoPilot) · response (endpoint change, approval) · prompt (ask the analyst) · output.
    category: Literal["enrichment", "endpoint", "logic", "action", "response", "prompt", "output"]
    description: str
    icon: Optional[str] = None
    inputs: List[NodeInputDef] = Field(default_factory=list)
    required_scopes: List[str] = Field(default_factory=list)
    output_kind: str = "table"
    #: ``read`` (enrichment, read-only collect) · ``write`` (writes back to CoPilot — an analyst
    #: action, no approval) · ``change`` (modifies an endpoint — the approval phase).
    risk: str = "read"
    #: The datapaths this node's output exposes, for the datapath picker when binding another node to it.
    output_fields: List[str] = Field(default_factory=list)
    #: The block's typed output table: every datapath with its type, what it contains and a list's item fields.
    outputs: List[OutputFieldOut] = Field(default_factory=list)
    #: The app (``AppOut.id``) this block belongs to, for the Apps browser.
    app: str
    #: How the block's output affects taint: ``untrusted`` (fetched/external data), ``propagate`` (untrusted
    #: iff an input is) or ``trusted``. A change node refuses a free-text command bound to untrusted data.
    taint: Literal["trusted", "untrusted", "propagate"]
    #: The datapaths of a ``propagate`` block that stay trusted even when its body is untrusted (``decision``'s
    #: ``result``, ``prompt``'s ``answer``): a NodeRef reading one cleanses the chain. Empty for other blocks.
    trusted_paths: List[str] = Field(default_factory=list)
    #: CF-7: whether the block can end in an error, so an "on failure" edge may leave it (False for Join, Prompt and
    #: Sub-playbook blocks).
    can_fail: bool = True
    #: What leaves CoPilot when this block runs: ``indicator`` (an IOC value sent to a third party), ``content``,
    #: or None (nothing leaves). For the egress chip.
    egress: Optional[Literal["indicator", "content"]] = None
    #: The third parties this block sends to (``["VirusTotal"]``); empty when ``egress`` is None.
    egress_to: List[str] = Field(default_factory=list)
    #: ``investigate`` (reads) · ``write`` (writes back to CoPilot) · ``contain`` (changes an endpoint,
    #: approval) · ``logic`` · ``prompt`` (asks the analyst).
    action_type: Literal["investigate", "write", "contain", "logic", "prompt"]
    #: Whether the configuration this block needs is in place. None = could not be checked.
    available: Optional[bool] = None
    #: Why it isn't available: a fixed text, never a URL, key or exception text.
    unavailable_reason: Optional[str] = None
    #: RB-17: every per-value input starting with this prefix refuses fetched data (``arg.`` on Shuffle change blocks).
    refuses_untrusted_prefix: Optional[str] = None
    #: RB-17: a read or write Shuffle block refuses fetched data in an ``arg.<input>`` naming where a request goes or who
    #: receives it; which inputs those are is the catalogue's ``destination_inputs`` (per action).
    refuses_untrusted_destinations: bool = False


class AppOut(BaseModel):
    """An app in the Apps browser and whether it is configured (configuration only, not reachability)."""

    id: str
    label: str
    icon: Optional[str] = None
    description: str
    #: ``ready`` · ``not_configured`` · ``simulated`` (endpoint actions are simulated) · ``unknown`` (not checked).
    status: Literal["ready", "not_configured", "simulated", "unknown"]
    #: True for ready/simulated, False for not_configured, None for unknown.
    available: Optional[bool] = None
    #: Why it is not ready: a fixed text, never a URL, key or exception text.
    reason: Optional[str] = None


class NodeTypesResponse(BaseModel):
    success: bool = True
    message: str = "Node types retrieved"
    node_types: List[NodeTypeOut]
    #: Lab/demo switch is on — Velociraptor endpoint actions (collect/command/quarantine) are simulated.
    simulate_endpoints: bool = False
    #: The Apps browser's apps, in display order, each with its configuration status.
    apps: List[AppOut] = Field(default_factory=list)
    #: A block run once per item (``foreach``) outputs this wrapper, not its own table.
    foreach_outputs: List[OutputFieldOut] = Field(default_factory=list)
    #: CF-7: the datapaths every block's result exposes beside its own table (``block_status``, ``block_error``).
    block_outputs: List[OutputFieldOut] = Field(default_factory=list)
    #: CF-7: every value ``block_status`` can read.
    block_status_values: List[str] = Field(default_factory=list)
    #: CF-7: the block-result datapaths that stay trusted whatever the block fetched (``block_status``).
    block_trusted_paths: List[str] = Field(default_factory=list)
    #: CF-8: the longest default an optional binding may carry.
    binding_default_max: int = BINDING_DEFAULT_MAX
    #: RB-10: the longest reason (code points, after trimming) a Deny or a Withdraw may carry.
    decision_reason_max: int = DECISION_REASON_MAX
    #: RB-27: the bounds a playbook, a launch and a save are held to (``domain.graph_limits.PLAYBOOK_LIMITS``): the
    #: description, tag and entity limits a builder field should enforce while the analyst types, and the graph caps.
    playbook_limits: Dict[str, int] = Field(default_factory=lambda: dict(PLAYBOOK_LIMITS))


class EntityRef(BaseModel):
    """A node input bound to one of the run's entities (resolved at launch)."""

    entity: str


class NodeRef(BaseModel):
    """A node input bound to an upstream node's output, resolved after that node completes.

    ``path`` is an optional dotted path into the upstream node's result data
    (``"last_analysis_stats.malicious"``); with no path the whole data is passed as text. The
    reference also makes this node *depend* on ``node`` — the engine runs it only after ``node`` is done.

    CF-8, ``optional`` / ``default``: an optional binding may read a block that didn't run. It changes nothing about
    *when* the reader runs, only what it reads once its source has settled (``executor._uses_default``):

    - **Uses the default** (``default``, ``''`` when unset): the source was skipped for good (a false Decision branch,
      a closed failure path, a dry run's skipped block), was denied, expired or withdrawn, was dismissed and can't have
      run, or ended in an error after which it can't have run (with or without a failure path, a change whose approved
      run definitely failed included). The reader then runs with the default instead of being skipped.
    - **Still defers, exactly as before**: a source awaiting an approval or an answer, running, interrupted or pending,
      or skipped only behind one of those (directly or through a chain). The reader stays skipped (the generic reason)
      and the resume every decision or answer starts judges it again: an approval or an answer gives the real value,
      a deny, expiry or withdraw the default.
    - **Still closes, with today's reason**: a cancelled source, one that may have run (an error or dismissal whose
      outcome is unknown), and anything downstream of one: a default never stands in for something that may have
      happened.
    - **Read as before**: a source that ran (``ok``, ``empty``, or a ``blocked`` Decision, whose value is real). A missing
      path on a block that ran still reads ``''``: the default means "didn't run", not "empty".
    - ``block_status`` / ``block_error`` resolve for a block that ran or failed; a block that was skipped or decided
      still closes the reader. ``optional`` is allowed there and changes nothing (a warning).
    - A change block's inputs are never optional (``optional_not_allowed_on_change``): an endpoint action never runs on
      a default. Nor is any binding of a block a change block depends on, directly or further down (a Format feeding
      its command, a Decision gating it: ``optional_reaches_change``). A for-each list is never optional
      (``optional_foreach_list``).
    - Taint is the source's, whether or not the default is used: a default never launders an untrusted source.
    - Edges and Joins are unchanged: a Join with no taken branch still skips what follows it.

    Both fields are typed ``Any`` on purpose and checked by ``domain.validate`` (a readable refusal): a strict type that
    failed inside ``GraphNode.inputs``' union would make the binding fall silently into ``ItemRef(item='')``. Each is left
    out of a dump at its default, so a graph without them serialises exactly as before CF-8.
    """

    node: str
    path: Optional[str] = None
    #: CF-8: read ``default`` when the source didn't run (see above). Must be a bool (validated).
    optional: Any = Field(default=False, exclude_if=lambda v: v is False, json_schema_extra={"type": "boolean"})
    #: CF-8: the author's literal for an optional binding: short single-line text, a number or a bool (validated).
    default: Any = Field(
        default=None,
        exclude_if=lambda v: v is None,
        json_schema_extra={
            "anyOf": [
                {"type": "string", "maxLength": BINDING_DEFAULT_MAX},
                {"type": "number"},
                {"type": "boolean"},
                {"type": "null"},
            ],
        },
    )


class ItemRef(BaseModel):
    """A node input bound to the *current item* of a for-each run — ``{"item": "field.path"}`` (or
    ``{"item": ""}`` for the whole item). Only meaningful on a node that has ``foreach`` set. CF-8: an item always
    exists while its block runs, so ``optional`` / ``default`` keys on an item binding are ignored (no-op)."""

    item: str = ""


class GraphNode(BaseModel):
    id: str
    type: str
    #: Per-input binding: a literal string, ``{"entity": "ip"}`` (a run entity),
    #: ``{"node": "n1", "path": "…"}`` (an upstream node's output), or ``{"item": "…"}`` (the current
    #: for-each item, when ``foreach`` is set).
    inputs: Dict[str, Union[NodeRef, EntityRef, ItemRef, str]] = Field(default_factory=dict)
    #: SOAR "for each": run this node once per item of an upstream list datapath (a ``NodeRef`` to a
    #: list, e.g. ``{"node": "flt", "path": "items"}``). The node's ``ItemRef`` inputs read each item.
    foreach: Optional[NodeRef] = None
    #: The analyst's name for the block (``vt_reputation_1``), unique per graph ignoring case. Display only:
    #: bindings, edges and approvals name blocks by id. Analyst text, never markup.
    #: Checked by ``_valid_name`` (not ``pattern=``/``max_length=``) so a refusal is a readable 422 that names
    #: the rule, ``graph.nodes.N.name: Block names use only…``, and never echoes the value.
    name: Optional[str] = Field(default=None, json_schema_extra={"pattern": BLOCK_NAME_PATTERN, "maxLength": BLOCK_NAME_MAX})
    #: The analyst's notes on the block. Display only; analyst text, never markup.
    notes: Optional[str] = Field(default=None, json_schema_extra={"maxLength": BLOCK_NOTES_MAX})

    @field_validator("name", mode="before")
    @classmethod
    def _empty_name_is_none(cls, value: Any) -> Any:
        # A cleared name field means "no name", not an invalid one.
        return None if value == "" else value

    @field_validator("name")
    @classmethod
    def _valid_name(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not is_block_name(value):
            raise ValueError(INVALID_BLOCK_NAME)
        return value

    @field_validator("notes")
    @classmethod
    def _valid_notes(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and len(value) > BLOCK_NOTES_MAX:
            raise ValueError(INVALID_BLOCK_NOTES)
        return value


#: CF-7: the branch label of an "on failure" edge, and every branch label an edge may carry.
FAILURE_BRANCH = "failure"
BRANCH_LABELS = ("true", "false", FAILURE_BRANCH)


class GraphEdge(BaseModel):
    source: str
    target: str
    #: Optional branch label. From a Decision: ``"true"`` runs the target when the decision matched,
    #: ``"false"`` when it did not (real if/else routing). ``None`` = a plain flow edge (the target is
    #: skipped only if the source was blocked/skipped), unchanged from before.
    #:
    #: CF-7, ``"failure"`` (from any block that can fail, not a Join, Prompt or Sub-playbook block): taken only when
    #: the source ended in an error. When a block has at least one failure edge, its plain edges are NOT taken when it
    #: errors (the failure path replaces the normal one) and a block that only reads its data is skipped; a block
    #: without a failure edge behaves exactly as before. A change action that was denied, expired or withdrawn is not a
    #: failure (both of its paths are closed with the decision); one whose approved run errored is. A dry run never
    #: takes a failure edge. Kept a plain string so a bad label is a readable validation issue, not a 422.
    branch: Optional[str] = None


class PlaybookGraph(BaseModel):
    nodes: List[GraphNode] = Field(default_factory=list)
    #: Flow edges: a block runs after the blocks wired into it, and a Decision's ``true``/``false`` edges
    #: route the run. Also drawn on the canvas.
    edges: List[GraphEdge] = Field(default_factory=list)
    #: Where the graph came from, for the run record: ``playbook_id``, ``playbook_name`` and the canvas
    #: ``layout``. Every other key is dropped, so a client can never set a key the backend owns. The engine
    #: never reads it.
    meta: Optional[Dict[str, Any]] = None

    @model_validator(mode="before")
    @classmethod
    def _bounded(cls, data: Any) -> Any:
        """RB-27: refuse a graph past its size bounds (``domain.graph_limits``: block and link counts, inputs per block,
        literal and reference lengths, ids, types and branch labels) before any field is parsed, with a fixed text that
        never echoes the value. Parsing, validation, taint and every executor wave all run on the one event loop."""
        code = graph_bound_problem(data)
        if code is not None:
            raise ValueError(BOUND_TEXTS[code])
        return data

    @field_validator("meta", mode="before")
    @classmethod
    def _allowlisted_meta(cls, value: Any) -> Optional[Dict[str, Any]]:
        # Fixed texts only: a refusal never echoes the value.
        if value is None:
            return None
        if not isinstance(value, dict):
            raise ValueError("meta must be an object")
        out: Dict[str, Any] = {}
        if "playbook_id" in value and value["playbook_id"] is not None:
            playbook_id = value["playbook_id"]
            if isinstance(playbook_id, int) and not isinstance(playbook_id, bool):
                playbook_id = str(playbook_id)
            if not isinstance(playbook_id, str) or len(playbook_id) > PLAYBOOK_ID_MAX_LENGTH:
                raise ValueError(f"meta.playbook_id must be text of at most {PLAYBOOK_ID_MAX_LENGTH} characters")
            out["playbook_id"] = playbook_id
        if "playbook_name" in value and value["playbook_name"] is not None:
            playbook_name = value["playbook_name"]
            if not isinstance(playbook_name, str) or len(playbook_name) > PLAYBOOK_NAME_MAX_LENGTH:
                raise ValueError(f"meta.playbook_name must be text of at most {PLAYBOOK_NAME_MAX_LENGTH} characters")
            if playbook_name:
                out["playbook_name"] = playbook_name
        if "layout" in value and value["layout"] is not None:
            if not isinstance(value["layout"], dict):
                raise ValueError("meta.layout must be an object")
            out["layout"] = value["layout"]
        try:
            size = len(json.dumps(out, separators=(",", ":"), allow_nan=False))
        except (ValueError, TypeError, RecursionError):
            raise ValueError("meta is too large or not plain JSON") from None
        if size > GRAPH_META_MAX_BYTES:
            raise ValueError("meta is too large or not plain JSON")
        return out or None


class RunRequest(BaseModel):
    graph: PlaybookGraph
    #: The customer the run is scoped to (needed by customer-scoped nodes like event search).
    customer_code: Optional[str] = None
    #: The alert the run was launched from, if any — the write-back nodes (comment/status/tag/case) act on it.
    alert_id: Optional[int] = None
    #: The resolved entity values the nodes read from, e.g. ``{"ip": "10.0.0.5", "host": "ws-01"}``. RB-27: at most
    #: ``graph_limits.RUN_MAX_ENTITIES`` entries, each name at most ``ENTITY_NAME_MAX`` and each value at most
    #: ``ENTITY_VALUE_MAX`` characters (stored with the run, sent back on every poll, its names audited), each refused
    #: with its own fixed text (``graph_limits.entities_problem``).
    entities: Dict[str, str] = Field(default_factory=dict)
    #: Which saved playbook the run was launched from (recorded on the run for suggestions/metrics). The
    #: builder sends these for a loaded playbook; the route also falls back to ``graph.meta``.
    playbook_id: Optional[str] = Field(default=None, max_length=PLAYBOOK_ID_MAX_LENGTH)
    playbook_name: Optional[str] = Field(default=None, max_length=PLAYBOOK_NAME_MAX_LENGTH)
    #: R19: the canvas positions the run is launched from, ``{block id: {"x", "y"}}``, kept with the run so a
    #: reopened run lays out as launched. Display only and never a reason to refuse a launch: an entry for a block
    #: the run doesn't have, or a coordinate that is not a finite number within ±1,000,000, is dropped
    #: (``domain.run_layout.clean_layout``). When this map is absent, each graph node's own ``position``
    #: (the saved-graph shape, ``{"id", "type", "position": {"x", "y"}, …}``) is read instead
    #: (``_positions_from_nodes``); a map sent here wins. The flow direction is not part of it: it travels as
    #: ``graph.meta.layout`` (``{"direction": "LR"|"TB"}``) and comes back inside the run's ``graph.meta``.
    positions: Any = Field(
        default=None,
        json_schema_extra={
            "type": "object",
            "description": "Canvas positions by block id, {block id: {x, y}}; display only, malformed entries dropped.",
            "additionalProperties": {
                "type": "object",
                "properties": {"x": {"type": "number"}, "y": {"type": "number"}},
                "required": ["x", "y"],
            },
        },
    )

    @field_validator("entities", mode="before")
    @classmethod
    def _bounded_entities(cls, value: Any) -> Any:
        # RB-27: a fixed text per bound (count, name, value), naming a builder entity by its label, never a name or a
        # value the caller sent.
        problem = entities_problem(value)
        if problem is not None:
            raise ValueError(problem)
        return value

    @model_validator(mode="before")
    @classmethod
    def _positions_from_nodes(cls, data: Any) -> Any:
        """R19: with no top-level ``positions``, take each raw graph node's ``position`` (which ``GraphNode``
        itself ignores), so a payload carrying positions on its nodes is never silently dropped. Only the raw
        shape is read (a ``PlaybookGraph`` built in Python has no positions); ``clean_layout`` bounds the result.

        RB-27, first: a raw graph over ``GRAPH_MAX_CHARS`` is refused (a fixed text) before anything walks it. Positions
        stay display only, never a refusal: an explicit map with more entries than a request may carry blocks
        (``NODES_PARSE_MAX``) is dropped, and the nodes of a graph past that count are not harvested (the graph's own
        bound refuses it)."""
        if not isinstance(data, dict):
            return data
        graph = data.get("graph")
        if isinstance(graph, dict) and json_chars_exceed(graph, GRAPH_MAX_CHARS):
            raise ValueError(GRAPH_TOO_LARGE)
        positions = data.get("positions")
        if isinstance(positions, dict) and len(positions) > NODES_PARSE_MAX:
            return {**data, "positions": None}
        if positions is not None:
            return data
        nodes = graph.get("nodes") if isinstance(graph, dict) else None
        if not isinstance(nodes, list) or len(nodes) > NODES_PARSE_MAX:
            return data
        found: Dict[str, Any] = {}
        for node in nodes:
            if isinstance(node, dict) and isinstance(node.get("id"), str) and isinstance(node.get("position"), dict):
                found.setdefault(node["id"], node["position"])
        if not found:
            return data
        return {**data, "positions": found}


class ValidateRequest(RunRequest):
    """RB-27: ``POST /validate``'s body. ``RunRequest`` with the graph left raw for the route to parse, so a bound broken
    inside one block or link (a literal, a reference, an input's name or count, an id, a type or a branch label:
    ``graph_limits.LOCATED_BOUND_CODES``) and the link count come back as an issue in a 200, located on its block where
    it can be, exactly as the issues panel shows every other problem. The request's own checks still run first: a graph
    over ``GRAPH_MAX_CHARS`` and the entity bounds are 422s, and so is a graph past ``NODES_PARSE_MAX`` blocks or one
    that doesn't parse (the route raises them as the model would)."""

    graph: Any = Field(..., json_schema_extra={"type": "object"})
    #: RB-35: the customer the graph will be saved under (the Save dialog's; null or blank = shared). Sent, the
    #: sub-playbook blocks are checked exactly as Save checks them (``subplaybook_other_customer`` included, the loaded
    #: playbook's own id from ``playbook_id`` skipped); left out, visibility only, as before.
    playbook_customer_code: Optional[str] = Field(default=None, max_length=50)


class NodeResultOut(BaseModel):
    node_id: str
    type: str
    status: Literal["ok", "empty", "error"]
    summary: str = ""
    data: Any = None
    error: Optional[str] = None


class RunResponse(BaseModel):
    """Launch acknowledgement: the run executes in the background; poll ``/runs/{run_id}`` for results."""

    success: bool = True
    message: str = ""
    run_id: str
    status: str = "running"
    node_count: int = 0
    dry_run: bool = False
    #: The launch's non-error Shuffle issues (fixed texts; e.g. SB-4's ``shuffle_runs_blocked``): never a refusal.
    warnings: List[IssueOut] = Field(default_factory=list)


class NodeRunOut(BaseModel):
    node_id: str
    node_type: str
    #: The block's name in the graph it ran with (display only), or None.
    name: Optional[str] = None
    #: pending | running | ok | empty | error | awaiting_approval | awaiting_prompt | denied | skipped | blocked |
    #: expired | withdrawn | cancelled | interrupted | dismissed ('interrupted': a write or change stopped mid-way that
    #: may have run, or any block a backend restart cut (R18); 'dismissed': an interrupted block a person chose not to run
    #: again, R18)
    status: str
    summary: str = ""
    data: Any = None
    error: Optional[str] = None
    #: For a change action that needed approval: who approved/denied it.
    decided_by: Optional[str] = None
    #: Per-node timing (ISO, UTC) for the run-view timeline — when the node started and finished.
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    #: Per-caller (R13), computed in the route against the current user, never stored: whether this caller
    #: may decide this awaiting change action (role + run customer + the target host resolved within the run's
    #: customer, the same pinning approval applies), and whether they (the launcher) may withdraw it.
    can_decide: bool = False
    can_withdraw: bool = False
    #: R15, for the approval card (D29): when the node began awaiting a decision (ISO, UTC); while it awaits
    #: approval, when the approval expires and how many seconds are left by the server's clock.
    awaiting_since: Optional[str] = None
    approval_expires_at: Optional[str] = None
    approval_expires_in_seconds: Optional[int] = None
    #: PB-5, only while the block awaits an answer: when the prompt expires unanswered (ISO UTC), the seconds left by the
    #: server's clock, and whether it is already past that time (an interrupted run: resuming it expires the prompt).
    prompt_expires_at: Optional[str] = None
    prompt_expires_in_seconds: Optional[int] = None
    prompt_past_window: bool = False
    #: R15: the target host's agents row as the change was queued (customer_code, agent_id, velociraptor_id, os,
    #: quarantined, critical_asset), which approval compares against the row as it is then. None when not taken.
    #: SH3: for a Shuffle change block it is instead ``{kind: "shuffle_action", org_ref, app_id, app_name, app_version,
    #: action, action_title, risk, hint_read_only, hint_destructive, hint_idempotent, hint_open_world, input_schema
    #: (a digest), inputs_summary ("name (type, required); ..."), credential_id, credential (its label), environment,
    #: environment_chosen, captured_at}`` or ``{kind:
    #: "shuffle_workflow", org_ref, workflow_id, workflow_name, workflow_edited, risk, workflow_definition (a digest),
    #: workflow_steps: [{label, app, action, risk}], step_count, captured_at}``, or ``{kind, unavailable: true}`` when
    #: Shuffle couldn't be read as it was queued. Every string in it is Shuffle's (untrusted text).
    target_snapshot: Optional[Dict[str, Any]] = None
    #: R18: how many times the block was run again after an interruption.
    attempt: int = 0
    #: R21 (debugger): what the block was called with, per input, redacted and each value capped at 4 KB of JSON
    #: (``{truncated, preview, bytes}`` past it); a for-each item input holds the list of what each item ran with. None
    #: for a block that never ran (pending, skipped, a queued change, a prompt) or one saved before R21.
    resolved_inputs: Optional[Dict[str, Any]] = None
    #: R21: where each input came from: ``{kind: literal | entity | node | item, entity_type?, node?, path?,
    #: foreach_path?, untrusted, origin?}`` (``untrusted``/``origin`` from R08's taint). CF-8: a block-output source also
    #: carries ``optional: true`` when its binding is optional, and ``default_used: true`` when it read its default.
    input_sources: Optional[Dict[str, Any]] = None
    #: R21: how long the block ran, in milliseconds (finished_at - started_at); None unless both are set and the block
    #: actually executed (never for a skipped, denied, expired, withdrawn, dismissed or queued one).
    duration_ms: Optional[int] = None
    #: R21: ``"s"`` when the stored times keep whole seconds only (MySQL ``DATETIME``: a sub-second block reads 0, show
    #: "< 1 s"), ``"ms"`` when they carry fractions; None with ``duration_ms``.
    duration_precision: Optional[str] = None
    #: R18, per caller and never stored: whether this caller may settle this interrupted block, and how
    #: (``rerun`` and/or ``skip``; a for-each write of a real run can only be skipped).
    can_settle: bool = False
    settle_outcomes: List[str] = Field(default_factory=list)
    #: R18: an interrupted change action whose own host lock from the interrupted attempt still lives (it may still be
    #: acting on the host): when that lock expires (ISO, UTC). Re-run isn't offered until then.
    lock_held_until: Optional[str] = None
    #: R18: an interrupted block this backend is still finishing in the background: nothing can be done with it yet.
    still_finishing: bool = False
    #: SB-3, per caller and never stored: whether this caller may check this Shuffle block's run in Shuffle (``POST
    #: .../nodes/{node}/shuffle_outcome``): a Shuffle block of a real run, neither cancelled nor failed, that may have run
    #: (``interrupted``, or an error with ``data.may_have_run``), recorded its run's start (``data.shuffle_run``: its
    #: ``execution_id``, ``workflow_id``, ``kind``, ``risk``, ``started_at``...) and isn't still finishing, for a caller who
    #: may recover the run. A block settled from Shuffle's record carries ``data.shuffle_outcome`` (``checked_by``,
    #: ``checked_at``, ``shuffle_status``, ``previous_status``); a read whose run CoPilot asked Shuffle to stop carries
    #: ``data.abort_requested``. Never offered for a run Shuffle's record can't settle (final and only partly done: a
    #: failed or refused step, a failed run with a step done), which a check notes as ``data.shuffle_checked``
    #: (``final``, ``shuffle_status``, ``checked_by``, ``checked_at``).
    can_check_shuffle: bool = False
    #: RB-39, for an ``awaiting_prompt`` row only, never stored: whether its question carries fetched (untrusted) data,
    #: the approvals queue's ``PromptItemOut.untrusted_inputs`` worked out by the queue's own function
    #: (``{"question": {block_id, block_name, block_type}}``, else ``{"question": <origin block id>}``; fails closed:
    #: a graph that can't be read names the prompt itself), None otherwise. Not a change row's ``data.untrusted_inputs``.
    untrusted_inputs: Optional[Dict[str, Any]] = None


class SettleRequest(BaseModel):
    """R18: what to do with an interrupted block: run it again (a change action is re-queued for a fresh approval) or
    skip it for good."""

    model_config = ConfigDict(extra="forbid")

    outcome: Literal["rerun", "skip"]


class ApprovalRefusalOut(BaseModel):
    """An approval refused by an R15 approval-time guard: CoPilot's ``{success, message}`` plus what the
    approval card (D29) needs — the reason code, the drift diff and its fingerprint (only on ``drift``, the one
    refusal an acknowledgement can get past: send it back with ``acknowledge_drift=true``), the run holding the
    host's change lock, and when the approver may try again. ``target_changed`` and ``already_in_state`` can never
    succeed: the card should offer Deny (or the launcher's Withdraw), not Approve. ``lock_unavailable`` (503) means
    the lock store didn't answer, not that another run holds the host. ``mode_changed`` (409, R47) means the run was
    launched with another endpoint mode (live or simulated) than the switch says now; it can never succeed either, so the
    card should offer Deny/Withdraw. ``shuffle_check_failed`` (409, SH3) means the Shuffle action or workflow of a Shuffle
    change block couldn't be read to check it (nothing ran; retryable like ``lock_unavailable``, never acknowledgeable).
    ``shuffle_org_shared`` (409, SB-1: the run's customer's Shuffle org is shared with another customer) and
    ``shuffle_runs_blocked`` (409, SB-4: the org's app runs are known used up) are retryable too: the block stays
    awaiting_approval, nothing is spent, Deny and Withdraw still work; never acknowledgeable. For a Shuffle change block ``target_changed``
    means the action or workflow is gone, riskier, or in another organization, and ``drift``'s diff names the snapshot's
    fields (``target_snapshot``)."""

    success: bool = False
    message: str
    code: Literal[
        "target_changed",
        "already_in_state",
        "drift",
        "host_locked",
        "lock_unavailable",
        "rate_limited",
        "mode_changed",
        "shuffle_check_failed",
        "shuffle_org_shared",
        "shuffle_runs_blocked",
    ]
    #: ``{field: {"queued": value, "now": value}}`` for each field of the target host that changed; ``baseline``
    #: when the host couldn't be read as the action was queued (``queued`` is then "not recorded").
    diff: Optional[Dict[str, Dict[str, Any]]] = None
    drift_fingerprint: Optional[str] = None
    holder_run_id: Optional[str] = None
    retry_after_seconds: Optional[int] = None


class _DecisionReasonBody(BaseModel):
    """RB-10: an optional reason for a decision: at most ``DECISION_REASON_MAX`` (500) code points after trimming, CRLF
    folded, no control character but tab and newline and no format, surrogate, line or paragraph separator character
    (a 422 with a fixed text that never repeats it). Stored as the decided block's reason and audited with the decision;
    empty means no reason (``domain.decision_reason``)."""

    reason: Optional[str] = Field(default=None, json_schema_extra={"maxLength": DECISION_REASON_MAX})

    @field_validator("reason", mode="before")
    @classmethod
    def _clean_reason(cls, value: Any) -> Optional[str]:
        return clean_decision_reason(value)


class DenyRequest(_DecisionReasonBody):
    """Deny a pending change action (RB-10: with an optional, bounded reason)."""


class WithdrawRequest(_DecisionReasonBody):
    """RB-10: withdraw a pending change action you launched, with an optional, bounded reason."""


class RespondRequest(BaseModel):
    #: The option the analyst chose for a Prompt block (must be one of the prompt's offered options).
    option: str


class RunHistoryItem(BaseModel):
    run_id: str
    status: str
    #: The saved playbook's name the run was launched from, when the graph carried one.
    playbook_name: Optional[str] = None
    #: How the run executed ('live' | 'simulated'), and whether a change action was actually faked (R11).
    mode: str = "live"
    simulated: bool = False
    dry_run: bool = False
    alert_id: Optional[int] = None
    customer_code: Optional[str] = None
    node_count: int = 0
    ok_count: int = 0
    created_by: Optional[str] = None
    created_at: Optional[str] = None
    completed_at: Optional[str] = None
    #: R18: the run is ``interrupted``: it must be resumed before anything on it is decided or runs again.
    needs_resume: bool = False


class RunHistoryResponse(BaseModel):
    success: bool = True
    message: str = ""
    runs: List[RunHistoryItem] = Field(default_factory=list)
    #: RB-18: pass as ``before`` (with the same ``scope``) to read the next, older page; None when no older run exists.
    #: Opaque: send it back exactly as given.
    next_cursor: Optional[str] = None
    #: RB-18: older runs may exist past this page (``next_cursor`` is set). A decidable page can be short, even empty,
    #: while this is true: keep paging.
    has_more: bool = False


class ApprovalItemOut(BaseModel):
    """One change action awaiting approval, as the approvals queue lists it (R22). Every value is from the server's
    record: the inputs exactly as queued, the target as it was snapshotted at queue time, the expiry by the server's
    clock. Text only, never markup."""

    run_id: str
    node_id: str
    node_type: str
    #: The block's name in the run's graph snapshot, and the saved playbook's name, when they have one.
    node_name: Optional[str] = None
    playbook_name: Optional[str] = None
    alert_id: Optional[int] = None
    customer_code: Optional[str] = None
    #: Who launched the run, and whether that is the caller (the approve route enforces the self-approval rule).
    requested_by: str
    self_requested: bool
    #: A change on this run is faked (``PLAYBOOKS_SIMULATE_ENDPOINTS``), never a real one.
    simulated: bool
    #: When the block began awaiting (ISO UTC; the run's launch for a row queued before R11).
    awaiting_since: str
    expires_in_seconds: Optional[int] = None
    approval_expires_at: Optional[str] = None
    #: The resolved inputs the action runs with, exactly as queued.
    pending_inputs: Optional[Dict[str, Any]] = None
    #: Each input carrying fetched (untrusted) data → the block it came from: ``{block_id, block_name, block_type}``
    #: when the graph named it, else the block id.
    untrusted_inputs: Optional[Dict[str, Any]] = None
    #: The target as it was when the action was queued (R15's host shape or SH3's Shuffle shape), as stored.
    target_snapshot: Optional[Dict[str, Any]] = None
    can_decide: bool
    can_withdraw: bool
    #: R47: why an approval would be refused now (the run's endpoint mode differs from the switch), else None.
    mode_changed: Optional[str] = None
    #: RB-9: what this queue item is (a change action awaiting approval); prompts are listed apart, ``kind`` 'prompt'.
    kind: Literal["approval"] = "approval"


class PromptItemOut(BaseModel):
    """RB-9: one open prompt (a Prompt block awaiting an analyst's answer), as the approvals queue lists it. Every value
    comes from the stored record and is plain text, never markup: the question and options are the block's own as it
    was asked (analyst-authored), returned whole. The question may echo a bound (fetched) value: ``untrusted_inputs``
    then names where it came from."""

    kind: Literal["prompt"] = "prompt"
    run_id: str
    node_id: str
    node_type: str
    #: The block's name in the run's graph snapshot, and the saved playbook's name, when they have one.
    node_name: Optional[str] = None
    playbook_name: Optional[str] = None
    alert_id: Optional[int] = None
    customer_code: Optional[str] = None
    #: Who launched the run, and whether that is the caller.
    requested_by: str
    self_requested: bool
    #: A change on this run is faked (``PLAYBOOKS_SIMULATE_ENDPOINTS``), never a real one.
    simulated: bool
    #: When the prompt began waiting (ISO UTC): its ``awaiting_since``, else when it was asked, else the run's launch.
    awaiting_since: str
    #: PB-5: when the prompt expires unanswered (ISO UTC) and the seconds left by the server's clock; ``past_window``: it
    #: is past that time on an interrupted run (nothing on a frozen run expires; resuming the run expires it at once).
    expires_at: Optional[str] = None
    expires_in_seconds: Optional[int] = None
    past_window: bool = False
    #: The question as asked and the options an answer must be one of (exactly what the respond route checks).
    question: str
    options: List[str] = Field(default_factory=list)
    #: ``{"question": {block_id, block_name, block_type} | block id}`` when the question carries fetched (untrusted)
    #: data, else None.
    untrusted_inputs: Optional[Dict[str, Any]] = None
    #: Whether the caller may answer it now (the respond route's own rule, ``can_answer_prompt``, on a run not frozen).
    can_answer: bool
    #: The run is interrupted (or a restart left it behind): it must be resumed before the prompt can be answered.
    needs_resume: bool = False
    #: RB-6: why an answer would be refused now (the run's endpoint mode differs from the switch), else None.
    mode_changed: Optional[str] = None


class ApprovalsResponse(BaseModel):
    success: bool = True
    #: Describes ``approvals`` only (prompts have their own count).
    message: str = ""
    approvals: List[ApprovalItemOut] = Field(default_factory=list)
    #: Why ``approvals`` is empty because of who the caller is (no customers, or a role that decides no change), else
    #: None. Prompts can still be listed.
    empty_reason: Optional[str] = None
    #: More approvals matched than are listed (the newest are).
    truncated: bool = False
    #: RB-9: the open prompts (``kind`` 'prompt'): decidable, those the caller may answer; mine, those of runs the caller
    #: launched. Never a prompt of a cancelled, failed or completed run.
    prompts: List[PromptItemOut] = Field(default_factory=list)
    #: RB-9: how many listed prompts the caller may answer, kept apart from the approvals (whose count is unchanged).
    prompt_count: int = 0
    #: RB-9: more prompts matched than are listed (the newest are).
    prompts_truncated: bool = False


class CanvasPoint(BaseModel):
    """A block's position on the canvas (display only)."""

    x: float
    y: float


class SummaryPostedOut(BaseModel):
    """CF-5: who posted a run's summary comment to its alert, and when (ISO UTC; None when the stored marker has none)."""

    by: str
    at: Optional[str] = None


class SummaryRefusalOut(BaseModel):
    """CF-5: a post-summary refused because the run isn't final yet (``summary_not_final``: it is running, awaiting
    a decision, interrupted, or a block is still finishing) or its summary was already posted
    (``summary_already_posted``, with who posted it and when). CoPilot's ``{success, message}`` plus the code."""

    success: bool = False
    message: str
    code: Literal["summary_not_final", "summary_already_posted"]
    summary_posted: Optional[SummaryPostedOut] = None


class RunStatusResponse(BaseModel):
    """A run's live status + per-node results, as the builder polls it."""

    success: bool = True
    #: R18: what a recovery route did (for example, that settling a block resumed the rest of the run). Empty otherwise.
    message: str = ""
    run_id: str
    #: running | awaiting_approval | completed | interrupted | failed | cancelled. ``interrupted`` (R17): a write or change
    #: timed out and may have run, and nothing is still open; not final. R18: a run a backend restart cut reads
    #: ``interrupted`` too; ``POST /runs/{id}/resume`` and ``.../nodes/{node}/settle`` recover it.
    status: str
    #: How the run executed ('live' | 'simulated'), and whether a change action was actually faked (R11).
    mode: str = "live"
    simulated: bool = False
    dry_run: bool = False
    customer_code: Optional[str] = None
    #: The alert the run was launched from — where its write-backs and its posted summary land.
    alert_id: Optional[int] = None
    created_by: Optional[str] = None
    created_at: Optional[str] = None
    completed_at: Optional[str] = None
    node_count: int = 0
    ok_count: int = 0
    nodes: List[NodeRunOut] = Field(default_factory=list)
    #: Per caller (R17), never stored: whether this caller may cancel the run (the launcher, an admin, or a decider of
    #: one of its open blocks, while it is not finished). D33 shows Cancel run only when true.
    can_cancel: bool = False
    #: R17, never stored: how many of the run's blocks are still ``running``. A cancelled run can still have one (an
    #: approved action finishing as its approver), so a client keeps polling while this is above 0, whatever ``status``.
    in_flight: int = 0
    #: RB-8, never stored: the run's blocks waiting for a free slot in this process now (still 'pending' rows), each with
    #: the cap it waits on: ``run_limit`` (the run's own, ``PLAYBOOKS_MAX_PARALLEL_BLOCKS``), ``user_limit`` (the launcher's
    #: other runs) or ``process_limit`` (every playbook running in this CoPilot). A queued block isn't stuck; empty when
    #: nothing waits, or when another process runs the run.
    queued_blocks: Dict[str, str] = Field(default_factory=dict)
    #: R18, per caller and never stored: whether this caller may resume the run (it is ``interrupted``, they are its
    #: launcher, an admin or a decider of one of its blocks, and a resume would move something: not when every block left
    #: waits for Re-run/Skip, its host lock or its background finish, which ``needs_settle``, ``waiting_for_lock`` and
    #: ``still_finishing`` then name; never while ``mode_changed`` is set).
    can_resume: bool = False
    #: R47, never stored: why no change on this run can be approved, resumed or settled now (its recorded endpoint mode,
    #: live or simulated, differs from the switch as it is now), or None. A fixed text naming both modes; Deny and
    #: Withdraw stay open, so a card shows the reason instead of an Approve the route would refuse ('mode_changed').
    mode_changed: Optional[str] = None
    #: R18, on an interrupted run: what interrupted it, ``restart`` | ``timeout`` | ``both``, for the banner's wording.
    interrupted_by: Optional[str] = None
    #: R18, on an interrupted run the caller may recover: the interrupted writes that need Re-run or Skip first, the
    #: interrupted change actions waiting for their own host lock (block id → when it expires, ISO UTC, or None when the
    #: lock store couldn't be read), and the interrupted blocks still finishing in the background.
    needs_settle: List[str] = Field(default_factory=list)
    waiting_for_lock: Dict[str, Optional[str]] = Field(default_factory=dict)
    still_finishing: List[str] = Field(default_factory=list)
    #: R18: when the backend last showed it was working on the run (ISO, UTC).
    heartbeat_at: Optional[str] = None
    #: The saved playbook's name the run was launched from, when the graph carried one.
    playbook_name: Optional[str] = None
    #: The graph the run executed (sub-playbooks expanded as run), as stored at launch, without its canvas layout.
    #: None if unreadable.
    graph: Optional[Dict[str, Any]] = None
    #: The entity values the run resolved its bindings from.
    entities: Dict[str, str] = Field(default_factory=dict)
    #: R19: the canvas positions the run was launched from, ``{block id: {"x", "y"}}``. Empty for a run launched
    #: without positions (every run before R19); blocks a sub-playbook inlined (``sp/x``) have none. Only the
    #: positions: the flow direction the run was launched with is ``graph.meta.layout`` (a different thing that
    #: shares the word), returned inside ``graph``.
    layout: Dict[str, CanvasPoint] = Field(default_factory=dict)
    #: CF-5: who posted the run's summary comment to its alert and when, kept in the run's ``graph_snapshot`` (so it
    #: survives reloads and sessions); None = not posted. A run's summary is posted at most once.
    summary_posted: Optional[SummaryPostedOut] = None
    #: SB-3: on the answer of ``POST .../shuffle_outcome`` only: how Shuffle's record settled the block (``ok``: it
    #: finished and its normal path runs; ``failed``: it ended with no step done and its failure path runs;
    #: ``unchanged``: Shuffle can't tell yet, nothing changed). None on every other answer.
    shuffle_outcome: Optional[Literal["ok", "failed", "unchanged"]] = None


# --- Phase 1: alert context ------------------------------------------------------------------
# The builder, launched from an alert, pre-fills its entity inputs from the alert. Each entity
# carries where it came from (``source``) so the UI can show provenance — no invented placeholders.


class AlertEntityOut(BaseModel):
    #: ``host`` | ``ip`` | ``domain`` | ``hash`` | ``url`` | ``user`` | ``cve`` …
    type: str
    value: str
    #: Human-readable provenance, e.g. ``"asset"``, ``"ioc: IP"``, ``"correlation"``, or ``"context: <field>"`` for a value
    #: read from the alert's stored event data (``incident_management_alertcontext.context``).
    source: str


class AlertContextAsset(BaseModel):
    """A host on the alert — the target the Velociraptor collect node runs against."""

    hostname: str
    agent_id: Optional[str] = None
    velociraptor_id: Optional[str] = None
    #: The enrolled host's OS (from the agents table), so the builder can default the collect/action
    #: catalogue filter to the right platform. ``None`` when the host is not enrolled.
    os: Optional[str] = None
    #: ``"collector"`` for the Wazuh manager (agent ``000``) that received or forwarded the event (Office 365, syslog),
    #: never the endpoint the event is about: such an asset is never a host entity. ``None`` for an ordinary asset.
    role: Optional[str] = None


class AlertContextOut(BaseModel):
    alert_id: int
    alert_name: str
    source: Optional[str] = None
    customer_code: str
    status: Optional[str] = None
    created: Optional[str] = None
    #: Deduplicated entities extracted from the alert's assets and IOCs, with provenance.
    entities: List[AlertEntityOut] = Field(default_factory=list)
    assets: List[AlertContextAsset] = Field(default_factory=list)
    #: PB-10: how many of the alert's IOCs (of a type the builder reads) were dropped as run inputs: a hidden character,
    #: past the length cap, or not shaped like their type. A count only: the values are never sent.
    dropped_iocs: int = 0


class AlertContextResponse(BaseModel):
    success: bool = True
    message: str = ""
    context: Optional[AlertContextOut] = None


# --- D14: pick lists for typed inputs ----------------------------------------------------------
#: The lists ``GET /pickers`` answers (``truncated`` / ``unavailable`` name them).
PickerList = Literal["event_sources", "assignees", "tags"]


class PickerEventSource(BaseModel):
    name: str
    enabled: bool


class PickerAssignee(BaseModel):
    username: str
    role: Literal["admin", "analyst", "responder"]


class PickersResponse(BaseModel):
    """Pick lists for one customer. Names only: no field here can carry an email, an index pattern, a URL or a
    credential. ``truncated`` names a list cut at its cap; ``unavailable`` a list that could not be read."""

    success: bool = True
    message: str = ""
    customer_code: str
    event_sources: List[PickerEventSource] = Field(default_factory=list)
    assignees: List[PickerAssignee] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    truncated: List[PickerList] = Field(default_factory=list)
    unavailable: List[PickerList] = Field(default_factory=list)


# --- Phase 2: Velociraptor collect catalogue -------------------------------------------------
# The artifacts an analyst may collect (the ``ANALYST_ARTIFACTS`` allowlist), classified and given a
# friendly name. The real Velociraptor name is what actually runs; ``label`` is only for display.


class CatalogParam(BaseModel):
    name: str
    label: str
    type: Optional[str] = None
    default: Optional[Union[str, bool]] = None
    description: Optional[str] = None


class CatalogArtifact(BaseModel):
    #: The real Velociraptor artifact name — what is executed.
    name: str
    #: The friendly display name (humanised, or an operator override).
    label: str
    category: str
    #: ``Windows`` | ``Linux`` | ``MacOS`` | ``Generic``.
    os: str
    description: Optional[str] = None
    #: The parameters this caller may set. Read live, a privileged caller (admin/responder) gets every
    #: parameter the artifact declares and an analyst the allowlist's subset of them; on the allowlist
    #: fallback (and in simulate mode) every role gets the allowlist's parameter names.
    parameters: List[CatalogParam] = Field(default_factory=list)
    #: On the reviewed ``ANALYST_ARTIFACTS`` allowlist, so an analyst can collect it too.
    analyst_allowed: bool = False


class ArtifactCatalogResponse(BaseModel):
    success: bool = True
    message: str = ""
    artifacts: List[CatalogArtifact] = Field(default_factory=list)
    #: Where the list came from: the live Velociraptor server, the analyst allowlist (fallback), or
    #: the allowlist in simulate mode (no server asked).
    source: Literal["live", "allowlist", "simulated"] = "live"
    #: True when the live server could not be used and the allowlist is shown instead.
    degraded: bool = False
    #: Why the list is degraded: a fixed text, never exception text.
    degraded_reason: Optional[str] = None


# --- CoPilot Actions catalogue (remediation/response scripts run via Velociraptor) ------------
# A CoPilot Action is a vetted response script (kill a process, block an IP, isolate a host, pull
# triage…) from the SOCFortress catalogue. The builder offers them in the ``copilot_action`` node — a
# change action, behind approval — with the action's own parameters rendered as fields.


class CopilotActionParam(BaseModel):
    name: str
    label: str
    type: Optional[str] = None
    required: bool = False
    description: Optional[str] = None
    #: A fixed set of allowed values (rendered as a dropdown), when the action declares one.
    enum: Optional[List[str]] = None
    default: Optional[str] = None


class CopilotActionItem(BaseModel):
    #: The real action name — what is executed.
    name: str
    description: str = ""
    technology: Optional[str] = None
    category: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    #: The parameters an analyst may set for this action (name/type/required/enum), rendered as fields.
    parameters: List[CopilotActionParam] = Field(default_factory=list)
    #: A readable label ("Firewall IP block"); ``name`` stays the identity and what is executed.
    display_name: str = ""
    version: Optional[str] = None
    #: ISO 8601, UTC.
    last_updated: Optional[str] = None
    script_name: Optional[str] = None
    #: The action's source repository: https only, else None.
    repo_url: Optional[str] = None


class CopilotActionCatalogResponse(BaseModel):
    success: bool = True
    message: str = ""
    actions: List[CopilotActionItem] = Field(default_factory=list)
    #: ``ok``; ``not_configured`` (no COPILOT_API_KEY); ``unavailable`` (the inventory could not be read).
    status: Literal["ok", "not_configured", "unavailable"] = "ok"
    #: Why the status is not ``ok``: a fixed text, never upstream or exception text.
    status_reason: Optional[str] = None
    #: When the inventory shown was read (ISO 8601, UTC).
    fetched_at: Optional[str] = None
    #: The unfiltered inventory size.
    total: int = 0


# --- SH1: a customer's Shuffle catalogue (every string is Shuffle's: untrusted text) ---------------------------------

ShuffleRisk = Literal["read", "write", "change"]


class ShuffleHints(BaseModel):
    """Shuffle's safety hints for an action (``None`` = Shuffle gave none)."""

    read_only: Optional[bool] = None
    destructive: Optional[bool] = None
    idempotent: Optional[bool] = None
    open_world: Optional[bool] = None


class ShuffleCredential(BaseModel):
    """A saved Shuffle credential: its id and label only (never its fields)."""

    id: str
    label: str


class ShuffleAction(BaseModel):
    name: str
    title: str
    description: str = ""
    #: The action's inputs as a JSON Schema object (cleaned and bounded; secret-named inputs left out).
    input_schema: Dict[str, Any] = Field(default_factory=dict)
    #: From Shuffle's hints: read-only → read, destructive → change, any other → write, none → change.
    risk: ShuffleRisk
    hints: ShuffleHints = Field(default_factory=ShuffleHints)
    #: The block type that runs it (``shuffle_action_<risk>``).
    block_type: str
    #: RB-17: the inputs (names only, never a value) that say where a request goes or who receives it, judged with
    #: ``domain.shuffle.is_destination_input`` in this action's own context: a read or write block naming this action
    #: refuses fetched data bound to ``arg.<name>`` for them. Body inputs (CF-B1) are not listed.
    destination_inputs: List[str] = Field(default_factory=list)


class ShuffleApp(BaseModel):
    app_id: str
    name: str
    version: str = ""
    categories: List[str] = Field(default_factory=list)
    credential_required: bool = False
    credentials: List[ShuffleCredential] = Field(default_factory=list)
    actions: List[ShuffleAction] = Field(default_factory=list)
    #: True when the app's actions could not be read just now (its list is empty for that reason).
    actions_error: bool = False
    #: SB-25: the app is listed but CoPilot didn't read its actions (the organization has more apps, or larger ones, than
    #: one catalogue read reads actions for): its list is empty for that reason, and a block on it is refused.
    actions_unread: bool = False
    #: How many of the app's actions CoPilot does not offer (they run code, need a secret input, or can't be described).
    excluded_actions: int = 0
    #: SH7a: the Shuffle page where an admin saves this app's credential, only when the app needs one and none is saved
    #: (CoPilot never takes a credential itself).
    credential_setup_url: Optional[str] = None


class ShuffleWorkflowStep(BaseModel):
    """SH3: one step of a Shuffle workflow: its label, app and action (Shuffle's text) and its risk from the app's hints
    (a step CoPilot can't judge, or that runs code: change)."""

    label: str
    app: str
    action: str
    risk: ShuffleRisk


class ShuffleWorkflowStepKey(BaseModel):
    """SB-16: the key a step of ``steps_detail`` (same index) reads under in a run block's ``step_results``
    (``step_results.<key>.result``), its label as it made the key, and whether another step has the same label (then
    the keys are numbered ``_2``, ``_3`` in the workflow's order)."""

    key: str
    label: str
    duplicate_label: bool = False


class ShuffleWorkflow(BaseModel):
    id: str
    name: str
    description: str = ""
    steps: int = 0
    apps: List[str] = Field(default_factory=list)
    triggers: List[str] = Field(default_factory=list)
    #: The riskiest of its actions' (an unknown one, code, a subflow or an empty workflow → change).
    risk: ShuffleRisk
    #: The block type that runs it (``shuffle_workflow_<risk>``).
    block_type: str
    #: True when an app one of its steps uses could not be read just now, so ``risk`` is only a guess (``change``);
    #: launching or running it waits until Shuffle can be read.
    risk_unchecked: bool = False
    #: SH3: each step in Shuffle's order, with its own risk.
    steps_detail: List[ShuffleWorkflowStep] = Field(default_factory=list)
    #: SB-16: the key each step of ``steps_detail`` (same index) reads under in a run block's ``step_results``.
    step_keys: List[ShuffleWorkflowStepKey] = Field(default_factory=list)
    #: SB-2: why ``risk`` is a change beyond its steps' actions (fixed texts: it runs Shuffle template code, or it is too
    #: large for CoPilot to read every step).
    risk_reasons: List[str] = Field(default_factory=list)
    #: SB-2: the names of CoPilot's argument keys a step sends to a destination (an address, recipient, URL or header),
    #: never a value. A read or write block refuses fetched data in them.
    dest_keys: List[str] = Field(default_factory=list)
    #: SB-2: a step sends the whole argument (or another step's output) to a destination: no argument may be fetched data.
    whole_argument_to_destination: bool = False


class ShuffleEnvironment(BaseModel):
    """SH3: a runner (environment) of the customer's Shuffle organization. ``online`` is ``None`` for a cloud runner or
    one Shuffle gives no checkin for, else whether it checked in within the last 5 minutes. ``default`` is Shuffle's
    own org-default flag; a block with no runner set uses the runner the org's workflows use most for its app, else the
    default, else ``Cloud``. Archived runners are never listed."""

    name: str
    type: Literal["cloud", "onprem"]
    online: Optional[bool] = None
    default: bool = False


class ShuffleEnvironmentsResponse(BaseModel):
    success: bool = True
    message: str = ""
    environments: List[ShuffleEnvironment] = Field(default_factory=list)
    #: SB-1: this customer's Shuffle org is shared with another customer and CoPilot uses it only under
    #: ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG`` (apps on Shuffle Cloud or a named runner, never its workflows).
    shared: bool = False


class ShuffleStatusResponse(BaseModel):
    success: bool = True
    message: str = ""
    available: bool = False
    #: Why it isn't available: a fixed text, never Shuffle's.
    reason: Optional[str] = None
    apps_count: int = 0
    #: SH3: Shuffle is refusing this organization's runs (its app-run limit): known from a run it refused in the last 15
    #: minutes, or from what ``GET /getinfo`` says of the organization's usage. ``runs_blocked_reason`` is a fixed text.
    runs_blocked: bool = False
    runs_blocked_reason: Optional[str] = None
    #: SB-1: this customer's Shuffle org is shared with another customer (another customer's mapping, or the Shuffle
    #: connector's own org). ``shared_reason`` is a fixed text: CoPilot won't use it (``available`` false), or, under
    #: ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG``, what it still does with it.
    shared: bool = False
    shared_reason: Optional[str] = None


class ShuffleCredentialCheck(BaseModel):
    """SB-8: a saved credential as the re-check read it: id, label, and ``valid`` as Shuffle reports it (``None``: not
    checked, or Shuffle doesn't say; CoPilot never guesses). Never its fields."""

    id: str
    label: str
    valid: Optional[bool] = None


class ShuffleCredentialApp(BaseModel):
    """SB-8: one app of the customer's Shuffle and its credentials after a re-check. ``credential_required`` and
    ``ready`` are ``None`` when no catalogue was cached to say; ``credential_setup_url`` is Shuffle's page to add one,
    only while one is needed and none is saved."""

    app_id: str
    name: str
    version: str = ""
    credential_required: Optional[bool] = None
    credentials: List[ShuffleCredentialCheck] = Field(default_factory=list)
    ready: Optional[bool] = None
    credential_setup_url: Optional[str] = None


class ShuffleCredentialRecheckResponse(BaseModel):
    """SB-8: ``POST /shuffle/credentials/recheck``. ``message`` is a fixed text; ``cached`` when the re-check made moments
    ago was served again (Shuffle not asked); ``next_recheck_in_seconds`` until Shuffle may be asked again;
    ``catalogue_updated`` when the cached catalogue now carries these credentials. Never a key or an org id."""

    success: bool = True
    message: str = ""
    apps: List[ShuffleCredentialApp] = Field(default_factory=list)
    checked_at: datetime
    cached: bool = False
    next_recheck_in_seconds: int = 0
    catalogue_updated: bool = False
    shared: bool = False


class ShuffleCategoryLabel(BaseModel):
    """SH7b: one of Shuffle's labels for a tool category, and the action of this customer's chosen app it resolves to now
    (``None``: none; ``ambiguous``: several, so a block naming it is refused)."""

    label: str
    action: Optional[str] = None
    risk: Optional[ShuffleRisk] = None
    #: The Shuffle block type to place for it (from ``risk``; a weaker one is refused); ``None`` with no action.
    block_type: Optional[str] = None
    ambiguous: bool = False
    #: Not in Shuffle's vocabulary for the category: a label the chosen app's own actions carry.
    extra: bool = False


class ShuffleCategory(BaseModel):
    """SH7b: a tool category ("Any EDR") and the app this customer's Shuffle chose for it (``None``: none chosen;
    ``app_installed`` False: chosen, but the org doesn't have it). A block names it ``category:<key>`` +
    ``label:<label>``."""

    category: str
    key: str
    app_id: Optional[str] = None
    app_name: Optional[str] = None
    app_installed: bool = False
    #: The chosen app's actions couldn't be read: no label says what it resolves to (not "no such action").
    actions_unavailable: bool = False
    labels: List[ShuffleCategoryLabel] = Field(default_factory=list)


class ShuffleCatalogueResponse(BaseModel):
    success: bool = True
    message: str = ""
    apps: List[ShuffleApp] = Field(default_factory=list)
    #: SH7b: each tool category and this customer's chosen app for it (empty with ``categories_unavailable`` when
    #: Shuffle's choices couldn't be read; the apps are still listed).
    categories: List[ShuffleCategory] = Field(default_factory=list)
    categories_unavailable: bool = False
    #: SB-22: why the choices are not listed when that is CoPilot's rule rather than a failed read (a fixed text, never
    #: Shuffle's): a shared org (``SHARED_ORG_CATEGORY``), or one shared only because Shuffle couldn't say whether it has
    #: sub-organizations (``ORG_FAMILY_UNKNOWN``, retryable). ``None`` otherwise, so a failed read still reads as one.
    categories_reason: Optional[str] = None
    #: SB-1: this customer's Shuffle org is shared with another customer and CoPilot uses it only under
    #: ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG`` (apps on Shuffle Cloud or a named runner, never its workflows).
    shared: bool = False
    #: SB-25: the organization lists more apps than CoPilot keeps (2000); ``apps_left_out`` is how many were left out.
    truncated: bool = False
    apps_left_out: int = 0
    #: SB-25: how many listed apps carry ``actions_unread`` (counts, never Shuffle's text).
    actions_unread_apps: int = 0


class ShuffleWorkflowsResponse(BaseModel):
    success: bool = True
    message: str = ""
    workflows: List[ShuffleWorkflow] = Field(default_factory=list)
    #: SB-1: this customer's Shuffle org is shared with another customer and CoPilot uses it only under
    #: ``PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG`` (apps on Shuffle Cloud or a named runner, never its workflows).
    shared: bool = False


# --- SB-17: a read-only browse of the customer's Shuffle datastore (every string is Shuffle's: untrusted text) --------


class ShuffleDatastoreCategoryOut(BaseModel):
    """One datastore category of the customer's org, as Shuffle stores it (``default``: keys with no category)."""

    name: str
    #: How many of the newest keys read hold this category; ``None`` when none was seen (never 0: it may hold older ones).
    keys_seen: Optional[int] = None
    #: A datastore write block may use it (``copilot`` or ``copilot_<name>``, not named like a secret).
    writable: bool
    #: A datastore delete block may use it (``copilot`` or ``copilot_<name>``; a secret-named one included: removing a
    #: stale secret is allowed).
    deletable: bool = False
    #: SB-10: named like a secret, so its values are never shown.
    values_hidden: bool
    uncategorised: bool = False


class ShuffleDatastoreCategoriesResponse(BaseModel):
    success: bool = True
    message: str = ""
    categories: List[ShuffleDatastoreCategoryOut] = Field(default_factory=list)
    #: The org's keys counted (the newest ``CATEGORY_SCAN_TOP`` at most; 0 when counts aren't available).
    scanned: int = 0
    #: The scan read as many keys as it asked for, so older keys were not counted. False never proves every key was seen:
    #: Shuffle can answer from a list it keeps for up to 30 minutes.
    scan_full: bool = False
    counts_available: bool = True
    counts_note: str = ""
    truncated: bool = False
    #: Category names not listed because their shape or a secret in them would be shown (restricted ones aren't counted).
    hidden_categories: int = 0
    listed_by_shuffle: int = 0
    default_category: str = "copilot"
    checked_at: str = ""
    shared: bool = False


class ShuffleDatastoreKeyOut(BaseModel):
    """One key of a category: its name, when it was edited, its value's size and kind, and a preview of at most 500
    characters (line breaks kept). Never the whole value, its authorization, workflow, execution or org."""

    key: str
    #: The name is longer than CoPilot shows (``key`` is its first ``BROWSE_KEY_MAX`` characters).
    key_truncated: bool = False
    #: Shuffle's ``edited`` (epoch seconds), ``None`` when it gave none.
    edited: Optional[int] = None
    value_bytes: int
    preview: str = ""
    preview_truncated: bool = False
    value_kind: Optional[Literal["json_object", "json_array", "text", "empty"]] = None
    #: SB-10: stored under a key or category named like a secret, so the preview is empty.
    value_redacted: bool = False
    value_redacted_reason: Optional[str] = None
    #: A datastore read block can name this key (else ``read_problem`` says why).
    readable: bool
    read_problem: Optional[str] = None
    #: A datastore delete block can name this key in this category (else ``delete_problem`` says why).
    deletable: bool = False
    delete_problem: Optional[str] = None


class ShuffleDatastoreKeysResponse(BaseModel):
    success: bool = True
    message: str = ""
    category: str
    keys: List[ShuffleDatastoreKeyOut] = Field(default_factory=list)
    count: int = 0
    #: Entries Shuffle returned that were not this org's of this category (never shown).
    skipped: int = 0
    #: CoPilot's token for the next page (opaque; valid about 15 minutes for this customer and category).
    next_cursor: Optional[str] = None
    more: bool = False
    depth_limited: bool = False
    depth_note: Optional[str] = None
    order_note: str = ""
    #: What this category's listing means (``default`` on OpenSearch: found among the org's keys of every category).
    category_note: Optional[str] = None
    #: No next page, but Shuffle's answer was short, which can be its 30-minute list cache: older keys may exist.
    end_uncertain: bool = False
    end_note: Optional[str] = None
    #: Shuffle's answer was too large, so this page was read with fewer keys; the next page goes on from here.
    page_shortened: bool = False
    page_note: Optional[str] = None
    shared: bool = False


# --- SB-28: the customer org's Shuffle notifications (read only; every string Shuffle's, scrubbed: untrusted text) ----


class ShuffleNotificationOut(BaseModel):
    """One notification of the customer's Shuffle organization (a failed run, an app error, ...), copied field by
    field. Never the organization's id or name, a user's id or address, a URL's query or an authorization."""

    id: Optional[str] = None
    title: str = ""
    #: At most 1,000 characters (``truncated`` when cut).
    description: str = ""
    #: ``critical``, ``high``, ``medium``, ``low`` or ``info``; ``None`` for anything else.
    severity: Optional[str] = None
    #: ISO 8601 UTC times.
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    read: bool = False
    #: How many times Shuffle recorded it.
    amount: int = 0
    workflow_id: Optional[str] = None
    #: From CoPilot's cached workflow list only (``None`` when not cached).
    workflow_name: Optional[str] = None
    #: The item's own, else read from the ``/workflows/<id>?execution_id=..&node=..`` link Shuffle's own failure
    #: notifications carry (they set no other field for it); each an id of Shuffle's.
    execution_id: Optional[str] = None
    #: The failed step's id (Shuffle's ``node_id``, else the link's ``node``).
    node_id: Optional[str] = None
    app_name: Optional[str] = None
    action_name: Optional[str] = None
    node_label: Optional[str] = None
    failure_reason: str = ""
    #: Shuffle's UI and the link's path, plus only its checked ``execution_id``, ``view=executions`` and ``node`` on a
    #: ``/workflows/<id>`` link (so it opens that run); ``None`` for another host or a path CoPilot doesn't accept.
    reference_url: Optional[str] = None
    #: A text of this notification was longer than CoPilot shows and was cut.
    truncated: bool = False


class ShuffleNotificationsResponse(BaseModel):
    success: bool = True
    message: str = ""
    notifications: List[ShuffleNotificationOut] = Field(default_factory=list)
    count: int = 0
    limit: int = 20
    #: This organization's notifications Shuffle listed (the page holds at most ``limit`` of them, newest first).
    listed: int = 0
    more: bool = False
    #: Items Shuffle answered that were not shown: another organization's (or naming none), and a user's personal ones.
    dropped: int = 0
    #: Of ``dropped``, the personal ones (one Shuffle user's own, of this organization or another).
    dropped_personal: int = 0
    #: This organization's unread notifications among those listed.
    unread_count: int = 0
    #: Shuffle's whole list was too large, so only its unread notifications were read.
    unread_only: bool = False
    note: str = ""
    checked_at: str = ""


# --- SB-26: the customer org's Shuffle files (every string is Shuffle's: untrusted text) ------------------------------


class ShuffleFileOut(BaseModel):
    """One file of the customer's Shuffle organization, copied field by field and scrubbed. Never the organization's id,
    the storage URL or path, who created or edited it, its distribution or its access times."""

    id: str
    filename: str = ""
    #: The Shuffle namespace (folder); ``default`` for none.
    namespace: str = "default"
    #: ``active``, ``deleted``, ``uploading``, ``created`` or ``unknown``.
    status: str = "unknown"
    content_type: Optional[str] = None
    #: Bytes, as Shuffle records it.
    size: Optional[int] = None
    #: ISO 8601 UTC times.
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    workflow_id: Optional[str] = None
    #: From CoPilot's cached workflow list only (``None`` when not cached).
    workflow_name: Optional[str] = None
    #: At most 1,000 characters (``truncated`` when cut).
    description: str = ""
    tags: List[str] = Field(default_factory=list)
    shuffle_md5: Optional[str] = None
    shuffle_sha256: Optional[str] = None
    #: Its content can be read (the file is ``active``).
    readable: bool = False
    #: A text of this file was longer than CoPilot shows and was cut.
    truncated: bool = False


class ShuffleFilesResponse(BaseModel):
    success: bool = True
    message: str = ""
    files: List[ShuffleFileOut] = Field(default_factory=list)
    count: int = 0
    limit: int = 20
    #: The namespace the list was narrowed to (``None``: every namespace).
    namespace: Optional[str] = None
    #: The namespaces of this organization's files (never Shuffle's own list, which may name a parent org's).
    namespaces: List[str] = Field(default_factory=list)
    #: This organization's files the filter kept (the page holds at most ``limit`` of them, newest first).
    listed: int = 0
    more: bool = False
    #: Items Shuffle answered that were not shown: another organization's (or naming none), malformed or repeated.
    dropped: int = 0
    #: This organization's deleted files, left out.
    inactive: int = 0
    note: str = ""
    checked_at: str = ""


# --- SH7a: Shuffle's public app library (every string is the library's or Shuffle's: untrusted text) -----------------


class ShuffleLibraryApp(BaseModel):
    """One app of Shuffle's public library. ``installed``/``app_id``/``credential_required`` are this customer's Shuffle
    organization's (``credential_required`` is ``None`` for an app the organization doesn't have)."""

    library_id: str
    name: str
    description: Optional[str] = None
    categories: List[str] = Field(default_factory=list)
    labels: List[str] = Field(default_factory=list)
    image_url: Optional[str] = None
    verified: bool = False
    installed: bool = False
    app_id: Optional[str] = None
    actions_count: Optional[int] = None
    credential_required: Optional[bool] = None


class ShuffleLibraryFacets(BaseModel):
    """How many of the matching apps carry each category and action label (the library's own counts)."""

    categories: Dict[str, int] = Field(default_factory=dict)
    labels: Dict[str, int] = Field(default_factory=dict)


class ShuffleLibraryResponse(BaseModel):
    success: bool = True
    message: str = ""
    apps: List[ShuffleLibraryApp] = Field(default_factory=list)
    total: int = 0
    page: int = 0
    has_more: bool = False
    facets: ShuffleLibraryFacets = Field(default_factory=ShuffleLibraryFacets)
    #: The customer's Shuffle couldn't list its apps: every ``installed`` is ``False`` and unknown (``installed_note``
    #: says why, a fixed text).
    installed_unknown: bool = False
    installed_note: Optional[str] = None
    #: How many apps the public library has, and whether CoPilot's copy holds fewer (a read the library cut short, e.g.
    #: rate-limited: the rest is read on the next refresh, about every 15 minutes until whole). Search covers the copy.
    library_total: int = 0
    library_partial: bool = False


class ShuffleLibraryParam(BaseModel):
    """An action's input: its name and whether it is required (never a value, a default or an example)."""

    name: str
    required: bool = False


class ShuffleLibraryAction(BaseModel):
    name: str
    label: str
    description: Optional[str] = None
    parameters: List[ShuffleLibraryParam] = Field(default_factory=list)
    #: More inputs than the preview lists (the first 100 are listed).
    parameters_truncated: bool = False
    #: CoPilot will not offer it (it runs code, needs a secret input, or has a name CoPilot can't use);
    #: ``excluded_reason`` says which.
    excluded: bool = False
    excluded_reason: Optional[str] = None
    #: Inputs that choose where a request goes or who receives it.
    destination_inputs: List[str] = Field(default_factory=list)
    #: Unknown until the app is in the customer's Shuffle (its risk comes from the activated app's safety hints).
    risk: Optional[ShuffleRisk] = None


class ShuffleLibraryAppDetail(BaseModel):
    library_id: str
    name: str
    description: Optional[str] = None
    categories: List[str] = Field(default_factory=list)
    installed: bool = False
    app_id: Optional[str] = None
    credential_required: Optional[bool] = None
    actions: List[ShuffleLibraryAction] = Field(default_factory=list)
    actions_truncated: bool = False
    risk_note: str = ""


class ShuffleLibraryPreviewResponse(BaseModel):
    success: bool = True
    message: str = ""
    app: ShuffleLibraryAppDetail


class ShuffleLibraryChangeResponse(BaseModel):
    """An app added to (or removed from) the customer's Shuffle organization. ``playbooks``: the saved playbooks that use
    the app (a removal made with ``force``)."""

    success: bool = True
    message: str = ""
    app_id: Optional[str] = None
    name: str = ""
    library_id: str
    playbooks: List[str] = Field(default_factory=list)


# --- Phase 6: the saved-playbook library -----------------------------------------------------


class PlaybookSummary(BaseModel):
    #: ``"<int>"`` for a saved playbook, ``"template:<slug>"`` for a built-in starter template.
    id: str
    name: str
    description: str = ""
    tags: List[str] = Field(default_factory=list)
    customer_code: Optional[str] = None
    #: #1473: where a template comes from: ``builtin``, ``socfortress`` (SOCFortress's template repo) or ``customer``
    #: (the customer's own repo, ``customer_code`` naming it); null for a saved playbook.
    source: Optional[str] = None
    #: #1473: a repo template's repo (``owner/name``) and its folder in it; null otherwise.
    source_repo: Optional[str] = None
    source_path: Optional[str] = None
    enabled: bool = True
    is_template: bool = False
    node_count: int = 0
    #: When listed for an alert: the playbook uses at least one entity the alert provides (a starter template must also
    #: fit the alert's source and hosts, ``domain.scenarios.template_fit_score``).
    suggested: bool = False
    #: PB-1: a suggested starter template's fit, higher first (a vendor match, then a host OS match, then the entity types
    #: shared); ``null`` for anything not suggested and for saved playbooks. Computed per request, never stored.
    suggest_score: Optional[int] = None
    #: PB-7: a suggested starter template the alert's own detection (its name) points to (``domain.detection_hints``);
    #: its score includes ``DETECTION_MATCH_SCORE``. PB-11: also kept on a template that is not suggested because its
    #: Shuffle step can't run for this customer. False for anything else; computed per request, never stored.
    detection_match: bool = False
    created_by: Optional[str] = None
    updated_at: Optional[str] = None
    #: R20: how many saved playbooks (of any customer, disabled ones too) name this one in a sub-playbook block.
    #: Counted, never named; a playbook naming itself is not counted. Computed from the stored graphs, never stored.
    used_by: int = 0
    #: SH5: a starter template that runs Shuffle blocks (it needs the customer's Shuffle org). Never stored.
    requires_shuffle: bool = False
    #: SH5: the exact Shuffle app names the template's blocks name (``name:<App>``); empty for anything else. Never stored.
    requires_shuffle_apps: List[str] = Field(default_factory=list)
    #: SH5: when the library is listed for a customer, which of ``requires_shuffle_apps`` that customer's Shuffle org
    #: lacks (``[]``: none); ``null`` when unknown (no customer named, or Shuffle not read in time). Computed per request.
    shuffle_missing_apps: Optional[List[str]] = None
    #: SH5 review: when listed for a customer, whether it has a Shuffle set up at all (``false``: none configured or no
    #: org mapped, so no Shuffle template can run, an app-free one included); ``null`` when unknown. Computed per request.
    shuffle_available: Optional[bool] = None
    #: SH5 review: which of ``requires_shuffle_apps`` the customer's org has but can't run (the app needs a saved
    #: credential and has none: a Shuffle admin must add one); ``null`` when unknown. Computed per request.
    shuffle_unready_apps: Optional[List[str]] = None
    #: SB-25: which of ``requires_shuffle_apps`` the customer's org has but CoPilot didn't read the actions of (the org has
    #: more apps, or larger ones, than one catalogue read reads actions for): the template's blocks on them are refused
    #: (``shuffle_actions_unread``) and can't be checked; ``null`` when unknown. Computed per request.
    shuffle_unchecked_apps: Optional[List[str]] = None
    #: SH7b: the tool categories the template's "any tool" blocks name (``category:<Category>``), by display name
    #: (``EDR``); empty for anything else. Never stored.
    requires_shuffle_categories: List[str] = Field(default_factory=list)
    #: SH7b: when listed for a customer, which of ``requires_shuffle_categories`` that customer's Shuffle has no usable
    #: tool for (none chosen, or the chosen app not activated in its org; ``[]``: none); ``null`` when unknown.
    shuffle_missing_categories: Optional[List[str]] = None
    #: RB-12: the block types on this playbook's graph, and on the sub-playbooks it names (followed as a launch expands
    #: them: those the caller may use, within its depth and block bounds), that /node-types reports ``available: false``
    #: on this deployment (configuration, not reachability: such a block may still run). Computed per request by the
    #: library listing only, never stored; ``null`` when not computed (a detail, save or update answer, or the check
    #: failed): never read it as "nothing unavailable".
    unavailable_types: Optional[List[str]] = None


class IssueOut(BaseModel):
    """One graph-validation finding (``domain.validate.Issue``), for a 400 body or a save's warnings.

    ``message`` is a fixed text; ``node_id``/``input`` locate the finding without echoing a bound value."""

    code: str
    message: str
    severity: Literal["error", "warning"] = "error"
    node_id: Optional[str] = None
    input: Optional[str] = None


class ValidateResponse(BaseModel):
    """``POST /playbooks/validate`` — every structural issue in a graph, with no side effects."""

    success: bool = True
    message: str = ""
    #: True when the graph has no error-severity issue (warnings don't block a launch or a save).
    valid: bool
    issues: List[IssueOut] = Field(default_factory=list)


class PlaybookDetail(PlaybookSummary):
    #: The canvas graph: ``{"nodes": [{id, type, position, inputs}], "edges": [...]}``.
    graph: Dict[str, Any] = Field(default_factory=dict)
    #: Non-blocking validation warnings on the saved graph (e.g. a write block inside a for-each).
    warnings: List[IssueOut] = Field(default_factory=list)


class PlaybookSaveRequest(BaseModel):
    """RB-27: every field is bounded, each refused with a fixed text that never echoes the value (a 422): the name by
    its column (255), the description, the tags (count and length) and the graph's compact JSON (``GRAPH_MAX_CHARS``;
    its blocks, links and values are bounded again when the save parses it, a 400 naming the bound)."""

    name: str = Field(json_schema_extra={"maxLength": PLAYBOOK_NAME_MAX_LENGTH})
    description: str = Field(default="", json_schema_extra={"maxLength": PLAYBOOK_DESCRIPTION_MAX})
    graph: Dict[str, Any] = Field(default_factory=dict)
    tags: List[str] = Field(
        default_factory=list,
        json_schema_extra={"maxItems": PLAYBOOK_TAGS_MAX, "items": {"type": "string", "maxLength": PLAYBOOK_TAG_MAX}},
    )
    #: NULL = shared with every customer; a value scopes it to that tenant. Blank (or only spaces) means shared too.
    #: R20: sharing, or changing the customer of a shared playbook, is admin-only. 50 characters, as the column.
    customer_code: Optional[str] = Field(default=None, max_length=50)

    @field_validator("name", mode="before")
    @classmethod
    def _bounded_name(cls, value: Any) -> Any:
        # The column is varchar(255): a longer name was a database error and a 500.
        if isinstance(value, str) and len(value) > PLAYBOOK_NAME_MAX_LENGTH:
            raise ValueError(NAME_TOO_LONG_TEMPLATE.format(max=PLAYBOOK_NAME_MAX_LENGTH))
        return value

    @field_validator("description", mode="before")
    @classmethod
    def _bounded_description(cls, value: Any) -> Any:
        if isinstance(value, str) and len(value) > PLAYBOOK_DESCRIPTION_MAX:
            raise ValueError(DESCRIPTION_TOO_LONG)
        return value

    @field_validator("tags", mode="before")
    @classmethod
    def _bounded_tags(cls, value: Any) -> Any:
        # The count, else the first over-long tag by its position (never its text).
        problem = tags_problem(value)
        if problem is not None:
            raise ValueError(problem)
        return value

    @field_validator("graph", mode="before")
    @classmethod
    def _bounded_graph(cls, value: Any) -> Any:
        if isinstance(value, dict) and json_chars_exceed(value, GRAPH_MAX_CHARS):
            raise ValueError(GRAPH_TOO_LARGE)
        return value


class PlaybookListResponse(BaseModel):
    success: bool = True
    message: str = ""
    playbooks: List[PlaybookSummary] = Field(default_factory=list)
    templates: List[PlaybookSummary] = Field(default_factory=list)
    #: RB-36: more saved playbooks matched than one listing returns (``library.MAX_LIBRARY_ROWS``): only the newest are
    #: in ``playbooks``.
    truncated: bool = False


class PlaybookDetailResponse(BaseModel):
    success: bool = True
    message: str = ""
    playbook: Optional[PlaybookDetail] = None


class PlaybookParentOut(BaseModel):
    """A saved playbook that uses another one as a sub-playbook (R20), one the caller can see. ``name`` and
    ``created_by`` are untrusted text (the library list already shows both for every visible row). ``can_edit`` says
    whether the caller may change it (its creator or an admin), so the UI can say whom to ask otherwise."""

    id: str
    name: str
    created_by: Optional[str] = None
    can_edit: bool = False


class PlaybookInUseOut(BaseModel):
    """The 409 from ``DELETE /library/{id}`` while saved playbooks use it as a sub-playbook, and from ``PUT`` when moving
    it to a customer would break parents outside that customer (R20): CoPilot's
    ``{success, message}`` plus ``code`` (``in_use``, so it can't be confused with another 409), the parents the caller
    can see (``parents``, sorted by name) and how many others there are (``hidden_parents``: counted, never named,
    since they belong to customers the caller can't see). The message is a fixed text with the counts only; the
    names are untrusted text."""

    success: bool = False
    message: str
    code: Literal["in_use"] = "in_use"
    parents: List[PlaybookParentOut] = Field(default_factory=list)
    hidden_parents: int = 0


# --- SB-27: Shuffle's use-cases offered as starter templates ---------------------------------------------------------


class ShuffleUsecaseRefOut(BaseModel):
    """A Shuffle use-case a ``ShuffleUsecaseTemplateOut`` covers. Every string is Shuffle's (untrusted text, scrubbed of
    the key, the org id and anything secret-looking, and bounded); each ``*_cut`` says CoPilot cut that field at its
    ``text_limits`` length."""

    name: str
    group: str = ""
    description: str = ""
    #: The tool category the use-case starts from / ends in (Shuffle's ``type`` / ``last``, lower case when known).
    type: Optional[str] = None
    last: Optional[str] = None
    name_cut: bool = False
    group_cut: bool = False
    description_cut: bool = False
    type_cut: bool = False
    last_cut: bool = False


class ShuffleUsecaseTemplateOut(PlaybookDetail):
    """A CoPilot template offered for Shuffle's use-cases (``GET /shuffle/usecases``): **one per recipe**, listing the
    use-cases it covers (``usecases``). A ``PlaybookDetail`` whose ``graph`` is inline (its ``id``,
    ``shuffle-usecase:<recipe>``, is not a ``/library`` id and can't be named by a sub-playbook block), whose ``name`` and
    ``description`` are CoPilot's fixed recipe texts, and whose blocks are only vetted ones (no change block, nothing
    launches). ``based_on`` names the starter template it copies, which the UI links rather than offering again."""

    source: str = "shuffle_usecase"
    #: The starter template this one copies (``template:<slug>``), or ``null`` for CoPilot's own case recipe.
    based_on: Optional[str] = None
    usecases: List[ShuffleUsecaseRefOut] = Field(default_factory=list)


class ShuffleUsecaseNotOfferedOut(BaseModel):
    """A Shuffle use-case CoPilot doesn't offer: its name, group and categories (Shuffle's text, untrusted and scrubbed;
    ``*_cut`` when CoPilot cut a field), a ``code`` (``usecase_category_unknown``, ``usecase_action_unspecified``,
    ``usecase_source_unsupported``, ``usecase_template_invalid``), a fixed ``reason`` and, for an action CoPilot won't
    infer on an EDR, network or identity tool, the starter template that does it with approval
    (``suggested_template``: ``template:<slug>``, a ``/library`` id)."""

    name: str
    group: str = ""
    type: Optional[str] = None
    last: Optional[str] = None
    name_cut: bool = False
    group_cut: bool = False
    type_cut: bool = False
    last_cut: bool = False
    code: str
    reason: str
    suggested_template: Optional[str] = None


class ShuffleUsecasesResponse(BaseModel):
    """``GET /shuffle/usecases``: the templates offered (``templates``, one per recipe) and the use-cases not offered,
    how many Shuffle listed (``listed``), malformed ones dropped (``dropped``), repeats (``duplicates``), whether the list
    was cut (``truncated``), whether it came from CoPilot's cache (``cached``), a fixed ``note``, when it was answered and
    each text field's length limit (``text_limits``)."""

    success: bool = True
    message: str = ""
    templates: List[ShuffleUsecaseTemplateOut] = Field(default_factory=list)
    not_offered: List[ShuffleUsecaseNotOfferedOut] = Field(default_factory=list)
    listed: int = 0
    dropped: int = 0
    duplicates: int = 0
    truncated: bool = False
    cached: bool = False
    note: str = ""
    checked_at: Optional[str] = None
    #: The field -> the most characters CoPilot keeps of it (``name``, ``group``, ``description``, ``type``, ``last``): where a
    #: field flagged ``*_cut`` was cut.
    text_limits: Dict[str, int] = Field(default_factory=dict)


# --- #1473: template export and template repos ---------------------------------------------------------------------


class TemplateExportRequest(BaseModel):
    """A playbook to export as a template file: what the editor holds (name, description, tags and the saved-graph shape)."""

    name: str = Field(default="", max_length=255)
    description: str = Field(default="", max_length=20000)
    tags: List[str] = Field(default_factory=list)
    graph: Dict[str, Any]


class TemplateExportChangeOut(BaseModel):
    node_id: Optional[str] = None
    input: str
    reason: str


class TemplateExportResponse(BaseModel):
    success: bool = True
    message: str = ""
    #: The template file to download as ``<slug>.json`` (``services.template_files``).
    template: Dict[str, Any]
    #: What the export removed or replaced (block, input, a fixed reason), never the value.
    changes: List[TemplateExportChangeOut] = Field(default_factory=list)


class TemplateRepoRequest(BaseModel):
    """A customer's template repo. ``token`` is write-only: left out or empty, the stored one is kept."""

    repo: str = Field(max_length=201)
    branch: str = Field(default="main", max_length=200)
    token: Optional[str] = Field(default=None, max_length=500)
    enabled: bool = True


class TemplateRepoTestRequest(BaseModel):
    """Test a repo before saving it. Without ``token``, the stored token of ``customer_code``'s repo is used, if any."""

    repo: str = Field(max_length=201)
    branch: str = Field(default="main", max_length=200)
    token: Optional[str] = Field(default=None, max_length=500)
    customer_code: Optional[str] = Field(default=None, max_length=50)
