"""Runs (#1468): what one consists of, what became of it, and which are due. Pure.

**A run** is the jobs of one night, tied by ``run_id``: a discovery, a port scan of what is in scope, a
second discovery for the names the scan's certificates gave, and a web probe of the names. Each job that
ends queues the next (``services/scans.py``).

**A customer's first run is a sample**: a few addresses at a low rate, so that the first night shows
whether anything minds being scanned. The rest starts at the next window.

**What is due** follows from the customer's windows and its runs since the window opened. A run someone
cancelled isn't started again in the same window, one that failed is tried once more, and one CoPilot
stopped itself (the scope changed under it) starts over. A weekly run is followed by another while its scan
left hosts to look at.
"""

from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Tuple

from app.attack_surface.utils.windows import DAILY
from app.attack_surface.utils.windows import WEEKLY
from app.attack_surface.utils.windows import Window
from app.attack_surface.utils.windows import open_window

SAMPLE = "sample"
UDP = "udp"
PROFILES = (SAMPLE, DAILY, WEEKLY, UDP)

SCHEDULE = "schedule"
MANUAL = "manual"
RECHECK = "recheck"

#: A stage of a run -> the kind of job it is.
DISCOVER = "discover"
SCAN = "scan"
NAMES = "names"
PROBE = "probe"
KINDS = {DISCOVER: "discover", SCAN: "scan", NAMES: "discover", PROBE: "probe"}

QUEUED = "queued"
STARTING = "starting"
RUNNING = "running"
INGESTING = "ingesting"
ACTIVE = (QUEUED, STARTING, RUNNING, INGESTING)
COMPLETED = "completed"
PARTIAL = "partial"
FAILED = "failed"
CANCELLED = "cancelled"
WITH_RESULT = (COMPLETED, PARTIAL)
FINAL = (*WITH_RESULT, FAILED, CANCELLED)

#: What a run came to, beside "active", "failed" and "cancelled" (by a person).
DONE = "done"
VOID = "void"
UNDER_WAY = "active"

#: The error code of a job a person cancelled. CoPilot's own reasons to cancel one have others.
BY_A_PERSON = "cancelled"

FAILURES = 2
FAILURE_PAUSE = timedelta(hours=1)
#: Runs CoPilot may start over in one window. More than this, and something keeps changing the scope.
VOIDS = 10


def stages(profile: str) -> Tuple[str, ...]:
    """A scheduled or manual run's stages. UDP finds no certificate and no website."""
    return (DISCOVER, SCAN) if profile == UDP else (DISCOVER, SCAN, NAMES, PROBE)


def window_kind(profile: str) -> str:
    return DAILY if profile in (SAMPLE, DAILY) else WEEKLY


class Run(NamedTuple):
    run_id: str
    profile: str
    trigger: str
    queued_at: datetime
    #: When its last job last changed.
    changed_at: datetime
    outcome: str
    #: Its scan left something for another one in the same window (``services/planning.py``).
    more: bool = False


def outcome(jobs: Iterable[Any]) -> str:
    """What a run came to, from its jobs (``kind``, ``status``, ``error_code``). The port scan is what
    counts: a night whose web probe was cut off is done."""
    jobs = list(jobs)
    if any(job.status in ACTIVE for job in jobs):
        return UNDER_WAY
    stopped = [job.error_code for job in jobs if job.status == CANCELLED]
    if BY_A_PERSON in stopped:
        return CANCELLED
    scans = [job.status for job in jobs if job.kind == SCAN]
    if any(status in WITH_RESULT for status in scans):
        return DONE
    if stopped:
        return VOID
    # Without a scan there was nothing to scan, unless the discovery that would have found it failed.
    return FAILED if scans or all(job.status == FAILED for job in jobs) else DONE


def runs_of(jobs: Iterable[Any]) -> List[Run]:
    """Jobs in the order they were queued, as runs. ``more`` is what a job's plan noted of itself."""
    grouped: Dict[str, List[Any]] = {}
    for job in jobs:
        grouped.setdefault(job.run_id, []).append(job)
    return [
        Run(
            run_id,
            group[0].profile,
            group[0].trigger_type,
            group[0].queued_at,
            max(job.status_changed_at for job in group),
            outcome(group),
            any(job.status == PARTIAL or bool(job.more) for job in group if job.kind == SCAN and job.status in WITH_RESULT),
        )
        for run_id, group in grouped.items()
    ]


def enabled_profiles(settings: Any) -> List[str]:
    switches = ((DAILY, settings.daily_enabled), (WEEKLY, settings.weekly_enabled), (UDP, settings.udp_enabled))
    return [profile for profile, enabled in switches if enabled]


def window_kinds(settings: Any, profile: str = SAMPLE) -> List[str]:
    """The windows a scheduled run of this profile may fall in. A sample takes whichever this customer has
    that opens first."""
    used = {window_kind(enabled) for enabled in enabled_profiles(settings)} if profile == SAMPLE else {window_kind(profile)}
    return [kind for kind in (DAILY, WEEKLY) if kind in used]


def sampled(runs: Iterable[Run], before: Optional[datetime] = None) -> bool:
    """Whether this customer has had a run that went through, or one that did by ``before``."""
    return any(run.outcome == DONE and run.trigger != RECHECK and (before is None or run.changed_at <= before) for run in runs)


def _startable(profile: str, window: Window, runs: List[Run], now: datetime) -> bool:
    own = [run for run in runs if run.profile == profile and run.trigger != RECHECK]
    if any(run.outcome == UNDER_WAY for run in own):
        return False
    tonight = [run for run in own if run.queued_at >= window.start]
    outcomes = [run.outcome for run in tonight]
    if CANCELLED in outcomes or outcomes.count(FAILED) >= FAILURES or outcomes.count(VOID) >= VOIDS:
        return False
    done = [run for run in tonight if run.outcome == DONE]
    if done and not (profile == WEEKLY and done[-1].more):
        return False
    return all(now - run.changed_at >= FAILURE_PAUSE for run in tonight if run.outcome == FAILED)


def due(settings: Any, runs: List[Run], now: datetime, *, ever_scanned: bool = False) -> List[Tuple[str, Window]]:
    """The profiles to start a run of now, each with the window it falls in. ``ever_scanned``: a run
    older than ``runs`` went through."""
    windows = {kind: open_window(settings.windows, kind, now) for kind in window_kinds(settings)}
    opened = [window for window in windows.values() if window]
    if not opened:
        return []
    if not ever_scanned and not sampled(runs):
        return [(SAMPLE, opened[0])] if _startable(SAMPLE, opened[0], runs, now) else []
    found = []
    for profile in enabled_profiles(settings):
        window = windows[window_kind(profile)]
        if window and (ever_scanned or sampled(runs, window.start)) and _startable(profile, window, runs, now):
            found.append((profile, window))
    return found
