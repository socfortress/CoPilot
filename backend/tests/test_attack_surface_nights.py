"""Nights of a customer (#1468), from the scheduler's ticks to the inventory: what a run asks for, what it
stores, and what the journal calls news. The internet and the runner are ``attack_surface_runner.py``'s.
"""

from datetime import datetime
from datetime import timedelta

from tests.attack_surface_runner import SCANNER
from tests.attack_surface_runner import VERSION
from tests.attack_surface_runner import Cert
from tests.attack_surface_runner import Net
from tests.attack_surface_runner import https
from tests.attack_surface_runner import port
from tests.attack_surface_runner import ssh
from tests.attack_surface_scan_support import run_scans

CERT = Cert(("www.example.com", "example.com"))
VPN = Cert(("vpn.example.com",))


def company() -> Net:
    """A website on a hosted server, and two hosts in the company's own range."""
    net = Net()
    net.name("example.com", "198.51.100.20")
    net.name("www.example.com", "198.51.100.20", listed=["crtsh"])
    net.host("198.51.100.20", {443: https(CERT)})
    net.site("www.example.com", "198.51.100.20", CERT)
    net.host("192.0.2.10", {22: ssh(), 3389: port("ms-wbt-server")})
    net.host("192.0.2.11", {8443: https(VPN, product="FortiGate", version="")})
    return net


SEEDS = ("example.com", "192.0.2.0/28")


def kinds(jobs) -> list:
    return [(job.kind, job.status) for job in jobs]


# --- the first nights ------------------------------------------------------------------------------------


def test_the_first_night_is_a_sample_and_the_second_looks_at_the_rest(monkeypatch):
    async def scenario(sky):
        for last in range(1, 41):
            sky.net.host(f"192.0.2.{last}", {22: ssh()})
            sky.net.name(f"h{last:02}.example.com", f"192.0.2.{last}", listed=["crtsh"])
        await sky.customer("example.com", "192.0.2.0/24")
        first = await sky.night()
        assert kinds(first) == [("discover", "completed"), ("scan", "completed"), ("probe", "completed")]
        assert {(job.profile, job.trigger_type, job.run_id) for job in first} == {("sample", "schedule", first[0].run_id)}
        # A few hosts at a low rate, and a few names.
        scan, probe = sky.runner.bodies("scan")[0], sky.runner.bodies("probe")[0]
        assert (scan["profile"], scan["options"]["max_rate"], len(sky.runner.addresses_scanned())) == ("daily", 50, 32)
        assert len(probe["targets"]) == 32
        found = [asset for asset in (await sky.assets()).values() if asset.kind == "ip" and asset.last_check_result]
        assert len(found) == 32

        second = await sky.night()
        assert kinds(second) == kinds(first) and {job.profile for job in second} == {"daily"}
        assert len(sky.runner.addresses_scanned()) == 256
        assets = await sky.assets()
        assert {asset.last_check_result for asset in assets.values() if asset.kind == "ip"} == {"answered"}
        assert await sky.events() == []  # nobody had looked before

        # From here on, what is new is news.
        sky.net.host("192.0.2.50", {443: https(CERT)})
        third = await sky.night()
        assert (await sky.asset("192.0.2.50")).discovery == {
            "seed": {"kind": "range", "value": "192.0.2.0/24"},
            "steps": [{"step": "scan", "clue": "1 port answered"}],
        }
        assert await sky.events() == [
            ("asset_found", "192.0.2.50", None, {"scope": "in_scope", "reason": "declared_range"}),
            ("service_found", "192.0.2.50", 443, {"port": 443, "transport": "tcp", "name": "http", "product": "nginx"}),
        ]
        assert third[1].summary["changes"] == {"news": {"asset_found": 1, "service_found": 1}, "baseline": {}}

    run_scans(scenario, monkeypatch)


def test_a_night_stores_what_it_saw(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        discover, scan, names, probe = await sky.night()
        # One run, whose jobs follow one another, each kept with what it was sent and what came of it.
        assert [job.request["plan"]["stage"] for job in (discover, scan, names, probe)] == ["discover", "scan", "names", "probe"]
        assert discover.request["domains"] == ["example.com"]
        assert scan.request["targets"] == ["192.0.2.0/28", "198.51.100.20/32"]
        assert names.request["names"] == ["vpn.example.com"]  # a certificate named it
        assert (scan.runner_version, scan.nmap_version, scan.error_code) == (VERSION, "7.993", None)
        assert (scan.started_at, scan.finished_at) == (datetime(2026, 12, 21, 3, 10), datetime(2026, 12, 21, 3, 20))
        assert scan.summary["source"] == {"ipv4": SCANNER, "ipv6": None}
        assert [warning["code"] for job in (discover, scan, names, probe) for warning in job.summary["warnings"]] == []
        # The runner keeps nothing, and MinIO has every line.
        assert sky.runner.jobs == {}
        assert set(sky.minio.objects) == {("attack-surface", f"scans/{job.id}/result.ndjson") for job in (discover, scan, names, probe)}
        raw = sky.minio.objects[(scan.result_bucket, scan.result_object_key)]
        assert (scan.result_file_size, raw.count(b"\n")) == (len(raw), 1 + 1 + 16)

        assets = await sky.assets()
        assert {value: (asset.kind, asset.scope, asset.scope_reason, asset.confidence) for value, asset in assets.items()} == {
            "example.com": ("dns_domain", "in_scope", "declared_domain", 90),
            "www.example.com": ("dns_domain", "in_scope", "declared_domain", 90),
            "198.51.100.20": ("ip", "in_scope", "resolved", 80),
            "192.0.2.10": ("ip", "in_scope", "declared_range", 100),
            "192.0.2.11": ("ip", "in_scope", "declared_range", 100),
        }
        hosted, rdp = assets["198.51.100.20"], (await sky.ports("192.0.2.10"))[3389]
        assert hosted.network["names"] == ["example.com", "www.example.com"]
        assert (hosted.first_seen_at, hosted.last_checked_at) == (discover.started_at, scan.started_at)
        assert hosted.port_states["top_ports"] == {"open": 1, "filtered": 999, "at": "2026-12-21T03:10:00Z"}
        assert (rdp.state, rdp.name, rdp.checked_from, rdp.last_seen_at) == ("open", "ms-wbt-server", SCANNER, scan.started_at)
        https_port, site = (await sky.ports("198.51.100.20"))[443], (await sky.ports("www.example.com"))[443]
        assert https_port.tls_cert_sha256 == site.tls_cert_sha256 == CERT.sha256
        assert (https_port.product, https_port.http) == ("nginx", None)
        assert (site.http["title"], site.tls["version"]) == ("www.example.com", "tls13")
        assert set(await sky.findings()) == {("exposed_rdp", "192.0.2.10:3389")}
        assert await sky.events() == []

    run_scans(scenario, monkeypatch, company())


def test_a_quiet_night_changes_nothing_but_dates(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        before, last = await sky.inventory(), await sky.last_event()
        jobs = await sky.night()
        assert kinds(jobs) == [("discover", "completed"), ("scan", "completed"), ("probe", "completed")]
        assert await sky.last_event() == last
        assert await sky.inventory() == before
        seen = {asset.last_seen_at for asset in (await sky.assets()).values() if asset.scope == "in_scope"}
        assert min(seen) > sky.clock.now - timedelta(hours=1)

    run_scans(scenario, monkeypatch, company())


# --- ports -----------------------------------------------------------------------------------------------


def test_a_port_is_gone_after_two_misses_and_comes_back_as_the_same_row(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        rdp, host = (await sky.ports("192.0.2.10"))[3389], sky.net.hosts["192.0.2.10"]
        listening = host.tcp.pop(3389)
        await sky.night()
        once = (await sky.ports("192.0.2.10"))[3389]
        assert (once.state, once.misses, once.last_seen_at) == ("open", 1, rdp.last_seen_at)
        assert await sky.events() == [] and set(await sky.findings()) == {("exposed_rdp", "192.0.2.10:3389")}

        jobs = await sky.night()
        gone = (await sky.ports("192.0.2.10"))[3389]
        assert (gone.state, gone.gone_at) == ("gone", jobs[1].started_at)
        assert await sky.events() == [
            ("service_gone", "192.0.2.10", 3389, {"port": 3389, "transport": "tcp", "last_seen_at": f"{rdp.last_seen_at.isoformat()}Z"}),
            ("finding_resolved", "192.0.2.10", 3389, {"rule": "exposed_rdp", "severity": "high"}),
        ]
        assert await sky.findings() == {} and (await sky.asset("192.0.2.10")).gone_at is None

        last = await sky.last_event()
        host.tcp[3389] = listening
        await sky.night()
        back = (await sky.ports("192.0.2.10"))[3389]
        assert (back.id, back.state, back.misses, back.gone_at, back.first_seen_at) == (rdp.id, "open", 0, None, rdp.first_seen_at)
        returned = {"port": 3389, "transport": "tcp", "returned": True, "gone_at": f"{gone.gone_at.isoformat()}Z"}
        assert (await sky.events(since=last))[0] == ("service_found", "192.0.2.10", 3389, returned)
        opened = (await sky.findings())[("exposed_rdp", "192.0.2.10:3389")]
        assert (opened.first_seen_at, opened.opened_at) == (rdp.first_seen_at, back.last_seen_at)

    run_scans(scenario, monkeypatch, company())


def test_a_host_goes_with_its_last_port_and_a_hosted_one_with_its_last_name(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        # In the company's range nothing but an open port says that a host is there.
        del sky.net.hosts["192.0.2.11"]
        del sky.net.hosts["198.51.100.20"]
        for _ in range(2):
            await sky.night()
        assets = await sky.assets()
        assert assets["192.0.2.11"].gone_at is not None and assets["198.51.100.20"].gone_at is None
        assert (await sky.ports("198.51.100.20"))[443].state == "gone"
        assert assets["198.51.100.20"].last_check_result == "no_answer"

        # The names move to another server.
        last = await sky.last_event()
        for name in ("example.com", "www.example.com"):
            sky.net.name(name, "198.51.100.21")
        sky.net.host("198.51.100.21", {443: https(CERT)})
        await sky.night()
        moved = await sky.asset("198.51.100.21")
        assert moved.discovery["steps"] == [{"step": "dns", "clue": "example.com resolves to it"}]
        assert [event[:3] for event in await sky.events(since=last)] == [
            ("asset_found", "198.51.100.21", None),
            ("service_found", "198.51.100.21", 443),
        ]
        await sky.night()
        old = await sky.asset("198.51.100.20")
        assert old.gone_at is not None and ("asset_gone", "198.51.100.20", None, {"services": 0}) in await sky.events(since=last)
        scanned = sky.runner.bodies("scan")[-1]["targets"]
        assert "198.51.100.21/32" in scanned and "198.51.100.20/32" not in scanned

    run_scans(scenario, monkeypatch, company())


def test_what_changed_behind_a_port_is_news_and_what_nmap_missed_is_not(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        newer = Cert(CERT.names, expires=datetime(2028, 1, 1), serial=2)
        sky.net.hosts["192.0.2.10"].tcp[22] = ssh("9.9p2")
        sky.net.host("198.51.100.20", {443: https(newer)})
        sky.net.site("www.example.com", "198.51.100.20", newer)
        await sky.night()
        renewed = {"before": {"tls_cert_sha256": CERT.sha256}, "after": {"tls_cert_sha256": newer.sha256}}
        assert await sky.events() == [
            ("service_changed", "192.0.2.10", 22, {"before": {"version": "9.2p1"}, "after": {"version": "9.9p2"}}),
            ("service_changed", "198.51.100.20", 443, renewed),
            ("service_changed", "www.example.com", 443, renewed),
        ]
        last = await sky.last_event()
        # Nmap doesn't recognise it tonight, and reads no certificate.
        sky.net.hosts["192.0.2.10"].tcp[22] = port()
        sky.net.host("198.51.100.20", {443: https(newer)}, timeout=("tls",))
        await sky.night()
        assert await sky.events(since=last) == []
        known, web = (await sky.ports("192.0.2.10"))[22], (await sky.ports("198.51.100.20"))[443]
        assert (known.product, known.version, web.tls_cert_sha256) == ("OpenSSH", "9.9p2", newer.sha256)
        assert known.identified_at < known.last_seen_at

    run_scans(scenario, monkeypatch, company())


# --- names -----------------------------------------------------------------------------------------------


def test_a_certificates_names_are_looked_up_the_same_night_or_listed_for_an_admin(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        shared = Cert(("portal.example.com", "portal.example.org", "*.apps.example.net"), addresses=("203.0.113.77",))
        sky.net.name("portal.example.com", "198.51.100.33")
        sky.net.host("192.0.2.12", {443: https(shared)})
        sky.net.host("198.51.100.33", {22: ssh()})
        sky.net.host("203.0.113.77", {22: ssh()})
        jobs = await sky.night()
        # Found by the scan, looked up by the run's second discovery.
        assert jobs[2].request["names"] == ["portal.example.com"]
        assets = await sky.assets()
        step = {"step": "certificate", "clue": "named in the certificate on 192.0.2.12:443", "sha256": shared.sha256}
        way = {"seed": {"kind": "range", "value": "192.0.2.0/28"}, "steps": [{"step": "scan", "clue": "1 port answered"}, step]}
        assert assets["portal.example.com"].discovery == way
        assert assets["198.51.100.33"].discovery["steps"][2:] == [{"step": "dns", "clue": "portal.example.com resolves to it"}]
        listed = {value: (asset.kind, asset.scope_reason) for value, asset in assets.items() if asset.scope == "candidate"}
        assert listed == {
            "portal.example.org": ("dns_domain", "undeclared_domain"),
            "apps.example.net": ("dns_domain", "undeclared_domain"),
            "203.0.113.77": ("ip", "outside_ranges"),
        }
        assert assets["portal.example.org"].discovery == way

        # A candidate is never asked anything.
        await sky.night()
        assert "198.51.100.33" in sky.runner.addresses_scanned() and "203.0.113.77" not in sky.runner.addresses_scanned()
        asked = {name for body in sky.runner.bodies("discover") for name in body.get("names", [])}
        assert "portal.example.com" in asked and not asked & {"portal.example.org", "apps.example.net"}

    run_scans(scenario, monkeypatch, company())


def test_a_name_is_gone_after_two_nights_without_an_answer(monkeypatch):
    async def scenario(sky):
        sky.net.name("old.example.com", "198.51.100.40", listed=["crtsh"])
        sky.net.host("198.51.100.40", {22: ssh()})
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        del sky.net.names["old.example.com"]
        await sky.night()
        name, address = await sky.asset("old.example.com"), await sky.asset("198.51.100.40")
        assert (name.gone_at, name.misses, name.last_check_result) == (None, 1, "no_address")
        assert (address.gone_at, address.misses) == (None, 1)
        # Nothing in scope leads to the server now, so it isn't scanned.
        assert "198.51.100.40/32" not in sky.runner.bodies("scan")[-1]["targets"]
        await sky.night()
        assert {event[:3] for event in await sky.events()} == {
            ("asset_gone", "old.example.com", None),
            ("asset_gone", "198.51.100.40", None),
        }
        # It is still in the certificate logs, and doesn't come back for that.
        jobs = await sky.night()
        assert (await sky.asset("old.example.com")).gone_at is not None and kinds(jobs)[0] == ("discover", "completed")

    run_scans(scenario, monkeypatch, company())


def test_nothing_on_somebody_elses_platform_is_scanned(monkeypatch):
    async def scenario(sky):
        sky.net.name("shop.example.com", "203.0.113.40", listed=["crtsh"])
        sky.net.edges["203.0.113.40"] = {"cdn": "cloudflare"}
        sky.net.site("shop.example.com", "203.0.113.40", CERT)
        sky.net.name("mail.example.com", "203.0.113.50", cname=["example-com.mail.protection.outlook.com"], listed=["crtsh"])
        sky.net.name("app.example.com", "203.0.113.60", listed=["crtsh"])
        sky.net.edges["203.0.113.60"] = {"cloud": "aws"}
        sky.net.host("203.0.113.60", {443: https(CERT)})
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        assets = await sky.assets()
        assert {
            name: (assets[f"{name}.example.com"].edge, assets[f"{name}.example.com"].edge_provider) for name in ("shop", "mail", "app")
        } == {
            "shop": ("cdn", "cloudflare"),
            "mail": ("saas", "microsoft"),
            "app": ("cloud", "aws"),
        }
        # A cloud's address is the customer's while its name leads there. The others aren't assets.
        assert "203.0.113.60" in assets and not {"203.0.113.40", "203.0.113.50"} & set(assets)
        assert not {"203.0.113.40", "203.0.113.50"} & sky.runner.addresses_scanned()
        # The website is looked at by its name.
        assert (await sky.ports("shop.example.com"))[443].state == "open"

    run_scans(scenario, monkeypatch, company())


def test_a_website_whose_name_leads_elsewhere_at_every_lookup_is_found_and_stays(monkeypatch):
    """As S3's do: by the time the probe asks, the name leads to none of the addresses the discovery saw."""

    async def scenario(sky):
        sky.net.site("files.example.com", "203.0.113.99", CERT, anywhere=True, title="Files")
        await sky.customer(*SEEDS)
        for night in range(4):
            seen = f"198.51.100.{100 + night}"
            sky.net.name("files.example.com", seen, cname=["files.example-hosting.net"], listed=["crtsh"])
            sky.net.edges[seen] = {"cdn": "cloudfront"}
            jobs = await sky.night()
            assert kinds(jobs)[-1] == ("probe", "completed")
            web = await sky.ports("files.example.com")
            assert {number: (service.state, service.misses) for number, service in web.items()} == {80: ("open", 0), 443: ("open", 0)}
            assert web[443].last_seen_at == jobs[-1].started_at
        assert web[443].http["title"] == "Files"
        assert await sky.events("service_found", "service_gone", "service_changed") == []

    run_scans(scenario, monkeypatch, company())
