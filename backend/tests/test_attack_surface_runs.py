"""What a run came to, and which runs are due (#1468). Pure."""

from datetime import datetime
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.attack_surface.utils import runs
from app.attack_surface.utils.runs import Run
from app.attack_surface.utils.runs import due
from app.attack_surface.utils.runs import outcome

#: A Monday.
MONDAY = datetime(2026, 12, 14)
HOUR = timedelta(hours=1)
#: Daily from 01:00 for six hours, weekly from Friday 22:00 to Sunday 22:00.
WINDOWS = {"timezone": "UTC", "daily": {"start": "01:00", "hours": 6}, "weekly": {"weekday": 4, "start": "22:00", "hours": 48}}


def settings(daily=True, weekly=True, udp=False):
    return SimpleNamespace(daily_enabled=daily, weekly_enabled=weekly, udp_enabled=udp, windows=WINDOWS)


def job(kind, status, code=None):
    return SimpleNamespace(kind=kind, status=status, error_code=code)


@pytest.mark.parametrize(
    "jobs, expected",
    [
        # Under way, whatever ended before.
        ([job("discover", "completed"), job("scan", "running")], "active"),
        ([job("discover", "failed", "timeout"), job("scan", "queued")], "active"),
        # The scan is what counts.
        ([job("discover", "completed"), job("scan", "completed"), job("probe", "completed")], "done"),
        ([job("discover", "completed"), job("scan", "partial", "timeout")], "done"),
        ([job("discover", "failed", "timeout"), job("scan", "completed")], "done"),
        ([job("discover", "completed"), job("scan", "completed"), job("probe", "cancelled", "out_of_time")], "done"),
        ([job("discover", "completed"), job("scan", "completed"), job("probe", "failed", "tool_failed")], "done"),
        ([job("discover", "completed"), job("scan", "failed", "no_raw_socket")], "failed"),
        # Nothing to scan.
        ([job("discover", "completed"), job("probe", "completed")], "done"),
        ([job("discover", "completed")], "done"),
        ([job("discover", "failed", "timeout")], "failed"),
        # Stopped: by CoPilot, or by someone.
        ([job("discover", "cancelled", "out_of_time")], "void"),
        ([job("discover", "completed"), job("scan", "cancelled", "scope_changed")], "void"),
        ([job("discover", "completed"), job("scan", "cancelled", "cancelled")], "cancelled"),
        ([job("discover", "completed"), job("scan", "completed"), job("probe", "cancelled", "cancelled")], "cancelled"),
    ],
)
def test_what_a_run_came_to(jobs, expected):
    assert outcome(jobs) == expected


def test_jobs_are_tied_into_runs():
    def row(run_id, minute, **more):
        times = {"queued_at": MONDAY + timedelta(minutes=minute), "status_changed_at": MONDAY + timedelta(minutes=minute + 5)}
        known = {"run_id": run_id, "profile": "weekly", "trigger_type": "schedule", "error_code": None, "more": None}
        return SimpleNamespace(**{**known, **times, **more})

    rows = [
        row("a", 0, kind="discover", status="completed"),
        row("b", 1, kind="discover", status="partial"),
        row("a", 9, kind="scan", status="completed", more=True),
        row("b", 12, kind="scan", status="queued", more=True),
        row("c", 20, kind="scan", status="partial", more=False),
        row("d", 30, kind="scan", status="completed", more=False),
    ]
    found = runs.runs_of(rows)
    assert found[:2] == [
        Run("a", "weekly", "schedule", MONDAY, MONDAY + timedelta(minutes=14), "done", True),
        Run("b", "weekly", "schedule", MONDAY + timedelta(minutes=1), MONDAY + timedelta(minutes=17), "active", False),
    ]
    # A scan that was cut off left what it didn't get to.
    assert [(run.run_id, run.more) for run in found] == [("a", True), ("b", False), ("c", True), ("d", False)]


def ran(profile, start, result, minutes=30, trigger="schedule", more=False):
    return Run(f"{profile}-{start:%d%H%M}", profile, trigger, start, start + timedelta(minutes=minutes), result, more)


def profiles(found):
    return [profile for profile, _ in found]


def test_the_first_night_is_the_sample():
    at_one = MONDAY + HOUR
    assert due(settings(), [], MONDAY) == []
    assert profiles(due(settings(), [], at_one)) == ["sample"]
    # Nothing else in the window it ran in, and the daily run from the next.
    first = ran("sample", at_one, "done")
    assert due(settings(), [first], at_one + HOUR) == []
    assert profiles(due(settings(), [first], at_one + 24 * HOUR)) == ["daily"]
    # Whichever window opens first: here only the weekly run is on.
    friday = MONDAY + timedelta(days=4, hours=22)
    assert due(settings(daily=False), [], at_one) == []
    assert profiles(due(settings(daily=False), [], friday)) == ["sample"]
    assert due(settings(daily=False), [ran("sample", friday, "done")], friday + 2 * HOUR) == []
    # A sample that failed, or was stopped, hasn't shown anything.
    for result in ("failed", "void", "cancelled"):
        assert profiles(due(settings(), [ran("sample", at_one, result)], at_one + 24 * HOUR)) == ["sample"]
    # A re-check isn't a sample.
    assert profiles(due(settings(), [ran("daily", MONDAY, "done", trigger="recheck")], at_one)) == ["sample"]
    assert due(settings(daily=False, weekly=False), [], at_one) == []


BEFORE = ran("daily", MONDAY - 23 * HOUR, "done")


@pytest.mark.parametrize(
    "tonight, at, expected",
    [
        ([], 1, ["daily"]),
        ([], 6.9, ["daily"]),
        ([], 7, []),
        ([], 0.9, []),
        ([("active", 1)], 2, []),
        ([("done", 1)], 5, []),
        ([("cancelled", 1)], 5, []),
        # A failed run is tried once more, an hour later.
        ([("failed", 1)], 2.4, []),
        ([("failed", 1)], 2.5, ["daily"]),
        ([("failed", 1), ("failed", 2.5)], 6, []),
        ([("void", 1)], 1.6, ["daily"]),
        ([("void", 1 + n / 10) for n in range(9)], 3, ["daily"]),
        ([("void", 1 + n / 10) for n in range(10)], 3, []),
    ],
)
def test_when_the_daily_run_starts(tonight, at, expected):
    done = [BEFORE] + [ran("daily", MONDAY + start * HOUR, result) for result, start in tonight]
    assert profiles(due(settings(weekly=False), done, MONDAY + at * HOUR)) == expected


def test_a_run_started_by_hand_counts_and_a_recheck_does_not():
    at_two = MONDAY + 2 * HOUR
    for trigger, expected in (("manual", []), ("recheck", ["daily"])):
        assert profiles(due(settings(), [BEFORE, ran("daily", MONDAY + HOUR, "done", trigger=trigger)], at_two)) == expected
    # One started before the window opened, and still at it.
    assert due(settings(), [BEFORE, ran("daily", MONDAY, "active", trigger="manual")], at_two) == []


def test_the_weekly_run_goes_on_beside_the_daily_one():
    saturday = MONDAY + timedelta(days=5)
    friday_night = saturday - 2 * HOUR
    known = [BEFORE]
    assert profiles(due(settings(udp=True), known, friday_night)) == ["weekly", "udp"]
    # Again while its scan left hosts to look at. UDP is done in one run.
    known += [ran("weekly", friday_night, "done", more=True), ran("udp", friday_night, "done", more=True)]
    assert profiles(due(settings(udp=True), known, saturday)) == ["weekly"]
    assert profiles(due(settings(udp=True), known, saturday + HOUR)) == ["daily", "weekly"]
    known += [ran("weekly", saturday, "done")]
    assert profiles(due(settings(udp=True), known, saturday + HOUR)) == ["daily"]
    # The next weekend it starts over.
    assert profiles(due(settings(daily=False), known, friday_night + timedelta(weeks=1))) == ["weekly"]
    # The first daily run went through only after this weekend's window had opened.
    late = [ran("sample", friday_night + HOUR, "done")]
    assert profiles(due(settings(udp=True), late, saturday + HOUR)) == ["daily"]
    # A customer scanned long ago needs no other sample.
    assert profiles(due(settings(), [], friday_night, ever_scanned=True)) == ["weekly"]


def test_each_run_falls_in_its_window():
    saturday = MONDAY + timedelta(days=5)
    found = dict(due(settings(udp=True), [BEFORE], saturday + 2 * HOUR))
    assert found["daily"] == (saturday + HOUR, saturday + 7 * HOUR)
    assert found["weekly"] == found["udp"] == (saturday - 2 * HOUR, saturday + 46 * HOUR)


def test_the_stages_of_a_run():
    assert runs.stages("udp") == ("discover", "scan")
    for profile in ("sample", "daily", "weekly"):
        assert runs.stages(profile) == ("discover", "scan", "names", "probe")
    assert {runs.KINDS[stage] for stage in runs.stages("daily")} == {"discover", "scan", "probe"}
