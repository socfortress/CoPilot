"""RB-27: size bounds on a playbook graph, a launch's entities and a saved playbook's fields, with their fixed texts.

The backend is one process with one event loop: everything that parses, validates, expands or runs a graph does it
there. Before RB-27 only the node count was bounded, so one request could carry hundreds of thousands of (duplicate)
edges, megabyte literals or an unbounded entity map, and every pass over it (validation, taint, each executor wave, the
run snapshot re-sent on every poll, the library listing) stalled every CoPilot request. These caps bound each part of
a graph before any pass runs.

Pure: no app import but ``domain.sanitize``'s tag limit, so the schema module can import it without a cycle. Every
refusal is a fixed text that never interpolates a value (a graph can carry another tenant's text).

Measured when the caps were chosen (2026-12; PB-1's scenario pack included): the starter templates have at most 16
blocks, 12 links, 9 inputs per block, 2,837 characters of compact JSON, a 271-character literal, a 706-character
description and 9 tags of at most 23 characters; the lab's saved playbooks at most 11 blocks, 7 links and 1,915
characters; its run snapshots at most 1,364 characters and its entity snapshots at most 107. Every cap below is far above those.
"""
from __future__ import annotations

from typing import Any
from typing import Callable
from typing import Dict
from typing import NamedTuple
from typing import Optional

from app.playbooks.domain.sanitize import TAG_MAX

#: The most blocks a playbook (authored or expanded) may hold: the rule ``validate`` enforces as ``too_many_nodes``.
MAX_BLOCKS = 500
#: The most blocks a request body may even carry. 501 to 1,000 blocks still parse and get ``validate``'s readable
#: ``too_many_nodes`` issue (a 400, or an issue on /validate); past 1,000 the model refuses with the same text (a 422),
#: so no pass, and no R19 position harvest, ever walks an unbounded list.
NODES_PARSE_MAX = 2 * MAX_BLOCKS
#: The most links (edges) a graph may hold: four per block, so a fully wired 500-block graph fits with room to spare
#: (templates: 12). Before it, duplicate links made ``validate``'s failure-path walk O(blocks x links).
MAX_EDGES = 4 * MAX_BLOCKS
#: The most inputs one block may bind. A Shuffle block's ``arg.<name>`` values are at most 64
#: (``shuffle.MAX_ARG_INPUTS``) beside its own few inputs; templates use at most 8.
MAX_INPUTS_PER_BLOCK = 128
#: The longest input name: a Shuffle ``arg.<name>`` is at most 68 characters; templates use at most 18.
INPUT_NAME_MAX = 128
#: The longest typed (literal) input, in characters. Equal to ``shuffle.MAX_EXECUTION_ARGUMENT_BYTES`` (256 KiB), the
#: largest value a Shuffle workflow argument may carry, so no literal a block can use is refused here (templates: 271).
LITERAL_MAX_CHARS = 256 * 1024
#: The longest text inside a binding (a NodeRef's ``node``/``path``/``default``, an EntityRef's ``entity``, an ItemRef's
#: ``item``). Checked before the union parses, so an over-long one is refused, never degraded into ``ItemRef(item='')``.
#: At least ``schema.BINDING_DEFAULT_MAX`` (1,000), whose own rule stays the readable one for a default.
BINDING_TEXT_MAX = 1024
#: The longest block id or type, and an edge's ``source``/``target``. Authored ids are at most 64 characters (``validate``
#: refuses longer ones readably); this only stops a megabyte string reaching that check.
GRAPH_TEXT_FIELD_MAX = 256
#: The longest edge branch label (``true``, ``false``, ``failure``; anything else is ``invalid_branch_label``).
BRANCH_MAX = 32
#: The most a graph may weigh, as compact JSON characters, in a launch, a /validate or a save. Holds a few literals at
#: their cap and a full 500-block canvas with its positions (templates: 2,837; lab saves: 1,915).
GRAPH_MAX_CHARS = 2 * 1024 * 1024
#: The most a graph may weigh once its sub-playbooks are inlined: the same sub-playbook inlined many times must not
#: build a run snapshot (stored, and sent back on every 2 s poll) bigger than any graph a launch may send.
EXPANDED_GRAPH_MAX_CHARS = GRAPH_MAX_CHARS
#: The most work one expansion may do: every sub-playbook block walked (one that inlines to nothing included) and every
#: library load counts one. Twice ``MAX_BLOCKS``: the same sub-playbook used 500 times costs 501; a graph of sub-playbook
#: blocks pointing at sub-playbooks of empty ones (which no block count catches) is refused after 1,000.
MAX_EXPANSION_STEPS = 2 * MAX_BLOCKS
#: The most different playbooks one expansion may load (nested ones included). Each load reads a saved row and decodes
#: its graph on the event loop; the step budget alone would allow about 500 different ones. A playbook used many times
#: is loaded once and counts once (the lab's saved playbooks use at most a handful).
MAX_DISTINCT_SUBPLAYBOOKS = 50
#: The most the graphs one expansion loads may weigh together, as estimated compact JSON characters (each counted once,
#: whatever it holds, kept keys or not). Each is already at most ``GRAPH_MAX_CHARS``; this bounds their sum, so padded
#: saved rows can't make one request decode and walk hundreds of megabytes.
LOADED_SUBPLAYBOOKS_MAX_CHARS = 2 * GRAPH_MAX_CHARS
#: The most entities a launch may carry (an alert gives a handful: ip, host, user, hash...).
RUN_MAX_ENTITIES = 64
#: The longest entity name (``ip``, ``host``, ``src_ip``...).
ENTITY_NAME_MAX = 64
#: The longest entity value: a URL, a command line or a path fits (lab snapshots: 107 characters in all).
ENTITY_VALUE_MAX = 8192
#: The entity names the builder sends (``useBuilder.ts:ENTITY_TYPES``) and their labels. Fixed keys, never tenant data,
#: so a refusal may name one; any other name is never echoed.
ENTITY_LABELS: Dict[str, str] = {
    "ip": "IP",
    "host": "Host",
    "user": "User",
    "hash": "Hash",
    "domain": "Domain",
    "url": "URL",
    "cve": "CVE",
}
#: A saved playbook's description (templates: at most 600). The column is TEXT (64 KiB).
PLAYBOOK_DESCRIPTION_MAX = 4000
#: A saved playbook's tags: how many (templates: at most 9) and how long each (templates: at most 23), the alert tags'
#: own limit.
PLAYBOOK_TAGS_MAX = 20
PLAYBOOK_TAG_MAX = TAG_MAX
#: How deeply nested a graph's JSON may be: a graph is a few levels deep (graph, nodes, node, inputs, binding).
JSON_DEPTH_MAX = 64

# --- Fixed texts: never a value, never a count the caller sent ---------------------------------------------------------

TOO_MANY_NODES = f"A playbook may have at most {MAX_BLOCKS} blocks."
TOO_MANY_EDGES = f"A playbook may have at most {MAX_EDGES:,} links between blocks."
TOO_MANY_INPUTS = f"A block may have at most {MAX_INPUTS_PER_BLOCK} inputs."
INPUT_NAME_TOO_LONG = f"An input name is longer than {INPUT_NAME_MAX} characters."
LITERAL_TOO_LONG = f"A typed value is longer than {LITERAL_MAX_CHARS:,} characters."
BINDING_TOO_LONG = f"A block output, entity or item reference is longer than {BINDING_TEXT_MAX:,} characters."
GRAPH_TEXT_TOO_LONG = f"A block id or type, or a link's end, is longer than {GRAPH_TEXT_FIELD_MAX} characters."
BRANCH_TOO_LONG = f"A link's branch label is longer than {BRANCH_MAX} characters."
GRAPH_TOO_LARGE = f"The playbook is too large (more than {GRAPH_MAX_CHARS // (1024 * 1024)} MB). Remove blocks or shorten typed values."
#: RB-27: one text per entity bound (``entities_problem`` says which).
TOO_MANY_ENTITIES = f"A run may carry at most {RUN_MAX_ENTITIES} entities."
ENTITY_NAME_TOO_LONG = f"An entity name is longer than {ENTITY_NAME_MAX} characters."
ENTITY_VALUE_TOO_LONG = f"An entity value is longer than {ENTITY_VALUE_MAX:,} characters."
#: ``{label}`` is one of ``ENTITY_LABELS``' fixed labels, never a value.
NAMED_ENTITY_VALUE_TOO_LONG = "The {label} entity is longer than " + f"{ENTITY_VALUE_MAX:,} characters."
NAME_TOO_LONG_TEMPLATE = "A playbook name is at most {max} characters."
DESCRIPTION_TOO_LONG = f"A playbook description is at most {PLAYBOOK_DESCRIPTION_MAX:,} characters."
TOO_MANY_TAGS = f"A playbook may have at most {PLAYBOOK_TAGS_MAX} tags."
#: ``{position}`` is the tag's place in the list (1-based), never its text.
TAG_TOO_LONG_TEMPLATE = "Tag {position} is longer than " + f"{PLAYBOOK_TAG_MAX} characters."
EXPANSION_TOO_MUCH_WORK = (
    f"Sub-playbooks take too much work to expand (more than {MAX_EXPANSION_STEPS:,} sub-playbook blocks and loads "
    "in all). Use fewer sub-playbook blocks."
)
EXPANDED_TOO_MANY_LINKS = f"The expanded playbook has too many links between blocks (more than {MAX_EDGES:,})."
EXPANDED_TOO_LARGE = (
    f"The expanded playbook is too large (more than {EXPANDED_GRAPH_MAX_CHARS // (1024 * 1024)} MB). "
    "Use a sub-playbook fewer times, or shorten its typed values."
)
TOO_MANY_SUBPLAYBOOKS = (
    f"This playbook uses too many different sub-playbooks (more than {MAX_DISTINCT_SUBPLAYBOOKS}, nested ones included). "
    "Use fewer different sub-playbooks."
)
SUBPLAYBOOKS_TOO_LARGE_TOGETHER = (
    f"The sub-playbooks this playbook uses are too large together (more than "
    f"{LOADED_SUBPLAYBOOKS_MAX_CHARS // (1024 * 1024)} MB). Use fewer or smaller sub-playbooks."
)
#: ``{playbook_id}`` is the analyst's own reference, as the other sub-playbook texts name it; never a graph value.
SUBPLAYBOOK_TOO_LARGE = "Sub-playbook '{playbook_id}' is too large to include. Open it in the builder and make it smaller."

#: The graph bound codes ``graph_bound_problem`` returns and their texts (``validate.FIXED_MESSAGES`` carries them too).
BOUND_TEXTS: Dict[str, str] = {
    "too_many_nodes": TOO_MANY_NODES,
    "too_many_edges": TOO_MANY_EDGES,
    "too_many_inputs": TOO_MANY_INPUTS,
    "input_name_too_long": INPUT_NAME_TOO_LONG,
    "literal_too_long": LITERAL_TOO_LONG,
    "binding_too_long": BINDING_TOO_LONG,
    "graph_text_too_long": GRAPH_TEXT_TOO_LONG,
    "branch_too_long": BRANCH_TOO_LONG,
    "graph_too_large": GRAPH_TOO_LARGE,
}

#: The text fields a binding may carry (NodeRef, EntityRef, ItemRef).
_BINDING_TEXT_KEYS = ("node", "path", "entity", "item", "default")


def _field(obj: Any, name: str) -> Any:
    """``obj[name]`` for a dict, ``obj.name`` for a parsed model, else None. Never raises."""
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def _is_model(obj: Any) -> bool:
    return not isinstance(obj, type) and callable(getattr(type(obj), "model_dump", None))


def json_chars(
    value: Any,
    cap: int,
    depth_max: int = JSON_DEPTH_MAX,
    *,
    skip_none: bool = False,
    text_weight: Optional[Callable[[str], int]] = None,
    other_weight: Optional[Callable[[Any], Optional[int]]] = None,
    spaced: bool = False,
) -> int:
    """An estimate of ``value``'s compact JSON length in characters, or ``cap + 1`` as soon as it passes ``cap``, nests
    deeper than ``depth_max`` or holds a type JSON can't carry. Iterative (an explicit stack, no recursion) and it stops
    early, so a huge body costs at most ``cap`` characters' worth of work: a list's brackets and commas are counted
    before its items are pushed, so a ten-million-item list is refused at once. Escapes are not counted (a string is
    its length plus two quotes); parsed models are read through their dump. ``skip_none``: a dict entry whose value is
    None weighs nothing (a parsed graph's dump writes ``foreach``, ``name``, ``notes``, ``path`` and ``branch`` as null
    where the request left them out).

    RB-29 hooks, all off by default (RB-27's numbers are unchanged without them): ``text_weight`` weighs a string (a
    value: its weight plus two quotes; a key: plus three) in place of its length, so a caller can count escapes;
    ``other_weight`` weighs a value of a type JSON can't carry (a datetime written as its text), its None meaning
    "can't carry" as before; ``spaced`` counts ``json.dumps``' default separators (``", "`` and ``": "``), one character
    more per comma and per colon. With ``text_weight``, a string (or key) longer than the room left is over without being
    weighed (a weight is never under the length), so the work stays bounded by ``cap`` whatever one string holds. Pure."""
    over = cap + 1
    sep = 2 if spaced else 1
    total = 0
    stack = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        if depth > depth_max:
            return over
        if item is None or item is True:
            total += 4
        elif item is False:
            total += 5
        elif isinstance(item, str):
            if text_weight is not None:
                # RB-29: a string's weight is never under its length, so one longer than the room left is over at once,
                # without weighing it (a 50 MB endpoint output costs nothing here).
                if len(item) + 2 > cap - total:
                    return over
                total += text_weight(item) + 2
            else:
                total += len(item) + 2
        elif isinstance(item, (int, float)):
            total += len(repr(item))
        elif isinstance(item, dict):
            entries = [(k, c) for k, c in item.items() if c is not None] if skip_none else item.items()
            total += 2 + sep * max(len(entries) - 1, 0)
            if total > cap:
                return over
            for key, child in entries:
                if isinstance(key, str):
                    if text_weight is not None and len(key) + 2 + sep > cap - total:
                        return over
                    total += (text_weight(key) if text_weight is not None else len(key)) + 2 + sep
                elif key is None or isinstance(key, (bool, int, float)):
                    total += len(str(key)) + 2 + sep
                else:
                    return over
                if total > cap:
                    return over
                stack.append((child, depth + 1))
        elif isinstance(item, (list, tuple)):
            total += 2 + sep * max(len(item) - 1, 0)
            if total > cap:
                return over
            stack.extend((child, depth + 1) for child in item)
        elif _is_model(item):
            stack.append((item.model_dump(), depth))
        else:
            weight = other_weight(item) if other_weight is not None else None
            if weight is None:
                return over
            total += weight
        if total > cap:
            return over
    return total


def json_chars_exceed(
    value: Any,
    limit: int,
    depth_max: int = JSON_DEPTH_MAX,
    *,
    text_weight: Optional[Callable[[str], int]] = None,
    other_weight: Optional[Callable[[Any], Optional[int]]] = None,
    spaced: bool = False,
) -> bool:
    """Whether ``value``'s compact JSON would pass ``limit`` characters (or nest too deep, or isn't JSON). The RB-29
    hooks are ``json_chars``'. Pure."""
    return json_chars(value, limit, depth_max, text_weight=text_weight, other_weight=other_weight, spaced=spaced) > limit


def _long_text(value: Any, limit: int) -> bool:
    return isinstance(value, str) and len(value) > limit


def _binding_problem(binding: Any) -> Optional[str]:
    """The bound code for one input binding: a literal over ``LITERAL_MAX_CHARS``, or a reference whose text is over
    ``BINDING_TEXT_MAX``. Anything of another type is left to the model (its own error)."""
    if isinstance(binding, str):
        return "literal_too_long" if len(binding) > LITERAL_MAX_CHARS else None
    if isinstance(binding, dict) or _is_model(binding):
        for key in _BINDING_TEXT_KEYS:
            if _long_text(_field(binding, key), BINDING_TEXT_MAX):
                return "binding_too_long"
    return None


class BoundProblem(NamedTuple):
    """A graph bound broken, and where: ``code`` (of ``BOUND_TEXTS``), the block it is in (``node_id``: the block's own
    id, or a link's source, only when that id is itself within bounds: the caller's own authored text) and the input
    (``input``, only when its name is within bounds). Never a value."""

    code: str
    node_id: Optional[str] = None
    input: Optional[str] = None


#: The bound codes that sit inside one block or link: ``/validate`` reports them as a located issue (a 200), never a 422.
#: The others (``too_many_nodes`` past ``NODES_PARSE_MAX``, ``too_many_edges``) are about the whole graph.
LOCATED_BOUND_CODES = frozenset(
    ("too_many_inputs", "input_name_too_long", "literal_too_long", "binding_too_long", "graph_text_too_long", "branch_too_long"),
)


def _short_id(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and len(value) <= GRAPH_TEXT_FIELD_MAX else None


def graph_bound_location(data: Any) -> Optional[BoundProblem]:
    """The first bound a graph breaks, and where (``BoundProblem``), or None. ``data`` is a raw graph dict or a parsed
    ``PlaybookGraph``; its nodes and edges may be dicts or parsed models. Order: the block count (``NODES_PARSE_MAX``)
    and the link count, then per block its id and type, its inputs (count, names, literals and references) and its
    for-each reference, then per link its ends and branch. A field of the wrong type is left to the model, which refuses
    it with its own error. The byte cap (``GRAPH_MAX_CHARS``) is the requests' own check. Pure."""
    if not isinstance(data, dict) and not _is_model(data):
        return None
    nodes = _field(data, "nodes")
    edges = _field(data, "edges")
    nodes = nodes if isinstance(nodes, (list, tuple)) else ()
    edges = edges if isinstance(edges, (list, tuple)) else ()
    if len(nodes) > NODES_PARSE_MAX:
        return BoundProblem("too_many_nodes")
    if len(edges) > MAX_EDGES:
        return BoundProblem("too_many_edges")
    for node in nodes:
        if not isinstance(node, dict) and not _is_model(node):
            continue
        if _long_text(_field(node, "id"), GRAPH_TEXT_FIELD_MAX):
            return BoundProblem("graph_text_too_long")
        node_id = _short_id(_field(node, "id"))
        if _long_text(_field(node, "type"), GRAPH_TEXT_FIELD_MAX):
            return BoundProblem("graph_text_too_long", node_id)
        inputs = _field(node, "inputs")
        if isinstance(inputs, dict):
            if len(inputs) > MAX_INPUTS_PER_BLOCK:
                return BoundProblem("too_many_inputs", node_id)
            for name, binding in inputs.items():
                if _long_text(name, INPUT_NAME_MAX):
                    return BoundProblem("input_name_too_long", node_id)
                problem = _binding_problem(binding)
                if problem is not None:
                    return BoundProblem(problem, node_id, name if isinstance(name, str) else None)
        foreach = _field(node, "foreach")
        if foreach is not None and not isinstance(foreach, str):
            problem = _binding_problem(foreach)
            if problem is not None:
                return BoundProblem(problem, node_id, "foreach")
    for edge in edges:
        if not isinstance(edge, dict) and not _is_model(edge):
            continue
        if _long_text(_field(edge, "source"), GRAPH_TEXT_FIELD_MAX) or _long_text(_field(edge, "target"), GRAPH_TEXT_FIELD_MAX):
            return BoundProblem("graph_text_too_long")
        if _long_text(_field(edge, "branch"), BRANCH_MAX):
            return BoundProblem("branch_too_long", _short_id(_field(edge, "source")))
    return None


def graph_bound_problem(data: Any) -> Optional[str]:
    """The code of the first bound a graph breaks (``graph_bound_location``'s, without where), or None. Pure."""
    found = graph_bound_location(data)
    return found.code if found is not None else None


def entities_problem(value: Any) -> Optional[str]:
    """The fixed text for the first bound a launch's entity map breaks, or None: more than ``RUN_MAX_ENTITIES`` entries,
    a name that isn't text or is over ``ENTITY_NAME_MAX``, a value over ``ENTITY_VALUE_MAX`` (named by its label when
    the name is one of ``ENTITY_LABELS``, the builder's own, else not named). A value that isn't text is left to the
    model. Pure."""
    if not isinstance(value, dict):
        return None
    if len(value) > RUN_MAX_ENTITIES:
        return TOO_MANY_ENTITIES
    for name, entity in value.items():
        if not isinstance(name, str) or len(name) > ENTITY_NAME_MAX:
            return ENTITY_NAME_TOO_LONG
        if _long_text(entity, ENTITY_VALUE_MAX):
            label = ENTITY_LABELS.get(name)
            return NAMED_ENTITY_VALUE_TOO_LONG.format(label=label) if label else ENTITY_VALUE_TOO_LONG
    return None


def tags_problem(value: Any) -> Optional[str]:
    """The fixed text for the first bound a saved playbook's tag list breaks (more than ``PLAYBOOK_TAGS_MAX`` tags, then
    the first tag over ``PLAYBOOK_TAG_MAX`` characters, named by its position, never its text), or None. Pure."""
    if not isinstance(value, (list, tuple)):
        return None
    if len(value) > PLAYBOOK_TAGS_MAX:
        return TOO_MANY_TAGS
    for position, tag in enumerate(value, start=1):
        if _long_text(tag, PLAYBOOK_TAG_MAX):
            return TAG_TOO_LONG_TEMPLATE.format(position=position)
    return None


#: The limits a client should hold the analyst to while typing, served on ``GET /node-types`` as ``playbook_limits`` so
#: the builder's fields and these bounds can't drift (RB-27D reads them).
PLAYBOOK_LIMITS: Dict[str, int] = {
    "blocks_max": MAX_BLOCKS,
    "edges_max": MAX_EDGES,
    "inputs_per_block_max": MAX_INPUTS_PER_BLOCK,
    "literal_max_chars": LITERAL_MAX_CHARS,
    "graph_max_chars": GRAPH_MAX_CHARS,
    "entities_max": RUN_MAX_ENTITIES,
    "entity_name_max": ENTITY_NAME_MAX,
    "entity_value_max": ENTITY_VALUE_MAX,
    "description_max": PLAYBOOK_DESCRIPTION_MAX,
    "tags_max": PLAYBOOK_TAGS_MAX,
    "tag_max": PLAYBOOK_TAG_MAX,
    "subplaybooks_max": MAX_DISTINCT_SUBPLAYBOOKS,
}
