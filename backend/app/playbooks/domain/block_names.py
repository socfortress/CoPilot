"""Block names: the one definition of what an analyst may call a block on the canvas.

A name is a display handle (``vt_reputation_1``) shown in the run record, the approval card and the run
summary instead of an opaque id. The engine never runs on names: bindings, edges, taint and approvals all
name blocks by id. A name is analyst-written text, so it never reaches a command, a query or markup
unescaped. Pure: no I/O, no imports from the rest of the feature.
"""
from __future__ import annotations

import re
from typing import Any
from typing import Callable
from typing import Dict
from typing import Iterable
from typing import Mapping
from typing import Optional
from typing import Set

#: A block name: 1 to 50 ASCII letters, digits or underscores.
BLOCK_NAME_MAX = 50
BLOCK_NAME_PATTERN = r"^[A-Za-z0-9_]+$"
#: A block's notes: free analyst text, at most this many characters.
BLOCK_NOTES_MAX = 500
#: The fixed refusal for a graph that gives two blocks the same name (case-insensitive).
DUPLICATE_BLOCK_NAMES = "Block names must be unique"
#: The fixed 422 reasons for an invalid name or notes (never the value itself).
INVALID_BLOCK_NAME = f"Block names use only letters, digits and underscores, up to {BLOCK_NAME_MAX} characters"
INVALID_BLOCK_NOTES = f"Block notes are at most {BLOCK_NOTES_MAX} characters"
#: An inlined sub-playbook block is named ``<outer>__<inner>``; the inner part keeps at least this much.
INLINED_SEPARATOR = "__"
INLINED_INNER_MIN = 30

_NAME = re.compile(r"[A-Za-z0-9_]+")
_NOT_NAME_CHAR = re.compile(r"[^A-Za-z0-9_]")


def is_block_name(value: Any) -> bool:
    """Whether ``value`` is a valid block name (``fullmatch``: a trailing newline never passes)."""
    return isinstance(value, str) and 1 <= len(value) <= BLOCK_NAME_MAX and _NAME.fullmatch(value) is not None


def _field(item: Any, key: str) -> Any:
    if isinstance(item, Mapping):
        return item.get(key)
    return getattr(item, key, None)


def names_by_id(nodes: Any) -> Dict[str, str]:
    """``{block id: name}`` for the blocks that carry a valid name. Takes ``GraphNode`` objects or snapshot
    dicts; anything malformed (not a list, a non-string id, an invalid name) is left out."""
    if not isinstance(nodes, list):
        return {}
    out: Dict[str, str] = {}
    for item in nodes:
        node_id = _field(item, "id")
        name = _field(item, "name")
        if isinstance(node_id, str) and is_block_name(name):
            out[node_id] = name
    return out


def has_duplicate_names(names: Iterable[Optional[str]]) -> bool:
    """Whether two names are equal, ignoring case. ``None`` and ``""`` (no name) never collide."""
    seen: Set[str] = set()
    for name in names:
        if not isinstance(name, str) or not name:
            continue
        key = name.lower()
        if key in seen:
            return True
        seen.add(key)
    return False


def clean_block_name(value: Any) -> Optional[str]:
    """A name from unvalidated data (a saved playbook's graph): every other character becomes ``_``, cut to
    the maximum; ``None`` when nothing is left."""
    if not isinstance(value, str):
        return None
    cleaned = _NOT_NAME_CHAR.sub("_", value.strip())[:BLOCK_NAME_MAX]
    return cleaned or None


def clean_block_notes(value: Any) -> Optional[str]:
    """Notes from unvalidated data: text cut to the maximum, anything else ``None``."""
    if not isinstance(value, str):
        return None
    return value[:BLOCK_NOTES_MAX]


def unique_block_name(
    base: str,
    taken: Set[str],
    next_suffix: Optional[Dict[str, int]] = None,
    compose: Optional[Callable[[str], str]] = None,
) -> str:
    """``base`` (cut to the maximum), or ``base_2``, ``base_3``… when a name is already ``taken`` (lowercase
    keys). The chosen name is added to ``taken``.

    ``compose(suffix)`` builds the candidate for a suffix (``""``, ``"_2"``…) when the default (cut ``base``,
    then append) would cut the wrong end. ``next_suffix`` remembers, per first candidate, the next suffix to
    try, so naming many colliding blocks is linear rather than quadratic; pass the same dict for a whole graph.
    """
    if compose is None:

        def compose(suffix: str) -> str:
            return base[: BLOCK_NAME_MAX - len(suffix)] + suffix

    candidate = compose("")
    key = candidate.lower()
    if key in taken:
        n = next_suffix.get(key, 2) if next_suffix is not None else 2
        while True:
            candidate = compose(f"_{n}")
            n += 1
            if candidate.lower() not in taken:
                break
        if next_suffix is not None:
            next_suffix[key] = n
    taken.add(candidate.lower())
    return candidate


def inlined_block_name(prefix: str, inner: str, suffix: str = "") -> str:
    """An inlined sub-playbook block's name: ``<prefix>__<inner><suffix>`` within the maximum. The inner
    name is what tells the blocks apart, so it keeps at least ``INLINED_INNER_MIN`` characters (all of it
    when shorter) and the suffix is never cut; the outer prefix is what gets shortened."""
    room = BLOCK_NAME_MAX - len(INLINED_SEPARATOR) - len(suffix)
    kept = inner[: min(room, max(INLINED_INNER_MIN, room - len(prefix)))]
    head = prefix[: room - len(kept)]
    return f"{head}{INLINED_SEPARATOR}{kept}{suffix}"


def untrusted_sources(provenance: Mapping[str, str], by_id: Mapping[str, Any], names: Mapping[str, str]) -> Dict[str, Dict[str, Any]]:
    """For an approval card: each input carrying untrusted data → the block it came from, by id, name and
    type. The type is the authority (a name is chosen by the analyst and can sound trustworthy)."""
    return {
        inp: {"block_id": src, "block_name": names.get(src), "block_type": getattr(by_id.get(src), "type", None)}
        for inp, src in provenance.items()
    }
