"""How a customer's names come and go (#1468): behind a wildcard record, in reverse DNS, on certificates, and
when a name leads nowhere or somewhere else. On the harness of ``attack_surface_scan_support.py``.
"""

from datetime import timedelta

from app.attack_surface.services import clues
from app.attack_surface.services import ingestion
from tests.attack_surface_runner import Cert
from tests.attack_surface_runner import answer
from tests.attack_surface_runner import https
from tests.attack_surface_runner import ssh
from tests.attack_surface_scan_support import run_scans
from tests.test_attack_surface_nights import SEEDS
from tests.test_attack_surface_nights import company
from tests.test_attack_surface_silence import warnings_of

RDP = "192.0.2.10"


def asked_by_name(jobs) -> set:
    """The names a night's discoveries were given, beside what they searched for."""
    return {name for job in jobs if job.kind == "discover" for name in job.request.get("names", [])}


# --- wildcards --------------------------------------------------------------------------------------------


def test_only_a_few_names_are_kept_that_nothing_but_a_wildcard_answers_for(monkeypatch):
    async def scenario(sky):
        sky.net.wildcards["apps.example.com"] = answer("198.51.100.20")
        for number in range(1, 9):
            sky.net.listed[f"a{number}.apps.example.com"] = ["crtsh"]
        # One with a record of its own is somebody's, wildcard or not.
        sky.net.name("real.apps.example.com", "198.51.100.41", listed=["crtsh"])
        await sky.customer(*SEEDS)
        first = await sky.night()
        kept = {f"a{number}.apps.example.com" for number in range(1, 6)}
        under = {name for name in await sky.assets() if name.endswith(".apps.example.com")}
        assert under == {*kept, "real.apps.example.com"} and warnings_of(first[0]) == {"wildcard_names_left_out": 3}
        assert (await sky.asset("a1.apps.example.com")).network["wildcard"] is True

        # The same five stay, whatever else is listed.
        sky.net.listed["a0.apps.example.com"] = ["crtsh"]
        for _ in range(2):
            jobs = await sky.night()
        assert {name for name in await sky.assets() if name.endswith(".apps.example.com")} == under
        assert warnings_of(jobs[0]) == {"wildcard_names_left_out": 4} and await sky.events() == []

    run_scans(scenario, monkeypatch, company())


def test_a_name_someone_or_a_certificate_gave_counts_behind_a_wildcard_too(monkeypatch):
    async def scenario(sky):
        sky.net.wildcards["apps.example.com"] = answer("198.51.100.20")
        for number in range(1, 8):
            sky.net.listed[f"a{number}.apps.example.com"] = ["crtsh"]
        sky.net.host("192.0.2.12", {443: https(Cert(("on-a-certificate.apps.example.com",)))})
        await sky.customer(*SEEDS)
        await sky.world.ok("POST", "/ACME/seeds", {"kind": "host", "value": "declared.apps.example.com"})
        for _ in range(2):
            await sky.night()
        assert {"on-a-certificate.apps.example.com", "declared.apps.example.com"} <= set(await sky.assets())

    run_scans(scenario, monkeypatch, company())


# --- reverse DNS ------------------------------------------------------------------------------------------


def test_reverse_dns_gives_names_in_scope_and_is_noted_with_the_address(monkeypatch):
    async def scenario(sky):
        sky.net.ptr[RDP] = ["rdp.example.com", "host-10.isp.example.net"]
        sky.net.name("rdp.example.com", RDP)
        await sky.customer(*SEEDS)
        jobs = await sky.night()
        # Looked up by the same night's second discovery. The provider's name isn't the customer's, nor listed.
        assert "rdp.example.com" in jobs[2].request["names"] and "host-10.isp.example.net" not in await sky.assets()
        found = await sky.asset("rdp.example.com")
        assert found.discovery == {
            "seed": {"kind": "range", "value": "192.0.2.0/28"},
            "steps": [
                {"step": "scan", "clue": "2 ports answered"},
                {"step": "reverse_dns", "clue": f"reverse DNS names it for {RDP}"},
            ],
        }
        await sky.night()
        host = await sky.asset(RDP)
        assert (host.network["names"], host.network["ptr"]) == (["rdp.example.com"], ["rdp.example.com", "host-10.isp.example.net"])

        # Another record, and none: kept up to date, and no news.
        for names in (["old.isp.example.net"], []):
            sky.net.ptr[RDP] = names
            await sky.night()
            assert (await sky.asset(RDP)).network["ptr"] == names
        assert await sky.events() == []

    run_scans(scenario, monkeypatch, company())


# --- certificates -----------------------------------------------------------------------------------------


def test_a_candidate_stays_as_long_as_something_names_it(monkeypatch):
    async def scenario(sky):
        sky.net.host("192.0.2.12", {443: https(Cert(("portal.example.org",)))})
        await sky.customer(*SEEDS)
        await sky.night()
        first = await sky.asset("portal.example.org")
        jobs = await sky.night()
        again = await sky.asset("portal.example.org")
        assert (again.first_seen_at, again.last_seen_at) == (first.first_seen_at, jobs[1].started_at)
        # Nothing looks a candidate up, so nothing can miss it: it goes with the retention, or when an admin decides.
        del sky.net.hosts["192.0.2.12"]
        for _ in range(3):
            await sky.night()
        left = await sky.asset("portal.example.org")
        assert (left.scope, left.gone_at, left.misses, left.last_seen_at) == ("candidate", None, 0, again.last_seen_at)

        # Dismissed, it isn't touched when it's named again.
        await sky.world.ok("POST", f"/ACME/assets/{left.id}/dismiss", {"reason": "a supplier's", "expected_version": left.version})
        sky.net.host("192.0.2.12", {443: https(Cert(("portal.example.org",)))})
        await sky.night()
        dismissed = await sky.asset("portal.example.org")
        assert (dismissed.scope, dismissed.last_seen_at) == ("dismissed", again.last_seen_at)

    run_scans(scenario, monkeypatch, company())


def test_a_shared_certificate_lists_nobody_and_long_lists_go_on_the_next_night(monkeypatch):
    monkeypatch.setattr(clues, "MAX_FOREIGN", 3)
    monkeypatch.setattr(clues, "MAX_CANDIDATES", 2)
    monkeypatch.setattr(ingestion, "MAX_NAMES_FOUND", 2)

    async def scenario(sky):
        shared = Cert((*(f"customer{number}.example.net" for number in range(4)), "a.example.com", "b.example.com", "c.example.com"))
        theirs = Cert(("one.example.org", "two.example.org", "three.example.org"))
        for name in ("a", "b", "c"):
            sky.net.name(f"{name}.example.com", "198.51.100.20")
        # The one that lists strangers belongs to a hosting provider, say. What is in scope counts all the same.
        sky.net.host("192.0.2.12", {443: https(shared)})
        sky.net.host("192.0.2.13", {443: https(theirs)})
        await sky.customer(*SEEDS)
        scan = (await sky.night())[1]
        assert warnings_of(scan) == {"candidates_left_out": 1, "names_left_out": 2}  # vpn.example.com is one more
        candidates = {name for name, asset in (await sky.assets()).items() if asset.scope == "candidate"}
        assert len(candidates) == 2 and candidates < set(theirs.names)
        for _ in range(3):
            await sky.night()
        assets = await sky.assets()
        assert {name for name, asset in assets.items() if asset.scope == "candidate"} == set(theirs.names)
        assert {"a.example.com", "b.example.com", "c.example.com"} <= set(assets)

    run_scans(scenario, monkeypatch, company())


def test_what_is_excluded_is_neither_asked_about_nor_listed(monkeypatch):
    async def scenario(sky):
        named = Cert(("secret.example.com", "secret.example.org"), addresses=("203.0.113.77",))
        sky.net.host("192.0.2.12", {443: https(named)})
        sky.net.name("secret.example.com", "198.51.100.33")
        await sky.customer(*SEEDS)
        for target in ("secret.example.com", "secret.example.org"):
            await sky.world.ok("POST", "/ACME/exclusions", {"kind": "name", "target": target, "reason": "not ours to look at"})
        await sky.world.ok("POST", "/ACME/exclusions", {"kind": "range", "target": "203.0.113.0/24", "reason": "not ours to look at"})
        for _ in range(3):
            jobs = await sky.night()
            assert not asked_by_name(jobs) & {"secret.example.com", "secret.example.org"}
        assert not {"secret.example.com", "secret.example.org", "203.0.113.77", "198.51.100.33"} & set(await sky.assets())

    run_scans(scenario, monkeypatch, company())


def test_a_name_that_never_resolves_is_asked_about_for_a_week_after_its_certificate_is_gone(monkeypatch):
    async def scenario(sky):
        sky.net.host("192.0.2.12", {443: https(Cert(("staging.example.com",)))})
        await sky.customer(*SEEDS)
        for _ in range(3):
            assert "staging.example.com" in asked_by_name(await sky.night())
        assert "staging.example.com" not in await sky.assets()
        # The certificate is gone. Perhaps the name still comes to life.
        del sky.net.hosts["192.0.2.12"]
        asked = ["staging.example.com" in asked_by_name(await sky.night()) for _ in range(10)]
        assert asked == [True] * 8 + [False] * 2

    run_scans(scenario, monkeypatch, company())


# --- where a name leads -----------------------------------------------------------------------------------


def test_a_host_in_a_declared_range_stays_when_its_names_move_away(monkeypatch):
    async def scenario(sky):
        sky.net.name("rdp.example.com", RDP, listed=["crtsh"])
        # Nothing answers here: only the name says that something is there.
        sky.net.name("quiet.example.com", "192.0.2.14", listed=["crtsh"])
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        assert (await sky.asset(RDP)).network["names"] == ["rdp.example.com"]
        assert (await sky.asset("192.0.2.14")).gone_at is None
        for name in ("rdp.example.com", "quiet.example.com"):
            sky.net.name(name, "198.51.100.20", listed=["crtsh"])
        for _ in range(2):
            await sky.night()
        host = await sky.asset(RDP)
        assert (host.gone_at, host.misses, host.network["names"]) == (None, 0, [])
        assert [event[:3] for event in await sky.events()] == [("asset_gone", "192.0.2.14", None)]
        assert {"rdp.example.com", "quiet.example.com"} <= set((await sky.asset("198.51.100.20")).network["names"])

    run_scans(scenario, monkeypatch, company())


def test_a_name_that_leads_nowhere_or_inside_is_kept_and_nothing_is_asked(monkeypatch):
    async def scenario(sky):
        # A service that was given up while its DNS record stayed: whoever takes it over answers for this name.
        sky.net.name("old-shop.example.com", cname=["old-shop.azurewebsites.net"], listed=["crtsh"])
        sky.net.name("intranet.example.com", "10.0.0.5", listed=["crtsh"])
        await sky.customer(*SEEDS)
        for _ in range(4):
            jobs = await sky.night()
        left, inside = await sky.asset("old-shop.example.com"), await sky.asset("intranet.example.com")
        assert (left.last_check_result, left.gone_at, left.misses, left.network["cname"]) == (
            "no_address",
            None,
            0,
            ["old-shop.azurewebsites.net"],
        )
        assert (inside.last_check_result, inside.gone_at, inside.network["a"]) == ("resolved", None, ["10.0.0.5"])
        assert "10.0.0.5" not in await sky.assets() and "10.0.0.5" not in sky.runner.addresses_scanned()
        probed = {target["name"] for target in jobs[-1].request["targets"]}
        assert jobs[-1].kind == "probe" and not probed & {"old-shop.example.com", "intranet.example.com"}
        assert await sky.events() == []

    run_scans(scenario, monkeypatch, company())


def test_an_address_no_name_leads_to_any_more_isnt_scanned_and_goes_two_nights_later(monkeypatch):
    async def scenario(sky):
        sky.net.name("old.example.com", "198.51.100.40", listed=["crtsh"])
        sky.net.host("198.51.100.40", {22: ssh()})
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        before = len(sky.runner.bodies("scan"))
        sky.net.name("old.example.com", "198.51.100.41", listed=["crtsh"])
        for _ in range(2):
            await sky.night()
        # The next tenant of that address is somebody else.
        assert not any("198.51.100.40/32" in body["targets"] for body in sky.runner.bodies("scan")[before:])
        gone = await sky.asset("198.51.100.40")
        assert gone.gone_at is not None and (await sky.ports("198.51.100.40"))[22].state == "gone"
        assert gone.gone_at - gone.last_seen_at >= timedelta(hours=36)

    run_scans(scenario, monkeypatch, company())
