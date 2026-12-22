"""What doesn't answer (#1468): when that counts as a miss, when it says nothing, and when so much is silent at
once that the scanner itself is the likelier reason. On the harness of ``attack_surface_scan_support.py``.
"""

from collections import defaultdict

import pytest

from tests.attack_surface_runner import port
from tests.attack_surface_runner import ssh
from tests.attack_surface_scan_support import FRIDAY
from tests.attack_surface_scan_support import HOUR
from tests.attack_surface_scan_support import run_scans
from tests.test_attack_surface_nights import CERT
from tests.test_attack_surface_nights import SEEDS
from tests.test_attack_surface_nights import company

RDP = "192.0.2.10"


def warnings_of(job) -> dict:
    return {warning["code"]: warning["count"] for warning in job.summary["warnings"]}


async def misses(sky, address: str = RDP) -> dict:
    return {number: service.misses for number, service in (await sky.ports(address)).items() if service.state == "open"}


# --- everything at once ----------------------------------------------------------------------------------


def test_when_nothing_answers_any_more_it_is_believed_on_the_third_night(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        there, sky.net.hosts = sky.net.hosts, {}
        for night in (1, 2):
            scan = (await sky.night())[1]
            assert warnings_of(scan) == {"most_ports_silent": night}
            assert await misses(sky) == {22: 0, 3389: 0}
        # One good night, and the count starts over.
        sky.net.hosts = there
        assert warnings_of((await sky.night())[1]) == {}
        sky.net.hosts = {}
        for night in (1, 2):
            assert warnings_of((await sky.night())[1]) == {"most_ports_silent": night}
        assert await misses(sky) == {22: 0, 3389: 0} and await sky.events() == []

        # The third time in a row, and the fourth: the customer has really left.
        assert warnings_of((await sky.night())[1]) == {"most_ports_silent": 3}
        assert await misses(sky) == {22: 1, 3389: 1}
        await sky.night()
        assert await misses(sky) == {} and await sky.findings() == {}
        gone = {event[:3] for event in await sky.events("asset_gone", "service_gone")}
        assert gone == {
            ("service_gone", "192.0.2.10", 22),
            ("service_gone", "192.0.2.10", 3389),
            ("service_gone", "192.0.2.11", 8443),
            ("service_gone", "198.51.100.20", 443),
            ("asset_gone", "192.0.2.10", None),
            ("asset_gone", "192.0.2.11", None),
        }

    run_scans(scenario, monkeypatch, company())


def test_when_no_name_resolves_any_more_only_the_ranges_are_scanned(monkeypatch):
    async def scenario(sky):
        for name in ("a", "b", "c"):
            sky.net.name(f"{name}.example.com", "198.51.100.20", listed=["crtsh"])
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        sky.net.names = {}
        for night in (1, 2):
            jobs = await sky.night()
            assert warnings_of(jobs[0]) == {"most_names_failed": night}
            # Nothing says tonight that the hosted server is the customer's, and nobody has the names' websites.
            assert [job.kind for job in jobs] == ["discover", "scan"] and jobs[1].request["targets"] == ["192.0.2.0/28"]
            assets = (await sky.assets()).values()
            assert {asset.misses for asset in assets} == {0} and {asset.gone_at for asset in assets} == {None}
        await sky.night()
        assert (await sky.asset("a.example.com")).misses == (await sky.asset("198.51.100.20")).misses == 1
        assert await sky.events() == []
        await sky.night()
        names = {event[1] for event in await sky.events("asset_gone")}
        assert names == {"example.com", "www.example.com", "a.example.com", "b.example.com", "c.example.com", "198.51.100.20"}

    run_scans(scenario, monkeypatch, company())


def test_an_outage_of_one_weekend_night_is_no_news(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS, weekly_enabled=True)
        for _ in range(5):  # up to Friday
            await sky.night()
        # Friday evening's weekly scan misses it, and so does the nightly one three hours later.
        there = sky.net.hosts.pop(RDP)
        await sky.between(FRIDAY, FRIDAY + 9 * HOUR)
        assert await misses(sky) == {22: 2, 3389: 2} and (await sky.asset(RDP)).gone_at is None
        sky.net.hosts[RDP] = there
        await sky.between(FRIDAY + 9 * HOUR, FRIDAY + 48 * HOUR)
        assert await misses(sky) == {22: 0, 3389: 0} and await sky.events() == []

    run_scans(scenario, monkeypatch, company())


def test_a_weekend_without_dns_is_one_night_for_the_weekly_runs_and_two_for_the_daily_ones(monkeypatch):
    async def scenario(sky):
        for name in ("a", "b", "c"):
            sky.net.name(f"{name}.example.com", "198.51.100.20", listed=["crtsh"])
        await sky.customer("example.com", "192.0.2.0/25", weekly_enabled=True)
        for _ in range(2):
            await sky.night()
        there, sky.net.names = sky.net.names, {}
        counted = defaultdict(list)
        for job in await sky.weekend():
            if job.kind == "discover":
                counted[job.profile].append(warnings_of(job).get("most_names_failed"))
        # The weekly scan takes several runs, which all look the names up.
        assert counted["daily"] == [1, 2] and len(counted["weekly"]) > 1 and set(counted["weekly"]) == {1}
        assert {asset.misses for asset in (await sky.assets()).values() if asset.kind == "dns_domain"} == {0}
        sky.net.names = there
        assert warnings_of((await sky.night())[0]) == {} and await sky.events() == []

    run_scans(scenario, monkeypatch, company())


# --- one host --------------------------------------------------------------------------------------------


def test_a_host_that_turned_packets_away_and_now_swallows_them_may_block_the_scanner(monkeypatch):
    async def scenario(sky):
        sky.net.hosts[RDP].rest = "closed"
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        assert (await sky.asset(RDP)).port_states["top_ports"]["closed"] == 998
        sky.net.host(RDP, {})
        await sky.night()
        blocked = await sky.asset(RDP)
        assert blocked.port_states["top_ports"]["blocked"] is True and blocked.last_check_result == "no_answer"
        assert await misses(sky) == {22: 0, 3389: 0}
        # A new firewall rule looks the same that night. From the next one on it counts.
        await sky.night()
        assert await misses(sky) == {22: 1, 3389: 1}
        await sky.night()
        assert (await sky.asset(RDP)).gone_at is not None

    run_scans(scenario, monkeypatch, company())


def test_a_miss_counts_only_when_the_look_before_came_from_the_same_address(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        # The scan host moves, and the customer's firewall lets only the old one reach the port.
        sky.runner.scanner = ["203.0.113.251"]
        del sky.net.hosts[RDP].tcp[3389]
        await sky.night()
        rdp = (await sky.ports(RDP))[3389]
        assert (rdp.misses, rdp.checked_from) == (0, "203.0.113.251")
        await sky.night()
        assert await misses(sky) == {22: 0, 3389: 1}
        await sky.night()
        assert await misses(sky) == {22: 0}

    run_scans(scenario, monkeypatch, company())


def _times_out(net) -> None:
    net.hosts[RDP].timeout = ("top_ports", "must_not_miss")


def _loses_packets(net) -> None:
    net.send_errors = {"top_ports", "must_not_miss"}
    net.hosts[RDP].tcp.clear()


def _isnt_in_the_result(net) -> None:
    net.hosts[RDP].missing = True


@pytest.mark.parametrize(
    ("trouble", "result"),
    [(_times_out, "timed_out"), (_loses_packets, "no_result"), (_isnt_in_the_result, "no_result")],
)
def test_a_look_that_didnt_get_to_the_end_says_nothing_about_what_is_missing(monkeypatch, trouble, result):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        before = (await sky.asset(RDP)).port_states
        trouble(sky.net)
        for _ in range(3):
            scan = (await sky.night())[1]
        host = await sky.asset(RDP)
        assert (host.last_check_result, host.last_checked_at, host.port_states) == (result, scan.started_at, before)
        assert await misses(sky) == {22: 0, 3389: 0} and await sky.events() == []
        timed_out = [RDP] if result == "timed_out" else []
        assert (scan.summary["timed_out"], scan.summary["timed_out_total"]) == (timed_out, len(timed_out))

    run_scans(scenario, monkeypatch, company())


def test_a_pass_that_ran_out_of_time_says_nothing_about_its_own_ports(monkeypatch):
    async def scenario(sky):
        # 100 is on the list of common ports only, and the others on both.
        sky.net.hosts[RDP].tcp[100] = port("http")
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        sky.net.hosts[RDP].timeout = ("top_ports",)
        sky.net.hosts[RDP].tcp.clear()
        for _ in range(2):
            await sky.night()
        assert await misses(sky) == {100: 0}
        assert [event[:3] for event in await sky.events("service_gone", "asset_gone")] == [
            ("service_gone", RDP, 22),
            ("service_gone", RDP, 3389),
        ]

    run_scans(scenario, monkeypatch, company())


def test_a_firewall_that_answers_on_every_port_is_one_asset_without_ports(monkeypatch):
    async def scenario(sky):
        everything = {number: port() for number in range(1, 1001)}
        sky.net.host("192.0.2.12", everything)
        await sky.customer(*SEEDS)
        scan = (await sky.night())[1]
        found = await sky.asset("192.0.2.12")
        assert (found.last_check_result, await sky.ports("192.0.2.12")) == ("too_many_ports", {})
        assert found.port_states["top_ports"]["open"] == 992 and warnings_of(scan)["too_many_open_ports"] == 1
        assert found.discovery["steps"] == [{"step": "scan", "clue": "994 ports answered"}]
        # It stays the next nights, though no port of it is listed.
        for _ in range(3):
            await sky.night()
        assert (await sky.asset("192.0.2.12")).gone_at is None

        # A host whose ports are listed is followed when it begins to answer everywhere, and lists no more.
        sky.net.hosts[RDP].tcp.update({number: port() for number in range(1000, 1400)})
        for _ in range(2):
            await sky.night()
        host = await sky.asset(RDP)
        assert set(await sky.ports(RDP)) == {22, 3389}
        # Back to normal: what is missing counts again, and nothing is news.
        del sky.net.hosts["192.0.2.12"]
        for _ in range(2):
            await sky.night()
        assert host.gone_at is None and [event[:3] for event in await sky.events()] == [("asset_gone", "192.0.2.12", None)]

    run_scans(scenario, monkeypatch, company())


# --- IPv6 -----------------------------------------------------------------------------------------------


def test_ipv6_hosts_are_scanned_where_a_name_leads_or_a_range_declares_one(monkeypatch):
    async def scenario(sky):
        sky.net.name("six.example.com", "2001:db8::6", listed=["crtsh"])
        sky.net.host("2001:db8::6", {443: port("http")})
        sky.net.host("2001:db8:1::1", {22: ssh()})
        # A declared network is far too large to look through: only a single address in it is asked by itself.
        await sky.customer(*SEEDS, "2001:db8:1::/64", "2001:db8:1::1/128")
        scan = (await sky.night())[1]
        assert {"2001:db8::6/128", "2001:db8:1::1/128"} == {target for target in scan.request["targets"] if ":" in target}
        assets = await sky.assets()
        assert (assets["2001:db8::6"].scope_reason, assets["2001:db8:1::1"].scope_reason) == ("resolved", "declared_range")
        assert set(await sky.ports("2001:db8:1::1")) == {22}

        # The scan host loses its IPv6 route.
        for address in ("2001:db8::6", "2001:db8:1::1"):
            sky.net.hosts[address].no_route = True
        for _ in range(3):
            await sky.night()
        found = await sky.asset("2001:db8:1::1")
        assert (found.last_check_result, found.gone_at) == ("no_route", None) and await misses(sky, "2001:db8:1::1") == {22: 0}

    run_scans(scenario, monkeypatch, company())


# --- websites --------------------------------------------------------------------------------------------


def test_a_website_goes_after_two_nights_and_stays_when_only_the_probe_failed(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        name = "www.example.com"
        assert {number: service.name for number, service in (await sky.ports(name)).items()} == {80: "http", 443: "https"}
        # What isn't an answer isn't a closed port either.
        for number in (80, 443):
            sky.net.sites[(name, number)] = {"status": "error"}
        sky.net.tls[("198.51.100.20", 443, name)] = {"status": "handshake_failed"}
        for _ in range(3):
            await sky.night()
        assert await misses(sky, name) == {80: 0, 443: 0}

        sky.net.sites.clear()
        sky.net.tls.clear()
        await sky.night()
        assert await misses(sky, name) == {80: 1, 443: 1} and await sky.events() == []
        await sky.night()
        assert [event[:3] for event in await sky.events()] == [("service_gone", name, 80), ("service_gone", name, 443)]
        assert (await sky.asset(name)).gone_at is None  # it still resolves
        assert (await sky.ports("198.51.100.20"))[443].tls_cert_sha256 == CERT.sha256

    run_scans(scenario, monkeypatch, company())
