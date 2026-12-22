"""When something on CoPilot's side fails (#1468): scans that stop halfway, a runner that is away, restarts, is
full or answers nonsense, and MinIO. On the harness of ``attack_surface_scan_support.py``.
"""

from datetime import timedelta

import httpx
import pytest

from app.attack_surface.services import scans
from app.attack_surface.utils import runs
from tests.attack_surface_runner import Ending
from tests.attack_surface_runner import refusal
from tests.attack_surface_runner import ssh
from tests.attack_surface_scan_support import DAY
from tests.attack_surface_scan_support import HOUR
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import run_scans
from tests.test_attack_surface_nights import SEEDS
from tests.test_attack_surface_nights import company
from tests.test_attack_surface_silence import misses

RDP = "192.0.2.10"


def states(jobs) -> list:
    return [(job.request["plan"]["stage"], job.status, job.error_code) for job in jobs]


def at(request: httpx.Request, method: str, ending: str) -> bool:
    return request.method == method and request.url.path.endswith(ending)


# --- a job that doesn't finish ---------------------------------------------------------------------------


def test_a_scan_that_was_stopped_counts_for_the_hosts_it_got_to(monkeypatch):
    async def scenario(sky):
        # More than 256 addresses are scanned in groups.
        sky.net.host("198.51.100.70", {22: ssh()})
        await sky.customer("example.com", "192.0.2.0/24", "198.51.100.0/24")
        for _ in range(2):
            await sky.night()
        sky.net.hosts.pop(RDP)
        sky.net.hosts.pop("198.51.100.70")
        sky.runner.endings["scan"] = [Ending("partial", "timeout", done=1)]
        jobs = await sky.night()
        assert states(jobs)[1] == ("scan", "partial", "timeout") and jobs[-1].status == "completed"
        assert [bool(group["finished_at"]) for group in jobs[1].summary["groups"]] == [True, False]
        assert await misses(sky, RDP) == {22: 1, 3389: 1} and await misses(sky, "198.51.100.70") == {22: 0}
        await sky.night()
        assert await misses(sky, RDP) == {} and await misses(sky, "198.51.100.70") == {22: 1}

    run_scans(scenario, monkeypatch, company())


def test_the_next_night_goes_on_where_a_stopped_scan_left_off(monkeypatch):
    async def scenario(sky):
        # A night is long enough for about 1,100 addresses here.
        await sky.customer("198.18.0.0/21")
        await sky.night()
        sky.runner.endings["scan"] = [None, Ending("partial", "timeout", done=2)]
        first, stopped, last = [[job for job in await sky.night() if job.kind == "scan"][0] for _ in range(3)]
        sweeps = [job.request["plan"]["sweep"] for job in (first, stopped, last)]
        assert first.request["plan"]["hosts"] == sweeps[0]["count"] == 1068
        assert (sweeps[0]["to"], sweeps[1]["from"]) == ("198.18.4.43", "198.18.4.44")
        left = [group["targets"][0] for group in stopped.summary["groups"] if not group["finished_at"]]
        assert (left[0], sweeps[2]["from"]) == ("198.18.5.212/30", "198.18.5.212")

    run_scans(scenario, monkeypatch)


def test_a_failed_scan_is_tried_once_more_the_same_night(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.night()
        sky.runner.endings["scan"] = [Ending("failed", "nmap_failed"), Ending("failed", "nmap_failed")]
        tonight = NOW.replace(hour=1) + DAY
        jobs = await sky.between(tonight, tonight + 6 * HOUR, minutes=5)
        # The names are still looked at, and the second try is the last one.
        assert (
            states(jobs)
            == [
                ("discover", "completed", None),
                ("scan", "failed", "nmap_failed"),
                ("probe", "completed", None),
            ]
            * 2
        )
        assert jobs[3].queued_at - jobs[2].status_changed_at >= HOUR
        assert {number: service.misses for number, service in (await sky.ports(RDP)).items()} == {22: 0, 3389: 0}
        assert [status for _, status, _ in states(await sky.night())] == ["completed"] * 3

    run_scans(scenario, monkeypatch, company())


def test_a_discovery_that_failed_leaves_the_declared_ranges_to_scan(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        sky.runner.endings["discover"] = [Ending("failed", "tool_failed")]
        jobs = await sky.night()
        assert states(jobs) == [("discover", "failed", "tool_failed"), ("scan", "completed", None)]
        # Nobody knows tonight where the names lead.
        assert jobs[1].request["targets"] == ["192.0.2.0/28"]
        assert await misses(sky, "198.51.100.20") == {443: 0}

    run_scans(scenario, monkeypatch, company())


def test_a_public_source_that_is_down_takes_nothing_away(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        before = await sky.inventory()
        sky.net.failing = {"subfinder"}
        for _ in range(3):
            jobs = await sky.night()
        assert jobs[0].summary["warnings"] == [{"code": "subfinder_failed", "count": 1}]
        assert await sky.inventory() == before

    run_scans(scenario, monkeypatch, company())


# --- a runner that is away --------------------------------------------------------------------------------


def test_a_runner_that_restarts_has_lost_the_job(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.night()
        sky.clock.now = NOW.replace(hour=1) + DAY
        for _ in range(3):
            await sky.tick(5)
        running = [job for job in await sky.jobs() if job.status == "running"]
        assert [job.kind for job in running] == ["scan"]
        sky.runner.restart()
        await sky.tick()
        assert (await sky.jobs(scans.AttackSurfaceScan.id == running[0].id))[0].error_code == "results_lost"
        for _ in range(30):
            await sky.tick(5)
        # The run was tried again after an hour.
        assert [job.status for job in await sky.jobs() if job.kind == "scan"][-1] == "completed"

    run_scans(scenario, monkeypatch, company())


def test_a_runner_that_cant_be_reached_is_waited_for(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.night()
        sky.clock.now = NOW.replace(hour=1) + DAY
        sky.runner.down = True
        for _ in range(6):
            assert await sky.tick(5) is not None
        assert states(await sky.jobs())[-1] == ("discover", "queued", None)
        sky.runner.down = False
        for _ in range(2):
            await sky.tick(5)
        assert states(await sky.jobs())[-1] == ("scan", "running", None)
        # Away again while the scan runs: it goes on, and its results wait.
        sky.runner.down = True
        for _ in range(12):
            await sky.tick(5)
        assert states(await sky.jobs())[-1] == ("scan", "running", None)
        sky.runner.down = False
        await sky.tick()
        assert (await sky.jobs())[-2].status == "completed"

    run_scans(scenario, monkeypatch, company())


def test_a_run_that_cant_start_ends_with_its_window(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.night()
        sky.runner.down = True
        tonight = NOW.replace(hour=1) + DAY
        jobs = await sky.between(tonight, tonight + 8 * HOUR, minutes=30)
        assert states(jobs) == [("discover", "cancelled", "out_of_time")]
        # Too little of the window was left for anything, and it isn't started again after that.
        assert tonight + 5 * HOUR < jobs[0].status_changed_at <= tonight + 6 * HOUR
        sky.runner.down = False
        assert [status for _, status, _ in states(await sky.night())] == ["completed"] * 3

    run_scans(scenario, monkeypatch, company())


def test_a_job_whose_runner_is_gone_for_good_ends_after_a_day(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.night()
        sky.clock.now = NOW.replace(hour=1) + DAY
        await sky.tick()
        job = (await sky.jobs())[-1]
        assert job.status == "running"
        sky.runner.down = True
        limit = timedelta(seconds=job.request["options"]["timeout_seconds"])
        sky.clock.now = job.status_changed_at + limit + DAY - HOUR
        await sky.tick()
        assert (await sky.jobs(scans.AttackSurfaceScan.id == job.id))[0].status == "running"
        await sky.tick(120)
        ended = (await sky.jobs(scans.AttackSurfaceScan.id == job.id))[0]
        assert (ended.status, ended.error_code) == ("failed", "runner_unreachable")

    run_scans(scenario, monkeypatch, company())


@pytest.mark.parametrize("answer", [refusal(429, "busy"), refusal(429, "too_many_jobs"), httpx.ReadTimeout("slow")])
def test_a_job_the_runner_cant_take_now_waits_its_turn(monkeypatch, answer):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        sky.runner.instead = lambda request: answer if at(request, "POST", "/jobs") else None
        for _ in range(3):
            await sky.tick(5)
        waiting = await sky.jobs()
        assert states(waiting) == [("discover", "queued", None)] and set(waiting[0].request) == {"plan"}
        sky.runner.instead = None
        await sky.tick(5)
        assert states(await sky.jobs()) == [("discover", "running", None)]

    run_scans(scenario, monkeypatch, company())


# --- answers that make no sense ---------------------------------------------------------------------------


def test_a_job_the_runner_refuses_fails(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.night()
        no = refusal(422, "refused_target", {"field": "targets.0", "problem": "not_public"})
        sky.runner.instead = lambda request: no if at(request, "POST", "/jobs") and b'"scan"' in request.content else None
        jobs = await sky.night()
        assert states(jobs) == [("discover", "completed", None), ("scan", "failed", "refused"), ("probe", "completed", None)]
        assert jobs[1].runner_job_id is None and sky.runner.jobs == {}

    run_scans(scenario, monkeypatch, company())


@pytest.mark.parametrize("spoil", ["garbage", "cut_short"])
def test_a_result_that_cant_be_read_is_kept_to_look_at_and_not_believed(monkeypatch, spoil):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        before = await sky.inventory()
        sent = []

        def answer(request):
            if not at(request, "GET", "/result"):
                return None
            job = sky.runner.jobs[request.url.path.split("/")[3]]
            if job.body["kind"] != "scan":
                return None
            whole = sky.runner._answer(request).content
            sent.append(b"<html>nothing here</html>\n" if spoil == "garbage" else b"".join(whole.splitlines(keepends=True)[:-3]))
            return httpx.Response(200, content=sent[-1])

        sky.runner.instead = answer
        jobs = await sky.night()
        assert states(jobs)[1] == ("scan", "failed", "results_unreadable")
        assert sky.minio.objects[(jobs[1].result_bucket, jobs[1].result_object_key)] == sent[-1]
        assert await sky.inventory() == before

    run_scans(scenario, monkeypatch, company())


def test_a_runner_that_writes_another_version_gets_no_job(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        sky.runner.schema = "copilot-easm.result.v2"
        for _ in range(3):
            await sky.tick(5)
        assert states(await sky.jobs()) == [("discover", "queued", None)] and sky.runner.sent == []

    run_scans(scenario, monkeypatch, company())


# --- CoPilot itself ---------------------------------------------------------------------------------------


def test_a_result_copilot_cant_store_fails_its_job_and_nothing_else(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        store = scans.store_result

        async def broken(session, job, result, alive):
            if job.kind == "scan":
                raise KeyError("something nobody thought of")
            return await store(session, job, result, alive)

        monkeypatch.setattr(scans, "store_result", broken)
        jobs = await sky.night()
        assert states(jobs) == [("discover", "completed", None), ("scan", "failed", "ingest_failed"), ("probe", "completed", None)]
        # What the runner wrote is kept, to find out why.
        assert (jobs[1].result_bucket, jobs[1].result_object_key) in sky.minio.objects and sky.runner.jobs == {}

    run_scans(scenario, monkeypatch, company())


def test_results_that_cant_be_fetched_now_are_fetched_later(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        times = []

        def answer(request):
            if at(request, "GET", "/result") and len(times) < 3:
                times.append(sky.clock.now)
                return httpx.ConnectError("gone for a moment")
            return None

        sky.runner.instead = answer
        jobs = await sky.night()
        assert len(set(times)) == 3 and {job.status for job in jobs} == {"completed"}

    run_scans(scenario, monkeypatch, company())


def test_a_scan_counts_without_minio(monkeypatch):
    async def scenario(sky):
        sky.minio.problem = ConnectionError("no MinIO here")
        await sky.customer(*SEEDS)
        jobs = await sky.night()
        assert {job.status for job in jobs} == {"completed"} and {job.result_object_key for job in jobs} == {None}
        assert (await sky.asset(RDP)).last_check_result == "answered" and sky.runner.jobs == {}

    run_scans(scenario, monkeypatch, company())


def test_a_clock_that_is_ahead_doesnt_keep_the_next_nights_out(monkeypatch):
    async def scenario(sky):
        sky.runner.ahead = 3 * DAY
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        assert (await sky.ports(RDP))[22].last_seen_at <= sky.clock.now
        sky.runner.ahead = timedelta()
        sky.net.hosts[RDP].tcp[22] = ssh("9.9p2")
        del sky.net.hosts[RDP].tcp[3389]
        for _ in range(2):
            await sky.night()
        assert [event[:3] for event in await sky.events("service_changed", "service_gone")] == [
            ("service_changed", RDP, 22),
            ("service_gone", RDP, 3389),
        ]

    run_scans(scenario, monkeypatch, company())


def test_every_reason_has_words():
    codes = [value for name, value in vars(scans).items() if name.isupper() and isinstance(value, str) and value in scans.ERRORS]
    assert {scans.DISPATCH_LOST, scans.REFUSED, scans.SWITCHED_OFF, scans.SCOPE_CHANGED, runs.BY_A_PERSON} <= set(scans.ERRORS)
    assert len(codes) == 11
