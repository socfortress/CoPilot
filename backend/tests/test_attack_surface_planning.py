"""What each job of a run asks the runner for (#1468). In-memory SQLite; documentation addresses."""

import ipaddress
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.attack_surface.models.attack_surface import AttackSurfaceSettings
from app.attack_surface.services import planning
from app.attack_surface.services.planning import OutOfTime
from app.attack_surface.services.planning import Planner
from app.attack_surface.services.scope import RESOLVED
from app.attack_surface.services.scope import UNDECLARED_DOMAIN
from app.attack_surface.services.scope import Verdict
from tests.attack_surface_scan_support import DAY
from tests.attack_surface_scan_support import HOUR
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import asset
from tests.attack_surface_scan_support import documentation_is_public
from tests.attack_surface_scan_support import exclusion
from tests.attack_surface_scan_support import job
from tests.attack_surface_scan_support import name
from tests.attack_surface_scan_support import seed
from tests.attack_surface_scan_support import service
from tests.attack_surface_scan_support import settings
from tests.attack_surface_support import run as run_world

#: Saturday at 03:00, in the weekly window that opened the evening before.
SATURDAY = NOW - 2 * DAY


@pytest.fixture
def run(monkeypatch):
    """Run a scenario with rows already stored."""
    monkeypatch.setattr(planning, "is_public", documentation_is_public)

    def _run(scenario, *rows):
        async def _with_rows(world):
            if not any(isinstance(row, AttackSurfaceSettings) for row in rows):
                await world.db.add(settings())
            await world.db.add(*rows)
            return await scenario(world)

        return run_world(_with_rows, monkeypatch)

    return _run


async def plan(world, stage, now=NOW, rate=150, hours=4.0, **more):
    """The planned job, or None. The row it is for is stored, as at the handover."""
    row = job(stage, "starting", began=now, **more)
    await world.db.add(row)
    async with world.db.session() as session:
        stored = (await session.execute(select(AttackSurfaceSettings))).scalar_one()
        planned = await Planner(session, stored, row, now, rate=rate, deadline=now + timedelta(hours=hours)).plan()
    if planned is not None:
        assert "plan" not in planned.body
    return planned


def held(planned):
    """The addresses a scan would send to."""

    def every(texts):
        return {str(address) for text in texts for address in ipaddress.ip_network(text)}

    return every(planned.body["targets"]) - every(planned.body.get("exclude", ()))


# --- names ----------------------------------------------------------------------------------------------


def test_the_nightly_discovery_asks_about_everything_declared_or_known(run):
    async def scenario(world):
        planned = await plan(world, "discover")
        assert planned.body == {
            "kind": "discover",
            "domains": ["example.com"],
            # What is declared, then what is known, the longest unchecked first, then what other runs came across.
            "names": ["example.com", "app.example.net", "new.example.com", "old.example.com", "www.example.com", "seen.example.com"],
            "reverse": ["192.0.2.0/30", "192.0.2.4/31", "192.0.2.7/32", "198.51.100.9/32", "2001:db8::2/128", "2001:db8::3/128"],
            "options": {"timeout_seconds": 7200},
        }
        assert planned.notes == {}

    found = {"names_found": [{"name": "seen.example.com"}, {"name": "x.dev.example.com"}, {"name": "www.example.com"}]}
    run(
        scenario,
        seed("domain", "example.com"),
        seed("domain", "dev.example.com"),
        seed("host", "app.example.net"),
        seed("range", "192.0.2.0/29"),
        seed("range", "2001:db8::/48"),
        exclusion("dev.example.com"),
        exclusion("192.0.2.6/32"),
        exclusion("192.0.2.7/32", expires_at=NOW),
        name("www.example.com", "198.51.100.9", checked_at=NOW - DAY),
        name("old.example.com", "198.51.100.9", checked_at=NOW - 2 * DAY),
        asset("new.example.com"),
        name("api.dev.example.com", "198.51.100.10"),
        name("gone.example.com", gone_at=NOW),
        asset("www.example.org", UNDECLARED_DOMAIN),
        asset("dismissed.example.com", Verdict("dismissed", "declared_domain", 90)),
        name("www.globex.example", code="GLOBEX"),
        asset("198.51.100.9", RESOLVED),
        # Next to each other, and still one lookup each.
        asset("2001:db8::2"),
        asset("2001:db8::3"),
        job("scan", run_id="yesterday", began=NOW - DAY, summary=found),
        job("scan", run_id="long ago", began=NOW - 9 * DAY, summary={"names_found": [{"name": "stale.example.com"}]}),
        job("scan", run_id="theirs", code="GLOBEX", summary={"names_found": [{"name": "theirs.example.com"}]}),
        seed("domain", "globex.example", code="GLOBEX"),
    )


@pytest.mark.parametrize("profile", ["weekly", "udp"])
def test_the_weekly_runs_only_look_names_up(run, profile):
    async def scenario(world):
        planned = await plan(world, "discover", profile=profile)
        assert planned.body == {"kind": "discover", "names": ["example.com", "www.example.com"], "options": {"timeout_seconds": 7200}}

    run(scenario, seed("domain", "example.com"), seed("range", "192.0.2.0/29"), name("www.example.com", "192.0.2.1"))

    async def without_names(world):
        assert await plan(world, "discover", profile=profile) is None

    run(without_names, seed("range", "192.0.2.0/29"))


def test_more_domains_and_addresses_than_one_job_holds_are_asked_in_turns(run):
    async def scenario(world):
        nights = [await plan(world, "discover", now=NOW + night * DAY) for night in range(3)]
        domains = [planned.body["domains"] for planned in nights]
        assert [len(found) for found in domains] == [100, 100, 100]
        assert set().union(*domains[:2]) == {f"d{n}.example" for n in range(150)}
        for planned in nights:
            # Declared names are looked up every night, whatever the turn.
            assert len(planned.body["names"]) == 150
            assert sum(ipaddress.ip_network(text).num_addresses for text in planned.body["reverse"]) == 4096
        covered = {address for planned in nights[:2] for text in planned.body["reverse"] for address in ipaddress.ip_network(text)}
        assert len(covered) == 8192

    run(scenario, seed("range", "198.18.0.0/19"), *(seed("domain", f"d{n}.example") for n in range(150)))


def test_the_second_discovery_asks_only_about_names_nobody_asked_about(run):
    def came_across(*names):
        return {"names_found": [{"name": value, "step": "certificate"} for value in names]}

    async def scenario(world):
        planned = await plan(world, "names")
        assert planned.body == {"kind": "discover", "names": ["new.example.com"], "options": {"timeout_seconds": 7200}}
        # Nor when nothing was found.
        await world.db.add(job("discover", run_id="another"))
        assert await plan(world, "names", run_id="another") is None

    run(
        scenario,
        seed("domain", "example.com"),
        exclusion("dev.example.com"),
        name("www.example.com", "192.0.2.1"),
        job("discover", summary=came_across("new.example.com")),
        job("scan", summary=came_across("www.example.com", "new.example.com", "lately.example.com", "x.dev.example.com", "x.example.org")),
        job("scan", run_id="yesterday", began=NOW - DAY, summary=came_across("lately.example.com")),
    )


# --- port scans -----------------------------------------------------------------------------------------


def test_an_address_outside_the_ranges_is_scanned_only_while_a_name_leads_to_it(run):
    async def scenario(world):
        planned = await plan(world, "scan")
        assert planned.body == {
            "kind": "scan",
            "profile": "daily",
            "targets": ["192.0.2.0/29", "198.51.100.1/32"],
            "exclude": ["192.0.2.2/31"],
            "options": {"timeout_seconds": 4 * 3600},
        }
        assert held(planned) == {"198.51.100.1", *(f"192.0.2.{last}" for last in (0, 1, 4, 5, 6, 7))}
        assert planned.notes == {"hosts": 7, "sweep": {"from": "192.0.2.0", "to": "192.0.2.7", "count": 6}}

    run(
        scenario,
        seed("domain", "example.com"),
        seed("range", "192.0.2.0/29"),
        exclusion("dev.example.com"),
        exclusion("192.0.2.2/32"),
        asset("192.0.2.3", Verdict("dismissed", "declared_range", 100)),
        name("www.example.com", "198.51.100.1"),
        asset("198.51.100.1", RESOLVED),
        # Not looked up by this run.
        name("old.example.com", "198.51.100.2", checked_at=NOW - DAY),
        asset("198.51.100.2", RESOLVED),
        # Only a name that may not be asked about, or that isn't declared, leads there.
        name("api.dev.example.com", "198.51.100.3"),
        asset("198.51.100.3", RESOLVED),
        name("www.example.org", "198.51.100.4", verdict=UNDECLARED_DOMAIN),
        # The row says it is in scope; the seeds say it isn't any more.
        asset("198.51.100.4"),
        # A candidate, and one that is gone.
        asset("198.51.100.5", Verdict("candidate", "outside_ranges", 40)),
        asset("198.51.100.6", RESOLVED, gone_at=NOW),
        name("gone.example.com", "198.51.100.6"),
        job("discover", began=NOW - HOUR),
    )


@pytest.mark.parametrize("status", ["failed", "cancelled"])
def test_without_a_discovery_only_the_ranges_are_scanned(run, status):
    async def scenario(world):
        assert held(await plan(world, "scan")) == {"192.0.2.1"}
        assert await plan(world, "probe") is None

    run(
        scenario,
        seed("domain", "example.com"),
        seed("range", "192.0.2.1/32"),
        name("www.example.com", "198.51.100.1"),
        asset("198.51.100.1", RESOLVED),
        job("discover", status),
    )


def test_a_platforms_addresses_are_never_scanned(run):
    async def scenario(world):
        for profile in ("daily", "weekly", "udp"):
            planned = await plan(world, "scan", profile=profile, run_id=profile)
            assert not held(planned) & {"192.0.2.1", "192.0.2.2", "192.0.2.3"}, profile
            assert "192.0.2.4" in held(planned)

    edges = {"192.0.2.1": "cdn", "192.0.2.2": "waf", "192.0.2.3": "saas", "192.0.2.4": "cloud"}
    run(scenario, seed("range", "192.0.2.0/28"), *(asset(value, edge=edge) for value, edge in edges.items()))


def test_the_longest_unchecked_go_first_and_the_sweep_goes_on_where_it_stopped(run):
    async def scenario(world):
        async def night(run_id):
            # Room for five hosts: 15 packets a second for 1,008 seconds, at 70%, and 2,064 packets a host.
            planned = await plan(world, "scan", rate=15, hours=0.28, run_id=run_id)
            assert planned.notes["hosts"] == 5
            return planned

        first = await night("first")
        assert held(first) == {"198.51.100.1", "192.0.2.9", "192.0.2.8", "192.0.2.0", "192.0.2.1"}
        assert first.notes["sweep"] == {"from": "192.0.2.0", "to": "192.0.2.1", "count": 2}
        await world.db.add(job("scan", run_id="a", plan=first.notes))
        second = await night("second")
        assert second.notes["sweep"] == {"from": "192.0.2.2", "to": "192.0.2.3", "count": 2}
        # One that was cut off is gone on with at the first address it hadn't finished.
        groups = [
            {"family": 4, "targets": ["192.0.2.2/32"], "finished_at": "2026-12-21T03:00:00Z"},
            {"family": 4, "targets": ["192.0.2.3/32"], "finished_at": None},
        ]
        await world.db.add(job("scan", "partial", run_id="b", plan=second.notes, summary={"groups": groups}))
        assert (await night("third")).notes["sweep"] == {"from": "192.0.2.3", "to": "192.0.2.4", "count": 2}
        # Another profile's sweep, or a re-check, is none of its business.
        await world.db.add(
            job("scan", run_id="c", profile="weekly", plan={"sweep": {"from": "192.0.2.0", "to": "192.0.2.6", "count": 7}}),
            job("scan", run_id="d", trigger_type="recheck", plan={"hosts": 1}),
        )
        assert (await night("fourth")).notes["sweep"]["from"] == "192.0.2.3"

    run(
        scenario,
        seed("domain", "example.com"),
        seed("range", "192.0.2.0/28"),
        name("www.example.com", "198.51.100.1", checked_at=NOW),
        asset("198.51.100.1", RESOLVED, last_checked_at=NOW - HOUR),
        asset("192.0.2.8", last_checked_at=NOW - DAY),
        asset("192.0.2.9", last_checked_at=NOW - 2 * DAY),
        *(job("discover", run_id=run_id) for run_id in ("first", "second", "third", "fourth")),
    )


def test_a_declared_ipv6_address_needs_no_name(run):
    async def scenario(world):
        assert held(await plan(world, "scan")) == {"2001:db8::1", "2001:db8:1::5"}

    run(
        scenario,
        seed("range", "2001:db8::1/128"),
        seed("range", "2001:db8::2/128"),
        exclusion("2001:db8::2/128"),
        # A range isn't swept: only what was found in it is scanned.
        seed("range", "2001:db8:1::/48"),
        asset("2001:db8:1::5"),
    )


def test_the_first_run_is_a_small_and_slow_one(run):
    async def scenario(world):
        planned = await plan(world, "scan", profile="sample")
        assert planned.body["profile"] == "daily" and planned.body["options"]["max_rate"] == 50
        assert planned.body["extra_ports"] == [8006]
        assert planned.notes["hosts"] == len(held(planned)) == 32
        assert "192.0.2.200" in held(planned)

    run(scenario, settings(extra_ports=[8006]), seed("range", "192.0.2.0/24"), asset("192.0.2.200"))

    async def slower_still(world):
        assert (await plan(world, "scan", profile="sample")).body["options"]["max_rate"] == 20

    run(slower_still, settings(max_rate=20), seed("range", "192.0.2.0/24"))


def test_udp_looks_at_live_hosts_only(run):
    async def scenario(world):
        planned = await plan(world, "scan", profile="udp")
        assert planned.body == {
            "kind": "scan",
            "profile": "udp",
            "targets": ["192.0.2.7/32"],
            "options": {"timeout_seconds": 4 * 3600, "max_rate": 100},
        }

    options = {"max_rate": 100, "extra_ports": [8006], "ssl_enum_ciphers": True}
    run(scenario, settings(**options), seed("range", "192.0.2.0/24"), asset("192.0.2.7"))

    async def nothing_alive(world):
        assert await plan(world, "scan", profile="udp") is None

    run(nothing_alive, seed("range", "192.0.2.0/24"))


def test_the_options_a_customer_chose(run):
    async def scenario(world):
        planned = await plan(world, "scan", hours=2)
        assert planned.body["extra_ports"] == [8006, 9443]
        assert planned.body["options"] == {"timeout_seconds": 7200, "max_rate": 40, "ssl_enum_ciphers": True}
        # 40 packets a second, not the runner's 150: 2 x 1,034 ports a host.
        assert planned.notes["hosts"] == int(40 * 7200 * 0.7 / 2068)

    run(scenario, settings(max_rate=40, extra_ports=[8006, 9443], ssl_enum_ciphers=True), seed("range", "198.18.0.0/16"))


def test_the_weekly_run_goes_on_where_the_last_one_of_the_window_stopped(run):
    async def scenario(world):
        async def next_job(run_id, **more):
            planned = await plan(world, "scan", now=SATURDAY, profile="weekly", run_id=run_id, hours=20, **more)
            return planned, held(planned)

        def done(run_id, planned, status="completed", groups=(), **more):
            return job("scan", status, run_id=run_id, profile="weekly", began=SATURDAY - HOUR, plan=planned.notes, summary=groups, **more)

        # Six hours' worth at 150 packets a second and 131,070 a host, though there are twenty left.
        first, hosts = await next_job("first")
        assert first.notes["hosts"] == 17 and first.notes["more"] is True
        assert {"192.0.2.11", "192.0.2.12", "192.0.2.13"} < hosts
        assert first.notes["sweep"] == {"from": "192.0.2.0", "to": "192.0.2.16", "count": 14}
        # The hosts it finished aren't looked at again, whether or not all of their ports could be.
        finished = [{"family": 4, "targets": ["192.0.2.11/32", "192.0.2.12/31"], "finished_at": "2026-12-19T02:00:00Z"}]
        await world.db.add(done("a", first, groups={"groups": finished}))
        second, hosts = await next_job("second")
        assert not {"192.0.2.11", "192.0.2.12", "192.0.2.13"} & hosts
        assert second.notes["sweep"] == {"from": "192.0.2.17", "to": "192.0.2.33", "count": 17}
        # A quarter of the 253 silent addresses a weekend: 64, of which 31 are taken.
        await world.db.add(done("b", second, groups={"groups": []}))
        third, _ = await next_job("third")
        assert third.notes["sweep"]["count"] == 17 and third.notes["more"] is True
        await world.db.add(done("c", third, groups={"groups": []}))
        fourth, _ = await next_job("fourth")
        assert fourth.notes["sweep"]["count"] == 16 and fourth.notes["more"] is False
        await world.db.add(done("d", fourth, groups={"groups": []}))
        assert await plan(world, "scan", now=SATURDAY, profile="weekly", run_id="fifth") is None
        # Someone who starts one gets the hosts that waited longest, whatever this weekend's runs did.
        _, hosts = await next_job("by hand", trigger_type="manual")
        assert {"192.0.2.11", "192.0.2.12", "192.0.2.13"} < hosts
        # The next weekend starts over, and the sweep goes on.
        later = await plan(world, "scan", now=SATURDAY + 7 * DAY, profile="weekly", run_id="next week", hours=20)
        assert {"192.0.2.11", "192.0.2.12", "192.0.2.13"} < held(later)
        assert later.notes["sweep"]["from"] == "192.0.2.67"

    known = [
        asset("192.0.2.11"),
        asset("192.0.2.12", all_ports_checked_at=SATURDAY - 7 * DAY),
        asset("192.0.2.13", all_ports_checked_at=SATURDAY - 14 * DAY),
    ]
    run(scenario, seed("range", "192.0.2.0/24"), *known)


def test_a_runner_that_doesnt_say_what_it_finished(run):
    """Before copilot-easm 0.2.0. The addresses it was sent are what it looked at."""

    async def scenario(world):
        planned = await plan(world, "scan", now=SATURDAY, profile="weekly", run_id="second", hours=20)
        assert held(planned) == {"192.0.2.12"} and planned.notes["more"] is False

    sent = {"targets": ["192.0.2.11/32"]}
    run(
        scenario,
        seed("range", "192.0.2.11/32"),
        seed("range", "192.0.2.12/32"),
        asset("192.0.2.11"),
        asset("192.0.2.12"),
        job("scan", run_id="first", profile="weekly", began=SATURDAY - HOUR, plan={"hosts": 1}, sent=sent, summary={}),
    )


# --- web probes -----------------------------------------------------------------------------------------


def test_a_probe_asks_by_name_at_the_addresses_this_run_found(run):
    async def scenario(world):
        planned = await plan(world, "probe")
        assert planned.body == {
            "kind": "probe",
            # Whoever's address it is: a site behind a CDN is still the customer's site.
            "targets": [
                {"name": "example.com", "addresses": ["198.51.100.1", "2001:db8::1"]},
                {"name": "www.example.com", "addresses": ["198.51.100.1"]},
            ],
            "http_ports": [80, 443],
            "tls_ports": [443],
            "options": {"timeout_seconds": 7200},
        }

    run(
        scenario,
        seed("domain", "example.com"),
        exclusion("dev.example.com"),
        exclusion("192.0.2.6/32"),
        name("www.example.com", "198.51.100.1", "10.0.0.7"),
        name("example.com", "198.51.100.1", "2001:db8::1"),
        name("internal.example.com", "10.0.0.7"),
        name("excluded.example.com", "192.0.2.6"),
        name("api.dev.example.com", "198.51.100.1"),
        name("yesterday.example.com", "198.51.100.1", checked_at=NOW - DAY),
        name("dangling.example.com"),
        name("gone.example.com", "198.51.100.1", checked_at=NOW - DAY, gone_at=NOW - DAY),
        name("www.example.org", "198.51.100.1", verdict=UNDECLARED_DOMAIN),
        job("discover"),
    )


def test_a_sample_looks_at_a_few_names(run):
    async def scenario(world):
        asked = [target["name"] for target in (await plan(world, "probe", profile="sample")).body["targets"]]
        assert len(asked) == 32 and asked[0] == "example.com"

    names = [name(f"n{n:02}.example.com", "198.51.100.1") for n in range(40)]
    run(scenario, seed("domain", "example.com"), name("example.com", "198.51.100.1"), *names, job("discover", profile="sample"))


def test_only_the_first_weekly_run_of_a_window_looks_at_every_name(run):
    async def scenario(world):
        async def asked(run_id):
            planned = await plan(world, "probe", now=SATURDAY, profile="weekly", run_id=run_id)
            return [target["name"] for target in planned.body["targets"]] if planned else None

        assert await asked("first") == ["new.example.com", "www.example.com"]
        await world.db.add(job("scan", run_id="first", profile="weekly", began=SATURDAY - HOUR))
        assert await asked("second") is None
        # What this run came across is new to everyone.
        await world.db.add(job("names", run_id="second", profile="weekly", began=SATURDAY - HOUR / 4))
        assert await asked("second") == ["new.example.com"]

    run(
        scenario,
        seed("domain", "example.com"),
        name("www.example.com", "198.51.100.1", checked_at=SATURDAY - HOUR / 2),
        name("new.example.com", "198.51.100.1", checked_at=SATURDAY),
        *(job("discover", run_id=run_id, profile="weekly", began=SATURDAY - HOUR) for run_id in ("first", "second")),
    )


# --- re-checks ------------------------------------------------------------------------------------------


def test_a_recheck_of_an_address(run):
    async def scenario(world):
        host = await world.db.add(asset("192.0.2.7", network={"names": ["www.example.com", "www.example.org"], "names_total": 2}))
        await world.db.add(service(host, 8006), service(host, 22), service(host, 53, transport="udp"), service(host, 9000, state="gone"))
        about = {"recheck_asset_id": host, "trigger_type": "recheck"}
        # It's in a declared range, so it depends on no name.
        assert await plan(world, "discover", **about) is None
        planned = await plan(world, "scan", **about)
        assert planned.body["targets"] == ["192.0.2.7/32"] and planned.body["extra_ports"] == [22, 8006, 8443]
        assert planned.notes == {"hosts": 1}

    run(scenario, settings(extra_ports=[8443]), seed("domain", "example.com"), seed("range", "192.0.2.0/24"))


def test_a_recheck_of_what_is_gone(run):
    async def scenario(world):
        gone = {"gone_at": NOW - DAY}
        in_range = await world.db.add(asset("192.0.2.7", **gone))
        assert held(await plan(world, "scan", recheck_asset_id=in_range, run_id="a")) == {"192.0.2.7"}
        named = await world.db.add(asset("198.51.100.7", RESOLVED, network={"names": ["www.example.com"], "names_total": 1}, **gone))
        about = {"recheck_asset_id": named, "run_id": "b"}
        looked_up = await plan(world, "discover", **about)
        assert looked_up.body["names"] == ["www.example.com"] and "reverse" not in looked_up.body
        # No name leads there any more.
        await world.db.add(job("discover", run_id="b"))
        assert await plan(world, "scan", **about) is None
        await world.db.add(name("www.example.com", "198.51.100.7"))
        assert held(await plan(world, "scan", **about)) == {"198.51.100.7"}

    run(scenario, seed("domain", "example.com"), seed("range", "192.0.2.0/24"))


def test_a_recheck_of_a_name(run):
    async def scenario(world):
        asked = await world.db.add(name("www.example.com", "198.51.100.1"), name("example.com", "198.51.100.1"))
        about = {"recheck_asset_id": asked, "trigger_type": "recheck"}
        assert (await plan(world, "discover", **about)).body["names"] == ["www.example.com"]
        await world.db.add(job("discover", trigger_type="recheck"))
        assert (await plan(world, "probe", **about)).body["targets"] == [{"name": "www.example.com", "addresses": ["198.51.100.1"]}]
        assert await plan(world, "scan", **about) is None

    run(scenario, seed("domain", "example.com"))


def test_a_recheck_never_reaches_what_may_not_be_scanned(run):
    async def scenario(world):
        rows = {
            "excluded": asset("192.0.2.6"),
            "a CDN's": asset("192.0.2.7", edge="cdn"),
            "dismissed": asset("192.0.2.8", Verdict("dismissed", "declared_range", 100)),
            "a candidate": asset("198.51.100.8", Verdict("candidate", "outside_ranges", 40)),
            "a CDN's that a name leads to": asset("198.51.100.9", RESOLVED, edge="cdn", network={"names": ["www.example.com"]}),
            "one only an excluded name leads to": asset("198.51.100.10", RESOLVED, network={"names": ["private.example.com"]}),
            "an excluded name": name("private.example.com", "198.51.100.10"),
        }
        await world.db.add(*rows.values())
        for why, row in rows.items():
            for stage in ("discover", "scan", "probe"):
                assert await plan(world, stage, recheck_asset_id=row.id, run_id=str(row.id)) is None, (why, stage)
        assert await plan(world, "scan", recheck_asset_id=999) is None

    run(scenario, seed("range", "192.0.2.0/24"), seed("domain", "example.com"), exclusion("192.0.2.6/32"), exclusion("private.example.com"))


# --- time -----------------------------------------------------------------------------------------------


def test_nothing_starts_when_the_window_is_about_to_close(run):
    async def scenario(world):
        with pytest.raises(OutOfTime):
            await plan(world, "scan", hours=599 / 3600)
        assert (await plan(world, "scan", hours=600 / 3600)).body["options"]["timeout_seconds"] == 600
        assert (await plan(world, "discover", hours=0.5)).body["options"]["timeout_seconds"] == 1800

    run(scenario, seed("range", "192.0.2.0/30"))
