"""Expand ``subplaybook`` nodes into their referenced playbook's graph — SOAR sub-playbook composition.

A sub-playbook block is authored on the canvas like any other node, but instead of running something it
*stands in for a whole saved playbook*. Before a run executes, ``expand_graph`` replaces every
``subplaybook`` node with the referenced playbook's own nodes — namespaced so ids never collide — and
rewires the flow edges around it: edges into the sub-playbook node feed its entry nodes, edges out of it
come from its terminal nodes. A sub-graph that branches internally has several terminals; when it also has a
downstream, one synthetic ``join`` (OR-merge) ``<prefix>__exit`` is inserted that every terminal feeds, and
the parent's out-edges are bridged from the join — so the parent's next node runs once *any* inner branch
completes (bridging from every terminal would AND them and always-skip the downstream), and (RB-1) only once every
inner branch has settled: an inner change still awaiting approval, or a prompt still unanswered, holds it. A ``NodeRef``
to the sub-playbook block reads a real block, never the synthetic join: its last one (RB-35, below). The expanded graph is then run by
the normal engine, so a sub-playbook's Decisions, approvals, prompts and for-each loops all compose exactly
as if they had been drawn inline.

Design notes:

* **Pure + injectable.** The only outside dependency is ``loader`` — a callable ``id -> graph dict | None``
  (sync or async). The route passes a loader backed by the library service; the tests pass a dict. No DB,
  no globals, so it is unit-tested without any infrastructure.
* **Entities are the inputs.** A sub-playbook shares the parent run's entities (its ``EntityRef`` inputs
  resolve against the same ``{host, ip, user, …}``). That is the natural SOAR default and matches how the
  whole builder already binds. Explicit per-input mapping is a later enhancement; nothing here precludes it.
* **Output = the last block.** An outside ``NodeRef`` (or ``foreach``) pointed at the sub-playbook node is
  repointed to the sub-graph's output block — "the sub-playbook's result" — so downstream bindings keep working
  after inlining. RB-35: when nothing reads the result, or the sub-graph has one end off its failure paths, that is
  the end, as before. When something reads it and the sub-graph can end in several blocks (an inner Decision, a
  parallel fan-out), it is the one block every other block off the failure paths leads to, by link or reference
  (``_output_node``): it settles last, so the reader waits for the whole sub-playbook. Without such a block the
  reading is refused (``SUBPLAYBOOK_RESULT_AMBIGUOUS``, naming only the block): the result would otherwise depend on
  which end sorts first, read a skipped block, or run before an inner branch (an approval) settled. A sub-playbook
  ending in a Join keeps the old rule (the Join is its one end), and a Join has no result: /validate warns about such a
  reader (``join_result_reads``). A refusal carries a ``code`` for /validate's own issue codes and is located on the
  caller's own top-level block (``SubPlaybookError.node_id``), never changing its text.
* **"On failure" edges (CF-7).** Inside a sub-graph they keep their branch when namespaced, and an edge into the
  sub-playbook node bridges to each entry with its branch (a failure edge into it stays one). A failure edge never
  makes its source a non-terminal: a block whose success path ends inside the sub-graph is a terminal beside its
  failure path's end, so the exit join reconverges both. The output block prefers a terminal that is not on a failure
  path anywhere along it (``_on_failure_path``: reached from a failure edge's target without passing a Join). A
  failure edge *out of* the sub-playbook node is refused by validation. A sub-graph without a failure edge expands
  exactly as before.
* **Safety.** Recursion (a playbook that includes itself, directly or transitively) is refused with a clear
  error; a sub-playbook block given a for-each is refused (RB-2, ``LOGIC_IN_FOREACH``: inlining would drop the
  list); nesting depth and total node count are capped. Expansion is recursive, so a sub-playbook that
  itself contains sub-playbooks is fully flattened. Library graphs are saved unvalidated, so each loaded
  graph's size is checked before any per-block work (naming included) and its structure is validated, a
  broken one refused by its playbook id.
* **Bounded work (RB-27).** The caps above bound the *output*; these bound the *work*, which runs on the one event
  loop. One expansion loads, size-checks and shape-checks each playbook id once (``_Expansion.loaded``) and flattens
  it once per nesting depth (``_Expansion.flat``, keyed by id and depth, so the depth rule stays exact; only a
  successful flatten is kept, and it proves its subtree free of recursion), then namespaces that copy per block. Every
  sub-playbook block walked (one that inlines to nothing included) and every load costs one step, at most
  ``MAX_EXPANSION_STEPS``: sub-playbooks of empty sub-playbooks, which no block count catches, are refused with a
  fixed text. Links are capped as blocks are (``MAX_EDGES``: a loaded graph's own, and the bridges a block would add,
  projected before any is built), and so is the expanded graph's weight (``EXPANDED_GRAPH_MAX_CHARS``; a loaded graph
  over ``GRAPH_MAX_CHARS`` is refused by its id). What is *loaded* is bounded too, whatever it inlines: at most
  ``MAX_DISTINCT_SUBPLAYBOOKS`` different playbooks, weighing at most ``LOADED_SUBPLAYBOOKS_MAX_CHARS`` together, each
  measured whole (keys the inlining drops included), so padded rows can't make one request decode and walk hundreds of
  megabytes. The expanded weight counts only what the inlining adds: the top graph's own weight never blames a
  sub-playbook. A loaded graph, a template's included, is never modified: references are repointed on copies
  (``_repoint_refs``). An empty sub-playbook stays a pass-through.
* **Names.** An inlined block's name gets its sub-playbook block's name (or id) and ``__`` as a prefix, is cut
  to 50 characters and kept unique (``_2``, ``_3``…) ignoring case; its notes are cut to 500. Names are display
  only. ``meta`` is kept from the top-level graph only: an inlined playbook's own ``meta`` is dropped.
"""
from __future__ import annotations

import inspect
from typing import Any
from typing import Callable
from typing import Dict
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple

from pydantic import ValidationError

from app.playbooks.domain.block_names import clean_block_name
from app.playbooks.domain.block_names import clean_block_notes
from app.playbooks.domain.block_names import inlined_block_name
from app.playbooks.domain.block_names import is_block_name
from app.playbooks.domain.block_names import unique_block_name
from app.playbooks.domain.graph_limits import EXPANDED_GRAPH_MAX_CHARS
from app.playbooks.domain.graph_limits import EXPANDED_TOO_LARGE
from app.playbooks.domain.graph_limits import EXPANDED_TOO_MANY_LINKS
from app.playbooks.domain.graph_limits import EXPANSION_TOO_MUCH_WORK
from app.playbooks.domain.graph_limits import GRAPH_MAX_CHARS
from app.playbooks.domain.graph_limits import LOADED_SUBPLAYBOOKS_MAX_CHARS
from app.playbooks.domain.graph_limits import MAX_DISTINCT_SUBPLAYBOOKS
from app.playbooks.domain.graph_limits import MAX_EDGES
from app.playbooks.domain.graph_limits import MAX_EXPANSION_STEPS
from app.playbooks.domain.graph_limits import SUBPLAYBOOK_TOO_LARGE
from app.playbooks.domain.graph_limits import SUBPLAYBOOKS_TOO_LARGE_TOGETHER
from app.playbooks.domain.graph_limits import TOO_MANY_SUBPLAYBOOKS
from app.playbooks.domain.graph_limits import json_chars
from app.playbooks.domain.validate import LOGIC_IN_FOREACH
from app.playbooks.schema.playbooks import FAILURE_BRANCH
from app.playbooks.schema.playbooks import PlaybookGraph

#: How deeply sub-playbooks may nest (a chain A→B→C→… of this length), and the ceiling on the fully
#: expanded node count — guards against a pathological or malicious library blowing a run up.
MAX_DEPTH = 5
MAX_NODES = 500

#: The longest a namespaced node id may be. ``ResponsePlaybookNodeRun.node_id`` is ``varchar(64)``, so an
#: id longer than this would pass structural validation and then break at the DB write. Refused here, as a
#: ``SubPlaybookError`` → 400, before any run row is created.
MAX_NODE_ID_LENGTH = 64


def _check_node_id_length(node_id: str) -> None:
    """Refuse a namespaced id that would not fit ``node_run.node_id`` (varchar(64)). The message is fixed
    and value-free — a shared library graph can carry another tenant's block-id text."""
    if len(node_id) > MAX_NODE_ID_LENGTH:
        raise SubPlaybookError(
            f"A sub-playbook block id is too long (over {MAX_NODE_ID_LENGTH} characters) once namespaced. "
            "Reduce the sub-playbook nesting or shorten its block ids.",
        )


class SubPlaybookError(ValueError):
    """A sub-playbook could not be expanded (missing, recursive, too deep, too large, unselected).

    A plain ``ValueError`` subclass so the route can turn it into a 400 with its message.

    RB-35: ``code`` names a refusal /validate reports under its own issue code (``RUN_CUSTOMER_CODE``,
    ``RESULT_AMBIGUOUS_CODE``), else None. ``node_id`` / ``input`` locate it on the caller's own top-level canvas: the
    block that reads an ambiguous result, or the top-level sub-playbook block the refusal came from (input
    ``"playbook"``), set by ``expand_graph``. Neither ever changes the message.
    """

    def __init__(self, message: str, *, code: Optional[str] = None, node_id: Optional[str] = None, input: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.node_id = node_id
        self.input = input


def _binding_node(binding: Any) -> Optional[str]:
    """The upstream node id a binding references (``{"node": "n1", …}``), or ``None`` for anything else."""
    if isinstance(binding, dict) and "node" in binding:
        node = binding.get("node")
        return node if isinstance(node, str) else None
    return None


def _namespace(sub: Dict[str, Any], prefix: str) -> (List[Dict[str, Any]], List[Dict[str, Any]]):
    """Return the sub-graph's nodes and edges with every id prefixed, so an inlined copy never collides
    with the parent (or with a second copy of the same playbook). NodeRef inputs and ``foreach`` targets
    — which only ever point at sibling sub-nodes — are repointed to their prefixed ids too."""
    nodes: List[Dict[str, Any]] = []
    for n in sub.get("nodes", []):
        nn = dict(n)
        nn["id"] = prefix + str(n.get("id", ""))
        inputs: Dict[str, Any] = {}
        for key, binding in (n.get("inputs") or {}).items():
            ref = _binding_node(binding)
            if ref is not None:
                nb = dict(binding)
                nb["node"] = prefix + ref
                inputs[key] = nb
            else:
                inputs[key] = binding
        nn["inputs"] = inputs
        fe = n.get("foreach")
        if isinstance(fe, dict) and isinstance(fe.get("node"), str):
            nn["foreach"] = {**fe, "node": prefix + fe["node"]}
        nodes.append(nn)
    edges: List[Dict[str, Any]] = [
        {**e, "source": prefix + str(e.get("source", "")), "target": prefix + str(e.get("target", ""))} for e in sub.get("edges", [])
    ]
    return nodes, edges


def _name_inlined(sub_nodes: List[Dict[str, Any]], sp: Dict[str, Any], sp_id: str, nodes: List[Dict[str, Any]]) -> None:
    """Name the inlined copies (``_namespace``'s, never the loaded templates): ``<outer>__<inner>``, cut to
    the maximum and unique ignoring case against every other block in the graph. Only keys that are present
    are touched, so a graph with no names gains none."""
    name_prefix = clean_block_name(sp.get("name")) or clean_block_name(sp_id) or "subplaybook"
    taken = {n["name"].lower() for n in nodes if n is not sp and is_block_name(n.get("name"))}
    next_suffix: Dict[str, int] = {}
    for nn in sub_nodes:
        if "notes" in nn:
            nn["notes"] = clean_block_notes(nn["notes"])
        if "name" in nn:
            raw = clean_block_name(nn["name"])
            if not raw:
                nn["name"] = None
                continue
            # The inner name identifies the block, so the outer prefix is what gets shortened.
            nn["name"] = unique_block_name(
                inlined_block_name(name_prefix, raw),
                taken,
                next_suffix,
                compose=lambda suffix, raw=raw: inlined_block_name(name_prefix, raw, suffix),
            )


def _repoint_refs(node: Dict[str, Any], old_id: str, new_id: Optional[str]) -> None:
    """Repoint an outer node's NodeRef / foreach that referenced the sub-playbook node (``old_id``) at the
    sub-graph's output node (``new_id``). With no output node, the reference is left to resolve to empty.

    RB-27: copy on write. ``node`` is this level's own copy, but its ``inputs`` dict is still the loaded graph's (a
    saved row's or a template's, cached for the whole expansion): it is replaced by a new dict (same key order), never
    written into."""
    if new_id is None:
        return
    inputs = node.get("inputs") or {}
    changed: Dict[str, Any] = {}
    for key, binding in inputs.items():
        if _binding_node(binding) == old_id:
            nb = dict(binding)
            nb["node"] = new_id
            changed[key] = nb
    if changed:
        node["inputs"] = {**inputs, **changed}
    fe = node.get("foreach")
    if isinstance(fe, dict) and fe.get("node") == old_id:
        node["foreach"] = {**fe, "node": new_id}


#: RB-35: the fixed refusal (after "Sub-playbook block '<id>': ") for a block reading the result of a sub-playbook that
#: can end in more than one block. A Join has no result, so the advice is a block after the Join.
SUBPLAYBOOK_RESULT_AMBIGUOUS = (
    "a later block reads this sub-playbook's result, but the sub-playbook can end in more than one block, so the result "
    "would depend on the branch taken. End it with a block after a Join that reads what it needs from the branches, or "
    "link to the next block instead of reading its result."
)
#: RB-35: the ``SubPlaybookError.code`` of a sub-playbook kept for a customer that isn't the run's (raised by the launch's
#: loader), and the issue code /validate reports it under.
RUN_CUSTOMER_CODE = "subplaybook_run_customer"
#: RB-35: the ``SubPlaybookError.code`` of ``SUBPLAYBOOK_RESULT_AMBIGUOUS`` (/validate reports it as
#: ``subplaybook_not_expandable``, located on the reading block).
RESULT_AMBIGUOUS_CODE = "subplaybook_result_ambiguous"


def _first_reader(nodes: List[Dict[str, Any]], sp: Dict[str, Any], block_id: str) -> Optional[Tuple[str, Optional[str]]]:
    """RB-35: the first block of ``nodes`` (authored order) reading ``block_id``'s result, and the input it reads it
    with (None for a for-each list). Pure."""
    for o in nodes:
        if o is sp or not _reads_block(o, block_id):
            continue
        name = next((k for k, b in (o.get("inputs") or {}).items() if _binding_node(b) == block_id), None)
        return str(o.get("id", "")), name
    return None


def join_result_reads(authored: Dict[str, Any], expanded: Dict[str, Any]) -> List[Tuple[str, Optional[str]]]:
    """RB-35: the top-level blocks of ``authored`` that read a sub-playbook block's result which the expansion bound to
    a Join (a sub-playbook ending in a Join): a Join has no result, so the value read is empty. Each as (block id,
    input; None for a for-each list), in authored order. Pure: ``expanded`` is ``expand_graph``'s answer for
    ``authored``, whose top-level ids it keeps."""
    sub_ids = {n.get("id") for n in authored.get("nodes") or [] if isinstance(n, dict) and n.get("type") == "subplaybook"}
    if not sub_ids:
        return []
    by_id = {n.get("id"): n for n in expanded.get("nodes") or [] if isinstance(n, dict)}

    def _is_join(nid: Any) -> bool:
        return isinstance(nid, str) and (by_id.get(nid) or {}).get("type") == "join"

    found: List[Tuple[str, Optional[str]]] = []
    for node in authored.get("nodes") or []:
        if not isinstance(node, dict) or node.get("type") == "subplaybook":
            continue
        now = by_id.get(node.get("id"))
        if now is None:
            continue
        for name, binding in (node.get("inputs") or {}).items():
            if _binding_node(binding) in sub_ids and _is_join(_binding_node((now.get("inputs") or {}).get(name))):
                found.append((str(node["id"]), name))
        fe, fe_now = node.get("foreach"), now.get("foreach")
        if isinstance(fe, dict) and fe.get("node") in sub_ids and isinstance(fe_now, dict) and _is_join(fe_now.get("node")):
            found.append((str(node["id"]), None))
    return found


def _reads_block(node: Dict[str, Any], block_id: str) -> bool:
    """RB-35: whether ``node`` reads ``block_id``'s result: a NodeRef input or a for-each list on it (what
    ``_repoint_refs`` repoints). Pure."""
    if any(_binding_node(binding) == block_id for binding in (node.get("inputs") or {}).values()):
        return True
    fe = node.get("foreach")
    return isinstance(fe, dict) and fe.get("node") == block_id


def _output_node(
    sub_nodes: List[Dict[str, Any]],
    sub_edges: List[Dict[str, Any]],
    sub_ids: Set[str],
    terminals: List[str],
    failure_path: Set[str],
    *,
    read: bool,
    sp_id: str,
) -> Optional[str]:
    """RB-35: the block an outside NodeRef / for-each to the sub-playbook block reads. ``terminals`` sorted, computed
    before the synthetic exit join exists.

    The ends off the failure paths are the candidates (all ends when every one is on one). With at most one candidate,
    or when nothing reads the result, the first candidate, exactly as before. Otherwise the one block off the failure
    paths that no other such block depends on, by NodeRef, for-each or link on any branch (the executor's
    ``_dependency_map``): every other such block is its ancestor, so it settles last and its readers wait for the whole
    sub-playbook. When there is no single such block, or it isn't a candidate, the reading is refused with a fixed text
    naming only the caller's own block. Pure."""
    candidates = [t for t in terminals if t not in failure_path] or list(terminals)
    if len(candidates) <= 1 or not read:
        return candidates[0] if candidates else None
    success = sub_ids - failure_path
    has_dep: Set[str] = set()
    for n in sub_nodes:
        nid = n.get("id")
        if nid not in success:
            continue
        for binding in (n.get("inputs") or {}).values():
            src = _binding_node(binding)
            if src is not None and src in sub_ids and src != nid:
                has_dep.add(src)
        fe = n.get("foreach")
        if isinstance(fe, dict):
            src = fe.get("node")
            if isinstance(src, str) and src in sub_ids and src != nid:
                has_dep.add(src)
    for e in sub_edges:
        if e.get("target") in success and e.get("source") in sub_ids and e.get("source") != e.get("target"):
            has_dep.add(e["source"])
    sinks = sorted(success - has_dep)
    if len(sinks) == 1 and sinks[0] in candidates:
        return sinks[0]
    raise SubPlaybookError(f"Sub-playbook block '{sp_id}': {SUBPLAYBOOK_RESULT_AMBIGUOUS}", code=RESULT_AMBIGUOUS_CODE)


def _subplaybook_id(node: Dict[str, Any]) -> str:
    """The playbook id a sub-playbook node references — its ``playbook`` literal input."""
    binding = (node.get("inputs") or {}).get("playbook")
    if isinstance(binding, str):
        return binding.strip()
    # Defensive: a non-literal binding (NodeRef/EntityRef) can't name a playbook.
    return ""


def _on_failure_path(sub_nodes: List[Dict[str, Any]], sub_edges: List[Dict[str, Any]], sub_ids: Set[str]) -> Set[str]:
    """CF-7: every block of a sub-graph that runs only on a failure path: those a failure edge points at, and every block
    reachable from them through any edge without passing through a Join (a Join merges the failure path back with the
    normal one, so it and what follows run either way). Empty without a failure edge. Pure."""
    joins = {n["id"] for n in sub_nodes if n.get("type") == "join"}
    succ: Dict[str, List[str]] = {}
    starts: List[str] = []
    for e in sub_edges:
        if e["source"] not in sub_ids or e["target"] not in sub_ids:
            continue
        succ.setdefault(e["source"], []).append(e["target"])
        if e.get("branch") == FAILURE_BRANCH:
            starts.append(e["target"])
    seen: Set[str] = set()
    stack = [t for t in starts if t not in joins]
    while stack:
        nid = stack.pop()
        if nid in seen:
            continue
        seen.add(nid)
        stack.extend(t for t in succ.get(nid, ()) if t not in seen and t not in joins)
    return seen


def _check_size(count: int, max_nodes: int) -> None:
    if count > max_nodes:
        raise SubPlaybookError(f"The expanded playbook has too many blocks (more than {max_nodes})")


def _min_expanded_size(loaded: Dict[str, Any]) -> int:
    """A lower bound on a loaded graph's expanded block count: its blocks that are not sub-playbooks (a
    sub-playbook block may expand to nothing). Cheap, so an oversized library graph is refused at once."""
    raw = loaded.get("nodes")
    if not isinstance(raw, list):
        return 0
    return sum(1 for n in raw if not (isinstance(n, dict) and n.get("type") == "subplaybook"))


def _check_shape(loaded: Dict[str, Any], playbook_id: str) -> None:
    """Refuse a loaded graph whose structure is not a valid playbook graph, naming the playbook (the
    analyst's own reference) and never its values. Names, notes and ``meta`` are display data, cleaned or
    dropped when inlined, so they are left out of this check."""
    raw_nodes = loaded.get("nodes", [])
    try:
        if not isinstance(raw_nodes, list) or not all(isinstance(n, dict) for n in raw_nodes):
            raise ValueError("nodes")
        structural = [{k: v for k, v in n.items() if k not in ("name", "notes")} for n in raw_nodes]
        PlaybookGraph.model_validate({"nodes": structural, "edges": loaded.get("edges", [])})
    except (ValidationError, ValueError, TypeError):
        raise SubPlaybookError(f"Sub-playbook '{playbook_id}' has an invalid graph. Open it in the builder and save it again.") from None


async def _resolve(loader: Callable[[str], Any], playbook_id: str) -> Optional[Dict[str, Any]]:
    result = loader(playbook_id)
    if inspect.isawaitable(result):
        result = await result
    return result if isinstance(result, dict) else None


class _Expansion:
    """RB-27: one expansion's limits, its step count and its caches. ``loaded``: per playbook id, the graph as loaded,
    its ``_min_expanded_size``, its estimated weight and whether its shape was checked. ``loaded_chars``: the loaded
    graphs' weight together. ``flat``: per (id, depth), the flattened graph and its weight. Nothing outlives the
    ``expand_graph`` call that made it."""

    def __init__(
        self,
        loader: Callable[[str], Any],
        max_depth: int,
        max_nodes: int,
        max_steps: int,
        max_edges: int,
        max_chars: int,
    ) -> None:
        self.loader = loader
        self.max_depth = max_depth
        self.max_nodes = max_nodes
        self.max_steps = max_steps
        self.max_edges = max_edges
        self.max_chars = max_chars
        self.steps = 0
        self.loaded_chars = 0
        self.loaded: Dict[str, List[Any]] = {}
        self.flat: Dict[Tuple[str, int], Tuple[Dict[str, Any], int]] = {}
        #: RB-35: the top-level sub-playbook block being inlined, while it is (None between blocks).
        self.top_block: Optional[str] = None

    def charge(self) -> None:
        """Count one step (a sub-playbook block walked, or a load); refuse past the budget."""
        self.steps += 1
        if self.steps > self.max_steps:
            raise SubPlaybookError(EXPANSION_TOO_MUCH_WORK)


def _edge_count(graph: Dict[str, Any]) -> int:
    edges = graph.get("edges")
    return len(edges) if isinstance(edges, list) else 0


def _payload_chars(nodes: List[Any], edges: List[Any], cap: int) -> int:
    """RB-27: the estimated JSON weight of these blocks and links, their list brackets aside (empty lists weigh 0),
    or more than ``cap`` once it passes it. A null field weighs nothing (``skip_none``): the top level comes from a
    parsed graph's dump, which writes every absent ``foreach``, ``name``, ``notes``, ``path`` and ``branch`` as null."""
    return max(0, json_chars(nodes, cap, skip_none=True) + json_chars(edges, cap, skip_none=True) - 4)


async def expand_graph(
    graph: Dict[str, Any],
    loader: Callable[[str], Any],
    *,
    max_depth: int = MAX_DEPTH,
    max_nodes: int = MAX_NODES,
    max_steps: int = MAX_EXPANSION_STEPS,
    max_edges: int = MAX_EDGES,
    max_chars: int = EXPANDED_GRAPH_MAX_CHARS,
    _stack: Optional[List[str]] = None,
    _ctx: Optional[_Expansion] = None,
) -> Dict[str, Any]:
    """Return a copy of ``graph`` with every ``subplaybook`` node replaced by its referenced playbook's
    (recursively expanded) graph. A graph with no sub-playbook nodes is returned structurally unchanged.

    ``loader(playbook_id)`` returns that playbook's ``{"nodes": [...], "edges": [...]}`` dict, or ``None``
    if it does not exist / the caller may not see it. It may be sync or async. RB-27: it is called at most once per
    playbook id, and the whole expansion is bounded by ``max_steps``, ``max_edges`` and ``max_chars``.
    """
    ctx = _ctx or _Expansion(loader, max_depth, max_nodes, max_steps, max_edges, max_chars)
    try:
        out, _chars = await _expand(graph, ctx, list(_stack or []))
    except SubPlaybookError as exc:
        # RB-35: a refusal not located yet is located on the top-level block it came from (the caller's own id).
        if exc.node_id is None and ctx.top_block is not None and not _stack:
            exc.node_id, exc.input = ctx.top_block, "playbook"
        raise
    return out


async def _expand(graph: Dict[str, Any], ctx: _Expansion, _stack: List[str]) -> Tuple[Dict[str, Any], int]:
    """``expand_graph``'s body: the expanded graph and its estimated weight: the JSON of its own blocks (sub-playbook
    blocks aside) and links, plus every inlined copy's weight. An empty sub-playbook weighs nothing."""
    max_depth = ctx.max_depth
    max_nodes = ctx.max_nodes
    nodes: List[Dict[str, Any]] = [dict(n) for n in graph.get("nodes", [])]
    edges: List[Dict[str, Any]] = [dict(e) for e in graph.get("edges", [])]
    # RB-27: nothing below walks a graph past the block or link cap.
    if any(n.get("type") == "subplaybook" for n in nodes):
        _check_size(len(nodes), max_nodes)
        if len(edges) > ctx.max_edges:
            raise SubPlaybookError(EXPANDED_TOO_MANY_LINKS)
    # The level's own weight: its blocks (sub-playbook blocks aside) and links, as their JSON would carry them (a parsed
    # graph's dump writes absent fields as null: they weigh nothing, so the request's raw measure and this one agree).
    level_chars = _payload_chars([n for n in nodes if n.get("type") != "subplaybook"], edges, ctx.max_chars)

    # Expand one sub-playbook node at a time until none remain. Each expansion only ever adds
    # non-subplaybook nodes (the recursive call already flattened the sub-graph), so this terminates.
    while True:
        sp = next((n for n in nodes if n.get("type") == "subplaybook"), None)
        if sp is None:
            break
        sp_id = str(sp.get("id", ""))
        if not _stack:
            ctx.top_block = sp_id
        ctx.charge()
        # RB-2: a sub-playbook block never runs once per item (``logic_in_foreach``). Inlining would silently drop its
        # for-each, so a nested library graph (saved unvalidated) carrying one is refused here, before any load.
        if sp.get("foreach"):
            raise SubPlaybookError(f"Sub-playbook block '{sp_id}': {LOGIC_IN_FOREACH}")
        playbook_id = _subplaybook_id(sp)
        if not playbook_id:
            raise SubPlaybookError(f"Sub-playbook block '{sp_id}' has no playbook selected")
        if playbook_id in _stack:
            chain = " → ".join(_stack + [playbook_id])
            raise SubPlaybookError(f"Sub-playbook recursion: '{playbook_id}' includes itself ({chain})")
        if len(_stack) >= max_depth:
            raise SubPlaybookError(f"Sub-playbooks are nested too deeply (more than {max_depth} levels)")

        # RB-27: each playbook id is loaded once per expansion (a step), and size- and shape-checked once.
        entry = ctx.loaded.get(playbook_id)
        if entry is None:
            # At most MAX_DISTINCT_SUBPLAYBOOKS different playbooks per expansion, refused before the next is read.
            if len(ctx.loaded) >= MAX_DISTINCT_SUBPLAYBOOKS:
                raise SubPlaybookError(TOO_MANY_SUBPLAYBOOKS)
            ctx.charge()
            loaded = await _resolve(ctx.loader, playbook_id)
            if loaded is None:
                raise SubPlaybookError(f"Sub-playbook '{playbook_id}' was not found")
            # Its whole weight, every key included (what the inlining drops was still read): on its own, then with the
            # others loaded so far.
            chars = json_chars(loaded, GRAPH_MAX_CHARS)
            if chars > GRAPH_MAX_CHARS:
                raise SubPlaybookError(SUBPLAYBOOK_TOO_LARGE.format(playbook_id=playbook_id))
            ctx.loaded_chars += chars
            if ctx.loaded_chars > LOADED_SUBPLAYBOOKS_MAX_CHARS:
                raise SubPlaybookError(SUBPLAYBOOKS_TOO_LARGE_TOGETHER)
            entry = [loaded, _min_expanded_size(loaded), chars, False]
            ctx.loaded[playbook_id] = entry
        loaded = entry[0]
        # Library graphs may predate validation: check the size before any per-block work, then the shape.
        _check_size(len(nodes) - 1 + entry[1], max_nodes)
        if _edge_count(loaded) > ctx.max_edges:
            raise SubPlaybookError(EXPANDED_TOO_MANY_LINKS)
        if not entry[3]:
            _check_shape(loaded, playbook_id)
            entry[3] = True

        # Flatten the sub-graph first (its own sub-playbooks), then namespace the whole thing under this
        # block's id so repeated or nested copies never collide. RB-27: once per id and depth.
        flat_key = (playbook_id, len(_stack))
        cached = ctx.flat.get(flat_key)
        if cached is None:
            cached = await _expand(loaded, ctx, _stack + [playbook_id])
            ctx.flat[flat_key] = cached
        flattened, child_chars = cached
        # Before naming: naming touches every inlined block, so an oversized sub-graph never gets that far.
        _check_size(len(nodes) - 1 + len(flattened.get("nodes") or []), max_nodes)
        level_chars += child_chars
        # Only an inline that adds weight can pass the cap: a top graph that is heavy on its own (its request already
        # bounded it) is never blamed on a sub-playbook it inlines, empty or not.
        if child_chars > 0 and level_chars > ctx.max_chars:
            raise SubPlaybookError(EXPANDED_TOO_LARGE)
        prefix = sp_id + "/"
        sub_nodes, sub_edges = _namespace(flattened, prefix)
        _name_inlined(sub_nodes, sp, sp_id, nodes)
        # Every namespaced id must fit node_run.node_id (varchar(64)). ``_namespace`` runs at every recursion
        # level and the top level carries the fully-accumulated ids (a deeper ``__exit`` join included), so one
        # check here covers every inner id across all nesting depths, before any DB write.
        for n in sub_nodes:
            _check_node_id_length(n["id"])
        sub_ids = {n["id"] for n in sub_nodes}

        # Entry nodes: nothing inside the sub-graph points at them. Terminal nodes: they point at nothing
        # inside it. These are where the parent's flow edges reconnect.
        has_incoming = {e["target"] for e in sub_edges if e["source"] in sub_ids and e["target"] in sub_ids}
        # CF-7: a failure edge never makes its source a non-terminal (its success path may end there).
        has_outgoing = {
            e["source"] for e in sub_edges if e["source"] in sub_ids and e["target"] in sub_ids and e.get("branch") != FAILURE_BRANCH
        }
        failure_path = _on_failure_path(sub_nodes, sub_edges, sub_ids)
        entries = sorted(nid for nid in sub_ids if nid not in has_incoming)
        terminals = sorted(nid for nid in sub_ids if nid not in has_outgoing)

        in_edges = [e for e in edges if e.get("target") == sp_id and e.get("source") != sp_id]
        out_edges = [e for e in edges if e.get("source") == sp_id and e.get("target") != sp_id]

        # An outside reference to the sub-playbook node's output → a *real* block of the sub-graph ("its result");
        # computed before any synthetic exit join so the NodeRef never resolves to the join.
        # CF-7: prefer a terminal that is not on a failure path, anywhere along it (identity when the sub-graph has no
        # failure edge): on the success path the parent's readers then read a block that ran.
        # RB-35: when something reads it and the sub-graph can end in several blocks, the block that settles last, or a
        # refusal (``_output_node``); with one end, or no reader, exactly as before.
        reader = _first_reader(nodes, sp, sp_id)
        try:
            output_node = _output_node(sub_nodes, sub_edges, sub_ids, terminals, failure_path, read=reader is not None, sp_id=sp_id)
        except SubPlaybookError as exc:
            if not _stack and reader is not None:
                exc.node_id, exc.input = reader  # the caller's own block that reads it: the one to change
            raise

        # The parent's downstream is bridged from ``bridge_sources``. A single-terminal sub-graph bridges
        # straight from that terminal. But a sub-graph that branches internally has several terminals, and a
        # downstream node needs *every* incoming edge taken (AND) — so bridging from every terminal makes the
        # parent's next node always-skip (one branch is never taken). When a multi-terminal sub-graph has a
        # downstream, insert one synthetic ``join`` (OR-merge) that every terminal feeds, and bridge from it:
        # the parent's next node then runs once the taken inner branch reaches the join.
        bridge_sources = terminals
        if len(terminals) > 1 and out_edges:
            exit_join_id = prefix + "__exit"
            # ``__exit`` is a legal authored id, so disambiguate against the sub-graph's own ids.
            suffix = 2
            while exit_join_id in sub_ids:
                exit_join_id = prefix + "__exit" + str(suffix)
                suffix += 1
            _check_node_id_length(exit_join_id)
            # RB-1: an ordinary Join, so it waits for every inner branch to settle: an inner change's approval or an
            # unanswered inner prompt holds the parent's downstream until it is decided.
            sub_nodes.append({"id": exit_join_id, "type": "join", "inputs": {}})
            for terminal in terminals:
                sub_edges.append({"source": terminal, "target": exit_join_id, "branch": None})
            sub_ids.add(exit_join_id)
            bridge_sources = [exit_join_id]

        # RB-27: the links this block would leave, projected before any bridge is built: the parent's other links, the
        # sub-graph's own, and every in x entry, out x bridge-source (and, for an empty sub-playbook, in x out) bridge.
        kept = [e for e in edges if e.get("source") != sp_id and e.get("target") != sp_id]
        projected = len(kept) + len(sub_edges) + len(in_edges) * len(entries) + len(out_edges) * len(bridge_sources)
        if not sub_nodes:
            projected += len(in_edges) * len(out_edges)
        if projected > ctx.max_edges:
            raise SubPlaybookError(EXPANDED_TOO_MANY_LINKS)

        bridged: List[Dict[str, Any]] = []
        for ie in in_edges:
            for entry_id in entries:
                bridged.append({"source": ie["source"], "target": entry_id, "branch": ie.get("branch")})
        for oe in out_edges:
            for src in bridge_sources:
                bridged.append({"source": src, "target": oe["target"], "branch": oe.get("branch")})
        # An empty sub-playbook is a pass-through: wire each incoming source straight to each outgoing target.
        if not sub_nodes:
            for ie in in_edges:
                for oe in out_edges:
                    bridged.append({"source": ie["source"], "target": oe["target"], "branch": oe.get("branch") or ie.get("branch")})
        for other in nodes:
            if other is sp:
                continue
            _repoint_refs(other, sp_id, output_node)

        nodes = [n for n in nodes if n is not sp] + sub_nodes
        # Keep the parent's other edges (dropping the ones touching the sub-playbook node), the sub-graph's
        # own internal edges, and the bridges that reconnect the parent's flow to the sub-graph's ends.
        edges = kept + sub_edges + bridged

        _check_size(len(nodes), max_nodes)
        if not _stack:
            ctx.top_block = None

    out: Dict[str, Any] = {"nodes": nodes, "edges": edges}
    if "meta" in graph:
        out["meta"] = graph.get("meta")
    return out, level_chars


def has_subplaybook(graph: Dict[str, Any]) -> bool:
    """Whether a graph dict contains at least one ``subplaybook`` node (so the route only expands when needed)."""
    return any(n.get("type") == "subplaybook" for n in (graph or {}).get("nodes", []))
