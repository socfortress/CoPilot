"""Weekly and UDP runs of a customer (#1468): which addresses each weekend's jobs take, what of it is news, and how
they get along with the nightly ones. On the harness of ``attack_surface_scan_support.py``.
"""

import ipaddress
from datetime import timedelta

from sqlalchemy import update

from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.models.attack_surface import AttackSurfaceSettings
from tests.attack_surface_runner import _addresses
from tests.attack_surface_runner import port
from tests.attack_surface_runner import ssh
from tests.attack_surface_scan_support import DAY
from tests.attack_surface_scan_support import FRIDAY
from tests.attack_surface_scan_support import HOUR
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import run_scans
from tests.test_attack_surface_nights import SEEDS
from tests.test_attack_surface_nights import company


def scans_of(jobs, profile) -> list:
    return [job for job in jobs if (job.kind, job.profile) == ("scan", profile)]


def asked_of(jobs) -> list:
    """The addresses each scan asked, as sets."""
    return [{str(address) for address in _addresses(job.request["targets"], job.request.get("exclude", []))[4]} for job in jobs]


def test_a_weekend_takes_every_host_and_a_quarter_of_the_silent_addresses(monkeypatch):
    async def scenario(sky):
        await sky.customer("example.com", "192.0.2.0/25", weekly_enabled=True)
        for _ in range(2):
            await sky.night()
        everything = {str(address) for address in ipaddress.ip_network("192.0.2.0/25")}
        hosts = {"192.0.2.10", "192.0.2.11", "198.51.100.20"}
        swept = []
        for number in range(4):
            jobs = scans_of(await sky.weekend(number), "weekly")
            # What six hours are enough for at a time, until nothing is left of this weekend's share.
            assert [job.request["plan"]["hosts"] for job in jobs] == [17, 17, 1]
            assert [job.request["plan"]["more"] for job in jobs] == [True, True, False]
            asked = asked_of(jobs)
            assert hosts <= asked[0] and sum(map(len, asked)) == len(set().union(*asked)) == 3 + 32
            swept.append(set().union(*asked) - hosts)
        assert set().union(*swept) == everything - hosts
        assert not swept[0] & swept[1] and not swept[1] & swept[2]
        checked = {value: asset.all_ports_checked_at for value, asset in (await sky.assets()).items() if value in hosts}
        assert min(checked.values()) > FRIDAY + timedelta(days=21)

    run_scans(scenario, monkeypatch, company())


def test_what_the_first_weekend_finds_is_no_news_and_what_the_next_one_does_is(monkeypatch):
    async def scenario(sky):
        listening = sky.net.hosts["192.0.2.10"].tcp
        listening[50000] = port("http")
        await sky.customer(*SEEDS, weekly_enabled=True)
        for _ in range(2):
            await sky.night()
        assert set(await sky.ports("192.0.2.10")) == {22, 3389}
        await sky.weekend()
        high = (await sky.ports("192.0.2.10"))[50000]
        assert (high.state, high.name) == ("open", "http")
        assert ("service_found", "192.0.2.10", 50000) in [event[:3] for event in await sky.events(news=False)]
        assert await sky.events() == []

        # The nightly scan doesn't look there, so it can't miss it.
        for _ in range(3):
            await sky.night()
        assert (await sky.ports("192.0.2.10"))[50000].misses == 0

        del listening[50000]
        listening[50001] = port("http")
        await sky.weekend(1)
        assert await sky.events() == [
            ("service_found", "192.0.2.10", 50001, {"port": 50001, "transport": "tcp", "name": "http"}),
        ]
        assert (await sky.ports("192.0.2.10"))[50000].misses == 1
        await sky.weekend(2)
        ports = await sky.ports("192.0.2.10")
        assert (ports[50000].state, ports[50001].state) == ("gone", "open")

    run_scans(scenario, monkeypatch, company())


def test_a_port_someone_starts_to_watch_isnt_news_the_first_night(monkeypatch):
    async def scenario(sky):
        listening = sky.net.hosts["192.0.2.10"].tcp
        listening[50000] = port("http")
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        async with sky.db.session() as session:
            await session.execute(update(AttackSurfaceSettings).values(extra_ports=[50000, 50001]))
            await session.commit()
        await sky.night()
        assert 50000 in await sky.ports("192.0.2.10") and await sky.events() == []
        listening[50001] = port("http")
        await sky.night()
        assert [event[:3] for event in await sky.events()] == [("service_found", "192.0.2.10", 50001)]

    run_scans(scenario, monkeypatch, company())


def test_a_customer_with_weekly_runs_only(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS, daily_enabled=False, weekly_enabled=True)
        assert await sky.between(NOW, NOW + 4 * DAY, minutes=60) == []
        # The first weekend is the sample, and it doesn't start the rest right after.
        first = await sky.weekend()
        assert {job.profile for job in first} == {"sample"} and len({job.run_id for job in first}) == 1
        # Nobody else searches for its names.
        sky.net.name("new.example.com", "192.0.2.12", listed=["crtsh"])
        second = await sky.weekend(1)
        assert {job.profile for job in second} == {"weekly"}
        assert second[0].request["domains"] == ["example.com"] and "new.example.com" in await sky.assets()

    run_scans(scenario, monkeypatch, company())


def test_udp_runs(monkeypatch):
    async def scenario(sky):
        resolver = port("domain", scripts={"dns-recursion": {"output": "Recursion appears to be enabled"}})
        sky.net.hosts["192.0.2.10"].udp[53] = resolver
        await sky.customer(*SEEDS, udp_enabled=True)
        for _ in range(2):
            await sky.night()
        jobs = [job for job in await sky.weekend() if job.profile == "udp"]
        # No certificate and no website is found over UDP. Only known hosts are asked: silence says nothing there.
        assert [(job.kind, job.status) for job in jobs] == [("discover", "completed"), ("scan", "completed")]
        assert asked_of(jobs[1:]) == [{"192.0.2.10", "192.0.2.11", "198.51.100.20"}]
        assert "domains" not in jobs[0].request
        found = {(row.transport, row.port): row for row in (await sky.db.rows(AttackSurfaceService))}
        assert found[("udp", 53)].name == "domain"
        assert set(await sky.findings()) == {("exposed_rdp", "192.0.2.10:3389"), ("open_dns_recursion", "192.0.2.10:53")}
        assert await sky.events() == []

        sky.net.hosts["192.0.2.11"].udp[161] = port("snmp")
        await sky.weekend(1)
        assert [event[:3] for event in await sky.events()] == [("service_found", "192.0.2.11", 161)]
        del sky.net.hosts["192.0.2.10"].udp[53]
        for number in (2, 3):
            await sky.weekend(number)
        assert [event[:3] for event in await sky.events()][1:] == [
            ("service_gone", "192.0.2.10", 53),
            ("finding_resolved", "192.0.2.10", 53),
        ]

    run_scans(scenario, monkeypatch, company())


def test_a_long_weekly_scan_never_undoes_what_a_later_night_saw(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS, weekly_enabled=True)
        for _ in range(2):
            await sky.night()
        sky.runner.takes["weekly"] = 6 * HOUR
        await sky.between(FRIDAY, FRIDAY + HOUR, minutes=5)
        weekly = next(job for job in sky.runner.jobs.values() if job.body.get("profile") == "weekly")
        assert weekly.result  # what it finds is what was there on Friday

        # Then SSH is updated and Remote Desktop closed, and the night's scan sees both before the other one ends.
        sky.net.hosts["192.0.2.10"].tcp[22] = ssh("9.9p2")
        del sky.net.hosts["192.0.2.10"].tcp[3389]
        sky.net.host("192.0.2.12", {22: ssh()})
        await sky.between(FRIDAY + HOUR, FRIDAY + 5 * HOUR, minutes=5)
        before = await sky.inventory()
        assert (await sky.ports("192.0.2.10"))[22].version == "9.9p2"
        assert (await sky.ports("192.0.2.10"))[3389].misses == 1

        last = await sky.last_event()
        await sky.between(FRIDAY + 5 * HOUR, FRIDAY + 8 * HOUR, minutes=5)
        done = [job for job in await sky.jobs() if (job.kind, job.profile, job.status) == ("scan", "weekly", "completed")]
        assert len(done) == 1 and done[0].finished_at > FRIDAY + 6 * HOUR
        after = await sky.inventory()
        assert (await sky.ports("192.0.2.10"))[22].version == "9.9p2"
        assert await sky.events(since=last) == []
        # The port was open when this scan began, so the night's miss starts over.
        before["192.0.2.10"]["ports"][3389]["misses"] = 0
        for seen in after.values():
            seen.get("states", {}).pop("all_ports", None)  # what only this scan looks at
        assert after == before

    run_scans(scenario, monkeypatch, company())


def test_weekly_runs_never_keep_every_place(monkeypatch):
    async def scenario(sky):
        sky.runner.takes["weekly"] = 6 * HOUR
        sky.net.host("198.51.100.129", {22: ssh()})
        await sky.customer(*SEEDS, weekly_enabled=True)
        await sky.customer("198.51.100.128/28", code="GLOBEX", weekly_enabled=True)
        for _ in range(3):
            await sky.night()
        most = 0
        sky.clock.now = FRIDAY
        while sky.clock.now < FRIDAY + 26 * HOUR:
            await sky.tick(5)
            running = [job.body.get("profile") for job in sky.runner.running() if job.body["kind"] == "scan"]
            most = max(most, running.count("weekly"))
        assert most == 1
        done = {(job.customer_code, job.profile) for job in await sky.jobs() if job.queued_at >= FRIDAY and job.status == "completed"}
        assert done >= {("ACME", "weekly"), ("GLOBEX", "weekly"), ("ACME", "daily"), ("GLOBEX", "daily")}
        nightly = [job for job in await sky.jobs() if job.queued_at >= FRIDAY and (job.kind, job.profile) == ("scan", "daily")]
        # The nights went on as usual beside them.
        assert all(job.finished_at.hour < 3 for job in nightly) and len(nightly) == 2

    run_scans(scenario, monkeypatch, company())
