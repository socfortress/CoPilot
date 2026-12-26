"""The rules that lead from an open port to its software and that software's vulnerabilities (#1468):
``attack_surface/utils/port_software.py``. Pure, no database and no network."""

import re
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Tuple

import pytest

from app.attack_surface.utils import port_software as rules
from app.attack_surface.utils.port_software import PARTS
from app.attack_surface.utils.port_software import PRODUCTS
from app.attack_surface.utils.port_software import Host
from app.attack_surface.utils.port_software import Listed
from app.attack_surface.utils.port_software import Listener
from app.attack_surface.utils.port_software import Package
from app.attack_surface.utils.port_software import Process
from app.attack_surface.utils.port_software import Seen
from app.attack_surface.utils.port_software import Service
from app.attack_surface.utils.port_software import Traced
from app.attack_surface.utils.port_software import trace

ADDRESS = "203.0.113.10"
SVCHOST = r"C:\Windows\System32\svchost.exe"
LSASS = r"C:\Windows\system32\lsass.exe"
PART = {part.name: part for part in PARTS}


def host(
    *listeners: Tuple[int, str, Optional[int]],
    windows: bool = False,
    at: str = "0.0.0.0",
    transport: str = "tcp",
    services: Iterable[Tuple[int, str, str]] = (),
    packages: Iterable[Tuple[str, ...]] = (),
    processes: Optional[Dict[int, Process]] = None,
    reports_services: Optional[bool] = None,
    **more: Any,
) -> Host:
    """An agent. ``listeners``: port, process and its ID. ``services``: process ID, service and program. ``packages``: name,
    version, folder and kind. A Windows that reports its services has RpcSs among them."""
    found: Dict[Tuple[str, int], List[Listener]] = {}
    for number, process, pid in listeners:
        found.setdefault((transport, number), []).append(Listener(at, process, pid))
    running: Dict[int, List[Service]] = {}
    for pid, service, path in services:
        running.setdefault(pid, []).append(Service(service, path))
    if windows and (running if reports_services is None else reports_services):
        running.setdefault(99_999, []).append(Service("RpcSs", SVCHOST))
    listed = [Package(*package) for package in packages]
    return Host(
        windows=windows,
        listeners=found,
        services=running,
        packages=listed,
        processes=processes or {},
        **{"has_ports": True, **more},
    )


def seen(number: int, name: str = "", product: str = "", transport: str = "tcp", address: str = ADDRESS) -> Seen:
    return Seen(address, (transport, number), name, product)


def found(traced: Traced) -> Dict[str, str]:
    return {software.name: software.method for software in traced.software}


# --- Windows: services and their programs --------------------------------------------------------------


def test_a_service_of_windows_is_a_part_of_it():
    rdp = host((3389, "svchost.exe", 1044), windows=True, services=[(1044, "TermService", SVCHOST)])
    traced = trace(seen(3389), rdp)
    assert found(traced) == {"Remote Desktop": "service"}
    assert traced.software[0].part is PART["Remote Desktop"] and not traced.software[0].packages
    assert traced.software[0].evidence == {"process": "svchost.exe", "service": "TermService"}
    # On another port too: that is a setting of Windows.
    moved = host((3390, "svchost.exe", 1044), windows=True, services=[(1044, "TermService", SVCHOST)])
    assert found(trace(seen(3390), moved)) == {"Remote Desktop": "service"}


def test_a_services_program_is_in_its_packages_folder():
    mysql = host(
        (3306, "mysqld.exe", 2100),
        windows=True,
        services=[(2100, "MySQL80", r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqld.exe")],
        packages=[
            ("MySQL Server 8.0", "8.0.36", "C:\\Program Files\\MySQL\\MySQL Server 8.0\\"),
            ("MySQL Workbench 8.0 CE", "8.0.36", "C:\\Program Files\\MySQL\\MySQL Workbench 8.0\\"),
            ("MySQL Installer", "1.6.8.0", "C:\\Program Files\\MySQL\\"),
        ],
    )
    traced = trace(seen(3306), mysql)
    assert found(traced) == {"MySQL": "service"}
    assert [package.name for package in traced.software[0].packages] == ["MySQL Server 8.0"], "the innermost folder"


def test_a_child_of_the_service_leads_to_it():
    """As with PostgreSQL on the lab's Windows host."""
    postgres = host(
        (5432, "postgres.exe", 5120),
        windows=True,
        processes={
            5120: Process("postgres.exe", 4980, "2026-12-01T08:00:01Z"),
            4980: Process("pg_ctl.exe", 700, "2026-12-01T08:00:00Z"),
        },
        services=[(4980, "postgresql-x64-17", r"C:\Program Files\PostgreSQL\17\bin\pg_ctl.exe")],
        packages=[("PostgreSQL 17", "17.12-3", r"C:\Program Files\PostgreSQL\17"), ("pgAdmin 4", "8.1", r"C:\Program Files\pgAdmin 4")],
    )
    traced = trace(seen(5432), postgres)
    assert found(traced) == {"PostgreSQL": "parent"}
    assert traced.software[0].evidence == {"process": "postgres.exe", "service": "postgresql-x64-17"}
    assert traced.software[0].packages == (Package("PostgreSQL 17", "17.12-3", r"C:\Program Files\PostgreSQL\17"),)


def test_what_isnt_in_the_list_is_called_by_its_package():
    java = host(
        (8080, "java.exe", 300),
        windows=True,
        processes={300: Process("java.exe", 200), 200: Process("wrapper.exe", 4)},
        services=[(200, "servicedesk", r"C:\ManageEngine\ServiceDesk\bin\wrapper.exe")],
        packages=[("ManageEngine ServiceDesk Plus", "14.0", r"C:\ManageEngine\ServiceDesk")],
    )
    assert found(trace(seen(8080), java)) == {"ManageEngine ServiceDesk Plus": "parent"}


def test_a_service_that_only_started_the_program_isnt_it():
    """As a deployment tool's does."""
    tentacle = r"C:\Program Files\Octopus Deploy\Tentacle"
    started = {
        "processes": {5000: Process("nginx.exe", 4000), 4000: Process("Tentacle.exe", 700)},
        "services": [(4000, "OctopusDeploy Tentacle", rf"{tentacle}\Tentacle.exe")],
        "windows": True,
    }
    packages = [("Octopus Deploy Tentacle", "8.1.1701", tentacle), ("nginx", "1.24.0", "")]
    nginx = host((80, "nginx.exe", 5000), packages=packages, **started)
    assert found(trace(seen(80), nginx)) == {"NGINX": "name"}
    # Of a program that nobody knows by its name, the service is all there is.
    unknown = host((80, "nginx.exe", 5000), packages=packages[:1], **started)
    assert found(trace(seen(80), unknown)) == {"Octopus Deploy Tentacle": "parent"}


def test_a_dead_parents_id_leads_nowhere():
    """Windows gives the ID of a process that ended to a new one."""
    reused = host(
        (8080, "app.exe", 300),
        windows=True,
        reports_services=True,
        processes={300: Process("app.exe", 200, "2026-12-01T08:00:00Z"), 200: Process("other.exe", 4, "2026-12-02T09:00:00Z")},
        services=[(200, "Other", r"C:\Program Files\Other\other.exe")],
        packages=[("Other", "1.0", r"C:\Program Files\Other")],
    )
    assert trace(seen(8080), reused) == Traced((), "no_package", {"process": "app.exe"})


def test_an_id_that_another_process_has_by_now_leads_nowhere():
    stale = host(
        (8080, "app.exe", 300),
        windows=True,
        processes={300: Process("notepad.exe", 200), 200: Process("other.exe", 4)},
        services=[(300, "Service", r"C:\Program Files\Other\other.exe"), (200, "Other", r"C:\Program Files\Other\other.exe")],
        packages=[("Other", "1.0", r"C:\Program Files\Other")],
    )
    assert trace(seen(8080), stale).problem == "no_package"


def test_of_several_services_in_one_process_the_port_says_which():
    """Older versions of Windows put many services in one process, and a domain controller's lsass.exe always does."""
    services = [(620, name, LSASS) for name in ("NTDS", "Kdc", "Netlogon", "SamSs")]
    controller = host((389, "lsass.exe", 620), (88, "lsass.exe", 620), (49667, "lsass.exe", 620), windows=True, services=services)
    assert found(trace(seen(389), controller)) == {"Active Directory": "service"}
    assert found(trace(seen(88), controller)) == {"Kerberos": "service"}
    assert trace(seen(49667), controller) == Traced((), "no_package", {"process": "lsass.exe"})


def test_openssh_is_windows_own_or_a_package():
    own = host((22, "sshd.exe", 9), windows=True, services=[(9, "sshd", r"C:\Windows\System32\OpenSSH\sshd.exe")])
    assert found(trace(seen(22), own)) == {"OpenSSH for Windows": "service"}
    path = r"C:\Program Files\OpenSSH\sshd.exe"
    # This installer doesn't say where it put it.
    package = host((22, "sshd.exe", 9), windows=True, services=[(9, "sshd", path)], packages=[("OpenSSH", "9.5.0.0", "")])
    traced = trace(seen(22), package)
    assert found(traced) == {"OpenSSH": "name"} and traced.software[0].packages[0].version == "9.5.0.0"


def test_a_program_without_a_package_is_named_and_no_more():
    unknown = host(
        (9000, "agent.exe", 77),
        windows=True,
        services=[(77, "Acme Agent", r"C:\Acme\agent.exe")],
        packages=[("Other", "1", r"C:\Other")],
    )
    assert trace(seen(9000), unknown) == Traced((), "no_package", {"process": "agent.exe", "service": "Acme Agent"})


@pytest.mark.parametrize(
    "folder",
    ["C:\\", "C:\\Program Files", "C:\\Program Files (x86)\\", "C:\\Windows", "c:\\programdata", "C:\\Users", "", " "],
)
def test_a_folder_of_many_programs_is_no_packages_own(folder: str):
    path = r"C:\Program Files\Acme\agent.exe"
    careless = host((9000, "agent.exe", 77), windows=True, services=[(77, "Acme", path)], packages=[("Careless", "1.0", folder)])
    assert trace(seen(9000), careless).problem == "no_package"


def test_a_folder_that_only_begins_like_another_isnt_it():
    path = r"C:\Acme Tools\agent.exe"
    beside = host((9000, "agent.exe", 77), windows=True, services=[(77, "Acme", path)], packages=[("Acme", "1.0", r"C:\Acme")])
    assert trace(seen(9000), beside).problem == "no_package"


@pytest.mark.parametrize(
    ("command", "program"),
    [
        (
            r'"C:\Program Files\PostgreSQL\17\bin\pg_ctl.exe" runservice -N "pg" -D "C:\data"',
            r"C:\Program Files\PostgreSQL\17\bin\pg_ctl.exe",
        ),
        (r"C:\Program Files\My App\app.exe --password hunter2", r"C:\Program Files\My App\app.exe"),
        (r"C:\Windows\system32\svchost.exe -k termsvcs -s TermService", r"C:\Windows\system32\svchost.exe"),
        (r"C:\nginx\nginx.exe", r"C:\nginx\nginx.exe"),
        (r"\SystemRoot\System32\drivers\http.sys", r"\SystemRoot\System32\drivers\http.sys"),
        # Where the program ends can't be told, so nothing is kept.
        (r"C:\My App\run --token abc123", ""),
        ("", ""),
        ("   ", ""),
    ],
)
def test_a_programs_arguments_are_cut_off(command: str, program: str):
    assert rules.program(command) == program


# --- Windows: what answers through the kernel ------------------------------------------------------------


def through_the_kernel(
    number: int,
    *running: str,
    said: str = "",
    packages: Iterable[Tuple[str, ...]] = (),
    reports_services: bool = True,
) -> Tuple[List[str], Optional[str]]:
    """What answers on a port that Windows' kernel holds, and why that may not be all."""
    services = [(1000 + at, name, SVCHOST) for at, name in enumerate(running)]
    windows = host((number, "System", 4), windows=True, services=services, packages=packages, reports_services=reports_services)
    traced = trace(seen(number, "http" if said else "", said), windows)
    assert set(found(traced).values()) <= {"system"}
    assert traced.evidence == ({"process": "System"} if traced.problem else {})
    return list(found(traced)), traced.problem


ON_IIS, ON_THE_DRIVER = "Microsoft IIS httpd", "Microsoft HTTPAPI httpd"
EXCHANGE = [("Microsoft Exchange Server 2019 Cumulative Update 14", "15.2.1544.4", "")]


def test_system_answers_for_the_services_that_run():
    assert through_the_kernel(445, "LanmanServer", "W3SVC") == (["SMB"], None)
    assert through_the_kernel(443, "LanmanServer", "W3SVC") == (["IIS", "HTTP.sys"], None)
    assert through_the_kernel(443, "W3SVC", said=ON_THE_DRIVER) == (["IIS", "HTTP.sys"], None), "as for a name it has no site for"
    assert through_the_kernel(5985, "WinRM", "W3SVC") == (["Windows Remote Management", "HTTP.sys"], None)
    assert through_the_kernel(8530, "WsusService", "W3SVC") == (["Windows Server Update Services", "HTTP.sys"], None)
    assert through_the_kernel(443, "TSGateway") == (["Remote Desktop Gateway", "HTTP.sys"], None)


def test_the_driver_alone_doesnt_say_what_is_there():
    """Any program can have it answer: ScreenConnect does, and SQL Server Reporting Services."""
    unknown = (["HTTP.sys"], "hands_over")
    assert through_the_kernel(8040) == through_the_kernel(8040, said=ON_THE_DRIVER) == through_the_kernel(443) == unknown
    # The client side of a VPN runs on every laptop, and the devices nearby are found through this port.
    assert through_the_kernel(443, "RasMan", "SstpSvc") == through_the_kernel(5357, "W3SVC", said=ON_IIS) == unknown
    # That IIS runs says something of its usual ports. For another one, it takes the scan.
    assert through_the_kernel(8040, "W3SVC") == through_the_kernel(8040, "W3SVC", said=ON_THE_DRIVER) == unknown
    assert through_the_kernel(8040, "W3SVC", said=ON_IIS) == through_the_kernel(8040, said=ON_IIS) == (["IIS", "HTTP.sys"], None)
    # Remote Management's port, and SMB's, while neither of the two runs.
    assert through_the_kernel(5985, "W3SVC") == unknown
    assert through_the_kernel(445, "W3SVC") == ([], "hands_over")


def test_a_web_application_behind_iis_counts_too():
    services = ("W3SVC", "MSExchangeIS", "MSExchangeServiceHost")
    whole = (["Exchange Server", "IIS", "HTTP.sys"], None)
    assert through_the_kernel(443, *services, packages=EXCHANGE) == whole
    assert through_the_kernel(444, *services, packages=EXCHANGE, said=ON_IIS) == whole
    assert through_the_kernel(8040, *services, packages=EXCHANGE) == (["HTTP.sys"], "hands_over")
    assert through_the_kernel(443, "W3SVC", packages=EXCHANGE) == (["IIS", "HTTP.sys"], None), "installed, and stopped"


def test_a_port_of_the_kernel_that_nothing_explains():
    netbios = host((137, "System", 4), windows=True, transport="udp", reports_services=True)
    assert trace(seen(137, transport="udp"), netbios) == Traced((), "hands_over", {"process": "System"})


def test_the_kernels_ports_of_an_agent_that_reports_no_services():
    """One from before Wazuh 4.14, or one that reports only some."""

    def told(number: int, *running: str, **more: Any) -> Tuple[List[str], Optional[str]]:
        return through_the_kernel(number, *running, reports_services=False, **more)

    assert told(445) == (["SMB"], None)
    assert told(5985) == (["Windows Remote Management", "HTTP.sys"], None)
    assert told(8443, said=ON_IIS) == (["IIS", "HTTP.sys"], None)
    # AD FS, a gateway for Remote Desktop and a VPN can all be on 443, with IIS and without.
    assert told(443) == told(8443) == (["HTTP.sys"], "no_services")
    assert told(443, said=ON_IIS) == told(443, "W3SVC") == (["IIS", "HTTP.sys"], "no_services")
    # What is installed there can be asked.
    assert told(443, packages=EXCHANGE) == (["Exchange Server", "HTTP.sys"], "no_services")
    assert told(443, packages=EXCHANGE, said=ON_IIS) == (["Exchange Server", "IIS", "HTTP.sys"], "no_services")
    assert told(8443, packages=EXCHANGE) == (["HTTP.sys"], "no_services")


def test_an_agent_that_reports_no_services():
    """The process and the port have to do."""

    def told(number: int, process: str, name: str = "", product: str = "", **more: Any) -> Dict[str, str]:
        return found(trace(seen(number, name, product), host((number, process, 900), windows=True, **more)))

    assert told(3389, "svchost.exe") == {"Remote Desktop": "name"}
    assert told(33890, "svchost.exe", "ms-wbt-server", "Microsoft Terminal Services") == {"Remote Desktop": "name"}
    assert told(33890, "svchost.exe") == {}
    assert told(389, "lsass.exe") == {"Active Directory": "name"}
    assert told(22, "sshd.exe") == {"OpenSSH for Windows": "name"}
    assert told(22, "sshd.exe", packages=[("OpenSSH", "9.5.0.0", "")]) == {"OpenSSH": "name"}
    # For IIS and Remote Management, the kernel would have the port.
    assert told(443, "svchost.exe", "http", ON_IIS) == told(5985, "svchost.exe") == {}
    # Another program on a port that Windows uses too.
    assert told(3389, "other.exe") == {}
    assert trace(seen(3389), host((3389, "other.exe", 900), windows=True)) == Traced((), "no_services", {"process": "other.exe"})
    # This one says what runs, and Remote Desktop isn't among it.
    says = host((3389, "svchost.exe", 900), windows=True, reports_services=True)
    assert trace(seen(3389), says) == Traced((), "no_package", {"process": "svchost.exe"})


# --- Linux: by name ------------------------------------------------------------------------------------


#: A process, a package of its host's, and what that makes of the port.
PROCESSES = [
    ("sshd", "openssh-server", "OpenSSH"),
    ("nginx", "nginx-core", "NGINX"),
    ("nginx", "openresty", "OpenResty"),
    ("apache2", "apache2-bin", "Apache HTTP Server"),
    ("httpd", "httpd-core", "Apache HTTP Server"),
    ("mysqld", "mysql-server-core-8.0", "MySQL"),
    ("mysqld", "mysql8.4-server", "MySQL"),
    ("mysqld", "MariaDB-server", "MariaDB"),
    ("mariadbd", "mariadb-server-core", "MariaDB"),
    ("mariadbd", "mariadb1011-server", "MariaDB"),
    ("postgres", "postgresql-15", "PostgreSQL"),
    ("postmaster", "postgresql16-server", "PostgreSQL"),
    ("master", "postfix", "Postfix"),
    ("exim4", "exim4-daemon-light", "Exim"),
    ("named", "bind9", "BIND"),
    ("named", "bind", "BIND"),
    ("smbd", "samba", "Samba"),
    ("redis-server", "redis-server", "Redis"),
    ("redis-server", "redis-tools", "Redis"),
    ("redis6-server", "redis6", "Redis"),
    ("valkey-server", "valkey", "Valkey"),
    ("influxd", "influxdb2", "InfluxDB"),
    ("cache-main", "varnish", "Varnish"),
    ("snmpd", "net-snmp", "Net-SNMP"),
    # Nothing special: the package has the process's name.
    ("memcached", "memcached", "memcached"),
    ("asterisk", "asterisk", "asterisk"),
]


@pytest.mark.parametrize(("process", "installed", "name"), PROCESSES)
def test_a_process_leads_to_its_package(process: str, installed: str, name: str):
    traced = trace(seen(1234), host((1234, process, 812), packages=[(installed, "1.0"), ("bash", "5.2")]))
    assert found(traced) == {name: "name"}
    assert [package.name for package in traced.software[0].packages] == [installed]
    assert traced.software[0].evidence == {"process": process}


#: Programs of one family, each with vulnerabilities of its own.
FAMILIES = {
    "zabbix_server": ("Zabbix server", "zabbix-server-mysql"),
    "zabbix_proxy": ("Zabbix proxy", "zabbix-proxy-sqlite3"),
    "zabbix_agentd": ("Zabbix agent", "zabbix-agent"),
    "pdns_server": ("PowerDNS", "pdns-server"),
    "pdns_recursor": ("PowerDNS Recursor", "pdns-recursor"),
}


@pytest.mark.parametrize("process", FAMILIES)
def test_programs_of_one_family_are_told_apart(process: str):
    packages = [(package, "6.0.30") for _, package in FAMILIES.values()]
    name, package = FAMILIES[process]
    traced = trace(seen(10050), host((10050, process, 700), packages=packages))
    assert found(traced) == {name: "name"}
    assert [one.name for one in traced.software[0].packages] == [package]


def test_a_library_with_a_servers_name_isnt_the_server():
    """Python's ``redis`` is a client."""
    client = ("redis", "4.5.1", "", "pypi")

    def told(*packages: Tuple[str, ...]) -> Traced:
        return trace(seen(6379), host((6379, "redis-server", 7), packages=[client, *packages]))

    assert told() == Traced((), "no_package", {"process": "redis-server"}), "the server was built by hand"
    assert [package.name for package in told(("redis-server", "7.0.15", "", "deb")).software[0].packages] == ["redis-server"]
    # Where both have the same name, their kind tells the vulnerabilities apart.
    server = told(("redis", "6.2.18", "", "rpm")).software[0]
    listed = [
        Listed("CVE-2023-28859", False, "redis", "4.5.1", kind="pypi"),
        Listed("CVE-2024-46981", False, "redis", "6.2.18", kind="rpm"),
        Listed("CVE-2024-51741", False, "redis", "6.2.18"),
    ]
    assert [one.cve for one in rules.listed_for(server, listed)] == ["CVE-2024-46981", "CVE-2024-51741"]
    # Others listen themselves.
    gunicorn = host((8000, "gunicorn", 7), packages=[("gunicorn", "21.2.0", "", "pypi")])
    assert found(trace(seen(8000), gunicorn)) == {"gunicorn": "name"}


def test_a_process_without_a_package_is_named_and_no_more():
    built = host((80, "nginx", 812), packages=[("bash", "5.2")])
    assert trace(seen(80), built) == Traced((), "no_package", {"process": "nginx"}), "built by hand, for one"
    # Python runs something that nobody names. Its own flaws aren't what is on the port.
    assert trace(seen(80), host((80, "python3", 812), packages=[("python3", "3.11")])) == Traced((), "interpreter", {"process": "python3"})
    assert trace(seen(2049), host((2049, "", 0))).problem == "no_process", "the kernel's NFS"


@pytest.mark.parametrize("process", ["conmon", "dockerd", "rootlessport-child"])
def test_what_holds_the_port_of_a_container_isnt_what_answers(process: str):
    """Podman's own process does as root, and Docker's for a swarm, or without its proxy."""
    packages = [("conmon", "2.1.12"), ("docker-ce", "27.3.1"), ("nginx", "1.22")]
    traced = trace(seen(443, "http", "nginx"), host((443, process, 900), packages=packages))
    assert traced == Traced((), "container", {"process": process})
    # Another process has the same socket, one that CoPilot doesn't know.
    beside = host((443, "catatonit", 899), (443, process, 900), packages=packages)
    assert trace(seen(443, "http", "nginx"), beside) == traced


def test_docker_itself():
    docker = {"packages": [("docker-ce", "27.3.1")]}
    assert found(trace(seen(2376), host((2376, "dockerd", 900), **docker))) == {"Docker": "name"}
    assert found(trace(seen(4243, "docker", "Docker"), host((4243, "dockerd", 900), **docker))) == {"Docker": "name"}


def test_what_is_in_a_container_isnt_the_hosts():
    packages = [("nginx", "1.22")]
    assert trace(seen(80, "http", "nginx"), host((80, "docker-proxy", 900), packages=packages)) == Traced(
        (),
        "container",
        {"process": "docker-proxy"},
    )
    # On the host's own network, the container's process holds the port itself.
    processes = {
        900: Process("nginx -g daemon off;", 890),
        890: Process("tini", 880),
        880: Process("containerd-shim-runc-v2", 1),
        1: Process("init", 0),
    }
    assert trace(seen(80, "http", "nginx"), host((80, "nginx", 900), packages=packages, processes=processes)).problem == "container"
    own = {900: Process("nginx: master process /usr/sbin/nginx", 1), 1: Process("init", 0)}
    assert found(trace(seen(80), host((80, "nginx", 900), packages=packages, processes=own))) == {"NGINX": "name"}


# --- which socket --------------------------------------------------------------------------------------


def test_the_socket_on_the_scanned_address_answers():
    everywhere, here, inside = Listener("0.0.0.0", "haproxy", 1), Listener(ADDRESS, "nginx", 2), Listener("10.0.0.5", "apache2", 3)
    assert rules.nearest([everywhere, here, inside], ADDRESS) == [[here]]
    assert rules.nearest([everywhere, here, inside], "198.51.100.7") == [[everywhere]]
    assert rules.nearest([inside], "198.51.100.7") == [[inside]], "behind a firewall"
    # Linux shows a socket for both only once, as IPv6.
    both = [Listener("::", "nginx", 2), Listener("0.0.0.0", "apache2", 3)]
    assert rules.nearest(both, ADDRESS) == [[Listener("0.0.0.0", "apache2", 3)]]
    assert rules.nearest(both, "2001:db8::10") == rules.nearest(both[:1], ADDRESS) == [[Listener("::", "nginx", 2)]]
    assert rules.nearest([], ADDRESS) == []
    # Two processes on each of two sockets, and another one on a third.
    pairs = [Listener(address, *process) for address in ("10.0.0.6", "10.0.0.5") for process in (("systemd", 1), ("sshd", 7))]
    other = Listener("10.0.0.7", "", 8)
    assert rules.nearest([other, *pairs], ADDRESS) == [[Listener("10.0.0.5", "sshd", 7), Listener("10.0.0.5", "systemd", 1)], [other]]


def test_of_programs_on_addresses_of_their_own_the_scan_says_which():
    """The public address is on none of the cards, as in most clouds. A hypervisor's dnsmasq listens for its guests."""
    both = host(packages=[("bind9", "9.18.28"), ("dnsmasq-base", "2.90")])
    both.listeners = {("tcp", 53): [Listener("10.0.0.5", "named", 700), Listener("192.168.122.1", "dnsmasq", 800)]}
    assert found(trace(seen(53, "domain", "ISC BIND"), both)) == {"BIND": "name"}
    assert found(trace(seen(53, "domain", "dnsmasq"), both)) == {"dnsmasq": "name"}
    either = trace(seen(53), both)
    assert found(either) == {"BIND": "name", "dnsmasq": "name"} and either.problem is None
    # One of them can't be told: it may be the one.
    both.listeners[("tcp", 53)].append(Listener("10.0.0.6", "docker-proxy", 900))
    either = trace(seen(53), both)
    assert set(found(either)) == {"BIND", "dnsmasq"} and either.problem == "container"
    assert trace(seen(53, "domain", "ISC BIND"), both).problem is None
    # One is a container's, and the other says nothing: the server that the agent has isn't the only one it could be.
    other = host(packages=[("nginx", "1.24")])
    other.listeners = {("tcp", 80): [Listener("10.0.0.5", "systemd", 1), Listener("10.0.0.6", "docker-proxy", 900)]}
    assert trace(seen(80, "http", "nginx"), other) == Traced((), "container", {"process": "docker-proxy"})
    # Each worker of one program is that program.
    both.listeners = {("tcp", 53): [Listener("10.0.0.5", "named", 700), Listener("10.0.0.6", "named", 701)]}
    assert found(trace(seen(53), both)) == {"BIND": "name"}


# --- what the scan recognised ----------------------------------------------------------------------------


def test_what_listens_for_another_takes_the_scans_word():
    """Ubuntu's ssh.socket: systemd holds port 22, and starts sshd when someone connects."""
    packages = [("openssh-server", "1:9.6p1-3ubuntu13.5"), ("systemd", "255.4"), ("nginx", "1.24")]
    socket = host((22, "systemd", 1), packages=packages)
    traced = trace(seen(22, "ssh", "OpenSSH"), socket)
    assert found(traced) == {"OpenSSH": "scan"}
    assert traced.software[0].evidence == {"recognised": "OpenSSH", "process": "systemd"}
    assert trace(seen(22), socket) == Traced((), "hands_over", {"process": "systemd"})


def test_java_runs_only_what_runs_on_java():
    packages = [("tomcat9", "9.0.70"), ("nginx", "1.22")]
    java = host((8080, "java", 700), packages=packages)
    assert found(trace(seen(8080, "http", "Apache Tomcat"), java)) == {"Tomcat": "scan"}
    # Something else answered the scan than what listens here.
    assert trace(seen(8080, "http", "nginx"), java) == Traced((), "interpreter", {"process": "java"})


@pytest.mark.parametrize("product", ["OpenSearch", "Amazon OpenSearch REST API", "Elasticsearch REST API"])
def test_whatever_the_scan_calls_the_indexer_it_is_opensearch(product: str):
    indexer = host((9200, "java", 700), packages=[("wazuh-indexer", "4.14.11-1"), ("openjdk-17-jre-headless", "17.0.13+11-2")])
    traced = trace(seen(9200, "http", product), indexer)
    assert found(traced) == {"OpenSearch": "scan"}
    assert [package.name for package in traced.software[0].packages] == ["wazuh-indexer"]


def test_a_port_that_a_firewall_sends_to_another_one():
    behind = host((443, "nginx", 5), packages=[("nginx", "1.22")], elsewhere=[("nginx", ("tcp", 8080)), ("nginx", ("tcp", 443))])
    traced = trace(seen(8443, "http", "nginx"), behind)
    assert found(traced) == {"NGINX": "scan"}
    assert traced.software[0].evidence == {"recognised": "nginx", "process": "nginx", "port": 443}
    assert trace(seen(8443, "http", "Apache httpd"), behind) == Traced((), "not_listening"), "the agent has none"
    # Installed, and listening nowhere: it can't be what answered.
    assert trace(seen(8443, "http", "nginx"), host(packages=[("nginx", "1.22")])).problem == "not_listening"
    rdp = host(windows=True, services=[(7, "TermService", SVCHOST)])
    traced = trace(seen(33890, "ms-wbt-server", "Microsoft Terminal Services"), rdp)
    assert found(traced) == {"Remote Desktop": "scan"}
    assert traced.software[0].evidence == {"recognised": "Microsoft Terminal Services", "service": "TermService"}


def test_an_agent_with_the_address_itself_passes_the_port_on():
    """It has the address, and nothing on it listens: Docker without its proxy, or a router."""
    passes = host(packages=[("nginx", "1.22")], elsewhere=[("nginx", ("tcp", 80))], addresses={ADDRESS})
    assert trace(seen(8443, "http", "nginx"), passes) == Traced((), "not_listening", {"own_address": True})


def test_the_scans_word_never_outweighs_the_process():
    traced = trace(seen(443, "http", "nginx"), host((443, "haproxy", 5), packages=[("nginx", "1.22"), ("haproxy", "2.6")]))
    assert found(traced) == {"HAProxy": "name"}
    # Nor does it for a program that nobody knows.
    traced = trace(seen(443, "http", "nginx"), host((443, "shopd", 5), packages=[("nginx", "1.22")]))
    assert traced == Traced((), "no_package", {"process": "shopd"})


def test_an_agent_without_an_inventory():
    assert trace(seen(443, "http", "nginx"), Host()) == Traced((), "no_inventory")


# --- its vulnerabilities ----------------------------------------------------------------------------------


def of_windows(cve: str, description: str) -> Listed:
    return Listed(cve, True, "Microsoft Windows Server 2022 Standard 10.0.20348", "10.0.20348.2700", "high", 8.1, description)


#: What Microsoft writes of a vulnerability, and the parts of Windows that names.
DESCRIPTIONS = [
    # As Microsoft words them since 2025, then before, then before 2021.
    (
        "Use after free in Windows Remote Desktop Services allows an unauthorized attacker to execute code over a network.",
        {"Remote Desktop"},
    ),
    ("Windows Remote Desktop Services Remote Code Execution Vulnerability", {"Remote Desktop"}),
    (
        "A remote code execution vulnerability exists in Remote Desktop Services formerly known as Terminal Services when an unauthenticated "
        "attacker connects to the target system using RDP, aka 'Remote Desktop Services Remote Code Execution Vulnerability'.",
        {"Remote Desktop"},
    ),
    ("Heap-based buffer overflow in Remote Desktop Client allows an unauthorized attacker to execute code over a network.", set()),
    ("Remote Desktop Protocol Client Information Disclosure Vulnerability", set()),
    ("Windows Remote Desktop Licensing Service Remote Code Execution Vulnerability", set()),
    ("Windows Remote Desktop Gateway (RD Gateway) Denial of Service Vulnerability", {"Remote Desktop Gateway"}),
    ("Windows SMBv3 Server Remote Code Execution Vulnerability", {"SMB"}),
    ("Improper authentication in Windows SMB Server allows an authorized attacker to elevate privileges over a network.", {"SMB"}),
    ("Windows SMB Client Elevation of Privilege Vulnerability", set()),
    ("Windows SMB Witness Service Elevation of Privilege Vulnerability", set()),
    (
        "A remote code execution vulnerability exists in the way that the Microsoft Server Message Block 3.1.1 (SMBv3) protocol handles certain "
        "requests, aka 'Windows SMBv3 Client/Server Remote Code Execution Vulnerability'.",
        {"SMB"},
    ),
    ("HTTP Protocol Stack Remote Code Execution Vulnerability", {"HTTP.sys"}),
    ("Uncontrolled resource consumption in Windows HTTP.sys allows an unauthorized attacker to deny service over a network.", {"HTTP.sys"}),
    ("Windows IIS Server Elevation of Privilege Vulnerability", {"IIS"}),
    ("Internet Information Services Information Disclosure Vulnerability", {"IIS"}),
    ("Windows DNS Server Remote Code Execution Vulnerability", {"DNS Server"}),
    ("DNS Client Spoofing Vulnerability", set()),
    ("Windows Lightweight Directory Access Protocol (LDAP) Remote Code Execution Vulnerability", {"Active Directory"}),
    ("Lightweight Directory Access Protocol (LDAP) Client Remote Code Execution Vulnerability", set()),
    ("Windows KDC Proxy Service (KPSSVC) Remote Code Execution Vulnerability", set()),
    ("Windows Kerberos Elevation of Privilege Vulnerability", {"Kerberos"}),
    ("Windows Routing and Remote Access Service (RRAS) Remote Code Execution Vulnerability", {"Routing and Remote Access"}),
    ("Microsoft OpenSSH for Windows Remote Code Execution Vulnerability", {"OpenSSH for Windows"}),
    ("Remote Procedure Call Runtime Remote Code Execution Vulnerability", {"RPC"}),
    ("Improper authentication in Windows RPC API allows an unauthorized attacker to elevate privileges over an adjacent network.", {"RPC"}),
    ("Windows Internet Key Exchange (IKE) Protocol Extensions Remote Code Execution Vulnerability", {"IKE"}),
    ("Windows Kernel Elevation of Privilege Vulnerability", set()),
    ("Win32k Elevation of Privilege Vulnerability", set()),
    # A name inside another word is no name.
    ("Windows Biometric Service: strikes, spikes and wrdpad", set()),
]


@pytest.mark.parametrize(("description", "parts"), DESCRIPTIONS)
def test_a_description_names_the_part_of_windows(description: str, parts: set):
    assert {part.name for part in PARTS if rules.is_about(part, description)} == parts


def test_the_vulnerabilities_of_a_part_of_windows():
    rdp = trace(seen(3389), host((3389, "svchost.exe", 1), windows=True, services=[(1, "TermService", SVCHOST)])).software[0]
    listed = [
        of_windows("CVE-2025-0001", "Windows Remote Desktop Services Remote Code Execution Vulnerability"),
        of_windows("CVE-2025-0002", "Windows Kernel Elevation of Privilege Vulnerability"),
        Listed("CVE-2025-0003", False, "Remote Desktop Manager", "1.0", "high", 8.0, "A flaw in Remote Desktop Manager"),
    ]
    assert [one.cve for one in rules.listed_for(rdp, listed)] == ["CVE-2025-0001"]


def test_the_vulnerabilities_of_a_package():
    packages = [("nginx-core", "1.22.1-9"), ("nginx-common", "1.22.1-9"), ("nginx-common", "1.22.1-8")]
    nginx = trace(seen(80), host((80, "nginx", 1), packages=packages)).software[0]
    listed = [
        Listed("CVE-2024-0002", False, "nginx-core", "1.22.1-9"),
        Listed("CVE-2024-0001", False, "nginx-core", "1.22.1-9"),
        Listed("CVE-2024-0001", False, "nginx-common", "1.22.1-9"),
        Listed("CVE-2024-0003", False, "openssl", "3.0.11"),
        Listed("CVE-2024-0004", True, "nginx-core", "1"),
    ]
    mine = rules.listed_for(nginx, listed)
    assert [(one.cve, one.package) for one in mine] == [("CVE-2024-0001", "nginx-common"), ("CVE-2024-0002", "nginx-core")]
    # What the vulnerabilities are listed for is the version that runs. The inventory keeps old ones.
    assert rules.versions(nginx, mine) == ["1.22.1-9"]
    assert rules.versions(nginx, []) == ["1.22.1-8", "1.22.1-9"]


def test_versions_side_by_side_are_all_named():
    """An old PostgreSQL that an upgrade left installed: nothing says which of them runs."""
    packages = [("postgresql-12", "12.22"), ("postgresql-16", "16.10"), ("postgresql-16", "16.11")]
    postgres = trace(seen(5432), host((5432, "postgres", 1), packages=packages)).software[0]
    assert rules.versions(postgres, []) == ["12.22", "16.10", "16.11"]
    assert rules.versions(postgres, [Listed("CVE-2025-1094", False, "postgresql-12", "12.22")]) == ["12.22", "16.10", "16.11"]
    assert rules.versions(postgres, [Listed("CVE-2026-0001", False, "postgresql-16", "16.11")]) == ["12.22", "16.11"]


def test_a_name_that_is_no_text():
    """A program's name can hold half a character, which nothing can store."""
    broken = trace(seen(80), host((80, "shop\udc80", 1), packages=[("shop\udc80", "1.0")]))
    assert len(broken.software[0].identity) == 64


@pytest.mark.parametrize(
    ("condition", "version"),
    [
        ("Package less than 1:9.2p1-2+deb12u3", "1:9.2p1-2+deb12u3"),
        ("Package less than 10.0.20348.3091", "10.0.20348.3091"),
        ("Package less than or equal to 1.22.1-9", None),
        ("Package equal to 1.0", None),
        ("Package default status", None),
        ("Unknown", None),
        ("", None),
    ],
)
def test_the_version_that_has_it_fixed(condition: str, version: Optional[str]):
    assert rules.fixed_in(condition) == version


def test_sql_servers_clients_arent_the_server():
    server = [
        ("SQL Server 2019 Database Engine Services", "15.0.2000.5", ""),
        ("Microsoft SQL Server 2019 (64-bit)", "", ""),
        ("Microsoft SQL Server 2012 Native Client ", "11.4.7001.0", ""),
        ("Microsoft ODBC Driver 17 for SQL Server", "17.10.5.1", ""),
        ("Microsoft SQL Server Management Studio - 19.1", "19.1", ""),
    ]
    path = r"C:\Program Files\Microsoft SQL Server\MSSQL15.MSSQLSERVER\MSSQL\Binn\sqlservr.exe"
    sql = host((1433, "sqlservr.exe", 8), windows=True, services=[(8, "MSSQLSERVER", path)], packages=server)
    traced = trace(seen(1433), sql)
    assert found(traced) == {"Microsoft SQL Server": "name"}
    assert [package.name for package in traced.software[0].packages] == [
        "SQL Server 2019 Database Engine Services",
        "Microsoft SQL Server 2019 (64-bit)",
    ]


# --- the lists themselves -----------------------------------------------------------------------------------


def patterns() -> List[str]:
    products = [text for one in PRODUCTS for text in (one.processes, one.packages, one.recognised, one.runs_in, one.behind_iis)]
    return [text for text in products + [text for one in PARTS for text in (one.services, one.described, one.recognised)] if text]


def test_the_patterns_mean_the_same_to_the_indexer():
    """Lucene's regular expressions: no classes, anchors or lookarounds, and a hyphen first in brackets. Letters in brackets
    are matched as they are written, however the search is told to ignore case."""
    for pattern in patterns():
        re.compile(pattern)
        assert not re.search(r"\\[a-zA-Z]|\^|\$|\(\?|-\]", pattern), pattern
        for inside in re.findall(r"\[([^]]*)\]", pattern):
            assert not re.search(r"[a-zA-Z]-[a-zA-Z]", inside), pattern
            assert "-" not in inside.replace("0-9", "").lstrip("-"), pattern
    assert not [one.name for one in PARTS if one.not_described and not one.described]


def test_every_name_is_there_once():
    names = [one.name for one in (*PRODUCTS, *PARTS)]
    # A package on Linux, a part of Windows: never on one host.
    assert sorted({name for name in names if names.count(name) > 1}) == ["Kerberos", "NFS", "Telnet"]
    assert max(map(len, names)) <= 64


def test_what_to_ask_the_inventory_for():
    linux = host((443, "nginx", 5), (8000, "uvicorn", 6))
    patterns, names = rules.product_patterns(seen(443, "ssl/http", "Apache httpd"), linux)
    assert {pattern for pattern in patterns if "nginx" in pattern or "apache2" in pattern} and names == {"nginx"}
    assert rules.product_patterns(seen(8000), linux) == (set(), {"uvicorn"})
    assert rules.recognised_processes(seen(8443, "http", "nginx")) == {r"nginx(\.exe)?"}

    services = [(9, "Acme", r"C:\Acme\acme.exe"), (8, "TermService", SVCHOST)]
    processes = {300: Process("child.exe", 9), 9: Process("acme.exe", 1)}
    windows = host((9000, "child.exe", 300), (3389, "svchost.exe", 8), windows=True, services=services, processes=processes)
    assert rules.needs_folders(seen(9000), windows) and not rules.needs_folders(seen(3389), windows)
    assert not rules.needs_folders(seen(443), linux)
    assert rules.product_patterns(seen(9000), windows) == (set(), set()), "on Windows the folder leads to the package"
    silent = host((443, "System", 4), windows=True)
    assert any("exchange" in pattern for pattern in rules.product_patterns(seen(443), silent)[0]), "no service says that it runs"
