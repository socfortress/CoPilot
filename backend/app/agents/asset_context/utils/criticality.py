"""An agent's criticality (#1410): the levels, their order, and reading a stored or requested value.

``agents.criticality`` is nullable, and NULL means **nobody has assessed the asset** (Not set), never
Low: the distinction ``incidents/services/alert_severity.py`` keeps for a severity the source didn't
give. Low means someone chose Low.

The levels are alert severity's names (without Informational), so prioritization can rank an alert's
severity and its assets' criticality on one scale: ``criticality_rank`` beside ``severity_rank``. Not
set ranks below Low (0), apart from it: a caller that ranks priority decides what an unassessed asset
counts as, rather than inheriting Low.

Pure: no FastAPI, no database.
"""

from typing import Any
from typing import Iterable
from typing import List
from typing import Optional
from typing import Tuple

#: Least to most critical.
CRITICALITY_LEVELS: Tuple[str, ...] = ("Low", "Medium", "High", "Critical")
CRITICAL = "Critical"
#: The query value that selects agents nobody has assessed.
NOT_SET = "not_set"
BAD_CRITICALITY_FILTER = "criticality must be " + ", ".join(CRITICALITY_LEVELS) + f" or {NOT_SET}"

_BY_LOWER = {level.lower(): level for level in CRITICALITY_LEVELS}


def normalize_criticality(value: Any) -> Optional[str]:
    """A level as stored (``high`` → ``High``), or None for anything else, a blank included."""
    if not isinstance(value, str):
        return None
    return _BY_LOWER.get(value.strip().lower())


def criticality_rank(value: Any) -> int:
    """0 for Not set (or anything that isn't a level), then 1 (Low) to 4 (Critical)."""
    level = normalize_criticality(value)
    return CRITICALITY_LEVELS.index(level) + 1 if level is not None else 0


def requested_levels(values: Optional[Iterable[Any]]) -> List[str]:
    """What a criticality filter asks for, its values repeated or comma-separated: the levels as stored,
    most critical first, then ``not_set``. Empty for no filter; a ``ValueError`` for anything else."""
    asked = [part.strip() for value in values or [] for part in str(value).split(",") if part.strip()]
    wanted = {NOT_SET if part.lower() == NOT_SET else normalize_criticality(part) for part in asked}
    if None in wanted:
        raise ValueError(BAD_CRITICALITY_FILTER)
    return [level for level in (*reversed(CRITICALITY_LEVELS), NOT_SET) if level in wanted]


def is_critical(value: Any) -> bool:
    """What ``agents.critical_asset`` holds for this criticality."""
    return normalize_criticality(value) == CRITICAL
