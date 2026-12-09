"""The canvas positions a run was launched from (R19), so a reopened run lays out exactly as launched.

Display only: the engine never reads them. They are stored inside the run's existing ``graph_snapshot`` JSON
column, as a sibling of ``nodes``/``edges``/``meta`` under :data:`RUN_LAYOUT_KEY`, so
``PlaybookGraph.model_validate(graph_snapshot)`` ignores them (pydantic's default ``extra='ignore'``) and what
the executor runs is unchanged. Not the same thing as ``graph.meta.layout``, which holds the flow direction.

Pure, no I/O. A malformed entry is dropped, never a reason to refuse a launch: an id the graph doesn't have, a
point that isn't an object, a missing coordinate, or a coordinate that isn't a finite number within
±:data:`LAYOUT_COORD_MAX` (a bool or text is not a number).
"""
from __future__ import annotations

import math
from typing import Any
from typing import Dict
from typing import Iterable
from typing import Optional

#: The key in ``graph_snapshot`` that holds ``{block id: {"x": float, "y": float}}``.
RUN_LAYOUT_KEY = "layout"
#: The largest absolute coordinate kept.
LAYOUT_COORD_MAX = 1_000_000


def _coord(value: Any) -> Optional[float]:
    """A coordinate as a float, or None when it isn't a finite number within bounds."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        # Checked on the int first: float(10**400) would overflow.
        return float(value) if abs(value) <= LAYOUT_COORD_MAX else None
    if isinstance(value, float):
        return value if math.isfinite(value) and abs(value) <= LAYOUT_COORD_MAX else None
    return None


def clean_layout(raw: Any, node_ids: Iterable[Any]) -> Dict[str, Dict[str, float]]:
    """``{block id: {"x", "y"}}`` for the ids in ``node_ids`` only (in that order, each once), every other entry dropped."""
    if not isinstance(raw, dict):
        return {}
    out: Dict[str, Dict[str, float]] = {}
    for node_id in node_ids:
        if not isinstance(node_id, str) or node_id in out:
            continue
        point = raw.get(node_id)
        if not isinstance(point, dict):
            continue
        x = _coord(point.get("x"))
        y = _coord(point.get("y"))
        if x is None or y is None:
            continue
        out[node_id] = {"x": float(x), "y": float(y)}
    return out
