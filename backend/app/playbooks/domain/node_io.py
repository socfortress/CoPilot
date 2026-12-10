"""What a block was called with, and where each value came from (R21, debugger step 1). Pure: no I/O.

Every executed block stores, per input, the value it ran with (``resolved_inputs``) and its source
(``input_sources``): a literal, a run entity, an upstream block's datapath, or the current for-each item. A source
is ``untrusted`` exactly when R08's taint says so (``taint.untrusted_input_sources``), with the block the untrusted
chain began at as ``origin``; nothing here re-derives taint.

A stored value is **redacted first** (an input named like a secret is replaced whole; otherwise S15's
``redact_secrets``), then capped at ``MAX_IO_VALUE_BYTES`` of serialized JSON: a longer value becomes
``{"truncated": True, "preview": <the first PREVIEW_CHARS characters of the redacted text>, "bytes": <UTF-8 size of
the whole value (a list: its JSON)>}``. The cap only ever sees redacted text, so a preview can't show part of a secret.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Set

from app.playbooks.domain.sanitize import MAX_SANITIZE_INPUT
from app.playbooks.domain.sanitize import REDACTED
from app.playbooks.domain.sanitize import redact_secrets
from app.playbooks.domain.sanitize import strip_unsafe_chars
from app.playbooks.domain.taint import untrusted_input_sources
from app.playbooks.schema.playbooks import EntityRef
from app.playbooks.schema.playbooks import ItemRef
from app.playbooks.schema.playbooks import NodeRef

#: The most a stored input value may take, serialized as JSON (UTF-8 bytes).
MAX_IO_VALUE_BYTES = 4096
#: How many characters of a capped value are kept as its preview.
PREVIEW_CHARS = 1024
#: An input whose *name* says it holds a secret is never stored, whatever its value looks like.
_SECRET_NAME = re.compile(r"(?i)(password|passwd|passphrase|secret|token|api[_-]?key|apikey|private[_-]?key|credential)")


def input_sources(
    graph: Any,
    node_id: str,
    taint: Optional[Dict[str, bool]] = None,
    defaulted: Optional[Set[str]] = None,
) -> Dict[str, Dict[str, Any]]:
    """``{input_name: source}`` for a graph node's bindings, ``{}`` when the node isn't in the graph.

    ``{kind: "literal"}``, ``{kind: "entity", entity_type}``, ``{kind: "node", node, path}`` or, for a for-each
    block's item input, ``{kind: "item", node, path, foreach_path}`` (``node``/``foreach_path``: the list it iterates,
    ``path``: the field of each item). Each carries ``untrusted`` and, when true, ``origin``.

    CF-8: a ``node`` source also carries ``optional: True`` when its binding is optional, and ``default_used: True``
    when the input is in ``defaulted`` (it read its default, the source having not run). ``untrusted``/``origin`` stay
    the source's (taint is static per binding), whether or not the default was used. A binding that isn't optional gets
    exactly the keys it had before CF-8."""
    node = next((n for n in getattr(graph, "nodes", None) or [] if n.id == node_id), None)
    if node is None:
        return {}
    untrusted = untrusted_input_sources(graph, node_id, taint)
    foreach = getattr(node, "foreach", None)
    out: Dict[str, Dict[str, Any]] = {}
    for name, binding in (node.inputs or {}).items():
        if isinstance(binding, EntityRef):
            src: Dict[str, Any] = {"kind": "entity", "entity_type": binding.entity}
        elif isinstance(binding, NodeRef):
            src = {"kind": "node", "node": binding.node, "path": binding.path or ""}
            if binding.optional is True:
                src["optional"] = True
            if defaulted and name in defaulted:
                src["default_used"] = True
        elif isinstance(binding, ItemRef):
            src = {
                "kind": "item",
                "node": foreach.node if foreach is not None else None,
                "path": binding.item or "",
                "foreach_path": (foreach.path or "") if foreach is not None else "",
            }
        else:
            src = {"kind": "literal"}
        src["untrusted"] = name in untrusted
        if name in untrusted:
            src["origin"] = untrusted[name]
        out[name] = src
    return out


def _redact_text(value: Any) -> str:
    """S15's redaction, run on the text with control/format characters stripped (as S15's own docstring requires), so
    a zero-width character can't split a secret past the patterns. When the stripped text holds a secret, the stripped,
    redacted text is stored; otherwise the original text (redacted too, which is then normally a no-op)."""
    cut = str(value if value is not None else "")[:MAX_SANITIZE_INPUT]
    stripped = strip_unsafe_chars(cut, strict=True)
    red = redact_secrets(stripped)
    if red != stripped:
        return red
    return redact_secrets(cut)


def stored_value(name: str, value: Any) -> Any:
    """The value as stored: redacted, then capped (see the module docstring). ``value`` is a resolved input (text), or
    the list of each item's text for a for-each item input. ``None`` (a for-each item input no item was run for: the
    block was refused before its loop, or a dry run) is stored as ``None``, never as an empty list."""
    if value is None:
        return None
    original = value if isinstance(value, list) else ("" if value is None else str(value))
    if isinstance(original, list):
        full_bytes = len(json.dumps(original, ensure_ascii=False, default=str).encode("utf-8"))
    else:
        full_bytes = len(original.encode("utf-8"))
    if _SECRET_NAME.search(name or ""):
        redacted: Any = [REDACTED for _ in original] if isinstance(original, list) else REDACTED
    elif isinstance(original, list):
        redacted = [_redact_text(v) for v in original]
    else:
        redacted = _redact_text(original)
    text = json.dumps(redacted, ensure_ascii=False)
    if len(text.encode("utf-8")) <= MAX_IO_VALUE_BYTES:
        return redacted
    preview_source = redacted if isinstance(redacted, str) else text
    return {"truncated": True, "preview": preview_source[:PREVIEW_CHARS], "bytes": full_bytes}


def build_node_io(values: Dict[str, Any], sources: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """``{"resolved_inputs": …, "input_sources": …}`` ready for the node-run row's two JSON columns."""
    resolved: Dict[str, Any] = {name: stored_value(name, value) for name, value in (values or {}).items()}
    kept: Dict[str, Dict[str, Any]] = {name: dict(src) for name, src in (sources or {}).items() if name in resolved}
    out = {"resolved_inputs": resolved, "input_sources": kept}
    json.dumps(out)  # plain JSON only: a value that can't be stored fails here, never in the row write
    return out


def item_input_names(graph_node: Any) -> List[str]:
    """The inputs of a for-each block that read the current item."""
    return [name for name, binding in (getattr(graph_node, "inputs", None) or {}).items() if isinstance(binding, ItemRef)]


def duration_ms(started_at: Any, finished_at: Any) -> Optional[int]:
    """How long a block ran, in whole milliseconds (never negative), or None unless both times are datetimes."""
    if not isinstance(started_at, datetime) or not isinstance(finished_at, datetime):
        return None
    if (started_at.tzinfo is None) != (finished_at.tzinfo is None):
        started_at, finished_at = started_at.replace(tzinfo=None), finished_at.replace(tzinfo=None)
    return max(0, int((finished_at - started_at).total_seconds() * 1000))


#: The statuses of a block that actually executed (an answered prompt and an approved change are claimed again, which
#: resets ``started_at``, so their duration is the run, not the wait). Anything else never ran: no duration.
RAN_STATUSES = frozenset({"ok", "empty", "error", "interrupted", "running"})


def node_duration(status: Any, started_at: Any, finished_at: Any, recorded_inputs: Any = None) -> Optional[int]:
    """``duration_ms`` for a block's row: only for a block that ran (``RAN_STATUSES``, or one ``cancelled`` mid-run, told
    by its recorded inputs), never for a skipped, denied, expired, withdrawn, dismissed or still-queued one, whose
    ``started_at`` is only the claim (a denied change's would be the whole wait for a decision)."""
    ran = status in RAN_STATUSES or (status == "cancelled" and isinstance(recorded_inputs, dict))
    return duration_ms(started_at, finished_at) if ran else None


def duration_precision(started_at: Any, finished_at: Any) -> Optional[str]:
    """``"s"`` when both times carry no fraction of a second (MySQL's ``DATETIME`` columns keep whole seconds, so a
    duration there is a multiple of 1000 and a sub-second block reads 0), else ``"ms"``; None without both times."""
    if not isinstance(started_at, datetime) or not isinstance(finished_at, datetime):
        return None
    return "s" if started_at.microsecond == 0 and finished_at.microsecond == 0 else "ms"


def dict_or_none(value: Any) -> Optional[Dict[str, Any]]:
    """A stored JSON column as a dict, or None when it holds anything else."""
    return value if isinstance(value, dict) else None
