"""What is read from Wazuh of the software on agents' ports, and of its vulnerabilities (#1468):
``attack_surface/services/software_facts.py``, behind ``inventory_support.FakeInventory``. No database.

The rules it reads for are pinned in ``test_attack_surface_software_rules.py``, and what is stored of it in
``test_attack_surface_port_software.py``. A real indexer: ``e2e/attack_surface_agents_indexer_e2e.py``."""

import asyncio
from datetime import datetime
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Union

import pytest

from app.agents.asset_context.services import inventory
from app.agents.vulnerabilities.services.findings import IncompleteExport
from app.attack_surface.services import software_facts
from app.attack_surface.services.software_facts import Known
from app.attack_surface.utils.port_software import Seen
from app.attack_surface.utils.port_software import Traced
from tests.inventory_support import KINDS
from tests.inventory_support import PASSWORD
from tests.inventory_support import FakeInventory
from tests.inventory_support import flaw
from tests.inventory_support import host

ADDRESS, V6 = "203.0.113.10", "2001:db8::10"
#: Agents, as their documents name them.
TS, WEB = ("001", "ts-01"), ("002", "web-01")
SVCHOST = r"C:\Windows\System32\svchost.exe"


def at(number: int, name: str = "", product: str = "", transport: str = "tcp", address: str = ADDRESS) -> Seen:
    return Seen(address, (transport, number), name, product)


@pytest.fixture
def read():
    """What is known of the only agent asked about, or of each when there are several."""

    def _read(asked: Dict[tuple, List[Seen]], *hosts: Dict[str, List[dict]], **problems: Any) -> Union[Known, Dict[tuple, Known]]:
        read.inventory = FakeInventory(*hosts, **problems)
        found = asyncio.run(software_facts.read_software(read.inventory, asked))
        assert set(found) == set(asked)
        return found if len(asked) > 1 else next(iter(found.values()))

    def _read_kinds() -> set:
        return {kind for kind in KINDS if read.inventory.bodies(kind)}

    _read.kinds = _read_kinds
    read = _read
    return _read


def behind(known: Known) -> Dict[int, Union[str, Dict[Optional[str], str]]]:
    """Port number -> its software and how that was found, or why it isn't known. When only part of it is known, None says
    why."""

    def told(traced: Traced) -> Union[str, Dict[Optional[str], str]]:
        found = {one.name: one.method for one in traced.software}
        return {**found, **({None: traced.problem} if traced.problem else {})} if found else traced.problem

    return {seen.port[1]: told(traced) for seen, traced in known.ports.items()}


def flaws(known: Known) -> Dict[str, List[str]]:
    """The name of each piece of software -> its CVEs."""
    return {software.name: [one.cve for one in known.listed[identity]] for identity, software in known.software.items()}


# --- Windows --------------------------------------------------------------------------------------------


def terminal_server(**more: Any) -> Dict[str, List[dict]]:
    """Remote Desktop, a website on IIS, file sharing, a database that a service's child answers for, and SQL Server."""
    return host(
        *TS,
        running=[
            ("TermService", 1200, f"{SVCHOST} -k termsvcs -s TermService"),
            ("LanmanServer", 1300, f"{SVCHOST} -k netsvcs -p"),
            ("W3SVC", 1400, f"{SVCHOST} -k iissvcs"),
            ("postgresql-x64-17", 5000, f'"C:\\Program Files\\PostgreSQL\\17\\bin\\pg_ctl.exe" runservice {PASSWORD}'),
            ("MSSQL$SHOP", 6000, f'"C:\\Program Files\\Microsoft SQL Server\\MSSQL16.SHOP\\MSSQL\\Binn\\sqlservr.exe" -sSHOP {PASSWORD}'),
        ],
        listening=[
            ("svchost.exe", "0.0.0.0", 3389, 1200),
            ("System", "::", 445, 4),
            ("System", "::", 443, 4),
            ("postgres.exe", "0.0.0.0", 5432, 5100),
            ("sqlservr.exe", "0.0.0.0", 1433, 6000),
        ],
        processes=[(5000, "pg_ctl.exe", 760), (5100, "postgres.exe", 5000), (6000, "sqlservr.exe", 760), (1200, "svchost.exe", 760)],
        packages=[
            ("PostgreSQL 17", "17.2-1", r"C:\Program Files\PostgreSQL\17"),
            ("Microsoft SQL Server 2022 (64-bit)", "16.0.1000.6", r"C:\Program Files\Microsoft SQL Server"),
            ("7-Zip 24.08 (x64)", "24.08", r"C:\Program Files\7-Zip"),
        ],
        vulnerabilities=[
            flaw(
                "CVE-2026-0001",
                severity="Critical",
                score=9.8,
                description="Remote Desktop Services Remote Code Execution Vulnerability",
            ),
            flaw("CVE-2026-0002", severity="Medium", score=5.5, description="Remote Desktop Client Spoofing Vulnerability"),
            flaw("CVE-2026-0003", description="Windows SMB Server Elevation of Privilege Vulnerability"),
            flaw("CVE-2026-0004", description="HTTP.sys Denial of Service Vulnerability"),
            flaw("CVE-2026-0005", description="Windows Kernel Information Disclosure Vulnerability"),
            flaw("CVE-2026-0006", "PostgreSQL 17", "17.2-1", fixed_in="17.6"),
            flaw("CVE-2026-0007", "7-Zip 24.08 (x64)", "24.08", description="It is about an archive"),
        ],
        **more,
    )


def test_each_port_of_a_windows_server_leads_to_its_software(read):
    known = read({TS: [at(3389), at(445), at(443), at(5432), at(1433)]}, terminal_server())
    assert behind(known) == {
        3389: {"Remote Desktop": "service"},
        445: {"SMB": "system"},
        443: {"IIS": "system", "HTTP.sys": "system"},
        5432: {"PostgreSQL": "parent"},
        1433: {"Microsoft SQL Server": "service"},
    }
    assert flaws(known) == {
        "Remote Desktop": ["CVE-2026-0001"],
        "SMB": ["CVE-2026-0003"],
        "IIS": [],
        "HTTP.sys": ["CVE-2026-0004"],
        "PostgreSQL": ["CVE-2026-0006"],
        "Microsoft SQL Server": [],
    }
    assert (known.version, known.any_listed) == ("10.0.20348.2113", True)


def test_a_service_s_arguments_go_no_further(read):
    known = read({TS: [at(5432), at(1433)]}, terminal_server())
    assert set(flaws(known)) == {"PostgreSQL", "Microsoft SQL Server"}
    assert PASSWORD not in repr(known) and "runservice" not in repr(known) and "-sSHOP" not in repr(known)


def test_only_what_a_port_needs_is_asked_for(read):
    """An agent has hundreds of packages and vulnerabilities."""
    read({TS: [at(3389)]}, terminal_server())
    assert read.kinds() == {"system", "ports", "processes", "services", "vulnerabilities"}
    (body,) = read.inventory.bodies("vulnerabilities")
    assert "7-Zip" not in str(body) and "PostgreSQL" not in str(body)
    read({TS: [at(5432)]}, terminal_server())
    assert read.kinds() == set(KINDS) - {"networks"}
    (body,) = read.inventory.bodies("vulnerabilities")
    assert "PostgreSQL 17" in str(body) and "7-Zip" not in str(body) and "remote desktop" not in str(body).lower()


def test_a_long_description_is_read_all_the_same(read):
    """The indexer doesn't index a text of more than 1,024 characters."""
    long = "A flaw. " * 200 + "It is in Remote Desktop Services."
    other = "A flaw. " * 200 + "It is in the kernel."
    documents = [flaw("CVE-2026-0011", description=long), flaw("CVE-2026-0012", description=other)]
    server = host(
        *TS,
        running=[("TermService", 1200, SVCHOST)],
        listening=[("svchost.exe", "0.0.0.0", 3389, 1200)],
        vulnerabilities=documents,
    )
    assert flaws(read({TS: [at(3389)]}, server)) == {"Remote Desktop": ["CVE-2026-0011"]}


def test_an_agent_from_before_wazuh_4_14_reports_no_services(read):
    known = read({TS: [at(3389, "ms-wbt-server"), at(445), at(5432)]}, terminal_server(reports_services=False))
    assert behind(known) == {3389: {"Remote Desktop": "name"}, 445: {"SMB": "system"}, 5432: {"PostgreSQL": "name"}}
    assert flaws(known)["Remote Desktop"] == ["CVE-2026-0001"]


def test_a_dead_process_s_id_is_told_from_its_child(read):
    """``postgres.exe`` still names a parent whose ID another service got since."""
    server = host(
        *TS,
        running=[("OtherSvc", 5000, r"C:\Program Files\Other\other.exe")],
        listening=[("postgres.exe", "0.0.0.0", 5432, 5100)],
        processes=[(5100, "postgres.exe", 5000, "2026-12-01T06:00:00Z"), (5000, "other.exe", 760, "2026-12-10T06:00:00Z")],
        packages=[("Other", "1.0", r"C:\Program Files\Other"), ("PostgreSQL 17", "17.2-1", "")],
    )
    assert behind(read({TS: [at(5432)]}, server)) == {5432: {"PostgreSQL": "name"}}


@pytest.mark.parametrize("oldest_first", [True, False])
def test_of_two_processes_with_one_id_the_older_has_ended(read, oldest_first):
    server = terminal_server()
    before = host(*TS, processes=[(5100, "setup.exe", 760, "2026-11-01T06:00:00Z")])["processes"]
    server["processes"] = [*before, *server["processes"]] if oldest_first else [*server["processes"], *before]
    assert behind(read({TS: [at(5432)]}, server)) == {5432: {"PostgreSQL": "parent"}}


def test_a_service_that_is_stopped_answers_nowhere(read):
    server = host(*TS, stopped=["W3SVC"], listening=[("System", "::", 443)])
    assert behind(read({TS: [at(443)]}, server)) == {443: {"HTTP.sys": "system", None: "hands_over"}}


# --- Linux ----------------------------------------------------------------------------------------------


def web_server(**more: Any) -> Dict[str, List[dict]]:
    """NGINX and OpenSSH, a container, Tomcat, a name server, and a database for itself only."""
    given = {
        "listening": [
            ("nginx", "0.0.0.0", 443),
            ("nginx", "::", 443),
            ("docker-proxy", "0.0.0.0", 8080),
            ("java", "::", 8443),
            ("systemd", "0.0.0.0", 9090),
            ("mysqld", "127.0.0.1", 3306),
        ],
        "packages": [
            ("nginx", "1.22.1-9+deb12u2"),
            ("nginx-common", "1.22.1-9+deb12u2"),
            ("openssh-server", "1:9.2p1-2+deb12u2"),
            ("openssh-server", "1:9.2p1-2+deb12u3"),
            ("tomcat10", "10.1.6-1"),
            ("cockpit-ws", "287.1-0"),
            ("mysql-server-8.0", "8.0.36"),
            ("bind9", "9.18.24-1"),
        ],
        "vulnerabilities": [
            flaw("CVE-2026-1001", "nginx", "1.22.1-9+deb12u2", severity="Medium", score=5.3, fixed_in="1.22.1-9+deb12u3"),
            flaw("CVE-2026-1001", "nginx-common", "1.22.1-9+deb12u2", severity="Medium", score=5.3),
            flaw("CVE-2026-1002", "openssh-server", "1:9.2p1-2+deb12u3", severity="-", score=None),
            flaw("CVE-2026-1003", "libssl3", "3.0.11", severity="Critical", score=9.8, description="nginx uses it"),
            flaw("CVE-2026-1004", "mysql-server-8.0", "8.0.36", severity="Critical", score=9.1),
        ],
    }
    return host(*WEB, "debian", **{**given, **more})


def test_each_port_of_a_linux_server_leads_to_its_packages(read):
    asked = [
        at(443, "https", "nginx"),
        at(22),
        at(8080),
        at(8443, "http", "Apache Tomcat"),
        at(9090, "http", "Cockpit web service"),
        at(3306),
    ]
    known = read({WEB: [*asked, at(53, transport="udp")]}, web_server())
    assert behind(known) == {
        443: {"NGINX": "name"},
        22: {"OpenSSH": "name"},
        8080: "container",
        8443: {"Tomcat": "scan"},
        9090: {"Cockpit": "scan"},
        # Something in front of it answers on this one: here it is for the agent itself only.
        3306: "not_listening",
        53: {"BIND": "name"},
    }
    assert flaws(known) == {
        "NGINX": ["CVE-2026-1001"],
        "OpenSSH": ["CVE-2026-1002"],
        "Tomcat": [],
        "Cockpit": [],
        "BIND": [],
    }
    # Windows has services with a program and a process: here nobody asks for them.
    assert read.kinds() == set(KINDS) - {"services"}


def test_a_port_that_a_firewall_sends_to_another_one(read):
    known = read({WEB: [at(4433, "https", "nginx")]}, web_server())
    assert behind(known) == {4433: {"NGINX": "scan"}}
    assert next(iter(known.ports.values())).software[0].evidence == {"recognised": "nginx", "process": "nginx", "port": 443}
    # The agent has the scanned address itself, so it is the one that passes the port on.
    known = read({WEB: [at(4433, "https", "nginx")]}, web_server(addresses=[ADDRESS]))
    assert behind(known) == {4433: "not_listening"}
    assert next(iter(known.ports.values())).evidence == {"own_address": True}
    # A UDP socket that has no port is none to look at.
    listening = [("nginx", "0.0.0.0", 443), ("nginx", "0.0.0.0", None, None, None, "udp")]
    assert behind(read({WEB: [at(4433, "https", "nginx")]}, web_server(listening=listening))) == {4433: {"NGINX": "scan"}}


def test_an_address_is_the_same_however_it_is_written(read):
    server = web_server(listening=[("nginx", V6, 443), ("java", "::", 443)], addresses=["2001:db8:0:0::10"])
    assert behind(read({WEB: [at(443, address=V6)]}, server)) == {443: {"NGINX": "name"}}
    assert behind(read({WEB: [at(4433, "https", "nginx", address=V6)]}, server)) == {4433: "not_listening"}


def test_what_wazuh_says_of_a_vulnerability(read):
    documents = [
        flaw("CVE-2026-1101", "nginx", "1.22", "High", 7.456, "Text", fixed_in="1.24", detected="2026-12-01T10:00:00.123Z"),
        flaw("CVE-2026-1102", "nginx", "1.22", "Low", -1, "", detected="2026-12-01T12:00:00+02:00"),
        flaw("CVE-2026-1103", "nginx", "1.22", "-", None, "Text", detected=None),
        flaw("", "nginx", "1.22"),
    ]
    known = read({WEB: [at(443)]}, web_server(vulnerabilities=documents))
    first, second, third = next(iter(known.listed.values()))
    assert (first.cve, first.severity, first.cvss, first.fixed_in) == ("CVE-2026-1101", "high", 7.5, "1.24")
    assert (first.package, first.version, first.description) == ("nginx", "1.22", "Text")
    assert (first.detected_at, second.detected_at) == (datetime(2026, 12, 1, 10), datetime(2026, 12, 1, 10))
    assert (second.severity, second.cvss, second.fixed_in) == ("low", None, None)
    assert (third.severity, third.cvss, third.detected_at) == (None, None, None)


def test_a_library_with_a_server_s_name(read):
    """pip's ``redis`` talks to a Redis server. On Debian that has a package with the same name."""
    installed = [("redis-server", "5:7.0.15-1"), ("redis", "5:7.0.15-1"), ("redis", "4.5.1", "/usr/lib/python3/dist-packages", "pypi")]
    listed = [
        flaw("CVE-2026-1201", "redis", "5:7.0.15-1", installer="deb"),
        flaw("CVE-2026-1202", "redis", "4.5.1", installer="pypi"),
        flaw("CVE-2026-1203", "redis-server", "5:7.0.15-1"),
    ]
    server = web_server(listening=[("redis-server", "0.0.0.0", 6379)], packages=installed, vulnerabilities=listed)
    known = read({WEB: [at(6379)]}, server)
    assert flaws(known) == {"Redis": ["CVE-2026-1201", "CVE-2026-1203"]}
    (redis,) = known.software.values()
    assert {package.version for package in redis.packages} == {"5:7.0.15-1"}
    # Alone, it says nothing of the server: that was built from source.
    server = web_server(listening=[("redis-server", "0.0.0.0", 6379)], packages=installed[2:], vulnerabilities=listed)
    assert behind(read({WEB: [at(6379)]}, server)) == {6379: "no_package"}


def test_a_date_that_was_never_set(read):
    dates = ["0001-01-01T00:00:00+14:00", "0001-01-01T00:00:00Z", "1970-01-01T00:00:00.000Z", None]
    documents = [flaw(f"CVE-2026-13{i:02d}", "nginx", detected=date) for i, date in enumerate(dates)]
    known = read({WEB: [at(443)]}, web_server(vulnerabilities=documents))
    assert [one.detected_at for one in next(iter(known.listed.values()))] == [None] * len(dates)
    # An index without Wazuh's types takes any text for one.
    assert [software_facts._moment(text) for text in ("soon", "", "2026-13-01")] == [None] * 3


def test_whether_wazuh_lists_anything_of_an_agent(read):
    """Nothing in the software of its ports is good news only when Wazuh looks at the agent at all."""
    clean = read({WEB: [at(443)]}, web_server(vulnerabilities=[flaw("CVE-2026-1003", "libssl3")]))
    assert (flaws(clean), clean.any_listed) == ({"NGINX": []}, True)
    unknown = read({WEB: [at(443)]}, web_server(vulnerabilities=[]))
    assert (flaws(unknown), unknown.any_listed) == ({"NGINX": []}, False)
    assert len(read.inventory.bodies("vulnerabilities")) == 2


# --- which agent it is ------------------------------------------------------------------------------------


def test_each_agent_has_its_own(read):
    asked = {TS: [at(3389), at(443)], WEB: [at(443), at(3389)]}
    found = read(asked, terminal_server(), web_server())
    assert behind(found[TS]) == {3389: {"Remote Desktop": "service"}, 443: {"IIS": "system", "HTTP.sys": "system"}}
    assert behind(found[WEB]) == {443: {"NGINX": "name"}, 3389: "not_listening"}
    assert flaws(found[WEB]) == {"NGINX": ["CVE-2026-1001"]}


def test_an_agent_that_nothing_is_known_of(read):
    """The third has another agent's Wazuh id, or its name."""
    strangers = [host("002", "other", "debian", listening=[("nginx", "0.0.0.0", 443)]), host("003", "web-01", "debian")]
    known = read({WEB: [at(443, "https", "nginx")]}, *strangers)
    assert (behind(known), known.software, known.any_listed) == ({443: "no_inventory"}, {}, False)
    assert read.kinds() == {"system"}


def test_an_agent_that_two_clusters_report_is_nobody_s(read):
    known = read({WEB: [at(443)]}, web_server(), web_server(cluster="other"))
    assert behind(known) == {443: "ambiguous"}
    assert read.kinds() == {"system"}


@pytest.mark.parametrize("problem", ["unreadable", "cut_short"])
@pytest.mark.parametrize("kind", ["system", "ports", "processes", "services", "packages", "vulnerabilities"])
def test_part_of_it_is_none_of_it(read, monkeypatch, kind, problem):
    monkeypatch.setattr(inventory, "EXPORT_BATCH", 1)
    asked = {TS: [at(3389), at(5432)], WEB: [at(443)]}
    assert read(asked, terminal_server(), web_server())
    with pytest.raises(ConnectionError if problem == "unreadable" else IncompleteExport):
        read(asked, terminal_server(), web_server(), **{problem: kind})


def test_the_network_cards_matter_only_where_nothing_listens(read):
    assert behind(read({WEB: [at(443)]}, web_server(), unreadable="networks")) == {443: {"NGINX": "name"}}
    with pytest.raises(ConnectionError):
        read({WEB: [at(4433)]}, web_server(), unreadable="networks")
