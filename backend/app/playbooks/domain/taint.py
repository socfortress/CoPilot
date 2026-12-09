"""Taint tracking over a response-playbook graph — command-injection safety (roadmap §1.1).

A node's output is **untrusted** when it can carry attacker-influenceable data: anything *fetched* or
*endpoint-reported* — intel lookups, event search, agent/alert reads, Velociraptor collections. **Trusted**
data is the alert's CoPilot-typed entities and analyst literals. Blocks that carry data through
(``format``/``merge``/``filter``/``extract``, and ``decision``/``prompt``, which echo their inputs and whose
answer is one of their options) **propagate** taint: their output is untrusted iff one of their inputs is.

Why it matters: untrusted data must never reach a *free-text command* input of a change action
(``velociraptor_command`` / ``copilot_action``) — an approver would see a plausible command and
rubber-stamp an injection. These are **pure** functions over the graph + registry; the executor uses them
to (a) refuse a change action whose command carries untrusted data, and (b) show provenance on the
approval card. No DB, no execution.
"""
from __future__ import annotations

import json
from typing import Any
from typing import Callable
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple

from app.playbooks.domain.nodes import FORMAT_PLACEHOLDER
from app.playbooks.domain.nodes import REGISTRY
from app.playbooks.domain.nodes import effective_taint
from app.playbooks.domain.outputs import BLOCK_ERROR_PATH
from app.playbooks.domain.outputs import BLOCK_STATUS_PATH
from app.playbooks.domain.shuffle import ARG_PREFIX as SHUFFLE_ARG_PREFIX
from app.playbooks.domain.shuffle import BODY_INPUT_NAMES  # noqa: F401
from app.playbooks.domain.shuffle import OPAQUE_ACTION
from app.playbooks.domain.shuffle import SHUFFLE_TYPES as SHUFFLE_RUN_TYPES
from app.playbooks.domain.shuffle import action_context
from app.playbooks.domain.shuffle import is_body_input as _is_body_input
from app.playbooks.domain.shuffle import is_destination_input
from app.playbooks.schema.playbooks import ItemRef
from app.playbooks.schema.playbooks import NodeRef

#: The free-text command surfaces per node — inputs that must not carry untrusted data. (Typed inputs
#: like ``hostname`` (an entity), ``shell``/``action_name`` (a fixed choice) are not free-text.) The
#: change nodes are refused before they are queued for approval; ``velociraptor_collect`` runs inline
#: with no approval, so fetched data must not pick its artifact or write its parameters either.
COMMAND_FREE_TEXT_INPUTS: Dict[str, List[str]] = {
    "velociraptor_command": ["command"],
    "copilot_action": ["parameters"],
    "velociraptor_collect": ["artifact_name", "parameters"],
    # SH1: a destructive Shuffle action's arguments, and a destructive workflow's execution argument (plus every
    # ``arg.<input>`` binding, ``COMMAND_FREE_TEXT_PREFIXES``): an approver must never be shown fetched data as the
    # value a destructive action runs with. Read and write Shuffle blocks may carry fetched data (recorded as provenance).
    "shuffle_action_change": ["arguments"],
    "shuffle_workflow_change": ["execution_argument"],
    # SH1: a read or write Shuffle block runs inline with no approval: fetched data may fill a value one by one
    # (``arg.<input>``, recorded as provenance) but never the whole argument object, whose keys it would then choose,
    # nor an input that says where a request goes or who receives it (``COMMAND_FREE_TEXT_ARG_RULE``).
    "shuffle_action_read": ["arguments"],
    "shuffle_action_write": ["arguments"],
    "shuffle_workflow_read": ["execution_argument"],
    "shuffle_workflow_write": ["execution_argument"],
}

#: SB-5: the inputs that pick which Shuffle datastore entry a block reads, writes or deletes. Fetched data never chooses
#: them (a fetched key could read another entry, or overwrite one); the value a write stores may be fetched data
#: (recorded as provenance). Kept apart from ``COMMAND_FREE_TEXT_INPUTS``, which the builder mirrors; refused the same way
#: (``unsafe_command_inputs``: at /validate, launch, run and before a delete is queued).
DATASTORE_ID_INPUTS: Dict[str, List[str]] = {
    "shuffle_datastore_read": ["key", "category"],
    "shuffle_datastore_write": ["key", "category"],
    "shuffle_datastore_delete": ["key", "category"],
}

#: SB-26: the input that picks which Shuffle file "Read a Shuffle file" reads. Shuffle doesn't scope a file id to an org
#: (``GetFile`` looks it up by id alone, and the handlers accept any org the key's user is in: every org, for CoPilot's
#: key), so fetched data must not choose one: an id read from a lookup, an event or an alert could name another
#: customer's file. The block also checks the record is this org's own before asking for the content
#: (``services.shuffle_files``), and that check is what protects. Kept apart from ``DATASTORE_ID_INPUTS`` (the builder
#: mirrors that one), refused the same way (``unsafe_command_inputs``).
#: SB-26B (owner decision, 2026-12-03, option B): the one exception is an id read straight from a Shuffle action or
#: workflow-run block of this run (``file_id_source``), so "run the export workflow, then read the report it wrote" works;
#: every other fetched source is still refused. See SHUFFLE_INTEGRATION.md, SB-26.
FILE_ID_INPUTS: Dict[str, List[str]] = {
    "shuffle_file_read": ["file_id"],
}

#: SB-26B: the blocks whose own output may give a Shuffle file's id (``file_id_source``): the Shuffle action and
#: workflow-run blocks, every risk. Not the datastore, recent-runs or file blocks.
FILE_ID_SHUFFLE_SOURCES: FrozenSet[str] = SHUFFLE_RUN_TYPES

#: Free-text input *prefixes* per node (per-value bindings named at authoring time): every input starting with one is a
#: command surface too.
COMMAND_FREE_TEXT_PREFIXES: Dict[str, str] = {
    "shuffle_action_change": "arg.",
    "shuffle_workflow_change": "arg.",
}


def _shuffle_context(node: Any) -> Any:
    """The context a Shuffle block's inputs are judged in: an action block's plain action name, else (a workflow block,
    a missing action, an action bound to another block) ``OPAQUE_ACTION``, where a contact always counts (fail closed)."""
    if str(getattr(node, "type", "") or "").startswith("shuffle_action_"):
        return action_context((getattr(node, "inputs", None) or {}).get("action"))
    return OPAQUE_ACTION


def _shuffle_destination(input_name: str, node: Any) -> bool:
    """Whether ``arg.<input_name>`` on a read or write Shuffle block says where a request goes or who receives it
    (``domain.shuffle.is_destination_input``, judged in the block's ``_shuffle_context``)."""
    return is_destination_input(input_name, _shuffle_context(node))


# CF-B1: an input of a read or write Shuffle block that carries a whole JSON request body (``BODY_INPUT_NAMES``, moved to
# ``domain.shuffle`` with ``is_body_input`` by SB-2 and re-imported here): fetched data may fill it only through a
# JSON-mode Format block (``_body_untrusted_origin``).

#: How deep ``_json_placeholder_paths`` walks a JSON-mode Format template (the Format block's own limit).
_TEMPLATE_DEPTH = 32


def _json_placeholder_paths(template: Any) -> Optional[Dict[int, List[List[str]]]]:
    """For a JSON-mode Format template, each placeholder slot's key paths (``{3: [["message", "toRecipients",
    "emailAddress", "address"]]}``; list indices are not keys). ``None`` when the template is not JSON, nests too deep,
    or holds a placeholder in a key (the Format block refuses those templates, but never judge one as safe). Pure."""
    if not isinstance(template, str):
        return None
    try:
        parsed = json.loads(template)
    except (ValueError, RecursionError):
        return None
    out: Dict[int, List[List[str]]] = {}

    def walk(value: Any, path: List[str], depth: int) -> bool:
        if depth > _TEMPLATE_DEPTH:
            return False
        if isinstance(value, str):
            for m in FORMAT_PLACEHOLDER.finditer(value):
                out.setdefault(int(m.group(1) or m.group(2)), []).append(list(path))
            return True
        if isinstance(value, list):
            return all(walk(v, path, depth + 1) for v in value)
        if isinstance(value, dict):
            for key, v in value.items():
                if FORMAT_PLACEHOLDER.search(str(key)) or not walk(v, [*path, str(key)], depth + 1):
                    return False
        return True

    try:
        ok = walk(parsed, [], 0)
    except RecursionError:
        return None
    return out if ok else None


def _body_untrusted_origin(graph, node: Any, input_name: str, taint: Dict[str, bool]) -> Optional[str]:
    """CF-B1: whether a body input (``BODY_INPUT_NAMES``) of a read or write Shuffle block lets fetched data choose
    where the request goes or who receives it; the origin of that data, else ``None``.

    Trusted data never does. Untrusted data is allowed only as the ``text`` of a **JSON-mode** Format block whose
    template is a literal, each untrusted value then sitting inside one string: refused when any untrusted slot's key
    path holds a destination key (``domain.shuffle.is_destination_input`` in the block's context: ``toRecipients``,
    ``url``, a send action's ``address``...). Anything else (bound straight to fetched data, a text-mode Format whose
    values can add keys, the Format's ``values``, a template that doesn't parse) lets fetched data write the body's keys
    and is refused (fail closed), as the whole ``arguments`` object is."""
    direct = untrusted_input_sources(graph, node.id, taint=taint, input_names=[input_name])
    if input_name not in direct:
        return None
    binding = (node.inputs or {}).get(input_name)
    fmt = {n.id: n for n in graph.nodes}.get(binding.node) if isinstance(binding, NodeRef) else None
    if fmt is None or fmt.type != "format" or binding.path != "text":
        return direct[input_name]
    mode = (fmt.inputs or {}).get("mode")
    paths = _json_placeholder_paths((fmt.inputs or {}).get("template"))
    if not isinstance(mode, str) or mode.strip() != "json" or paths is None:
        return direct[input_name]
    slots = {f"value{slot}": slot for slot in paths}
    bad = untrusted_input_sources(graph, fmt.id, taint=taint, input_names=list(slots))
    context = _shuffle_context(node)
    for slot_name in sorted(bad, key=lambda n: slots[n]):
        if any(is_destination_input(key, context) for path in paths[slots[slot_name]] for key in path):
            return bad[slot_name]
    return None


#: Per-value inputs that are command surfaces only when their name says so: on a read or write Shuffle block, an
#: ``arg.<input>`` naming where a request goes or who receives it (http's ``url`` and ``headers``, a mail's ``to`` or
#: ``toRecipients``, a chat's ``chatId``, a send action's ``email``: ``_shuffle_destination``). Fetched data there would
#: let whoever wrote it pick the destination of the customer's Shuffle runner (inside the customer's network for an
#: on-premises one). Each rule takes the input's name (without ``arg.``) and the block.
COMMAND_FREE_TEXT_ARG_RULE: Dict[str, Callable[[str, Any], bool]] = {
    t: _shuffle_destination for t in ("shuffle_action_read", "shuffle_action_write", "shuffle_workflow_read", "shuffle_workflow_write")
}


def refused_untrusted_inputs(type_name: str) -> Tuple[str, ...]:
    """RB-17: the named inputs of a block type the run refuses fetched data in (``COMMAND_FREE_TEXT_INPUTS``,
    ``DATASTORE_ID_INPUTS``, ``FILE_ID_INPUTS``), in that order, each once. /node-types sends it per input
    (``refuses_untrusted``); ``unsafe_command_inputs`` starts from it."""
    out: List[str] = []
    for table in (COMMAND_FREE_TEXT_INPUTS, DATASTORE_ID_INPUTS, FILE_ID_INPUTS):
        for name in table.get(type_name) or ():
            if name not in out:
                out.append(name)
    return tuple(out)


def refused_untrusted_prefix(type_name: str) -> Optional[str]:
    """RB-17: the per-value input prefix whose every input refuses fetched data on this block type (``arg.`` on Shuffle
    change blocks, ``COMMAND_FREE_TEXT_PREFIXES``), else ``None``."""
    return COMMAND_FREE_TEXT_PREFIXES.get(type_name)


def judges_destination_args(type_name: str) -> bool:
    """RB-17: whether this block type refuses fetched data in an ``arg.<input>`` naming where a request goes or who
    receives it (``COMMAND_FREE_TEXT_ARG_RULE``: read and write Shuffle blocks)."""
    return type_name in COMMAND_FREE_TEXT_ARG_RULE


def refuses_untrusted_input(type_name: str, name: str) -> bool:
    """RB-17: whether the run refuses fetched data bound to the input ``name`` of a block of this type, from the named
    tables and the prefix rule (a destination ``arg.<input>`` depends on the action: see ``judges_destination_args``)."""
    return refused_untrusted_kind(type_name, name) is not None


#: RB-17: why an input refuses fetched data (``refused_untrusted_kind``): ``command`` a command or free-text argument the
#: run executes with (``COMMAND_FREE_TEXT_INPUTS``, ``COMMAND_FREE_TEXT_PREFIXES``), ``datastore_id`` the key or category
#: that picks a Shuffle datastore entry (``DATASTORE_ID_INPUTS``), ``file_id`` the id that picks a Shuffle file
#: (``FILE_ID_INPUTS``). The builder warns about each under its own heading.
REFUSED_KINDS = ("command", "datastore_id", "file_id")


def refused_untrusted_kind(type_name: str, name: str) -> Optional[str]:
    """RB-17: which of ``REFUSED_KINDS`` makes the run refuse fetched data bound to the input ``name`` of a block of this
    type, else ``None``; the command tables are read first. ``refuses_untrusted_input`` is exactly ``kind is not None``
    (a destination ``arg.<input>`` depends on the action: see ``judges_destination_args``)."""
    if not isinstance(name, str):
        return None
    prefix = refused_untrusted_prefix(type_name)
    if name in (COMMAND_FREE_TEXT_INPUTS.get(type_name) or ()) or (bool(prefix) and name.startswith(prefix)):
        return "command"
    if name in (DATASTORE_ID_INPUTS.get(type_name) or ()):
        return "datastore_id"
    if name in (FILE_ID_INPUTS.get(type_name) or ()):
        return "file_id"
    return None


def _taint_class(node_type: str) -> str:
    # A declared taint outside TAINTS reads as its category default (``effective_taint``), the same class
    # /node-types sends. Nothing is trusted by default (fail closed).
    nt = REGISTRY.get(node_type)
    return effective_taint(nt) if nt is not None else "propagate"


def _trusted_paths(node_type: str) -> tuple:
    """The datapaths of a ``propagate`` block whose output stays trusted even when the block's body is untrusted
    (``decision``'s ``result``, ``prompt``'s ``answer``). ``()`` for an unknown or non-propagate block."""
    nt = REGISTRY.get(node_type)
    return tuple(getattr(nt, "trusted_paths", ())) if nt is not None else ()


def _src_untrusted_on_path(node_type: str, path: Optional[str], src_body_untrusted: bool, *, as_list: bool = False) -> bool:
    """Whether reading ``path`` of a block of ``node_type`` whose body is ``src_body_untrusted`` yields untrusted
    data. An ``untrusted`` block is always untrusted; a ``trusted`` one never is; a ``propagate`` block is clean on
    a *named* trusted path (a whole-output ref — ``path is None`` — is never trusted), else carries its body.

    CF-7: a NodeRef read of ``block_status`` (how any block ended, from a fixed set the engine produces) is trusted
    whatever the block; ``block_error`` keeps the block's own taint (it falls through to the rules above). A for-each
    list (``as_list``) is read from the block's own data, never the engine's meta paths (``executor._resolve_list``), so
    a ``block_status`` list path carries the block's own taint too."""
    if path == BLOCK_STATUS_PATH and not as_list:
        return False  # engine-produced, fixed set
    cls = _taint_class(node_type)
    if cls == "untrusted":
        return True
    if cls != "propagate":  # "trusted"
        return False
    if path is not None and path in _trusted_paths(node_type):
        return False
    return src_body_untrusted


def compute_output_taint(graph) -> Dict[str, bool]:
    """Map each node id → whether its output body is untrusted, propagating along data edges (NodeRef inputs
    and a for-each source), **path-aware**: a NodeRef that reads a source's trusted path (``decision.result``)
    does not carry its taint. A missing/unknown reference carries nothing; a data cycle is resolved to untrusted
    (fail safe)."""
    by_id = {n.id: n for n in graph.nodes}
    taint: Dict[str, bool] = {}
    resolving: Set[str] = set()

    def resolve(nid: str) -> bool:
        if nid in taint:
            return taint[nid]
        if nid in resolving:  # a data cycle — fail safe
            return True
        node = by_id.get(nid)
        if node is None:
            return False  # reference to a node that isn't here — nothing to carry
        resolving.add(nid)
        cls = _taint_class(node.type)
        if cls == "untrusted":
            result = True
        elif cls == "propagate":
            result = False
            for binding in (node.inputs or {}).values():
                if isinstance(binding, NodeRef) and binding.node in by_id:
                    if _src_untrusted_on_path(by_id[binding.node].type, binding.path, resolve(binding.node)):
                        result = True
                        break
                if isinstance(binding, ItemRef):
                    fe = _foreach_ref(node)
                    if fe is not None and fe.node in by_id:
                        if _src_untrusted_on_path(by_id[fe.node].type, fe.path, resolve(fe.node), as_list=True):
                            result = True
                            break
        else:  # "trusted" — the output never carries attacker data
            result = False
        resolving.discard(nid)
        taint[nid] = result
        return result

    for nid in by_id:
        resolve(nid)
    return taint


def _foreach_ref(node) -> Optional[NodeRef]:
    return getattr(node, "foreach", None)


def ref_is_untrusted(graph, binding, taint: Optional[Dict[str, bool]] = None, *, as_list: bool = False) -> bool:
    """Whether a single binding resolves to untrusted data, **path-aware**. Only a NodeRef whose source is in the
    graph can be untrusted (a literal, an entity or a reference to an absent node is trusted). ``as_list``: the binding
    is a for-each list (CF-7: read from the block's data, so ``block_status`` is not the engine's trusted value)."""
    if not isinstance(binding, NodeRef):
        return False
    by_id = {n.id: n for n in graph.nodes}
    src = by_id.get(binding.node)
    if src is None:
        return False
    taint = taint if taint is not None else compute_output_taint(graph)
    return _src_untrusted_on_path(src.type, binding.path, taint.get(binding.node, False), as_list=as_list)


def _origin(by_id, binding: NodeRef, taint: Dict[str, bool], seen: Set[str]) -> str:
    """The node where an untrusted echo chain began — the first *untrusted-class* block upstream of a known-untrusted
    NodeRef. A ``propagate`` source is walked back through its own first untrusted input; a cycle stops at the source.
    Provenance names this origin, not the directly-bound (possibly echoing) block."""
    src = by_id.get(binding.node)
    if src is None:
        return binding.node
    if src.id in seen:
        return src.id
    seen.add(src.id)
    if _taint_class(src.type) == "untrusted":
        return src.id
    # A propagate source: recurse into its first input that carries untrusted data.
    for b in (src.inputs or {}).values():
        if isinstance(b, NodeRef) and b.node in by_id:
            if _src_untrusted_on_path(by_id[b.node].type, b.path, taint.get(b.node, False)):
                return _origin(by_id, b, taint, seen)
        elif isinstance(b, ItemRef):
            fe = _foreach_ref(src)
            if fe is not None and fe.node in by_id:
                if _src_untrusted_on_path(by_id[fe.node].type, fe.path, taint.get(fe.node, False), as_list=True):
                    return _origin(by_id, fe, taint, seen)
    return src.id  # shouldn't be reached when src is flagged untrusted, but fail to the source


def untrusted_input_sources(
    graph,
    node_id: str,
    taint: Optional[Dict[str, bool]] = None,
    input_names: Optional[Iterable[str]] = None,
) -> Dict[str, str]:
    """For a node, which of its (named) inputs carry untrusted data and the upstream node the echo chain
    *began* at — ``{input_name: origin_node_id}``. Only NodeRef / ItemRef bindings can be untrusted; literals and
    entities are trusted, and a trusted datapath of a propagate block (``decision.result``) is too. Feeds the
    approval card's provenance highlight and the executor's escape decision (keys), so the key is the input name
    and only the value changed with R08 (it names the origin, not the direct binding)."""
    taint = taint if taint is not None else compute_output_taint(graph)
    by_id = {n.id: n for n in graph.nodes}
    node = by_id.get(node_id)
    if node is None:
        return {}
    wanted = set(input_names) if input_names is not None else None
    out: Dict[str, str] = {}
    for name, binding in (node.inputs or {}).items():
        if wanted is not None and name not in wanted:
            continue
        if isinstance(binding, NodeRef):
            if ref_is_untrusted(graph, binding, taint):
                out[name] = _origin(by_id, binding, taint, set())
        elif isinstance(binding, ItemRef):
            fe = _foreach_ref(node)
            if fe is not None and ref_is_untrusted(graph, fe, taint, as_list=True):
                out[name] = _origin(by_id, fe, taint, set())
    return out


def file_id_source(graph, node: Any, input_name: str, taint: Optional[Dict[str, bool]] = None) -> Optional[str]:
    """SB-26B: the id of the Shuffle block of this graph whose own output gives ``node``'s Shuffle file id, when that is
    the one fetched source the file id takes; else ``None`` (the id is typed, or comes from any other source, which
    ``unsafe_command_inputs`` refuses). All of these must hold:

    - ``input_name`` is one of the block's file id inputs (``FILE_ID_INPUTS``), and the block has no for-each;
    - the binding is a NodeRef (never an ItemRef, an entity or a literal), not of ``block_error`` (the engine's text);
    - the source is in the graph, is a Shuffle action or workflow-run block (``FILE_ID_SHUFFLE_SOURCES``) and has no
      for-each (a for-each wrapper is many runs);
    - nothing fetched reaches the source's own inputs (else fetched data, a lookup echoed back by a "repeat" action,
      would launder through it).

    So a format, merge, filter or extract in between is refused, and so is an expanded sub-playbook node unless it is
    itself such a Shuffle block. The org is the same by construction: a Shuffle block and the file read both resolve it
    from the run's one customer. ``/validate``, launch, the engine and a dry run all decide through
    ``unsafe_command_inputs``, so they agree. ``node`` is a node or a node id. Pure, never raises."""
    try:
        by_id = {n.id: n for n in graph.nodes}
        if isinstance(node, str):
            node = by_id.get(node)
        if node is None or input_name not in (FILE_ID_INPUTS.get(getattr(node, "type", None)) or ()):
            return None
        if _foreach_ref(node) is not None:
            return None
        binding = (getattr(node, "inputs", None) or {}).get(input_name)
        if not isinstance(binding, NodeRef) or binding.path == BLOCK_ERROR_PATH:
            return None
        src = by_id.get(binding.node)
        if src is None or src.id == node.id or src.type not in FILE_ID_SHUFFLE_SOURCES or _foreach_ref(src) is not None:
            return None
        taint = taint if taint is not None else compute_output_taint(graph)
        if untrusted_input_sources(graph, src.id, taint):
            return None
        return src.id
    except Exception:  # pure and fail closed: an odd graph allows nothing
        return None


def file_id_shuffle_refusal(
    graph,
    node: Any,
    input_name: str,
    taint: Optional[Dict[str, bool]] = None,
) -> Optional[Tuple[str, str, Optional[str]]]:
    """SB-26B: when ``node``'s file id input is bound straight (a NodeRef, not of ``block_error``) to a Shuffle action or
    workflow-run block (``FILE_ID_SHUFFLE_SOURCES``) that ``file_id_source`` still refuses, why: ``(kind, shuffle_id,
    origin)``. ``kind`` is ``"fed"`` when fetched data reaches the Shuffle block's own inputs (``origin``: where that
    data began, ``untrusted_input_sources``), else ``"looped"`` (it, or the file read, runs once per item; ``origin``
    ``None``). ``None`` for any other binding, and when the source is allowed. Names the reason in /validate's issue and
    the engine's refusal; never widens what is allowed. Pure, never raises."""
    try:
        by_id = {n.id: n for n in graph.nodes}
        if isinstance(node, str):
            node = by_id.get(node)
        if node is None or input_name not in (FILE_ID_INPUTS.get(getattr(node, "type", None)) or ()):
            return None
        binding = (getattr(node, "inputs", None) or {}).get(input_name)
        if not isinstance(binding, NodeRef) or binding.path == BLOCK_ERROR_PATH:
            return None
        src = by_id.get(binding.node)
        if src is None or src.id == node.id or src.type not in FILE_ID_SHUFFLE_SOURCES:
            return None
        taint = taint if taint is not None else compute_output_taint(graph)
        if file_id_source(graph, node, input_name, taint) is not None:
            return None
        fed = untrusted_input_sources(graph, src.id, taint)
        if fed:
            return ("fed", src.id, fed[sorted(fed)[0]])
        return ("looped", src.id, None)
    except Exception:  # pure: an odd graph names no reason (the generic refusal stands)
        return None


def file_id_source_allowed(graph, node: Any, input_name: str, taint: Optional[Dict[str, bool]] = None) -> bool:
    """SB-26B: whether ``file_id_source`` names a Shuffle block for this file id input."""
    return file_id_source(graph, node, input_name, taint) is not None


def unsafe_command_inputs(graph, node_id: str, taint: Optional[Dict[str, bool]] = None) -> Dict[str, str]:
    """For a node with free-text command surfaces (``COMMAND_FREE_TEXT_INPUTS``), which of those inputs
    resolve from an untrusted source — ``{input_name: origin_node_id}``. Empty ⇒ safe to queue the action
    for approval (a change node) or to run it (the read-only collect block)."""
    node = {n.id: n for n in graph.nodes}.get(node_id)
    if node is None:
        return {}
    free_text = list(refused_untrusted_inputs(node.type))
    prefix = refused_untrusted_prefix(node.type)
    if prefix:
        free_text += [name for name in (node.inputs or {}) if isinstance(name, str) and name.startswith(prefix)]
    rule = COMMAND_FREE_TEXT_ARG_RULE.get(node.type)
    bodies: List[str] = []
    if rule is not None:
        for name in node.inputs or {}:
            if not isinstance(name, str) or not name.startswith(SHUFFLE_ARG_PREFIX):
                continue
            if rule(name[len(SHUFFLE_ARG_PREFIX) :], node):
                free_text.append(name)
            elif _is_body_input(name[len(SHUFFLE_ARG_PREFIX) :]):
                bodies.append(name)
    if not free_text and not bodies:
        return {}
    taint = taint if taint is not None else compute_output_taint(graph)
    out = untrusted_input_sources(graph, node_id, taint=taint, input_names=free_text) if free_text else {}
    for name in bodies:
        origin = _body_untrusted_origin(graph, node, name, taint)
        if origin is not None:
            out[name] = origin
    # SB-26B: a file id read straight from a Shuffle block of this run is the one fetched source a file read takes.
    for name in FILE_ID_INPUTS.get(node.type) or ():
        if name in out and file_id_source(graph, node, name, taint) is not None:
            del out[name]
    return out
