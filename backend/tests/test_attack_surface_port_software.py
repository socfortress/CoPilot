"""The software that answers on matched agents' ports, and what Wazuh lists as vulnerable in it (#1468): what the job
stores (``attack_surface/services/port_software.py``), on a real in-memory database.

Pinned here:
- only an agent that counts has software, on the ports that are open, and one web server is stored once however many
  websites it has;
- why software isn't known is stored too, and so is that Wazuh lists nothing at all of an agent;
- an agent is brought up to date as a whole: Wazuh is read before anything is locked, what can't be read changes
  nothing, and what changed meanwhile is looked at again;
- one agent never holds up the rest;
- only what changes is written.

How a port leads to its software is in ``test_attack_surface_software_rules.py``, and what is read for it in
``test_attack_surface_software_facts.py``. MySQL's locks and sizes: ``e2e/attack_surface_agents_mysql_e2e.py``.
"""

from datetime import datetime

import pytest
from sqlalchemy import delete
from sqlalchemy import update
from sqlalchemy.exc import DataError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.exc import OperationalError

from app.attack_surface.models.attack_surface import AttackSurfaceAgentMatch
from app.attack_surface.models.attack_surface import AttackSurfaceAgentSoftware
from app.attack_surface.models.attack_surface import AttackSurfaceAgentVulnerability
from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceMatchSoftware
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.services import agent_matching
from app.attack_surface.services import port_software
from app.attack_surface.services.findings import batches
from app.db.universal_models import Agents
from app.schedulers.services import refresh_automatic_tags as job
from tests.attack_surface_agents_support import asset
from tests.attack_surface_agents_support import listening
from tests.attack_surface_agents_support import run_fleet
from tests.attack_surface_scan_support import DAY
from tests.attack_surface_scan_support import MINUTE
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import name
from tests.attack_surface_scan_support import service
from tests.attack_surface_scan_support import settings
from tests.inventory_support import PASSWORD
from tests.inventory_support import flaw
from tests.inventory_support import host

HERE, THERE = "192.0.2.10", "192.0.2.11"
SHOP = "shop.example.com"
TABLES = (AttackSurfaceAgentSoftware, AttackSurfaceMatchSoftware, AttackSurfaceAgentVulnerability)

OLD, NEW = "1.22.1-9+deb12u2", "1.22.1-9+deb12u3"
FLAWS = (
    flaw("CVE-2026-1001", "nginx", OLD, "Medium", 5.3, "A flaw in NGINX", fixed_in=NEW),
    flaw("CVE-2026-1002", "nginx-common", OLD, "Critical", 9.8, "Another flaw", fixed_in=NEW, detected="2026-12-02T08:00:00Z"),
    flaw("CVE-2026-1003", "openssh-server", "1:9.2p1", "-", None, ""),
    flaw("CVE-2026-1004", "libssl3", "3.0.11", "Critical", 9.9),
)


def web_server(version: str = OLD, flaws=FLAWS, **more) -> dict:
    """What Wazuh says of a Linux server with NGINX and OpenSSH."""
    packages = [("nginx", version), ("nginx-common", version), ("openssh-server", "1:9.2p1"), ("libssl3", "3.0.11")]
    return {
        "platform": "debian",
        "addresses": [HERE],
        "listening": listening(443),
        "packages": packages,
        "vulnerabilities": flaws,
        **more,
    }


async def web_shop(fleet, **more) -> None:
    """An address with two open ports, and a website that leads there. Its agent is the first."""
    await fleet.db.add(settings())
    here = await fleet.db.add(asset(HERE, network={"names": [SHOP], "names_total": 1}))
    there = await fleet.db.add(name(SHOP, HERE))
    await fleet.db.add(service(here, 443), service(here, 22), service(there, 443))
    await fleet.agent(1, "web-01", **web_server(**more))


async def stored(fleet) -> list:
    """Every row of this feature's three tables."""
    return [row for table in TABLES for row in await fleet.db.rows(table)]


# --- what is stored -------------------------------------------------------------------------------------


def test_each_port_gets_its_software_and_its_vulnerabilities(monkeypatch):
    async def scenario(fleet):
        await web_shop(fleet)
        fleet.scores = {"CVE-2026-1001": 0.42, "CVE-2026-1002": 0.031, "CVE-2026-1004": 0.97}
        await fleet.match()
        assert await fleet.find() == (3, 3, 1, 0)
        assert await fleet.answers(HERE) == {443: {1: {"NGINX": "name"}}, 22: {1: {"OpenSSH": "name"}}}
        assert await fleet.answers(SHOP) == {443: {1: {"NGINX": "name"}}}
        links = await fleet.link_rows(SHOP)
        assert [(link.evidence, link.problem) for link in links[443][1]] == [({"process": "nginx"}, None)]

        nginx, openssh = (await fleet.software(1))["NGINX"], (await fleet.software(1))["OpenSSH"]
        assert (nginx.customer_code, nginx.agent_row_id, nginx.checked_at) == ("ACME", 1, NOW)
        assert (nginx.version, nginx.severity, nginx.epss, nginx.problem) == (OLD, "critical", 0.42, None)
        assert nginx.packages == [{"name": "nginx", "version": OLD}, {"name": "nginx-common", "version": OLD}]
        assert (openssh.version, openssh.severity, openssh.epss, openssh.problem) == ("1:9.2p1", "unrated", None, None)

        flaws = await fleet.flaws(1)
        assert {name: sorted(found) for name, found in flaws.items()} == {
            "NGINX": ["CVE-2026-1001", "CVE-2026-1002"],
            "OpenSSH": ["CVE-2026-1003"],
        }
        first, second, unrated = flaws["NGINX"]["CVE-2026-1001"], flaws["NGINX"]["CVE-2026-1002"], flaws["OpenSSH"]["CVE-2026-1003"]
        assert (first.severity, first.cvss, first.package_name, first.package_version, first.fixed_in) == ("medium", 5.3, "nginx", OLD, NEW)
        assert (first.description, first.detected_at) == ("A flaw in NGINX", datetime(2026, 12, 1, 10))
        assert (second.package_name, second.detected_at) == ("nginx-common", datetime(2026, 12, 2, 8))
        assert (unrated.severity, unrated.cvss, unrated.fixed_in, unrated.description) == ("unrated", None, None, None)

    run_fleet(scenario, monkeypatch)


def test_a_part_of_windows_and_a_program_whose_arguments_hold_a_password(monkeypatch):
    async def scenario(fleet):
        await fleet.db.add(settings())
        here = await fleet.db.add(asset(HERE))
        await fleet.db.add(service(here, 443), service(here, 1433), service(here, 8443))
        server = r"C:\Program Files\Microsoft SQL Server\MSSQL16.SHOP\MSSQL\Binn\sqlservr.exe"
        await fleet.agent(
            1,
            "srv-01",
            addresses=[HERE],
            running=[("W3SVC", 1400, r"C:\Windows\system32\svchost.exe -k iissvcs"), ("MSSQL$SHOP", 6000, f'"{server}" -sSHOP {PASSWORD}')],
            listening=[("System", "::", 443), ("sqlservr.exe", "::", 1433, 6000), ("own.exe", "::", 8443)],
            packages=[("Microsoft SQL Server 2022 (64-bit)", "16.0.1000.6", r"C:\Program Files\Microsoft SQL Server")],
            vulnerabilities=[flaw("CVE-2026-2001", description="HTTP.sys Remote Code Execution Vulnerability", severity="High")],
        )
        await fleet.match()
        assert await fleet.find() == (3, 2, 1, 0)
        assert await fleet.answers(HERE) == {
            443: {1: {"IIS": "system", "HTTP.sys": "system"}},
            1433: {1: {"Microsoft SQL Server": "service"}},
            8443: {1: "no_package"},
        }
        links = await fleet.link_rows(HERE)
        assert [link.evidence for link in links[1433][1]] == [{"process": "sqlservr.exe", "service": "MSSQL$SHOP"}]
        assert [(link.software_id, link.method, link.evidence) for link in links[8443][1]] == [(None, None, {"process": "own.exe"})]
        kernel = (await fleet.software(1))["HTTP.sys"]
        # Its version is Windows'.
        assert (kernel.version, kernel.packages, kernel.severity, kernel.problem) == ("10.0.20348.2113", None, "high", None)
        assert (await fleet.software(1))["IIS"].severity is None
        assert not [row for row in await stored(fleet) if PASSWORD in repr(row) or "-sSHOP" in repr(row)]

    run_fleet(scenario, monkeypatch)


def test_a_port_whose_software_is_only_known_in_part(monkeypatch):
    """Windows answers for a program with a web page, and nothing says for which. HTTP.sys is there all the same."""

    async def scenario(fleet):
        await fleet.db.add(settings())
        here = await fleet.db.add(asset(HERE))
        await fleet.db.add(service(here, 8040))
        server = {"addresses": [HERE], "listening": [("System", "::", 8040)]}
        kernel = flaw("CVE-2026-2001", description="HTTP.sys Remote Code Execution Vulnerability", severity="High")
        await fleet.agent(1, "srv-01", **server, vulnerabilities=[kernel])
        await fleet.match()
        assert await fleet.find() == (1, 0, 1, 0)
        assert await fleet.answers(HERE) == {8040: {1: {"HTTP.sys": "system", None: "hands_over"}}}
        assert set((await fleet.flaws(1))["HTTP.sys"]) == {"CVE-2026-2001"}
        links = (await fleet.link_rows(HERE))[8040][1]
        assert [link.evidence for link in links if link.software_id is None] == [{"process": "System"}]
        with fleet.statements() as sent:
            assert await fleet.find() == (1, 0, 0, 0)
        assert writes(sent) == []

        # An older agent doesn't tell, and then it is IIS after all.
        fleet.hosts[1] = host("001", "srv-01", **server, reports_services=False)
        assert await fleet.find() == (1, 0, 1, 0)
        assert await fleet.answers(HERE) == {8040: {1: {"HTTP.sys": "system", None: "no_services"}}}
        assert len(await fleet.db.rows(AttackSurfaceMatchSoftware)) == 2
        await fleet.scan(8040, name="http", product="Microsoft IIS httpd", method="probed")
        assert await fleet.find() == (1, 1, 1, 0)
        assert await fleet.answers(HERE) == {8040: {1: {"IIS": "system", "HTTP.sys": "system"}}}
        assert len(await fleet.db.rows(AttackSurfaceMatchSoftware)) == 2

    run_fleet(scenario, monkeypatch)


def test_a_web_server_is_stored_once_for_all_its_websites(monkeypatch):
    async def scenario(fleet):
        await web_shop(fleet)
        for i in range(30):
            website = await fleet.db.add(name(f"shop{i}.example.com", HERE))
            await fleet.db.add(service(website, 443))
        await fleet.match()
        assert await fleet.find() == (33, 33, 1, 0)
        assert len(await fleet.db.rows(AttackSurfaceAgentSoftware)) == 2
        assert len(await fleet.db.rows(AttackSurfaceAgentVulnerability)) == 3
        assert await fleet.answers("shop29.example.com") == {443: {1: {"NGINX": "name"}}}

    run_fleet(scenario, monkeypatch)


def test_an_agent_that_wazuh_lists_nothing_of(monkeypatch):
    """It may not look for vulnerabilities at all: that is no good news."""

    async def scenario(fleet):
        await web_shop(fleet, flaws=())
        await fleet.agent(2, "web-02", **web_server(flaws=FLAWS[3:], addresses=[THERE]))
        there = await fleet.db.add(asset(THERE))
        await fleet.db.add(service(there, 443))
        await fleet.match()
        await fleet.find()
        nothing, clean = (await fleet.software(1))["NGINX"], (await fleet.software(2))["NGINX"]
        assert (nothing.severity, nothing.problem) == (None, "no_data")
        assert (clean.severity, clean.problem) == (None, None)

    run_fleet(scenario, monkeypatch)


def test_long_and_odd_texts(monkeypatch):
    async def scenario(fleet):
        long = "x" * 300
        words = "One\r\ntwo\t\u202ethree\u200b four\x00 " + "word " * 200
        odd = flaw("CVE-2026-3001", "nginx", "1" * 300, "High", 7.5, words, fixed_in="2" * 300)
        broken = flaw("CVE-2026-3002", "nginx", "1.0\udc80", description="\udc80 broken")
        await web_shop(fleet)
        packages = [("nginx", "1" * 300), (f"nginx-{long}", "1")]
        fleet.hosts[1] = host("001", "web-01", **web_server(flaws=[odd, broken], packages=packages))
        await fleet.match()
        await fleet.find()
        nginx = (await fleet.software(1))["NGINX"]
        assert (nginx.version, nginx.packages) == ("1" * 255, [{"name": "nginx", "version": "1" * 255}])
        row = (await fleet.flaws(1))["NGINX"]["CVE-2026-3001"]
        assert (row.package_version, row.fixed_in) == ("1" * 255, "2" * 255)
        assert row.description.startswith("One two three four word word") and row.description.endswith("word…")
        assert len(row.description) <= 500
        # Half of a character is in no database.
        row = (await fleet.flaws(1))["NGINX"]["CVE-2026-3002"]
        assert (row.package_version, row.description) == ("1.0?", "broken")

    run_fleet(scenario, monkeypatch)


def test_a_description_becomes_one_line_of_plain_text():
    assert port_software.shortened("  a\n\n b\u2028c\u202e \x07d ") == "a b c d"
    assert port_software.shortened("\udc80broken") == "broken"
    assert port_software.shortened("") == ""
    assert port_software.shortened("x" * 500) == "x" * 500
    assert port_software.shortened("x" * 501) == "x" * 499 + "…"


# --- who has software here --------------------------------------------------------------------------------


def test_a_suggested_agent_has_none_until_someone_confirms_it(monkeypatch):
    async def scenario(fleet):
        await web_shop(fleet)
        # It doesn't have the address, and nothing but Velociraptor says that it is there.
        fleet.hosts[1] = host("001", "web-01", **web_server(addresses=[]))
        await fleet.db.run(update(Agents).values(velociraptor_id="C.0123456789abcdef", velociraptor_org="root"))
        fleet.clients = {"root": [("C.0123456789abcdef", f"{HERE}:50123")]}
        await fleet.match()
        assert {state for rows in (await fleet.matches(HERE)).values() for state, _ in rows.values()} == {"suggested"}
        assert await fleet.find() == (0, 0, 0, 0)
        assert await stored(fleet) == []

        await fleet.say(HERE, 1)
        await fleet.match()
        assert await fleet.find() == (3, 3, 1, 0)
        assert set(await fleet.software(1)) == {"NGINX", "OpenSSH"}

    run_fleet(scenario, monkeypatch)


def test_a_port_that_closes_and_the_last_one(monkeypatch):
    async def scenario(fleet):
        await web_shop(fleet)
        await fleet.run_job()
        await fleet.close(22, HERE)
        await fleet.run_job()
        assert set(await fleet.software(1)) == {"NGINX"}
        assert await fleet.answers(HERE) == {443: {1: {"NGINX": "name"}}}
        assert len(await fleet.db.rows(AttackSurfaceAgentVulnerability)) == 2

        await fleet.close(443, HERE)
        await fleet.close(443, SHOP)
        await fleet.match()
        # The agent has software and no port any more.
        assert await fleet.find() == (0, 0, 1, 0)
        assert await stored(fleet) == []

    run_fleet(scenario, monkeypatch)


@pytest.mark.parametrize("change", ["closed", "dismissed", "gone", "given to another customer"])
def test_ports_that_don_t_count_any_more(monkeypatch, change):
    """Their agents are matched again first. When that fails, what is stored of them goes all the same."""

    async def scenario(fleet):
        await web_shop(fleet)
        await fleet.run_job()
        changes = {
            "closed": update(AttackSurfaceService).values(state="gone", gone_at=NOW),
            "dismissed": update(AttackSurfaceAsset).values(scope="dismissed"),
            "gone": update(AttackSurfaceAsset).values(gone_at=NOW),
            "given to another customer": update(Agents).values(customer_code="GLOBEX"),
        }
        await fleet.db.run(changes[change])
        assert await fleet.find() == (0, 0, 1, 0)
        assert await stored(fleet) == []

    run_fleet(scenario, monkeypatch)


def test_an_agent_that_is_deleted_or_given_to_another_customer(monkeypatch):
    async def scenario(fleet):
        await web_shop(fleet)
        await fleet.run_job()
        await fleet.db.run(update(Agents).values(customer_code="GLOBEX"))
        await fleet.db.add(settings("GLOBEX"))
        there = await fleet.db.add(asset(HERE, code="GLOBEX"))
        await fleet.db.add(service(there, 443, code="GLOBEX"))
        await fleet.run_job()
        assert await fleet.answers(HERE) == {}
        assert await fleet.answers(HERE, "GLOBEX") == {443: {1: {"NGINX": "name"}}}
        assert {row.customer_code for row in await fleet.db.rows(AttackSurfaceAgentSoftware)} == {"GLOBEX"}

        await fleet.db.run(delete(Agents.__table__))
        assert await stored(fleet) == []

    run_fleet(scenario, monkeypatch)


def test_agents_that_share_their_id_and_name(monkeypatch):
    """A document of Wazuh's could be about either."""

    async def scenario(fleet):
        await web_shop(fleet)
        await fleet.run_job()
        assert set(await fleet.software(1)) == {"NGINX", "OpenSSH"}
        await fleet.agent(2, "web-01", "GLOBEX", columns={"agent_id": "001"}, **web_server())
        assert await fleet.find() == (3, 0, 1, 0)
        assert await fleet.answers(HERE) == {443: {1: "ambiguous"}, 22: {1: "ambiguous"}}
        assert await fleet.software(1) == {}

    run_fleet(scenario, monkeypatch)


# --- what changes ---------------------------------------------------------------------------------------


def writes(sent: list) -> list:
    return [verb for verb in (statement.split()[0] for statement in sent) if verb in ("INSERT", "UPDATE", "DELETE")]


def test_a_second_run_writes_nothing(monkeypatch):
    async def scenario(fleet):
        await web_shop(fleet)
        fleet.scores = {"CVE-2026-1001": 0.42}
        await fleet.run_job()
        before = await stored(fleet)
        fleet.clock.now += 30 * MINUTE
        with fleet.statements() as sent:
            assert await fleet.find() == (3, 3, 0, 0)
        assert writes(sent) == [] and not [statement for statement in sent if "FOR UPDATE" in statement]

        # A score that changed, and once a day the date, are written without locking anything.
        fleet.scores = {"CVE-2026-1001": 0.44}
        with fleet.statements() as sent:
            assert await fleet.find() == (3, 3, 0, 0)
        assert writes(sent) == ["UPDATE"]
        nginx, openssh = (await fleet.software(1))["NGINX"], (await fleet.software(1))["OpenSSH"]
        assert (nginx.epss, nginx.checked_at, openssh.checked_at) == (0.44, fleet.clock.now, NOW)
        fleet.clock.now = NOW + DAY
        with fleet.statements() as sent:
            assert await fleet.find() == (3, 3, 0, 0)
        assert writes(sent) == ["UPDATE"]
        assert (await fleet.software(1))["OpenSSH"].checked_at == NOW + DAY

        # While CoPilot has no scores there is nothing to go by.
        fleet.scores = {}
        await fleet.find()
        assert (await fleet.software(1))["NGINX"].epss is None
        assert [row.id for row in await stored(fleet)] == [row.id for row in before]

    run_fleet(scenario, monkeypatch)


def test_an_update_takes_the_vulnerabilities_away(monkeypatch):
    async def scenario(fleet):
        await web_shop(fleet)
        await fleet.run_job()
        before, links = await fleet.software(1), await fleet.link_rows(HERE)
        openssh = (await fleet.flaws(1))["OpenSSH"]

        fleet.clock.now += DAY
        fleet.hosts[1] = host("001", "web-01", **web_server(NEW, flaws=FLAWS[2:]))
        assert await fleet.find() == (3, 3, 1, 0)
        after = await fleet.software(1)
        nginx = after["NGINX"]
        assert (nginx.id, nginx.version, nginx.severity, nginx.checked_at) == (before["NGINX"].id, NEW, None, fleet.clock.now)
        assert nginx.packages == [{"name": "nginx", "version": NEW}, {"name": "nginx-common", "version": NEW}]
        # The rest is as it was.
        assert await fleet.flaws(1) == {"NGINX": {}, "OpenSSH": openssh}
        assert await fleet.link_rows(HERE) == links

        fleet.hosts[1] = host("001", "web-01", **web_server(NEW, flaws=[*FLAWS[2:], flaw("CVE-2026-1005", "nginx", NEW, "Low", 3.1)]))
        await fleet.find()
        assert (await fleet.software(1))["NGINX"].severity == "low"
        assert set((await fleet.flaws(1))["NGINX"]) == {"CVE-2026-1005"}

    run_fleet(scenario, monkeypatch)


def test_only_what_is_different_is_written(monkeypatch):
    """One vulnerability is new, one is rated otherwise, and one is gone. The rest keep their rows."""

    async def scenario(fleet):
        await web_shop(fleet)
        await fleet.run_job()
        before, links = await fleet.flaws(1), await fleet.link_rows(HERE)
        rated = flaw("CVE-2026-1001", "nginx", OLD, "High", 7.5, "A flaw in NGINX", fixed_in=NEW)
        fleet.hosts[1] = host("001", "web-01", **web_server(flaws=[rated, flaw("CVE-2026-1006", "nginx", OLD), *FLAWS[2:]]))
        with fleet.statements() as sent:
            assert await fleet.find() == (3, 3, 1, 0)
        # What goes is deleted last.
        assert writes(sent) == ["UPDATE", "INSERT", "UPDATE", "DELETE"]
        after = await fleet.flaws(1)
        assert set(after["NGINX"]) == {"CVE-2026-1001", "CVE-2026-1006"}
        first = after["NGINX"]["CVE-2026-1001"]
        assert (first.id, first.severity, first.cvss) == (before["NGINX"]["CVE-2026-1001"].id, "high", 7.5)
        assert after["OpenSSH"] == before["OpenSSH"]
        assert await fleet.link_rows(HERE) == links

    run_fleet(scenario, monkeypatch)


def test_software_that_is_found_another_way(monkeypatch):
    async def scenario(fleet):
        await web_shop(fleet)
        await fleet.scan(443, name="http", product="nginx", method="probed")
        await fleet.run_job()
        [before] = (await fleet.link_rows(HERE))[443][1]
        fleet.hosts[1] = host("001", "web-01", **web_server(listening=listening(443, process="systemd")))
        with fleet.statements() as sent:
            assert await fleet.find() == (3, 3, 1, 0)
        assert writes(sent) == ["UPDATE"]
        [after] = (await fleet.link_rows(HERE))[443][1]
        assert (before.method, after.method) == ("name", "scan")
        assert (after.id, after.software_id, after.evidence) == (
            before.id,
            before.software_id,
            {"process": "systemd", "recognised": "nginx"},
        )

    run_fleet(scenario, monkeypatch)


def test_another_program_takes_a_port_over(monkeypatch):
    async def scenario(fleet):
        await web_shop(fleet)
        await fleet.run_job()
        apache = {"listening": listening(443, process="apache2"), "packages": [("apache2", "2.4.62"), ("openssh-server", "1:9.2p1")]}
        fleet.hosts[1] = host("001", "web-01", **web_server(**apache, flaws=FLAWS[2:]))
        await fleet.find()
        assert await fleet.answers(HERE) == {443: {1: {"Apache HTTP Server": "name"}}, 22: {1: {"OpenSSH": "name"}}}
        assert set(await fleet.software(1)) == {"Apache HTTP Server", "OpenSSH"}
        # What listens there now has no package, and then nothing does.
        fleet.hosts[1] = host("001", "web-01", **web_server(listening=listening(443, process="shopd")))
        await fleet.find()
        assert (await fleet.answers(HERE))[443] == {1: "no_package"}
        fleet.hosts[1] = host("001", "web-01", **web_server(listening=[]))
        await fleet.find()
        assert (await fleet.answers(HERE))[443] == {1: "not_listening"}
        assert set(await fleet.software(1)) == {"OpenSSH"}
        # And NGINX is back.
        fleet.hosts[1] = host("001", "web-01", **web_server())
        await fleet.find()
        assert (await fleet.answers(HERE))[443] == {1: {"NGINX": "name"}}
        assert len(await fleet.db.rows(AttackSurfaceMatchSoftware)) == 3

    run_fleet(scenario, monkeypatch)


def test_a_guess_by_the_port_s_number_isn_t_the_scan_s_word(monkeypatch):
    async def scenario(fleet):
        await fleet.db.add(settings())
        here = await fleet.db.add(asset(HERE))
        await fleet.db.add(service(here, 1433, name="ms-sql-s", method="table"))
        server = {"listening": listening(1433, process="systemd"), "packages": [("mssql-server", "16.0.4135.4-1")]}
        await fleet.agent(1, "web-01", **web_server(**server))
        await fleet.run_job()
        assert await fleet.answers(HERE) == {1433: {1: "hands_over"}}
        await fleet.scan(1433, product="Microsoft SQL Server 2022", method="probed")
        await fleet.run_job()
        assert await fleet.answers(HERE) == {1433: {1: {"Microsoft SQL Server": "scan"}}}

    run_fleet(scenario, monkeypatch)


# --- what goes wrong --------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["system", "ports", "packages", "vulnerabilities"])
def test_what_can_t_be_read_changes_nothing(monkeypatch, kind):
    async def scenario(fleet):
        await web_shop(fleet)
        await fleet.run_job()
        before = await stored(fleet)
        fleet.hosts[1] = host("001", "web-01", **web_server(NEW, flaws=()))
        fleet.problems = {"unreadable": kind}
        with pytest.raises(ConnectionError):
            await fleet.find()
        assert await stored(fleet) == before
        fleet.problems = {}
        assert await fleet.find() == (3, 3, 1, 0)

    run_fleet(scenario, monkeypatch)


def unreadable(monkeypatch, *names: str) -> list:
    """Wazuh can't be read about these agents. Returns the agents of each read that was tried."""
    read, tried = port_software.read_software, []

    async def _read(client, asked):
        tried.append(sorted(hostname for _, hostname in asked))
        if set(names) & set(tried[-1]):
            raise TimeoutError
        return await read(client, asked)

    monkeypatch.setattr(port_software, "read_software", _read)
    return tried


def test_some_that_can_t_be_read_don_t_hold_up_the_rest(monkeypatch):
    monkeypatch.setattr(port_software, "AGENTS", 2)

    async def scenario(fleet):
        await many(fleet, 7)
        tried = unreadable(monkeypatch, "web-1", "web-6")
        assert await fleet.find() == (14, 6, 3, 4)
        assert tried == [["web-1", "web-2"], ["web-3", "web-4"], ["web-5", "web-6"], ["web-7"]]
        assert [bool(await fleet.software(i)) for i in range(1, 8)] == [False, False, True, True, False, False, True]

    run_fleet(scenario, monkeypatch)


def test_a_wazuh_that_answers_now_and_then_isn_t_gone(monkeypatch):
    monkeypatch.setattr(port_software, "AGENTS", 1)

    async def scenario(fleet):
        await many(fleet, 6)
        unreadable(monkeypatch, "web-1", "web-3", "web-5")
        assert await fleet.find() == (12, 6, 3, 3)

    run_fleet(scenario, monkeypatch)


def test_when_wazuh_is_gone_a_run_gives_up(monkeypatch):
    monkeypatch.setattr(port_software, "AGENTS", 1)

    async def scenario(fleet):
        await many(fleet, 6)
        tried = unreadable(monkeypatch, "web-2", "web-3", "web-4")
        with pytest.raises(TimeoutError):
            await fleet.find()
        assert tried == [["web-1"], ["web-2"], ["web-3"], ["web-4"]]
        assert set(await fleet.software(1)) == {"NGINX", "OpenSSH"}
        # Someone who waits doesn't wait for another.
        tried.clear()
        with pytest.raises(TimeoutError):
            await fleet.find(2, 5, seconds=10)
        assert tried == [["web-2"]]

    run_fleet(scenario, monkeypatch)


def test_nothing_is_asked_without_a_matched_port(monkeypatch):
    async def scenario(fleet):
        await web_shop(fleet)
        fleet.problems = {"unreadable": "system"}
        with fleet.statements() as sent:
            assert await fleet.find() == (0, 0, 0, 0)
        assert writes(sent) == []

    run_fleet(scenario, monkeypatch)


async def many(fleet, count: int) -> None:
    """Agents with an address each. NGINX answers on the first port, and OpenSSH on the second."""
    await fleet.db.add(settings())
    for i in range(1, count + 1):
        address = f"192.0.2.{i}"
        here = await fleet.db.add(asset(address))
        await fleet.db.add(service(here, 443), service(here, 22))
        await fleet.agent(i, f"web-{i}", **web_server(addresses=[address]))
    await fleet.match()


def test_many_agents_are_done_in_parts(monkeypatch):
    monkeypatch.setattr(port_software, "AGENTS", 3)
    monkeypatch.setattr(port_software, "CHUNK", 2)

    async def scenario(fleet):
        await many(fleet, 7)
        assert await fleet.find() == (14, 14, 7, 0)
        for i in range(1, 8):
            assert await fleet.answers(f"192.0.2.{i}") == {443: {i: {"NGINX": "name"}}, 22: {i: {"OpenSSH": "name"}}}
        assert await fleet.find() == (14, 14, 0, 0)
        # Only these are looked at.
        fleet.hosts = {i: host(f"{i:03d}", f"web-{i}", **web_server(NEW, FLAWS[2:], addresses=[f"192.0.2.{i}"])) for i in range(1, 8)}
        assert await fleet.find(2, 5) == (4, 4, 2, 0)
        assert [(await fleet.software(i))["NGINX"].version for i in (1, 2, 5, 7)] == [OLD, NEW, NEW, OLD]

    run_fleet(scenario, monkeypatch)


def test_what_another_transaction_holds_waits_for_the_next_run(monkeypatch):
    monkeypatch.setattr(port_software, "CHUNK", 1)

    async def scenario(fleet):
        await many(fleet, 3)
        lock, held = port_software.lock_customer, [True]

        async def locked_once(session, settings_id):
            if held.pop() if held else False:
                raise OperationalError("SELECT", {}, Exception(1205, "Lock wait timeout exceeded"))
            await lock(session, settings_id)

        monkeypatch.setattr(port_software, "lock_customer", locked_once)
        assert await fleet.find() == (6, 6, 2, 1)
        assert await fleet.find() == (6, 6, 1, 0)

        # Anything else is a fault, and says so.
        async def broken(session, settings_id):
            raise OperationalError("SELECT", {}, Exception(2013, "Lost connection"))

        monkeypatch.setattr(port_software, "lock_customer", broken)
        fleet.hosts[1] = host("001", "web-1", **web_server(NEW, flaws=(), addresses=["192.0.2.1"]))
        with pytest.raises(OperationalError):
            await fleet.find()

    run_fleet(scenario, monkeypatch)


def test_what_the_database_doesn_t_take_holds_up_one_agent(monkeypatch):
    """MySQL says so of a character that a table's character set lacks. The agents that are stored with it aren't."""
    insert = port_software._insert

    async def _insert(session, model, rows):
        if any("no such character" in str(row) for row in rows):
            raise DataError("INSERT", rows, Exception(1366, "Incorrect string value"))
        await insert(session, model, rows)

    monkeypatch.setattr(port_software, "_insert", _insert)

    async def scenario(fleet):
        await many(fleet, 4)
        odd = [flaw("CVE-2026-3001", "nginx", OLD, description="no such character")]
        fleet.hosts[2] = host("002", "web-2", **web_server(flaws=odd, addresses=["192.0.2.2"]))
        for changed in (3, 0):
            assert await fleet.find() == (8, 8, changed, 1)
            assert [set(await fleet.software(i)) for i in (1, 2, 3, 4)] == [{"NGINX", "OpenSSH"}, set(), *[{"NGINX", "OpenSSH"}] * 2]
        fleet.hosts[2] = host("002", "web-2", **web_server(addresses=["192.0.2.2"]))
        assert await fleet.find() == (8, 8, 1, 0)

    run_fleet(scenario, monkeypatch)


def test_agents_are_locked_in_one_order_whoever_s_they_are(monkeypatch):
    """Someone who edits several customers' agents at once locks them in the order of their ids."""

    async def scenario(fleet):
        await fleet.db.add(settings(), settings("GLOBEX"))
        for i, code in enumerate(("GLOBEX", "ACME", "GLOBEX", "ACME"), 1):
            here = await fleet.db.add(asset(f"192.0.2.{i}", code=code))
            await fleet.db.add(service(here, 443, code=code))
            await fleet.agent(i, f"web-{i}", code, **web_server(addresses=[f"192.0.2.{i}"]))
        await fleet.match()
        lock, locked = port_software.lock_agents, []

        async def _lock(session, agents):
            locked.append(dict(agents))
            await lock(session, agents)

        monkeypatch.setattr(port_software, "lock_agents", _lock)
        assert await fleet.find() == (4, 4, 4, 0)
        assert locked == [{1: "GLOBEX", 2: "ACME", 3: "GLOBEX", 4: "ACME"}]
        # One without a port any more can be anyone's by now.
        await fleet.close(443, "192.0.2.3", "GLOBEX")
        await fleet.find()
        assert locked[1:] == [{3: None}]
        # More than one statement is about are locked in the same order.
        asked, locked_by_id = [], agent_matching.locked_by_id

        def _locked_by_id(query, model, ids, **more):
            asked.append(list(ids))
            return locked_by_id(query, model, ids, **more)

        monkeypatch.setattr(agent_matching, "locked_by_id", _locked_by_id)
        monkeypatch.setattr(agent_matching, "batches", lambda ids: batches(ids, 2))
        async with fleet.db.session() as session:
            await lock(session, {4: "ACME", 1: None, 3: None, 2: None})
        assert asked == [[1, 2], [3, 4]]

    run_fleet(scenario, monkeypatch)


def while_wazuh_is_read(monkeypatch, happens) -> None:
    """``happens()`` once, after the vulnerabilities were read and before anything is locked."""
    read, left = port_software.read_software, [True]

    async def _read(*arguments):
        found = await read(*arguments)
        if left:
            left.clear()
            await happens()
        return found

    monkeypatch.setattr(port_software, "read_software", _read)


@pytest.mark.parametrize("change", ["deleted", "given to another customer"])
def test_an_agent_that_goes_meanwhile(monkeypatch, change):
    """The rest of its chunk waits for the next run too."""

    async def scenario(fleet):
        await many(fleet, 2)

        async def goes():
            row = Agents.__table__.c.id == 1
            gone = delete(Agents.__table__) if change == "deleted" else update(Agents.__table__).values(customer_code="GLOBEX")
            await fleet.db.run(gone.where(row))

        while_wazuh_is_read(monkeypatch, goes)
        assert await fleet.find() == (4, 4, 0, 2)
        assert await stored(fleet) == []
        await fleet.match()
        assert await fleet.find() == (2, 2, 1, 0)
        assert (await fleet.answers("192.0.2.1"), set(await fleet.software(2))) == ({}, {"NGINX", "OpenSSH"})

    run_fleet(scenario, monkeypatch)


def test_a_port_that_closes_meanwhile(monkeypatch):
    async def scenario(fleet):
        await web_shop(fleet)
        await fleet.match()

        async def closes():
            await fleet.close(22, HERE)
            await fleet.match()

        while_wazuh_is_read(monkeypatch, closes)
        assert await fleet.find() == (3, 3, 1, 0)
        assert set(await fleet.software(1)) == {"NGINX"}
        assert await fleet.answers(HERE) == {443: {1: {"NGINX": "name"}}}
        assert await fleet.find() == (2, 2, 0, 0)

    run_fleet(scenario, monkeypatch)


def test_a_port_matched_meanwhile_is_left_to_who_matched_it(monkeypatch):
    """A second backend, or a person who named the agent. They look for its software too, and what this run read is older."""

    async def scenario(fleet):
        await web_shop(fleet)
        await fleet.run_job()

        async def matched():
            await fleet.db.add(service((await fleet.sky.asset(HERE)).id, 8443))
            fleet.hosts[1] = host("001", "web-01", **web_server(NEW, FLAWS[2:], listening=listening(443, 8443)))
            await fleet.run_job()

        while_wazuh_is_read(monkeypatch, matched)
        assert await fleet.find() == (3, 3, 0, 0)
        assert (await fleet.answers(HERE))[8443] == {1: {"NGINX": "name"}}
        assert (await fleet.software(1))["NGINX"].version == NEW
        assert await fleet.find() == (4, 4, 0, 0)

    run_fleet(scenario, monkeypatch)


def test_only_agents_that_are_locked_are_written(monkeypatch):
    """A second backend stores something newer of an agent this run has nothing to say about."""

    async def scenario(fleet):
        await many(fleet, 2)
        await fleet.find()
        fleet.hosts[1] = host("001", "web-1", **web_server(NEW, FLAWS[2:], addresses=["192.0.2.1"]))
        lock, newer = port_software.lock_customer, {"version": "9", "digest": "9" * 64}

        async def locked(session, settings_id):
            await lock(session, settings_id)
            await session.execute(update(AttackSurfaceAgentSoftware).where(AttackSurfaceAgentSoftware.agent_row_id == 2).values(newer))

        monkeypatch.setattr(port_software, "lock_customer", locked)
        assert await fleet.find() == (4, 4, 1, 0)
        assert [(await fleet.software(row_id))["NGINX"].version for row_id in (1, 2)] == [NEW, "9"]

    run_fleet(scenario, monkeypatch)


def test_software_that_goes_before_it_is_dated(monkeypatch):
    """Nothing is locked for a date or a score. The other agents still get theirs."""

    async def scenario(fleet):
        await many(fleet, 3)
        await fleet.find()
        compare, left = port_software._changes, [True]

        async def _changes(session, *arguments):
            changes = await compare(session, *arguments)
            if left:
                left.clear()
                await session.execute(delete(Agents.__table__).where(Agents.__table__.c.id == 2))
            return changes

        monkeypatch.setattr(port_software, "_changes", _changes)
        fleet.clock.now += DAY
        assert await fleet.find() == (6, 6, 0, 0)
        assert {row.agent_row_id: row.checked_at for row in await fleet.db.rows(AttackSurfaceAgentSoftware)} == {1: NOW + DAY, 3: NOW + DAY}

    run_fleet(scenario, monkeypatch)


def test_two_backends_find_the_same(monkeypatch):
    async def scenario(fleet):
        await web_shop(fleet)
        await fleet.match()

        async def another():
            assert (await fleet.find()).changed == 1

        while_wazuh_is_read(monkeypatch, another)
        assert await fleet.find() == (3, 3, 0, 0)
        assert len(await fleet.db.rows(AttackSurfaceAgentSoftware)) == 2

        # Its first software can appear between the look and the locks: MySQL's unique key says so.
        def twice(*_):
            raise IntegrityError("INSERT", {}, Exception(1062, "Duplicate entry"))

        monkeypatch.setattr(port_software, "_write", twice)
        await fleet.db.run(delete(AttackSurfaceAgentSoftware.__table__))
        assert await fleet.find() == (3, 3, 0, 1)

    run_fleet(scenario, monkeypatch)


# --- the job, and a person's word -------------------------------------------------------------------------


def run_whole_job(fleet, monkeypatch):
    monkeypatch.setattr(job, "AsyncSession", lambda _engine: fleet.db.session())
    return job.refresh_automatic_tags()


def test_the_job_ends_with_the_software(monkeypatch):
    async def scenario(fleet):
        await web_shop(fleet)
        await run_whole_job(fleet, monkeypatch)
        assert set(await fleet.tagged()) == {1}
        assert set(await fleet.software(1)) == {"NGINX", "OpenSSH"}

    run_fleet(scenario, monkeypatch)


def test_the_job_does_the_rest_when_it_fails(monkeypatch):
    async def scenario(fleet):
        await web_shop(fleet)
        fleet.problems = {"unreadable": "vulnerabilities"}
        await run_whole_job(fleet, monkeypatch)
        assert set(await fleet.tagged()) == {1}
        assert await stored(fleet) == []

        async def broken(session):
            raise RuntimeError("no")

        # Without its matches brought up to date, the ports there are still count.
        fleet.problems = {}
        monkeypatch.setattr(job, "match_ports", broken)
        await run_whole_job(fleet, monkeypatch)
        assert set(await fleet.software(1)) == {"NGINX", "OpenSSH"}

    run_fleet(scenario, monkeypatch)


def body(*agents, port=443, version=1) -> dict:
    said = [{"agent_id": f"{row_id:03d}", "hostname": called, "is_match": is_match} for row_id, called, is_match in agents]
    return {"expected_version": version, "transport": "tcp", "port": port, "agents": said}


def test_a_person_s_word_brings_the_software_at_once(monkeypatch):
    async def scenario(fleet):
        await web_shop(fleet)
        await fleet.agent(2, "web-02", **web_server(addresses=[], flaws=FLAWS[:1]))
        await fleet.run_job()
        path, ok = "/ACME/assets/1/agents", fleet.sky.world.ok
        await ok("PUT", path, body((2, "web-02", True), (1, "web-01", False)), "ana")
        assert await fleet.answers(HERE) == {443: {2: {"NGINX": "name"}}, 22: {1: {"OpenSSH": "name"}}}
        assert await fleet.answers(SHOP) == {443: {2: {"NGINX": "name"}}}
        assert set(await fleet.software(1)) == {"OpenSSH"}
        assert set((await fleet.flaws(2))["NGINX"]) == {"CVE-2026-1001"}
        # And back again.
        await ok("PUT", path, body(version=2), "ana")
        assert await fleet.answers(HERE) == {443: {1: {"NGINX": "name"}}, 22: {1: {"OpenSSH": "name"}}}
        assert await fleet.software(2) == {}

    run_fleet(scenario, monkeypatch)


def test_a_person_s_word_doesn_t_wait_for_wazuh(monkeypatch):
    """The word itself is stored, and the job does what is left."""

    async def scenario(fleet):
        await web_shop(fleet)
        await fleet.agent(2, "web-02", **web_server(addresses=[]))
        await fleet.run_job()
        waits = []

        async def wait_for(reading, seconds):
            waits.append(seconds)
            reading.close()
            raise TimeoutError

        monkeypatch.setattr(port_software.asyncio, "wait_for", wait_for)
        await fleet.sky.world.ok("PUT", "/ACME/assets/1/agents", body((2, "web-02", True)), "ana")
        # For the agents, and then for their software.
        assert waits == [agent_matching.ASK_SECONDS] * 2
        assert await fleet.software(2) == {}
        assert (await fleet.matches(HERE))[443][2] == ("matched", "manual")

    run_fleet(scenario, monkeypatch)


def test_a_match_without_software_yet_is_only_that(monkeypatch):
    """The software of a port that was just matched comes with the last part of the job."""

    async def scenario(fleet):
        await web_shop(fleet)
        await fleet.match()
        assert len(await fleet.db.rows(AttackSurfaceAgentMatch)) == 3
        assert (await fleet.answers(HERE), await stored(fleet)) == ({}, [])

    run_fleet(scenario, monkeypatch)
