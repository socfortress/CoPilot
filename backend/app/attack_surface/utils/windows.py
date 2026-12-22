"""A customer's scan windows as moments in UTC (#1468).

The settings hold them as the customer reads a clock: ``{"timezone", "daily": {"start": "01:00",
"hours": 6}, "weekly": {"weekday": 4, "start": "22:00", "hours": 48}}``, weekday 0 for Monday. A window
ends when that clock shows its end, so on the two nights a year when the clocks change it is an hour
longer or shorter, and it never runs into the working day.

Times here are naive UTC, like the columns they are compared with.
"""

from datetime import datetime
from datetime import timedelta
from datetime import timezone
from typing import Any
from typing import Dict
from typing import List
from typing import NamedTuple
from typing import Optional
from zoneinfo import ZoneInfo

DAILY = "daily"
WEEKLY = "weekly"


class Window(NamedTuple):
    start: datetime
    end: datetime


def _utc(local: datetime) -> datetime:
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def _windows(windows: Dict[str, Any], which: str, now: datetime) -> List[Window]:
    """The windows of a kind from the last that may still be open to the next to come, in order."""
    zone = ZoneInfo(windows["timezone"])
    window = windows[which]
    hour = int(window["start"].partition(":")[0])
    today = now.replace(tzinfo=timezone.utc).astimezone(zone).date()
    if which == WEEKLY:
        # At most three days long, so only the last one to start can still be open.
        last = today - timedelta(days=(today.weekday() - window["weekday"]) % 7)
        days = [last + timedelta(weeks=week) for week in (0, 1, 2)]
    else:
        days = [today + timedelta(days=day) for day in (-1, 0, 1, 2)]
    found = []
    for day in days:
        # Python adds to a local time as a clock on the wall would.
        start = datetime(day.year, day.month, day.day, hour, tzinfo=zone)
        moments = Window(_utc(start), _utc(start + timedelta(hours=window["hours"])))
        if moments.start < moments.end:  # an hour the clocks skip can be a whole window
            found.append(moments)
    return found


def open_window(windows: Dict[str, Any], which: str, now: datetime) -> Optional[Window]:
    """The window ``now`` is in, or None."""
    return next((window for window in _windows(windows, which, now) if window.start <= now < window.end), None)


def next_window(windows: Dict[str, Any], which: str, now: datetime) -> Optional[Window]:
    """The first window that starts after ``now``."""
    return next((window for window in _windows(windows, which, now) if window.start > now), None)
