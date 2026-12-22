"""When people get in the way of a scan (#1468): switches turned off, a scope that changes under a running job,
re-checks and scans started by hand, and who goes first when the scan host is busy. On the harness of
``attack_surface_scan_support.py``.
"""

import json
from typing import Any
from typing import Awaitable
from typing import Callable

import httpx
import pytest
from sqlalchemy import update

from app.attack_surface.services import retention
from app.attack_surface.services import runner_client
from app.attack_surface.services import scans
from app.attack_surface.services import scheduler
from tests.attack_surface_runner import Net
from tests.attack_surface_runner import port
from tests.attack_surface_runner import ssh
from tests.attack_surface_scan_support import DAY
from tests.attack_surface_scan_support import HOUR
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import Sky
from tests.attack_surface_scan_support import run_scans
from tests.test_attack_surface_nights import SEEDS
from tests.test_attack_surface_nights import company
from tests.test_attack_surface_trouble import at
from tests.test_attack_surface_trouble import states

RDP = "192.0.2.10"
TONIGHT = NOW.replace(hour=1) + DAY


async def until(sky: Sky, stage: str, status: str = "running", code: str = "ACME") -> Any:
    """The scheduler's minutes until this customer has a job like this. That job."""
    for _ in range(120):
        for job in await sky.jobs(scans.AttackSurfaceScan.customer_code == code):
            if (job.request["plan"]["stage"], job.status) == (stage, status) and job.queued_at >= sky.since:
                return job
        await sky.tick()
    raise AssertionError(f"no {stage} job was ever {status}: {states(await sky.jobs())}")


async def nightfall(sky: Sky, *nights: str) -> None:
    """The window opens, after a first night for each of these customers."""
    for code in nights or ("ACME",):
        assert await sky.jobs(scans.AttackSurfaceScan.customer_code == code) == []
    await sky.night()
    sky.clock.now = sky.since = TONIGHT


async def row(sky: Sky, job: Any) -> Any:
    return (await sky.jobs(scans.AttackSurfaceScan.id == job.id))[0]


# --- switches -------------------------------------------------------------------------------------------


def two_companies() -> Net:
    net = company()
    net.host("198.51.100.130", {22: ssh()})
    return net


def test_the_kill_switch_stops_every_scan_within_a_minute(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.customer("198.51.100.128/28", code="GLOBEX")
        await nightfall(sky, "ACME", "GLOBEX")
        first, other = await until(sky, "scan"), await until(sky, "scan", code="GLOBEX")
        started = len(sky.runner.sent)

        await sky.world.ok("PUT", "/global", {"scanning_enabled": False})
        await sky.tick()
        assert sky.runner.jobs == {}
        for job in (first, other):
            assert ((await row(sky, job)).status, (await row(sky, job)).error_code) == ("cancelled", "switched_off")
        # Nothing follows, and nothing starts.
        for _ in range(12):
            await sky.tick(5)
        assert len(sky.runner.sent) == started and all(job.status in ("completed", "cancelled") for job in await sky.jobs())

        # Once it is on again, the night's scans start over.
        await sky.world.ok("PUT", "/global", {"scanning_enabled": True})
        jobs = await sky.between(sky.clock.now, TONIGHT + 6 * HOUR, minutes=5)
        assert {job.customer_code for job in jobs} == {"ACME", "GLOBEX"} and {job.status for job in jobs} == {"completed"}

    run_scans(scenario, monkeypatch, two_companies())


def test_a_customer_that_is_switched_off_is_stopped_and_the_others_go_on(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.customer("198.51.100.128/28", code="GLOBEX")
        await nightfall(sky, "ACME", "GLOBEX")
        await until(sky, "scan")
        other = await until(sky, "scan", code="GLOBEX")
        kept = (await sky.world.ok("GET", "/ACME/settings"))["settings"]
        switches = ("daily_enabled", "weekly_enabled", "udp_enabled", "ssl_enum_ciphers", "extra_ports", "max_rate", "windows")
        body = {**{name: kept[name] for name in switches}, "enabled": False, "expected_version": kept["version"]}
        await sky.world.ok("PUT", "/ACME/settings", body)
        await sky.tick()
        assert states(await sky.jobs(scans.AttackSurfaceScan.customer_code == "ACME"))[-1] == ("scan", "cancelled", "switched_off")
        assert (await row(sky, other)).status == "running"
        for _ in range(12):
            await sky.tick(5)
        assert (await row(sky, other)).status == "completed"
        assert states(await sky.jobs(scans.AttackSurfaceScan.customer_code == "ACME"))[-1] == ("scan", "cancelled", "switched_off")

    run_scans(scenario, monkeypatch, two_companies())


def test_the_kill_switch_works_whatever_else_fails(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)
        job = await until(sky, "scan")
        await sky.world.ok("PUT", "/global", {"scanning_enabled": False})

        async def broken(*_: Any, **__: Any) -> int:
            raise RuntimeError("something else is wrong")

        for module, name in (
            (scheduler, "recover"),
            (scheduler, "follow"),
            (scheduler, "queue_due"),
            (scheduler, "keep_facts"),
            (scans, "dispatch_queued"),
            (retention, "apply_hourly"),
        ):
            monkeypatch.setattr(module, name, broken)
        assert (await sky.tick())["stopped"] == 1
        assert (await row(sky, job)).status == "cancelled" and sky.runner.jobs == {}

    run_scans(scenario, monkeypatch, company())


def test_a_job_is_being_stopped_until_the_runner_says_so(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)
        job = await until(sky, "scan")
        await sky.world.ok("PUT", "/global", {"scanning_enabled": False})
        sky.runner.down = True
        for _ in range(3):
            await sky.tick()
        assert ((await row(sky, job)).status, (await row(sky, job)).error_code) == ("running", "switched_off")
        # It even ended meanwhile. What it found was scanned without leave, and isn't stored.
        sky.clock.now += HOUR
        last, sky.runner.down = await sky.last_event(), False
        await sky.tick()
        assert (await row(sky, job)).status == "cancelled" and sky.runner.jobs == {}
        assert await sky.last_event() == last

    run_scans(scenario, monkeypatch, company())


def test_switched_off_between_two_jobs_nothing_is_handed_over(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)
        sky.runner.max_concurrent = 0
        job = await until(sky, "discover", "queued")
        sent = len(sky.runner.sent)
        await sky.world.ok("PUT", "/global", {"scanning_enabled": False})
        sky.runner.max_concurrent = 2
        await sky.tick()
        assert ((await row(sky, job)).status, (await row(sky, job)).error_code) == ("cancelled", "switched_off")
        assert len(sky.runner.sent) == sent

    run_scans(scenario, monkeypatch, company())


def test_without_a_scan_host_nothing_is_queued(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        monkeypatch.delenv(runner_client.TOKEN_ENV)
        did = await sky.tick()
        assert (did["queued"], did["started"], await sky.jobs(), sky.runner.asked) == (0, 0, [], [])

    run_scans(scenario, monkeypatch, company())


# --- a scope that changes under a job ---------------------------------------------------------------------


async def exclude(sky: Sky, target: str) -> None:
    kind = "range" if "/" in target else "name"
    await sky.world.ok("POST", "/ACME/exclusions", {"kind": kind, "target": target, "reason": "fragile"})


async def take_away(sky: Sky, value: str) -> None:
    seed = next(seed for seed in (await sky.world.ok("GET", "/ACME/seeds"))["seeds"] if seed["value"] == value)
    await sky.world.ok("DELETE", f"/ACME/seeds/{seed['id']}")


async def dismiss(sky: Sky, value: str) -> None:
    found = await sky.asset(value)
    body = {"reason": "not theirs", "expected_version": found.version}
    await sky.world.ok("POST", f"/ACME/assets/{found.id}/dismiss", body)


def sent_to(body: Any, *texts: str) -> bool:
    """Whether a request names any of these."""
    return any(f'"{text}"' in json.dumps({**body, "exclude": []}) for text in texts)


@pytest.mark.parametrize(
    "stage, change, gone",
    [
        ("discover", lambda sky: exclude(sky, "www.example.com"), "www.example.com"),
        ("discover", lambda sky: take_away(sky, "example.com"), "example.com"),
        ("discover", lambda sky: dismiss(sky, "www.example.com"), "www.example.com"),
        ("scan", lambda sky: exclude(sky, f"{RDP}/32"), None),
        ("scan", lambda sky: take_away(sky, "192.0.2.0/28"), "192.0.2.0/28"),
        ("scan", lambda sky: dismiss(sky, RDP), None),
        # The address is in scope only because these two names lead to it.
        ("scan", lambda sky: exclude(sky, "example.com"), "198.51.100.20/32"),
    ],
)
def test_a_job_that_was_sent_what_may_not_be_scanned_any_more_is_stopped(stage, change, gone, monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)
        job = await until(sky, stage)
        await change(sky)
        before = len(sky.runner.bodies(job.kind))
        await sky.tick()
        assert ((await row(sky, job)).status, (await row(sky, job)).error_code) == ("cancelled", "scope_changed")
        # The night starts over, without it.
        jobs = await sky.between(sky.clock.now, TONIGHT + 6 * HOUR, minutes=5)
        assert len({job.run_id for job in jobs}) == 1 and {job.status for job in jobs} == {"completed"}
        again = sky.runner.bodies(job.kind)[before:]
        assert again and not (gone and any(sent_to(body, gone) for body in again))
        if gone is None:
            assert all(f"{RDP}/32" in body["exclude"] for body in again)

    run_scans(scenario, monkeypatch, company())


@pytest.mark.parametrize(
    "change, gone",
    [
        (lambda sky: exclude(sky, "www.example.com"), "www.example.com"),
        (lambda sky: exclude(sky, "198.51.100.20/32"), "198.51.100.20"),
        (lambda sky: take_away(sky, "example.com"), "example.com"),
    ],
)
def test_a_web_probe_that_is_stopped_ends_the_night_and_the_next_goes_without_it(change, gone, monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)
        job = await until(sky, "probe")
        await change(sky)
        await sky.tick()
        assert ((await row(sky, job)).status, (await row(sky, job)).error_code) == ("cancelled", "scope_changed")
        # The ports were scanned, which is what a night is for.
        assert await sky.between(sky.clock.now, TONIGHT + 6 * HOUR, minutes=5) == []
        before = len(sky.runner.sent)
        assert {job.status for job in await sky.night()} == {"completed"}
        assert not any(sent_to({**body, "reverse": []}, gone) for body in sky.runner.sent[before:])

    run_scans(scenario, monkeypatch, company())


def test_a_change_that_touches_nothing_a_job_was_sent_stops_nothing(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)
        job = await until(sky, "scan")
        await exclude(sky, "203.0.113.0/24")
        await exclude(sky, "shop.example.com")
        await sky.world.ok("POST", "/ACME/seeds", {"kind": "domain", "value": "example.org"})
        for _ in range(3):
            await sky.tick()
        assert (await row(sky, job)).status == "running"

    run_scans(scenario, monkeypatch, company())


def while_it_is_read(sky: Sky, stage_kind: str, meanwhile: Callable[[], Awaitable[None]]) -> Callable[[httpx.Request], Any]:
    """An answer that lets something happen between a result's first line and the rest."""

    async def lines(job: Any) -> Any:
        first, *rest = job.result
        yield json.dumps(first).encode() + b"\n"
        await meanwhile()
        for record in rest:
            yield json.dumps(record).encode() + b"\n"

    def answer(request: httpx.Request) -> Any:
        job = sky.runner.jobs.get(request.url.path.split("/")[3]) if at(request, "GET", "/result") else None
        if job is None or job.body["kind"] != stage_kind:
            return None
        sky.runner.instead = None
        return httpx.Response(200, content=lines(job), headers={"content-type": "application/x-ndjson"})

    return answer


def test_what_is_dismissed_while_its_results_are_stored_stays_so(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)
        sky.net.hosts[RDP].tcp[5900] = port("vnc")
        sky.runner.instead = while_it_is_read(sky, "scan", lambda: dismiss(sky, RDP))
        last = await sky.last_event()
        job = await until(sky, "scan", "completed")
        host = await sky.asset(RDP)
        assert (host.scope, job.error_code, sky.runner.instead) == ("dismissed", None, None)
        assert await sky.findings() == {}
        assert [(kind, value) for kind, value, *_ in await sky.events(since=last)] == [("scope_changed", RDP), ("finding_resolved", RDP)]

    run_scans(scenario, monkeypatch, company())


def test_what_is_taken_out_of_scope_while_its_results_are_stored_stays_out(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)
        sky.net.hosts[RDP].tcp[5900] = port("vnc")
        sky.runner.instead = while_it_is_read(sky, "scan", lambda: take_away(sky, "192.0.2.0/28"))
        await until(sky, "scan", "completed")
        for value in (RDP, "192.0.2.11"):
            assert ((await sky.asset(value)).scope, (await sky.asset(value)).scope_reason) == ("candidate", "seed_removed")
        assert await sky.findings() == {}

    run_scans(scenario, monkeypatch, company())


def test_a_job_another_backend_took_over_is_left_to_it(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)
        sky.net.hosts[RDP].tcp[5900] = port("vnc")
        job = await until(sky, "scan")
        # As ``recover`` does with one that nobody gave a sign of life of for a while.
        took_over = lambda: sky.db.run(update(scans.AttackSurfaceScan).values(status="running"))  # noqa: E731
        sky.runner.instead = while_it_is_read(sky, "scan", took_over)
        last = await sky.last_event()
        while sky.runner.instead:
            await sky.tick()
        assert (await row(sky, job)).status == "running" and await sky.events(since=last, news=False) == []
        await until(sky, "scan", "completed")
        assert [event[:3] for event in await sky.events("service_found", since=last)] == [("service_found", RDP, 5900)]

    run_scans(scenario, monkeypatch, company())


def test_a_scan_cancelled_while_it_is_handed_over_is_stopped(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)

        async def cancelled(request: httpx.Request) -> httpx.Response:
            sky.runner.instead = None
            starting = (await sky.jobs(scans.AttackSurfaceScan.status == "starting"))[0]
            answer = await sky.world.ok("POST", f"/ACME/scans/{starting.id}/cancel", who="ana")
            assert (answer["scan"]["status"], answer["scan"]["stopping"]) == ("starting", True)
            return sky.runner._answer(request)

        sky.runner.instead = lambda request: cancelled(request) if at(request, "POST", "/v1/jobs") else None
        job = await until(sky, "discover")
        assert job.error_code == "cancelled"
        await sky.tick()
        assert (await row(sky, job)).status == "cancelled" and sky.runner.jobs == {}

    run_scans(scenario, monkeypatch, company())


# --- the seeds, as people change them ---------------------------------------------------------------------


def test_the_assets_follow_who_changes_the_seeds(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        last = await sky.last_event()
        await take_away(sky, "192.0.2.0/28")
        moved = {"before": {"scope": "in_scope", "reason": "declared_range"}, "after": {"scope": "candidate", "reason": "seed_removed"}}
        assert await sky.events(since=last) == [
            ("scope_changed", RDP, None, moved),
            ("scope_changed", "192.0.2.11", None, moved),
            ("finding_resolved", RDP, 3389, {"rule": "exposed_rdp", "severity": "high"}),
        ]
        rows = await sky.db.rows(scans.AttackSurfaceAsset, scans.AttackSurfaceAsset.scope == "candidate")
        assert [row.value for row in rows] == [RDP, "192.0.2.11"]

        # Declaring one of them again is how a candidate is taken in.
        last = await sky.last_event()
        await sky.world.ok("POST", "/ACME/seeds", {"kind": "host", "value": "vpn.example.org"})
        assert await sky.last_event() == last
        await sky.db.add(scans.AttackSurfaceAsset(**{**vpn(), "customer_code": "ACME"}))
        await sky.world.ok("POST", "/ACME/seeds", {"kind": "domain", "value": "example.net"})
        assert (await sky.asset("vpn.example.net")).scope == "in_scope"
        journal = await sky.world.ok("GET", "/events?customer_codes=ACME&limit=1")
        assert (journal["events"][0]["kind"], journal["events"][0]["actor_username"]) == ("scope_changed", "admin")

    def vpn() -> dict:
        seen = {"first_seen_at": NOW, "last_seen_at": NOW, "discovery": {"seed": None, "steps": []}}
        return {
            "kind": "dns_domain",
            "value": "vpn.example.net",
            "scope": "candidate",
            "scope_reason": "undeclared_domain",
            "confidence": 40,
            **seen,
        }

    run_scans(scenario, monkeypatch, company())


# --- who goes first ---------------------------------------------------------------------------------------


def test_a_recheck_goes_first_and_the_schedule_last(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.customer("198.51.100.128/28", code="GLOBEX")
        await nightfall(sky, "ACME", "GLOBEX")
        sky.runner.max_concurrent = 0
        await until(sky, "discover", "queued", "GLOBEX")
        await sky.world.ok("POST", "/ACME/scans", {"profile": "weekly"})
        await sky.world.ok("POST", f"/ACME/assets/{(await sky.asset(RDP)).id}/recheck", who="ana")
        sky.runner.max_concurrent, sent = 1, len(await sky.jobs())
        for _ in range(90):
            await sky.tick(5)
        jobs = sorted((job for job in await sky.jobs() if job.started_at and job.queued_at >= TONIGHT), key=lambda job: job.started_at)
        assert {job.status for job in jobs} == {"completed"} and len(await sky.jobs()) > sent
        order = [(job.customer_code, job.trigger_type) for job in jobs]
        # A run that has begun is finished before the next one starts.
        assert [entry for i, entry in enumerate(order) if entry not in order[:i]] == [
            ("ACME", "recheck"),
            ("ACME", "manual"),
            # Its last night ended before ACME's did.
            ("GLOBEX", "schedule"),
            ("ACME", "schedule"),
        ]
        assert order == sorted(order, key=lambda entry: (["recheck", "manual", "schedule"].index(entry[1]), entry[0] == "ACME"))
        assert [job.request["plan"]["stage"] for job in jobs if job.trigger_type == "manual"] == ["discover", "scan", "probe"]

    run_scans(scenario, monkeypatch, two_companies())


def test_a_scan_nobody_had_room_for_is_given_up_after_a_day(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.night()
        sky.clock.now = NOW.replace(hour=12)
        sky.runner.max_concurrent = 0
        await sky.world.ok("POST", "/ACME/scans", {"profile": "daily"})
        queued = (await sky.jobs())[-1]
        await sky.tick(23 * 60)
        assert (await row(sky, queued)).status == "queued"
        await sky.tick(62)
        assert ((await row(sky, queued)).status, (await row(sky, queued)).error_code) == ("cancelled", "out_of_time")

    run_scans(scenario, monkeypatch, company())


# --- checking again -----------------------------------------------------------------------------------------


async def checked(sky: Sky, value: str) -> None:
    """Someone has an asset checked again, and it is."""
    asset = await sky.asset(value)
    await sky.world.ok("POST", f"/ACME/assets/{asset.id}/recheck", who="ana")
    queued = (await sky.jobs())[-1]
    for _ in range(12):
        await sky.tick(5)
    assert {job.status for job in await sky.jobs(scans.AttackSurfaceScan.run_id == queued.run_id)} == {"completed"}


def test_a_name_is_gone_after_two_checks_in_a_row_and_can_be_back(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        sky.clock.now = sky.clock.now.replace(hour=12)
        last, there = await sky.last_event(), sky.net.names.pop("www.example.com")
        await checked(sky, "www.example.com")
        assert await sky.events(since=last) == []
        await checked(sky, "www.example.com")
        assert await sky.events(since=last) == [("asset_gone", "www.example.com", None, {"services": 2})]
        # Only the name was asked about.
        assert [body["kind"] for body in sky.runner.sent[-2:]] == ["discover", "discover"]
        assert all(body["names"] == ["www.example.com"] for body in sky.runner.sent[-2:])

        sky.net.names["www.example.com"] = there
        await checked(sky, "www.example.com")
        found = [(kind, value, number) for kind, value, number, _ in await sky.events(since=last)][1:]
        assert found[0] == ("asset_found", "www.example.com", None)
        assert sorted(found[1:]) == [("service_found", "www.example.com", number) for number in (80, 443)]
        assert (await sky.asset("www.example.com")).gone_at is None

    run_scans(scenario, monkeypatch, company())


def test_a_host_that_is_gone_can_be_checked_and_come_back(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        sky.clock.now = sky.clock.now.replace(hour=12)
        last, there = await sky.last_event(), sky.net.hosts.pop(RDP)
        for _ in range(2):
            await checked(sky, RDP)
        assert (await sky.asset(RDP)).gone_at is not None and await sky.findings() == {}
        sky.net.hosts[RDP] = there
        await checked(sky, RDP)
        assert (await sky.asset(RDP)).gone_at is None and set(await sky.findings()) == {("exposed_rdp", f"{RDP}:3389")}
        assert [kind for kind, *_ in await sky.events(since=last)].count("service_found") == 2

    run_scans(scenario, monkeypatch, company())


def test_a_hosted_address_is_checked_while_its_name_leads_there(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        sky.clock.now = sky.clock.now.replace(hour=12)
        await checked(sky, "198.51.100.20")
        kinds = [(body["kind"], body.get("names") or body.get("targets")) for body in sky.runner.sent[-2:]]
        assert kinds == [("discover", ["example.com", "www.example.com"]), ("scan", ["198.51.100.20/32"])]
        # The names moved: what answers at the old address isn't the customer's to look at any more.
        for name in ("example.com", "www.example.com"):
            sky.net.name(name, "198.51.100.21")
        await checked(sky, "198.51.100.20")
        assert sky.runner.sent[-1]["kind"] == "discover"

    run_scans(scenario, monkeypatch, company())


def test_a_check_takes_nothing_from_the_night(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)
        await sky.world.ok("POST", f"/ACME/assets/{(await sky.asset(RDP)).id}/recheck", who="ana")
        jobs = await sky.between(TONIGHT, TONIGHT + 6 * HOUR, minutes=5)
        assert [(job.trigger_type, job.kind, job.status) for job in jobs if job.trigger_type == "schedule"] == [
            ("schedule", "discover", "completed"),
            ("schedule", "scan", "completed"),
            ("schedule", "probe", "completed"),
        ]

    run_scans(scenario, monkeypatch, company())


# --- two customers ----------------------------------------------------------------------------------------


def test_two_customers_on_the_same_addresses_know_nothing_of_each_other(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.customer("192.0.2.0/28", code="GLOBEX")
        for _ in range(2):
            await sky.night()
        # The VPN's certificate names it. The first customer declared its domain; for the other one it's a candidate.
        assert {value: found.scope for value, found in (await sky.assets("GLOBEX")).items()} == {
            RDP: "in_scope",
            "192.0.2.11": "in_scope",
            "vpn.example.com": "candidate",
        }
        await dismiss(sky, RDP)
        ours, theirs = await sky.asset(RDP), await sky.asset(RDP, "GLOBEX")
        assert (ours.scope, theirs.scope) == ("dismissed", "in_scope")
        sky.clock.now += DAY
        jobs = await sky.night()
        scan = {job.customer_code: job for job in jobs if job.kind == "scan"}
        assert f"{RDP}/32" in scan["ACME"].request["exclude"] and "exclude" not in scan["GLOBEX"].request
        assert (await sky.asset(RDP, "GLOBEX")).last_checked_at == scan["GLOBEX"].started_at
        assert (await sky.asset(RDP)).last_checked_at == ours.last_checked_at
        for code, other in (("ACME", "GLOBEX"), ("GLOBEX", "ACME")):
            listed = await sky.world.ok("GET", f"/events?customer_codes={code}&baseline=true&limit=200")
            assert listed["events"] and other not in {row["customer_code"] for row in listed["events"]}

    run_scans(scenario, monkeypatch, company())
