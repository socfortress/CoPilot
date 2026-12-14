"""How long a Wazuh rule disabled through CoPilot stays disabled (#1462).

``length_of_time`` on ``POST /wazuh_manager/rule/disable``, stored in ``disabledrule``: a whole number and a unit, from
5 minutes to 365 days (``30m``, ``12h``, ``7d``, ``2w``; ``30 minutes`` or ``1 day`` are read too, and stored in the
short form), or ``indefinite``. Once the time is up, the ``reenable_expired_wazuh_rules`` job puts the rule back at its
level (``services/disabled_rules.py``); nothing re-enables an indefinite one. A value stored before #1462 was free text,
and one that isn't of this form reads as indefinite: it was never re-enabled by itself either.

Pure: no database, no Wazuh.
"""

import re
from datetime import datetime
from datetime import timedelta
from typing import Optional

INDEFINITE = "indefinite"
SHORTEST = timedelta(minutes=5)
LONGEST = timedelta(days=365)

UNITS = {"m": timedelta(minutes=1), "h": timedelta(hours=1), "d": timedelta(days=1), "w": timedelta(weeks=1)}
ALIASES = {
    "m": "m",
    "min": "m",
    "mins": "m",
    "minute": "m",
    "minutes": "m",
    "h": "h",
    "hr": "h",
    "hrs": "h",
    "hour": "h",
    "hours": "h",
    "d": "d",
    "day": "d",
    "days": "d",
    "w": "w",
    "wk": "w",
    "wks": "w",
    "week": "w",
    "weeks": "w",
}
# ASCII digits only: \d would take other scripts' digits too.
PERIOD = re.compile(r"([0-9]{1,6})\s*([A-Za-z]+)")

INVALID = (
    "length_of_time must be a whole number and a unit (m, h, d or w), from 5m to 365d, such as 12h or 7d; "
    "or 'indefinite' to keep the rule disabled until it is enabled again"
)


def _read(text: object) -> Optional[str]:
    """``text`` in its stored form (``7d``, ``indefinite``), or None when it is neither."""
    if not isinstance(text, str):
        return None
    value = text.strip()
    if value.lower() == INDEFINITE:
        return INDEFINITE
    match = PERIOD.fullmatch(value)
    if match is None:
        return None
    unit = ALIASES.get(match.group(2).lower())
    if unit is None:
        return None
    count = int(match.group(1))
    if not SHORTEST <= UNITS[unit] * count <= LONGEST:
        return None
    return f"{count}{unit}"


def canonical_period(text: object) -> str:
    """``text`` as it is stored: ``7d`` for ``7 days``, ``indefinite`` for any case of it. ValueError otherwise."""
    value = _read(text)
    if value is None:
        raise ValueError(INVALID)
    return value


def period_of(text: object) -> Optional[timedelta]:
    """How long the rule stays disabled; None for indefinite, and for anything else that isn't a period (an old
    free-text value)."""
    value = _read(text)
    if value is None or value == INDEFINITE:
        return None
    return UNITS[value[-1]] * int(value[:-1])


def expiry(date_disabled: Optional[datetime], length_of_time: object) -> Optional[datetime]:
    """When the rule goes back to its level (naive UTC, as ``date_disabled``); None when nothing re-enables it."""
    period = period_of(length_of_time)
    if period is None or date_disabled is None:
        return None
    return date_disabled + period
