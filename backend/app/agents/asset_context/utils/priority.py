"""How an asset's criticality moves a priority (#1412), for all that has one: alerts (``incidents/services/alert_priority.py``)
and what external scans find (``attack_surface/utils/fixes.py``, #1468).

P1 (act first) to P5. A thing starts where its own severity puts it. The highest criticality among the assets it is about then
moves it one step at most:

- a **Critical** asset raises it one step (P2 → P1; a P1 stays P1);
- a **Low** asset lowers it one step (P2 → P3; a P5 stays P5);
- High, Medium, Not set or no asset that is known leave it where it is.

"Highest" ranks Not set and no asset above Low, so a thing is lowered only when everything it is about was assessed as Low: what
nobody has assessed, or CoPilot can't find, never makes it wait.

Pure: no FastAPI, no database.
"""

from typing import Optional

from app.agents.asset_context.utils.criticality import normalize_criticality

PRIORITIES = ("P1", "P2", "P3", "P4", "P5")
RAISED = "raised"
LOWERED = "lowered"

#: How much one asset counts when there are several: the highest decides. Not set and no asset sit above
#: Low, so they never let anything be lowered.
WEIGHT_LOW = 0
WEIGHT_NONE = 1
WEIGHT_MEDIUM = 2
WEIGHT_HIGH = 3
WEIGHT_CRITICAL = 4
WEIGHTS = {"Low": WEIGHT_LOW, "Medium": WEIGHT_MEDIUM, "High": WEIGHT_HIGH, "Critical": WEIGHT_CRITICAL}


def criticality_weight(criticality: Optional[str]) -> int:
    """An asset's weight by its level; Not set (or anything that isn't a level) is ``WEIGHT_NONE``."""
    level = normalize_criticality(criticality)
    return WEIGHTS[level] if level is not None else WEIGHT_NONE


def moved(start: int, weight: int) -> int:
    """The rule: one step up for a Critical asset, one down for a Low one, within P1 to P5."""
    if weight == WEIGHT_CRITICAL:
        return max(1, start - 1)
    if weight == WEIGHT_LOW:
        return min(len(PRIORITIES), start + 1)
    return start


def direction(start: int, number: int) -> Optional[str]:
    """Which way a priority moved from its start: ``RAISED``, ``LOWERED``, or None for neither."""
    return RAISED if number < start else LOWERED if number > start else None
