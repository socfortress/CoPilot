"""RB-29: a byte bound on every stored block result, with its fixed notes.

Before RB-29 a native block's result had no size limit: ``LIST_CAPS`` bounds how many rows a list keeps, never how big
a row is (a Velociraptor command's stdout, a collected artifact row, a CoPilot Action's responses), and a for-each kept
every item's whole data (up to 200 items). One block could put tens of megabytes in one JSON cell: past MySQL's
``max_allowed_packet`` the save raised and the run crashed after its blocks had acted, and below it every poll and every
finalize parsed and re-serialized the blob on the single event loop. Shuffle's results were already bounded
(``shuffle.MAX_RESULT_BYTES``, 64 KiB, and ``STEP_RESULTS_*``); these caps bound everything else the same way.

The caps:

- ``RESULT_BLOCK_BYTES`` (2 MiB, ``graph_limits.GRAPH_MAX_CHARS``): a block's stored result, single or for-each. It holds
  a Shuffle for-each at its own caps (``MAX_SHUFFLE_FOREACH_ITEMS`` items of ``MAX_RESULT_BYTES`` plus
  ``STEP_RESULTS_ITEM_BYTES``) and a datastore for-each (``MAX_DATASTORE_FOREACH_ITEMS`` x ``MAX_RESULT_BYTES``) uncut.
- ``RESULT_ITEM_BYTES`` (64 KiB, ``shuffle.MAX_RESULT_BYTES``): one item of a native for-each, as SB-16 bounds a Shuffle
  result. Shuffle and datastore items keep the block cap: SB-16 and SB-9 bound them already.
- ``RESULT_ROW_BYTES`` (64 KiB): one row of the list a block cuts, and one top-level text value.

A size is an upper bound on the stored text (``json.dumps`` with its default separators and ``ensure_ascii``, as the
JSON column writes it): every non-ASCII character weighs its ``\\uXXXX`` escape. So a cut result's ``json.dumps`` never
passes its cap. A cut is deterministic, never mutates its input and never splits a character: the block's own list is
cut from the end (its ``truncated`` note restamped, D21/R46's ``{field, kept, total}``), every top-level scalar the
engine reads (``may_have_run``, ``timed_out``, ``count``...) is kept first, then the short text values, then every key
in ``ENGINE_KEYS``, then the other text values (each at most a row; no engine key or text crowds out the text values
after it, which stay at worst empty), then the other keys in order.
``result_cut`` (a fixed note, the limit and how many values were shortened) says so. A for-each keeps its ``truncated``
note as it was (what ran against the list) and ``result_cut`` names its ``items`` cut instead. Measuring and cutting
never weigh more of a text than the limit it is held to, so a 50 MB output costs no more than its kept prefix.

A block's status is never touched; its summary and error are separate columns (MySQL ``TEXT``, 64 KiB) bounded on their
own to ``TEXT_MAX_CHARS`` code points (``bound_text``), with a fixed note when cut.

RB-36, the run as a whole: every cap above is per block, and a run may hold 500 blocks, so a run's stored results could
reach about a gigabyte, every poll reading and serializing all of it. ``RUN_RESULT_BUDGET_BYTES`` (32 MiB) bounds what one
run stores: ``RunResultBudget`` (seeded from the rows already stored, taken synchronously before a result is bounded, so
the blocks of one wave never both take the last room) grants each result its cap while room remains, then never less
than ``RUN_RESULT_FLOOR_BYTES`` (a row: the flags and engine keys still fit), and a result cut because the run's room ran
out carries ``result_cut`` with ``RUN_RESULT_CUT_NOTE``. A run's worst case is then about the budget plus a floor per
block. A poll serializes at most ``RUN_READ_BYTES`` of results and inputs (``read_views``): open decisions first, a
value that doesn't fit is replaced by its flags (data) or left out (inputs). Neither changes a stored row or the API
shape.

Pure: no I/O, no app import but the domain modules below.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

from app.playbooks.domain.graph_limits import GRAPH_MAX_CHARS
from app.playbooks.domain.graph_limits import JSON_DEPTH_MAX
from app.playbooks.domain.graph_limits import json_chars
from app.playbooks.domain.outputs import truncation
from app.playbooks.domain.shuffle import MAX_RESULT_BYTES

#: The most a stored block result may weigh (characters of ``json.dumps`` text): single or for-each.
RESULT_BLOCK_BYTES = GRAPH_MAX_CHARS
#: The most one item of a native for-each may weigh: Shuffle's own per-result cap (SB-16).
RESULT_ITEM_BYTES = MAX_RESULT_BYTES
#: A result at most this heavy is measured on the event loop; a heavier one is bounded in a worker thread.
RESULT_QUICK_BYTES = 64 * 1024
#: The most one row of a cut list, or one top-level text value, may weigh once a result is cut.
RESULT_ROW_BYTES = 64 * 1024
#: How far over ``RESULT_BLOCK_BYTES`` the save's backstop lets a value through before it cuts it itself.
RESULT_SLACK_BYTES = 64 * 1024
#: Room kept for the ``truncated`` and ``result_cut`` notes a cut adds.
MARKER_RESERVE = 4096

#: The most a stored summary or error may hold, in code points: 4 bytes of UTF-8 each stays well under MySQL's 64 KiB
#: ``TEXT`` column (a block's summary can carry a bound value: an IOC, a host name, a prompt's question).
TEXT_MAX_CHARS = 4000
#: The fixed note a cut summary or error ends with (never a value).
TEXT_CUT_NOTE = " [cut to its size limit]"

#: A top-level text value at most this long is kept whole before the engine keys when a result is cut (an id, a host
#: name, a status), while such values take at most half the room.
SHORT_TEXT_CHARS = 256

#: The fixed note of a cut result (never a value).
RESULT_CUT_NOTE = "Part of this result was left out to keep the stored result under its size limit"
#: The fixed note of a result that couldn't be measured or cut: only its top-level flags are kept.
RESULT_UNSTORABLE_NOTE = "This result couldn't be stored: only its top-level flags were kept"

#: RB-36: the most one run's stored block results may weigh together (characters of ``json.dumps`` text). Read when a
#: ``RunResultBudget`` is made, so a test can lower it.
RUN_RESULT_BUDGET_BYTES = 32 * 1024 * 1024
#: RB-36: what a result is still granted once its run's budget is spent: a row, so its flags and engine keys still fit.
RUN_RESULT_FLOOR_BYTES = RESULT_ROW_BYTES
#: RB-36: the fixed note of a result cut because its run reached its stored-result limit (never a value).
RUN_RESULT_CUT_NOTE = "Part of this result was left out because the run reached its stored-result limit"
#: RB-36: the most one ``GET /runs/{id}`` serializes of its blocks' results and recorded inputs together. At least a
#: run's worst stored results (the budget plus a floor per block), so it only bites legacy runs and extreme inputs.
RUN_READ_BYTES = 64 * 1024 * 1024
#: RB-36: the fixed note of a result left out of one read of a run because the read reached its size limit.
RUN_READ_CUT_NOTE = "This result is stored but can't be shown: this run's results together are over what one view can show"

#: The keys the engine reads from a block's data (approvals, resumes, recovery, Shuffle outcomes, for-each rows): kept
#: before any other key when a result is cut, so the engine never loses what it decides by. Scalars are kept anyway.
ENGINE_KEYS = frozenset(
    {
        "truncated",
        "stopped",
        "results",
        "runs",
        "shuffle_run",
        "shuffle_item_runs",
        "previous_shuffle_item_runs",
        "shuffle_outcome",
        "shuffle_checked",
        "shuffle_waiting",
        "shuffle_unchecked",
        "settled",
        "not_sent",
        "item_cap",
        "would_refuse",
        "simulated",
        "unsafe_inputs",
        "untrusted_inputs",
        "untrusted_sources",
        "defaulted_inputs",
        "pending_inputs",
        "requeued",
        "previous_approvals",
        "question",
        "options",
        # PB-10: an approved change whose result could not be saved (interrupted_cause and the block's card read it)
        "unrecorded",
    },
)

#: The control characters ``json.dumps`` escapes as six characters (counted with one ``str.count`` each: no list built).
_CTRL_CHARS = tuple(chr(code) for code in range(0x20))
_HIGH_SURROGATES = ("\ud800", "\udbff")
#: ``_fit``: nothing fits in the room given.
_NOFIT = object()


def json_text(value: Any) -> str:
    """A value JSON can't encode: a date/datetime as ISO 8601, anything else as its text."""
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def stored_text_weight(text: str) -> int:
    """An upper bound on ``len(json.dumps(text)) - 2`` (``ensure_ascii``): one per ASCII character, one more per quote
    and backslash, five more per control character, six per non-ASCII character and twelve per one outside the BMP.
    C-speed passes over the text, no Python loop and no list of matches. Never under ``len(text)``, so a caller with a
    limit checks the length first (``weight_within``): the work is then bounded by the limit, not by the text. Pure."""
    weight = len(text) + text.count('"') + text.count("\\") + 5 * sum(text.count(ch) for ch in _CTRL_CHARS)
    if not text.isascii():
        non_ascii = len(text) - len(text.encode("ascii", "ignore"))
        astral = len(text.encode("utf-16-le", "surrogatepass")) // 2 - len(text)
        weight += 5 * non_ascii + 6 * astral
    return weight


def bound_text(text: Any, max_chars: int = TEXT_MAX_CHARS) -> Any:
    """A summary or error text cut to ``max_chars`` code points with ``TEXT_CUT_NOTE`` at its end, never ending in a
    lone high surrogate; anything that isn't a string, or fits, comes back as it is. Deterministic. Pure."""
    if not isinstance(text, str) or len(text) <= max_chars:
        return text
    out = text[: max(max_chars - len(TEXT_CUT_NOTE), 0)]
    if out and _HIGH_SURROGATES[0] <= out[-1] <= _HIGH_SURROGATES[1]:
        out = out[:-1]
    return out + TEXT_CUT_NOTE


def weight_within(text: str, limit: int) -> int:
    """``stored_text_weight(text)``, or ``limit + 1`` without weighing it when ``text`` is longer than ``limit`` (its
    weight is never under its length). Pure."""
    if len(text) > limit:
        return limit + 1
    return stored_text_weight(text)


def _other_weight(value: Any) -> Optional[int]:
    try:
        return stored_text_weight(json_text(value)) + 2
    except Exception:
        return None


def stored_size(value: Any, cap: int) -> int:
    """An upper bound on ``value``'s stored JSON text (``json.dumps`` default separators, ``ensure_ascii``, dates and
    other values as their text), or ``cap + 1`` as soon as it passes ``cap`` or nests deeper than ``JSON_DEPTH_MAX``.
    Stops early (``graph_limits.json_chars``), so a huge value costs at most ``cap`` characters' worth of work. Pure."""
    return json_chars(value, cap, JSON_DEPTH_MAX, text_weight=stored_text_weight, other_weight=_other_weight, spaced=True)


def _key_text(key: Any) -> str:
    """A dict key as ``json.dumps`` writes it (a string; true/false/null, a number's text, anything else its text)."""
    if isinstance(key, str):
        return key
    if key is True:
        return "true"
    if key is False:
        return "false"
    if key is None:
        return "null"
    if isinstance(key, int):
        return int.__repr__(key)
    if isinstance(key, float):
        return float.__repr__(key)
    return json_text(key)


def _clip(text: str, chars: int, count: List[int]) -> str:
    """The longest prefix of ``text`` whose stored weight is at most ``chars``, never ending in a lone high surrogate.
    Counted in ``count`` when it shortened ``text``. Only the first ``chars`` characters are ever weighed (a weight is
    never under the length), so a 50 MB text costs no more than its kept prefix."""
    if weight_within(text, chars) <= chars:
        return text
    text = text[: max(chars, 0)]
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if stored_text_weight(text[:mid]) <= chars:
            lo = mid
        else:
            hi = mid - 1
    out = text[:lo]
    if out and _HIGH_SURROGATES[0] <= out[-1] <= _HIGH_SURROGATES[1]:
        out = out[:-1]
    count[0] += 1
    return out


def _number_weight(value: Any) -> Optional[int]:
    try:
        return len(int.__repr__(value) if isinstance(value, int) else float.__repr__(value))
    except ValueError:  # an int past Python's digit limit
        return None


def _empty(value: Any) -> Tuple[Any, int]:
    """The empty value of ``value``'s kind and its weight: ``""``, ``[]``, ``{}``, else null (a small scalar keeps)."""
    if isinstance(value, str):
        return "", 2
    if isinstance(value, (list, tuple)):
        return [], 2
    if isinstance(value, dict):
        return {}, 2
    if value is True:
        return True, 4
    if value is False:
        return False, 5
    if isinstance(value, (int, float)) and not (isinstance(value, float) and not math.isfinite(value)):
        weight = _number_weight(value)
        if weight is not None and weight <= 4:
            return value, weight
    return None, 4


def _fit(value: Any, budget: int, depth: int, count: List[int]) -> Any:
    """``(value fitted to budget, its weight)``, or ``_NOFIT`` when not even its empty form fits. JSON values only come
    out: NaN and infinities null, non-string keys their text, tuples lists, dates and other objects their text, a value
    past ``JSON_DEPTH_MAX`` null. Never mutates ``value``. Each value shortened, emptied or left out adds one to
    ``count``."""
    if depth > JSON_DEPTH_MAX:
        count[0] += 1
        return (None, 4) if budget >= 4 else _NOFIT
    if value is None or value is True:
        return (value, 4) if budget >= 4 else _NOFIT
    if value is False:
        return (False, 5) if budget >= 5 else _NOFIT
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return (None, 4) if budget >= 4 else _NOFIT  # JSON has no NaN or infinity: written null, nothing cut
        weight = _number_weight(value)
        if weight is None:
            count[0] += 1
            return (None, 4) if budget >= 4 else _NOFIT
        return (value, weight) if weight <= budget else _NOFIT
    if isinstance(value, str):
        if budget < 2:
            return _NOFIT
        out = _clip(value, budget - 2, count)
        return out, stored_text_weight(out) + 2
    if isinstance(value, (list, tuple)):
        if budget < 2:
            return _NOFIT
        items: List[Any] = []
        used = 2
        for item in value:
            sep = 2 if items else 0
            room = budget - used - sep
            before = count[0]
            got = _fit(item, room, depth + 1, count)
            if got is _NOFIT:
                count[0] = before + 1
                break
            fitted, weight = got
            if count[0] != before and items:
                # Not the first item and it had to be shortened: the list keeps whole items only.
                count[0] = before + 1
                break
            items.append(fitted)
            used += sep + weight
            if count[0] != before:
                break  # the first item, shortened: nothing after it fits
        return items, used
    if isinstance(value, dict):
        if budget < 2:
            return _NOFIT
        out_d: Dict[str, Any] = {}
        used = 2
        shrinking = False
        for key, child in value.items():
            name = _key_text(key)
            sep = 2 if out_d else 0
            key_weight = weight_within(name, budget) + 4
            room = budget - used - sep - key_weight
            if shrinking:
                empty, weight = _empty(child)
                if weight > room:
                    count[0] += 1
                    break
                if empty != child:
                    count[0] += 1
                out_d[name] = empty
                used += sep + key_weight + weight
                continue
            before = count[0]
            got = _fit(child, room, depth + 1, count) if room >= 0 else _NOFIT
            if got is _NOFIT:
                count[0] = before + 1
                break
            fitted, weight = got
            out_d[name] = fitted
            used += sep + key_weight + weight
            if count[0] != before:
                shrinking = True
        return out_d, used
    text = json_text(value)
    if budget < 2:
        return _NOFIT
    clipped = _clip(text, budget - 2, count)
    return clipped, stored_text_weight(clipped) + 2


def fit(value: Any, budget: int) -> Any:
    """``value`` as JSON values whose stored text weighs at most ``budget`` (null when not even that fits).
    Deterministic, never mutates ``value``: a string cut by code point (never a lone high surrogate at its end), a list
    a prefix of whole items (only the first item shortened when not even it fits), a dict its entries in order (the
    first that doesn't fit shortened, later ones emptied while they fit), NaN and infinities null, a key that isn't a
    string its text, anything past ``JSON_DEPTH_MAX`` null. Pure."""
    got = _fit(value, budget, 0, [0])
    return None if got is _NOFIT else got[0]


def jsonable(value: Any) -> Any:
    """``value`` as plain JSON values (``fit`` with no size limit to speak of). Pure."""
    return fit(value, 1 << 62)


def _is_scalar(value: Any) -> bool:
    return value is None or isinstance(value, (bool, int, float, str))


def _whole(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def cut_marker(note: str, cap: int, shortened: int, list_cut: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The ``result_cut`` value a cut adds: its fixed note, the limit and how many values were shortened or left out.
    ``list_cut`` (``{field, kept, of}``): the list cut for size when its ``truncated`` note is left as it was (a
    for-each's note says what ran against the list; the byte cut is said here instead)."""
    marker: Dict[str, Any] = {"note": note, "limit_bytes": cap, "shortened": shortened}
    if list_cut is not None:
        marker.update(list_cut)
    return marker


def unstorable(data: Any, cap: int, note: str = RESULT_UNSTORABLE_NOTE) -> Dict[str, Any]:
    """The result kept when bounding one failed: its top-level flags (booleans, null and finite numbers, under short
    keys, from its first 64 entries) and ``result_cut`` with ``note`` (``RESULT_UNSTORABLE_NOTE`` by default). Never
    raises. Pure."""
    out: Dict[str, Any] = {}
    left_out = 0
    try:
        if isinstance(data, dict):
            for index, (key, value) in enumerate(data.items()):
                if index >= 64:
                    left_out += 1
                    break
                flag = value is None or isinstance(value, bool) or (isinstance(value, (int, float)) and _number_weight(value) is not None)
                if isinstance(value, float) and not math.isfinite(value):
                    flag = False
                if isinstance(key, str) and len(key) <= 64 and key != "result_cut" and flag:
                    out[key] = value
                else:
                    left_out += 1
        else:
            left_out = 1
    except Exception:
        out = {}
    out["result_cut"] = cut_marker(note, cap, left_out)
    return out


def bound_data(
    data: Any,
    cap: int,
    *,
    list_field: Optional[str] = None,
    row_cap: Optional[int] = None,
    restamp: bool = True,
    note: str = RESULT_CUT_NOTE,
) -> Tuple[Any, bool]:
    """``(data bounded to cap, whether it was cut)``. Data whose stored text fits comes back as the same object. Else a
    new dict (non-dict data wrapped as ``{"value": ...}``) built within ``cap`` less ``MARKER_RESERVE``, in this order:
    every top-level flag (null, booleans, numbers), then the short top-level text values (``SHORT_TEXT_CHARS``, whole,
    while they take at most half the room), then ``ENGINE_KEYS`` (but ``list_field``; a text one at most ``row_cap``),
    then the other top-level text values (each at most ``row_cap``); neither an engine key nor a text value takes the
    room the text values after it need to stay present (one left without room is kept empty), then ``list_field``'s rows (each fitted to
    ``row_cap``, default ``min(RESULT_ROW_BYTES, cap // 4)``, appended whole while they fit), then the other keys in
    order. Keys keep their original order. A list cut restamps ``truncated`` (its total the larger of the list's length
    and an earlier note's total on the same field); with ``restamp=False`` the ``truncated`` note is kept as it was and
    ``result_cut`` names the list instead (``field``, ``kept``, ``of``). ``result_cut`` says a cut happened, with
    ``note`` (``RESULT_CUT_NOTE`` by default; RB-36: ``RUN_RESULT_CUT_NOTE`` when the run's budget set ``cap``).
    Deterministic, never mutates ``data``. Pure."""
    if stored_size(data, cap) <= cap:
        return data, False
    source: Dict[Any, Any] = data if isinstance(data, dict) else {"value": data}
    row_cap = row_cap if row_cap is not None else min(RESULT_ROW_BYTES, cap // 4)
    budget = max(cap - MARKER_RESERVE, 0)
    count = [0]
    chosen: Dict[str, Any] = {}
    used = 2

    def key_weight_of(name: str) -> int:
        return weight_within(name, budget) + 4

    def place(name: str, value: Any, limit: Optional[int] = None) -> None:
        nonlocal used
        sep = 2 if chosen else 0
        key_weight = key_weight_of(name)
        room = budget - used - sep - key_weight
        if limit is not None:
            room = min(room, limit)
        got = _fit(value, room, 1, count) if room >= 0 else _NOFIT
        if got is _NOFIT:
            count[0] += 1
            return
        chosen[name] = got[0]
        used += sep + key_weight + got[1]

    names = [(_key_text(key), value) for key, value in source.items()]
    list_value = None
    list_name = list_field if list_field is not None and isinstance(source.get(list_field), (list, tuple)) else None
    # 1. Every top-level flag the engine decides by (may_have_run, timed_out, count...): small, placed first.
    for name, value in names:
        if name not in chosen and name != list_name and _is_scalar(value) and not isinstance(value, str):
            place(name, value)
    # The top-level text values that aren't engine keys: each must stay present (at worst empty), so what they need empty
    # is held back from the engine keys below, and each one from the ones before it.
    texts = [(name, value) for name, value in names if name != list_name and name not in ENGINE_KEYS and isinstance(value, str)]

    def empty_need(name: str) -> int:
        return 2 + key_weight_of(name) + 2

    # 2. The short text values (an id, a host name, a status), whole, while they take at most half the room.
    for name, value in texts:
        if name not in chosen and len(value) <= SHORT_TEXT_CHARS:
            sep = 2 if chosen else 0
            weight = sep + key_weight_of(name) + stored_text_weight(value) + 2
            if used + weight <= budget // 2:
                place(name, value)
    # 3. The keys the engine reads (a text one, such as a prompt's question, at most a row), never taking the room the
    #    text values left need to stay present.
    for name, value in names:
        if name not in chosen and name != list_name and name in ENGINE_KEYS:
            sep = 2 if chosen else 0
            reserve = sum(empty_need(n) for n, _v in texts if n not in chosen)
            limit = budget - used - sep - key_weight_of(name) - reserve
            if isinstance(value, str):
                limit = min(limit, row_cap)
            place(name, value, max(limit, 2))
    # 4. The other text values, each at most a row and leaving room for the ones after it (at least empty).
    left = [(name, value) for name, value in texts if name not in chosen]
    rests = [0] * (len(left) + 1)
    for index in range(len(left) - 1, -1, -1):
        rests[index] = rests[index + 1] + empty_need(left[index][0])
    for index, (name, value) in enumerate(left):
        sep = 2 if chosen else 0
        place(name, value, max(min(row_cap, budget - used - sep - key_weight_of(name) - rests[index + 1]), 2))
    # 5. The block's own list, cut from the end.
    kept = 0
    list_cut = False
    if list_name is not None:
        list_value = source[list_name]
        sep = 2 if chosen else 0
        key_weight = key_weight_of(list_name)
        room = budget - used - sep - key_weight
        if room >= 2:
            rows: List[Any] = []
            list_used = 2
            for row in list_value:
                row_sep = 2 if rows else 0
                before = count[0]
                got = _fit(row, row_cap, 2, count)
                if got is _NOFIT or list_used + row_sep + got[1] > room:
                    count[0] = before
                    break
                rows.append(got[0])
                list_used += row_sep + got[1]
            chosen[list_name] = rows
            used += sep + key_weight + list_used
            kept = len(rows)
        list_cut = kept < len(list_value)
    # 6. Everything else, in order.
    for name, value in names:
        if name not in chosen and name != list_name:
            place(name, value)
    out: Dict[str, Any] = {}
    for name, _value in names:
        if name in chosen and name not in out:
            out[name] = chosen[name]
    shortened = count[0]
    list_note: Optional[Dict[str, Any]] = None
    if list_cut and list_name is not None and list_value is not None:
        shortened += 1
        if restamp:
            total = len(list_value)
            earlier = source.get("truncated")
            if isinstance(earlier, dict) and earlier.get("field") == list_name:
                earlier_total = _whole(earlier.get("total"))
                if earlier_total is not None and earlier_total > total:
                    total = earlier_total
            out.update(truncation(list_name, kept, total))
        else:
            list_note = {"field": list_name, "kept": kept, "of": len(list_value)}
    out["result_cut"] = cut_marker(note, cap, shortened, list_note)
    if stored_size(out, cap) > cap:
        fallback: Dict[str, Any] = {}
        for name, value in out.items():
            if name != "result_cut" and (value is None or isinstance(value, (bool, int, float))):
                fallback[name] = value
        fallback["result_cut"] = out["result_cut"]
        if stored_size(fallback, cap) > cap:
            fallback = {"result_cut": out["result_cut"]}
        return fallback, True
    return out, True


class RunResultBudget:
    """RB-36: what one run may still store of its block results (``RUN_RESULT_BUDGET_BYTES`` in all), seeded with what
    its rows already hold (``used``). ``reserve`` is synchronous and counts its grant as taken until ``settle``, so the
    blocks of one wave never both take the last room: each gets its cap while room remains, then what room is left, and
    never less than ``floor`` (``RUN_RESULT_FLOOR_BYTES``: the flags and engine keys still fit once the budget is spent).
    ``settle`` releases the reservation and charges what was actually stored (never more than the grant). The limit and
    floor are read when the budget is made. Pure."""

    def __init__(self, used: int = 0, limit: Optional[int] = None, floor: Optional[int] = None) -> None:
        self.limit = RUN_RESULT_BUDGET_BYTES if limit is None else int(limit)
        self.floor = RUN_RESULT_FLOOR_BYTES if floor is None else int(floor)
        self.used = max(int(used or 0), 0)
        self.reserved = 0

    def room(self) -> int:
        """What is left once the stored and the reserved results are counted (never negative)."""
        return max(self.limit - self.used - self.reserved, 0)

    def reserve(self, cap: int) -> int:
        """The bytes a result bounded to ``cap`` may take now (``cap`` while room remains, else the room left, never
        under ``min(cap, floor)``), counted as reserved until ``settle``."""
        room = self.room()
        grant = cap if cap <= room else max(min(cap, room), min(cap, self.floor))
        self.reserved += grant
        return grant

    def settle(self, grant: int, weight: int) -> None:
        """Release ``grant`` and charge ``weight`` (what was stored, at most the grant)."""
        self.reserved = max(self.reserved - grant, 0)
        self.used += max(min(int(weight), grant), 0)


def read_views(items: List[Tuple[Any, Any, Any, bool]], limit: Optional[int] = None) -> Dict[Any, Tuple[Any, Any]]:
    """RB-36: what one read of a run serializes of its blocks: ``{key: (data, inputs)}`` from ``(key, data, inputs,
    priority)`` items, at most ``limit`` (``RUN_READ_BYTES``) in all. The ``priority`` rows (a decision waiting on a
    person, or an approved change running) first, each with its result then its recorded inputs, so a decision always
    shows what it acts on; then the other rows' results, then their inputs, in order. A result that doesn't fit what is
    left is replaced by its flags and ``result_cut`` with ``RUN_READ_CUT_NOTE`` (``unstorable``), inputs that don't fit
    by None. Values that fit come back as the same objects. Never mutates. Pure."""
    limit = RUN_READ_BYTES if limit is None else limit
    room = limit
    data_views: Dict[int, Any] = {}
    input_views: Dict[int, Any] = {}

    def take_data(i: int) -> None:
        nonlocal room
        data = items[i][1]
        if data is None:
            data_views[i] = None
            return
        size = stored_size(data, room)
        if size <= room:
            data_views[i] = data
            room -= size
            return
        view = unstorable(data, limit, note=RUN_READ_CUT_NOTE)
        data_views[i] = view
        room = max(room - stored_size(view, limit), 0)

    def take_inputs(i: int) -> None:
        nonlocal room
        inputs = items[i][2]
        if inputs is None:
            input_views[i] = None
            return
        size = stored_size(inputs, room)
        if size <= room:
            input_views[i] = inputs
            room -= size
        else:
            input_views[i] = None

    first = [i for i in range(len(items)) if items[i][3]]
    rest = [i for i in range(len(items)) if not items[i][3]]
    for i in first:
        take_data(i)
        take_inputs(i)
    for i in rest:
        take_data(i)
    for i in rest:
        take_inputs(i)
    return {items[i][0]: (data_views[i], input_views[i]) for i in range(len(items))}
