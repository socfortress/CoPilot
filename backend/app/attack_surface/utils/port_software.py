"""Which software answers on an agent's port, and which of the vulnerabilities Wazuh lists are its (#1468). Pure: the
port as the scan saw it and what Wazuh's inventory says of the agent go in, and the software comes out.

**From the port to its software**, the surest first:

- On Windows a running service has the ID of the process that listens, or one of the process's parents has it:
  PostgreSQL's service is ``pg_ctl.exe``, and its child ``postgres.exe`` listens. The service's program is in the
  folder of an installed package.
- What comes with Windows isn't a package: ``PARTS`` knows it by its service. Some of it answers through the kernel
  (``System``), where only the port and the services that run tell what it is. Any program can have the kernel's HTTP
  driver answer for it, so the driver alone doesn't say what is there. An agent from before Wazuh 4.14 reports no
  services: then the usual port, or the scan's word, has to do.
- On Linux, the process's name leads to the package: one of the same name, or what ``PRODUCTS`` says (``sshd`` is
  openssh-server's).
- What the scan recognised counts when the agent has it too, and nothing better is known: when ``systemd`` or
  ``java`` listens, and when the port is another one on the agent, as behind a firewall.

**That it can't be told is an answer too** (``Traced.problem``), also beside what was found, and never reads as "no
vulnerabilities". What is in a container isn't in the host's inventory, for one.

**Its vulnerabilities**: Wazuh lists a package's under the package's name. What it finds in Windows it lists for the
system as a whole, so there the description has to name the part. That is the weakest link: say so where it is shown.

A process's arguments can hold passwords. They are cut off a service's program here, and nothing else asks for them.

The patterns are read by the indexer's ``regexp`` query and by Python alike, with the rules of
``asset_context/utils/software.py``. In brackets, the indexer minds the case of letters whatever it is told.
"""

import hashlib
import re
from dataclasses import dataclass
from dataclasses import field
from functools import lru_cache
from itertools import groupby
from typing import Any
from typing import Dict
from typing import Iterable
from typing import Iterator
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Sequence
from typing import Set
from typing import Tuple

from app.agents.asset_context.utils.software import ALWAYS_RUNNING
from app.agents.asset_context.utils.software import matches

#: ``tcp`` or ``udp``, and its number.
Port = Tuple[str, int]

#: How the software was found. Stored with it: never rename one.
SERVICE = "service"
PARENT = "parent"
NAME = "name"
SYSTEM = "system"
SCAN = "scan"

#: Why it isn't known. Stored: never rename one.
NO_INVENTORY = "no_inventory"
AMBIGUOUS = "ambiguous"
NOT_LISTENING = "not_listening"
NO_PROCESS = "no_process"
CONTAINER = "container"
HANDS_OVER = "hands_over"
INTERPRETER = "interpreter"
#: Only its Windows services could say, and the inventory doesn't have them.
NO_SERVICES = "no_services"
NO_PACKAGE = "no_package"
#: The software is known, and Wazuh lists no vulnerability of the agent at all: it may not look for any.
NO_DATA = "no_data"

#: Windows' kernel.
SYSTEM_PID = 4
#: How many parents of a process are looked at.
MAX_PARENTS = 4

#: They listen for whatever they start.
_STARTERS = "systemd|init|launchd|xinetd|inetd"
_INTERPRETERS = (
    r"javaw?(\.exe)?|python[0-9.]*(\.exe)?|pythonw(\.exe)?|node(\.exe)?|nodejs|mainthread|perl(\.exe)?|php[0-9.]*(-cgi)?(\.exe)?|"
    r"ruby[0-9.]*(\.exe)?|dotnet(\.exe)?|mono(-sgen)?|beam\.smp|erl(\.exe)?"
)
#: The processes that Windows runs its own services in.
_OF_WINDOWS = r"(svchost|lsass|dns|mqsvc|snmp|tlntsvr|sshd)\.exe"
_CONTAINER_PROXIES = r"docker-proxy|rootlessport.*|slirp4netns|pasta(\..+)?|gvproxy"
#: They start what is in a container. Podman's also holds its ports.
_CONTAINER_RUNTIMES = "containerd-shim.*|conmon.*|lxc-start|systemd-nspawn"
#: The ports that Docker itself answers on: its API, and a swarm's own.
_OF_DOCKER = frozenset({2375, 2376, 2377, 7946})
#: How packages of Python and Node.js came. They are libraries, many for a server with the same name.
_LIBRARIES = frozenset({"pypi", "npm"})
#: Beside a server's own packages, some with almost its name are for its clients.
_FOR_CLIENTS = re.compile(r"native client|odbc driver|ole db driver|management studio", re.IGNORECASE)


@dataclass(frozen=True)
class Product:
    """Server software that comes as a package."""

    name: str
    #: The process that listens. Linux cuts a name off after 15 characters.
    processes: str
    #: The packages that hold the server, on Linux and on Windows.
    packages: str
    #: The scan's name for it: Nmap's service or product.
    recognised: str = ""
    #: The interpreter that listens for it.
    runs_in: str = ""
    #: The services that run where it answers through IIS.
    behind_iis: str = ""


DOCKER = Product("Docker", "dockerd", r"docker-ce|docker\.io|moby-engine", "docker.*")

PRODUCTS: Tuple[Product, ...] = (
    Product("OpenSSH", r"sshd(\.exe)?", "openssh-server|openssh", "openssh.*"),
    Product("NGINX", r"nginx(\.exe)?", "nginx(-(core|full|light|extras|common|plus|mainline))?", "nginx.*"),
    Product("OpenResty", r"nginx(\.exe)?|openresty", "openresty", "openresty.*"),
    Product(
        "Apache HTTP Server",
        r"apache2|httpd(\.exe)?",
        "apache2(-bin|-common)?|httpd(-core|24-httpd)?|apache http server [0-9.]+.*",
        "apache httpd.*",
    ),
    Product(
        "Tomcat",
        r"tomcat[0-9]*(\.exe)?",
        "tomcat[0-9]*|apache tomcat [0-9.]+.*",
        "apache (tomcat|coyote|jserv).*",
        runs_in=r"javaw?(\.exe)?",
    ),
    Product("Elasticsearch", "elasticsearch", "elasticsearch", "elasticsearch.*", runs_in=r"javaw?(\.exe)?"),
    Product("OpenSearch", "opensearch", "opensearch|wazuh-indexer", "(amazon )?opensearch.*|elasticsearch.*", runs_in=r"javaw?(\.exe)?"),
    Product(
        "Microsoft SQL Server",
        r"sqlservr(\.exe)?",
        "mssql-server|(microsoft )?sql server 20[0-9][0-9].*",
        "microsoft sql server.*|ms-sql-s",
    ),
    Product(
        "MySQL",
        r"mysqld(\.exe)?",
        "mysql[0-9.]*-(community-)?server(-core)?(-[0-9.]+)?|percona-server-server.*|mysql server [0-9.]+",
        "mysql.*",
    ),
    Product(
        "MariaDB",
        r"mariadbd(\.exe)?|mysqld(\.exe)?",
        "mariadb[0-9.]*-server(-core)?(-[0-9.]+)?|mariadb [0-9.]+.*",
        "mariadb.*|mysql.*",
    ),
    Product(
        "PostgreSQL",
        r"postgres(\.exe)?|postmaster",
        "postgresql-[0-9.]+|postgresql[0-9]*-server|postgresql [0-9.]+.*",
        "postgresql.*",
    ),
    Product(
        "MongoDB",
        r"mongod(\.exe)?",
        "mongodb-(org|enterprise)-server|mongodb-server(-core)?|mongodb [0-9.]+.*",
        "mongodb.*",
    ),
    # On Debian and Ubuntu, the program itself is in the package with the tools.
    Product("Redis", r"redis[0-9]*-server(\.exe)?", "redis[0-9]*(-server|-tools)?|redis on windows.*", "redis.*"),
    Product("Valkey", "valkey-server", "valkey(-server|-tools)?", "valkey.*"),
    Product("InfluxDB", r"influxd(\.exe)?", "influxdb2?", "influxdb.*"),
    Product("Exim", "exim4?", "exim|exim4-(base|daemon-.+)", "exim.*"),
    Product("Postfix", "master|postfix", "postfix", "postfix.*"),
    Product("Sendmail", "sendmail(-mta)?", "sendmail(-bin)?", "sendmail.*"),
    Product("Dovecot", "dovecot|imap-login|pop3-login", "dovecot(-(core|imapd|pop3d|lmtpd|managesieved|submissiond))?", "dovecot.*"),
    Product("ProFTPD", "proftpd", "proftpd(-(core|basic))?", "proftpd.*"),
    Product("vsftpd", "vsftpd", "vsftpd", "vsftpd.*"),
    Product("BIND", r"named(\.exe)?", "bind9?|bind9-daemon|isc-bind.*|bind9[.][0-9]+", "isc bind.*"),
    Product("dnsmasq", "dnsmasq", "dnsmasq(-base)?", "dnsmasq.*"),
    Product("PowerDNS", "pdns_server", "pdns(-server)?", "powerdns( authoritative.*)?"),
    Product("PowerDNS Recursor", "pdns_recursor", "pdns-recursor", "powerdns recursor.*"),
    Product("Samba", "smbd|nmbd", "samba", "samba.*"),
    Product("OpenLDAP", "slapd", "slapd|openldap-servers", "openldap.*"),
    Product("Squid", "squid", "squid(-openssl)?", "squid.*"),
    Product("HAProxy", "haproxy", "haproxy", "haproxy.*"),
    Product("Varnish", "varnishd|cache-main", "varnish", "varnish.*"),
    Product("OpenVPN", r"openvpn(serv)?(\.exe)?", "openvpn|openvpn-as|openvpn [0-9.]+.*", "openvpn.*"),
    Product("strongSwan", "charon(-systemd)?", "strongswan(-charon|-starter|-swanctl)?|charon-systemd", "strongswan.*"),
    Product("Libreswan", "pluto", "libreswan", "libreswan.*"),
    Product("NTP", "ntpd", "ntp|ntpsec", "ntp.*"),
    Product("chrony", "chronyd", "chrony"),
    Product("Net-SNMP", "snmpd", "snmpd|net-snmp", "net-snmp.*"),
    Product("CUPS", "cupsd", "cups(-daemon)?", "cups.*"),
    Product("NFS", r"rpc\.(mountd|nfsd|statd)", "nfs-kernel-server|nfs-utils|nfs-common"),
    Product("VNC", "xvnc|xtigervnc|x0vncserver|xtightvnc|x11vnc", "tigervnc-.*|tightvncserver|x11vnc", ".*vnc.*"),
    Product("FreeRADIUS", "freeradius|radiusd", "freeradius", "freeradius.*"),
    Product("Kerberos", "krb5kdc|kadmind", "krb5-(kdc|admin-server|server)"),
    Product("Telnet", r"(in\.)?telnetd", "telnetd|inetutils-telnetd|telnet-server", ".*telnetd.*"),
    Product("TFTP", r"(in\.)?tftpd", "tftpd(-hpa)?|tftp-server"),
    Product("RabbitMQ", "rabbitmq-server", "rabbitmq-server", "rabbitmq.*", runs_in=r"beam\.smp|erl(\.exe)?"),
    DOCKER,
    Product("etcd", "etcd", "etcd(-server)?", "etcd.*"),
    Product("Grafana", "grafana(-server)?", "grafana(-enterprise)?", "grafana.*"),
    Product("Zabbix server", "zabbix_server", "zabbix-server(-.+)?", "zabbix.*"),
    Product("Zabbix proxy", "zabbix_proxy", "zabbix-proxy(-.+)?", "zabbix.*"),
    Product("Zabbix agent", r"zabbix_agent[d2]?(\.exe)?", "zabbix-agent2?(-.+)?|zabbix agent.*", "zabbix.*"),
    Product("Cockpit", "cockpit-(ws|tls)", "cockpit-ws", "cockpit.*"),
    Product("Webmin", r"miniserv\.pl", "webmin", "webmin.*|miniserv.*"),
    Product("Wazuh manager", "wazuh-(remoted|authd)", "wazuh-manager"),
    Product(
        "Exchange Server",
        r"edgetransport\.exe|msexchangefrontendtransport\.exe",
        "microsoft exchange server 20[0-9][0-9].*",
        "microsoft exchange.*",
        behind_iis="msexchange(is|servicehost|frontendtransport|transport)",
    ),
    Product(
        "SharePoint",
        r"owstimer\.exe",
        "microsoft sharepoint (server|foundation).*",
        "microsoft sharepoint.*",
        behind_iis="sptimerv4|sptracev4",
    ),
)


@dataclass(frozen=True)
class Part:
    """A part of Windows that answers on the network."""

    name: str
    #: Its service. Empty for HTTP.sys, which is there whenever ``System`` answers HTTP.
    services: str
    #: Its usual ports, by which it is told apart from other services of the same process.
    ports: Tuple[int, ...]
    #: What names it in a vulnerability's description, and what does and means something else.
    described: str
    not_described: str = ""
    #: The scan's name for it: Nmap's service or product.
    recognised: str = ""
    #: ``System`` can hold the port for it.
    in_system: bool = False


HTTP_SYS = Part(
    "HTTP.sys",
    "",
    (),
    r"http\.sys|http protocol stack|http/2",
    recognised="microsoft (iis|httpapi) httpd.*",
    in_system=True,
)
IIS = Part("IIS", "w3svc", (), "internet information serv(ices|er)|iis", recognised="microsoft iis httpd.*", in_system=True)
WINRM = Part("Windows Remote Management", "winrm", (5985, 5986, 47001), "windows remote management|winrm|ws-management", in_system=True)

PARTS: Tuple[Part, ...] = (
    Part(
        "Remote Desktop",
        "termservice",
        (3389,),
        "remote desktop|terminal serv(ices|er)|rdp",
        "remote desktop (protocol )?(client|gateway|licensing|connection broker|web access|web client)|(rd gateway|rdp client)",
        "ms-wbt-server|microsoft terminal services.*",
    ),
    Part("Remote Desktop Gateway", "tsgateway", (443, 3391), "remote desktop gateway|rd gateway", in_system=True),
    Part(
        "SMB",
        "lanmanserver",
        (139, 445),
        "smb(v[0-9.]+)?|server message block",
        "smb(v[0-9.]+)? (client|witness|redirector)",
        "microsoft-ds|.* microsoft-ds",
        in_system=True,
    ),
    HTTP_SYS,
    IIS,
    WINRM,
    Part("Windows Server Update Services", "wsusservice", (8530, 8531), "windows server update serv(ice|ices)|wsus", in_system=True),
    Part("AD FS", "adfssrv", (443, 49443), "active directory federation serv(ice|ices|er)|ad fs", in_system=True),
    Part(
        "Routing and Remote Access",
        "remoteaccess",
        (443, 1701, 1723),
        "routing and remote access|rras|point-to-point tunneling|secure socket tunneling|layer[- ](2|two) tunneling",
        recognised="pptp",
        in_system=True,
    ),
    Part("OpenSSH for Windows", "sshd", (22,), "openssh", recognised="openssh.*"),
    Part("DNS Server", "dns", (53,), "dns server|domain name service|windows dns", "dns client", "microsoft dns.*"),
    Part(
        "Active Directory",
        "ntds",
        (389, 636, 3268, 3269),
        "active directory domain serv(ice|ices)|lightweight directory access protocol|ldap",
        r"(lightweight directory access protocol( \(ldap\))?|ldap) client",
        "microsoft windows active directory ldap.*",
    ),
    Part("Kerberos", "kdc", (88, 464), "kerberos|key distribution center|kdc", "kdc proxy", "microsoft windows kerberos.*|kerberos-sec"),
    Part(
        "RPC",
        "rpcss|rpceptmapper",
        (135, 593),
        "remote procedure call|rpc (api|runtime|endpoint mapper)",
        recognised="microsoft windows rpc.*|msrpc",
    ),
    Part("IKE", "ikeext", (500, 4500), "internet key exchange|ike", recognised="isakmp"),
    Part("SNMP", "snmp", (161,), "snmp|simple network management protocol", recognised="snmp"),
    Part("FTP on IIS", "ftpsvc", (21, 990), "ftp serv(ice|er)|file transfer protocol|ftp", recognised="microsoft ftpd.*"),
    Part("Message Queuing", "msmq", (1801,), "message queuing|msmq", recognised="msmq"),
    Part("NFS", "nfsservice", (111, 2049), "network file system", recognised="nfs", in_system=True),
    Part("Telnet", "tlntsvr", (23,), "telnet", recognised=".*telnetd.*"),
    Part("Network Policy Server", "ias", (1812, 1813), "network policy server|radius"),
    Part("DHCP Server", "dhcpserver", (67,), "dhcp server"),
    Part("Windows Time", "w32time", (123,), "windows time( service)?", recognised="ntp"),
)
#: Ports where ``System`` doesn't speak HTTP, and those where it does, but not for IIS.
_NOT_HTTP = frozenset(port for part in PARTS if part.name in ("SMB", "NFS") for port in part.ports) | {137, 138, 1701, 1723}
_NOT_IIS = frozenset({*WINRM.ports, 2869, 5357, 5358, 10243})
#: Where a web application answers through IIS.
_WEB = frozenset({80, 443})


# --- what is known of an agent ------------------------------------------------------------------------


class Listener(NamedTuple):
    """A socket on one of its ports."""

    address: str
    process: str = ""
    pid: Optional[int] = None


class Service(NamedTuple):
    """A running service. ``program``: the file it runs, without arguments."""

    id: str
    program: str = ""


class Process(NamedTuple):
    name: str
    parent: Optional[int] = None
    started: str = ""


class Package(NamedTuple):
    name: str
    version: str = ""
    folder: str = ""
    #: What installed it: ``deb``, ``rpm``, ``win``, ``pypi``…
    kind: str = ""


@dataclass
class Host:
    """What the inventory says of an agent, cut down to what the rules need."""

    windows: bool = False
    #: The version of Windows, for its parts.
    version: str = ""
    listeners: Dict[Port, List[Listener]] = field(default_factory=dict)
    #: Which processes that the scan's words are about listen anywhere, and on which port.
    elsewhere: List[Tuple[str, Port]] = field(default_factory=list)
    #: The running services of Windows, by process ID.
    services: Dict[int, List[Service]] = field(default_factory=dict)
    processes: Dict[int, Process] = field(default_factory=dict)
    packages: List[Package] = field(default_factory=list)
    #: Those of the scanned addresses that are on its network cards.
    addresses: Set[str] = field(default_factory=set)
    #: Whether any listening port of it is listed at all.
    has_ports: bool = False

    def running(self, pattern: str) -> Optional[str]:
        """The service with such a name that runs, if there is one."""
        names = (service.id for services in self.services.values() for service in services)
        return next((name for name in sorted(names) if matches(pattern, name)), None)

    @property
    def reports_services(self) -> bool:
        """Whether the inventory has its services of Windows, so that one that isn't among them doesn't run."""
        return self.running(ALWAYS_RUNNING) is not None

    def services_of(self, pid: Optional[int], process: str) -> List[Service]:
        """The services in a process. Those whose program has another name are from before it got the ID."""
        services = sorted(self.services.get(pid or 0, ()))
        return [service for service in services if not (process and service.program) or _file(service.program) == process.casefold()]

    def parents(self, listener: Listener) -> Iterator[Tuple[int, Process]]:
        """The process's parents, the nearest first."""
        child = self.processes.get(listener.pid or 0)
        if child is None or (self.windows and listener.process and child.name.casefold() != listener.process.casefold()):
            return
        for _ in range(MAX_PARENTS):
            parent = self.processes.get(child.parent or 0)
            # Windows gives a dead process's ID to a new one, and its children keep it as their parent's.
            if parent is None or (self.windows and parent.started and child.started and parent.started > child.started):
                return
            yield child.parent or 0, parent
            child = parent


class Seen(NamedTuple):
    """An open port, as the scan saw it. ``address``: the one that was scanned, when it is known."""

    address: str
    port: Port
    #: What Nmap recognised: its service and its product.
    name: str = ""
    product: str = ""

    def recognised(self, pattern: str) -> Optional[str]:
        """The scan's word that fits the pattern, if there is one."""
        return next((word for word in (self.product, self.name) if word and matches(pattern, word)), None)


# --- what was found -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Software:
    name: str
    #: How it was found, and what by.
    method: str
    evidence: Dict[str, Any]
    #: Its packages, or the part of Windows it is.
    packages: Tuple[Package, ...] = ()
    part: Optional[Part] = None

    @property
    def identity(self) -> str:
        """The same for one agent's software on all its ports, and after an update."""
        names = [self.name, *sorted({package.name for package in self.packages})]
        return hashlib.sha256("\0".join(names).encode("utf-8", "replace")).hexdigest()


@dataclass(frozen=True)
class Traced:
    """The software behind a port, and why it isn't known, or not all of it."""

    software: Tuple[Software, ...] = ()
    problem: Optional[str] = None
    #: What goes with the problem.
    evidence: Dict[str, Any] = field(default_factory=dict)


def _known(**evidence: Any) -> Dict[str, Any]:
    return {name: value for name, value in evidence.items() if value not in (None, "", False)}


# --- tracing ------------------------------------------------------------------------------------------


def trace(seen: Seen, host: Host) -> Traced:
    """The software behind an open port of an agent."""
    listeners = nearest(host.listeners.get(seen.port, ()), seen.address)
    answers = [_sharing(seen, host, together) for together in listeners]
    if len(answers) > 1:
        # Each on an address of its own, and only the scan can say which of them the port leads to.
        answers = [one for one in answers if _is_recognised(seen, one)] or answers
    software = {one.identity: one for answer in answers for one in answer.software}
    unknown = min((one for one in answers if one.problem), key=lambda one: one.problem != CONTAINER, default=Traced())
    if software or unknown.problem == CONTAINER:
        return Traced(tuple(software.values()), unknown.problem, unknown.evidence)
    recognised = _by_scan(seen, host, listeners[0][0] if listeners else None)
    if recognised:
        return Traced(tuple(recognised))
    if unknown.problem:
        return unknown
    if not host.has_ports:
        return Traced(problem=NO_INVENTORY)
    return Traced(problem=NOT_LISTENING, evidence=_known(own_address=seen.address in host.addresses))


def nearest(listeners: Iterable[Listener], address: str) -> List[List[Listener]]:
    """Of several that listen on a port, each on an address of its own: those on the scanned address, else those on
    every address, else the rest, address by address. One of each process, those with a name first."""
    # ``::`` takes IPv4 too, unless something else listens on ``0.0.0.0``.
    order = (address, "::", "0.0.0.0") if ":" in address else (address, "0.0.0.0", "::")

    def fit(listener: Listener) -> int:
        return order.index(listener.address) if listener.address in order else len(order)

    listeners = sorted(listeners, key=lambda one: one.address)
    best = min(map(fit, listeners), default=0)
    found: Dict[Tuple[str, Optional[int]], Listener] = {}
    for listener in listeners:
        if fit(listener) == best:
            found.setdefault((listener.process, listener.pid), listener)
    near = sorted(found.values(), key=lambda one: (one.address, not one.process, one.process, one.pid or 0))
    return [list(together) for _, together in groupby(near, key=lambda one: one.address)]


def _sharing(seen: Seen, host: Host, listeners: Sequence[Listener]) -> Traced:
    """Of processes that share a socket, the one that is known: ``systemd`` holds it for ``sshd``."""
    answers = [_windows(seen, host, listener) if host.windows else _linux(seen, host, listener) for listener in listeners]
    return next((one for one in answers if one.software or one.problem == CONTAINER), answers[0])


def _is_recognised(seen: Seen, answer: Traced) -> bool:
    """Whether the scan's word is about any of the software."""
    words = {product.name: product.recognised for product in PRODUCTS}
    return any(seen.recognised(one.part.recognised if one.part else words.get(one.name, "")) for one in answer.software)


def _windows(seen: Seen, host: Host, listener: Listener) -> Traced:
    process, number = listener.process, seen.port[1]
    if listener.pid == SYSTEM_PID or process.casefold() == "system":
        return _in_system(seen, host)
    if not process and not listener.pid:
        return Traced(problem=NO_PROCESS)

    services = host.services_of(listener.pid, process)
    found = [
        Software(part.name, SERVICE, _known(process=process, service=service.id), part=part)
        for part in PARTS
        for service in services
        if part.services and matches(part.services, service.id) and comes_with_windows(service.program)
        # Older versions of Windows put many services in one process.
        and (len(services) == 1 or number in part.ports)
    ]
    if found:
        return Traced(tuple({software.name: software for software in found}.values()))
    for service in services:
        packages = _in_folder(service.program, host.packages)
        if packages:
            return Traced((_packaged(packages, SERVICE, _known(process=process, service=service.id)),))
    by_name = _by_name(host, process) or list(_without_services(seen, host, process))
    named = {package for software in by_name for package in software.packages}
    for pid, parent in host.parents(listener):
        for service in host.services_of(pid, parent.name):
            packages = _in_folder(service.program, host.packages)
            # A service that deploys others can have started a program that isn't its own.
            if packages and (not by_name or named.intersection(packages)):
                return Traced((_packaged(packages, PARENT, _known(process=process, service=service.id)),))
    if by_name:
        return Traced(tuple(by_name))
    # Of several services in one process, nothing says which it is.
    evidence = _known(process=process, service=services[0].id if len(services) == 1 else None)
    return Traced(problem=_unnamed(process) if host.reports_services or not process else NO_SERVICES, evidence=evidence)


def _without_services(seen: Seen, host: Host, process: str) -> Iterator[Software]:
    """The part of Windows that a process answers for, on an agent that reports no services."""
    if host.reports_services or not matches(_OF_WINDOWS, process):
        return
    for part in PARTS:
        word = seen.recognised(part.recognised) if part.recognised else None
        if not part.in_system and (word or seen.port[1] in part.ports):
            yield Software(part.name, NAME, _known(process=process, recognised=word), part=part)


def _in_system(seen: Seen, host: Host) -> Traced:
    """What Windows' kernel answers for on a port, from the web application down to the driver."""
    number, told = seen.port[1], host.reports_services
    web = number in _WEB
    runs = host.running(IIS.services) if web else None
    word = seen.recognised(IIS.recognised) if number not in _NOT_HTTP | _NOT_IIS else None

    found: List[Software] = []
    for product in PRODUCTS if runs or word or (web and not told) else ():
        service = host.running(product.behind_iis)
        packages = _installed(host, product) if service or (product.behind_iis and not told) else ()
        if packages:
            found.append(Software(product.name, SYSTEM, _known(process="System", service=service), packages))
    parts = [(part, host.running(part.services)) for part in PARTS if part.in_system and number in part.ports]
    # Without a word about its services, the port says it, unless several share it.
    parts = [(part, service) for part, service in parts if service or not (told or web)]
    found += [Software(part.name, SYSTEM, _known(process="System", service=service), part=part) for part, service in parts]
    if runs or word:
        found.append(Software(IIS.name, SYSTEM, _known(process="System", service=runs, recognised=None if runs else word), part=IIS))
    if number not in _NOT_HTTP:
        found.append(Software(HTTP_SYS.name, SYSTEM, {"process": "System"}, part=HTTP_SYS))

    if parts or ((runs or word) and (told or not web)):
        return Traced(tuple(found))
    # Any program can have the driver answer for it. Without the services, several of Windows' own could be on 443.
    return Traced(tuple(found), HANDS_OVER if told else NO_SERVICES, {"process": "System"})


def _linux(seen: Seen, host: Host, listener: Listener) -> Traced:
    process = listener.process
    if not process:
        return Traced(problem=NO_PROCESS)
    if _for_a_container(seen, host, listener):
        return Traced(problem=CONTAINER, evidence={"process": process})
    found = _by_name(host, process)
    if not found and not says_nothing(process):
        same = tuple(package for package in host.packages if package.name.casefold() == process.casefold())
        found = [Software(process, NAME, {"process": process}, same)] if same else []
    return Traced(tuple(found)) if found else Traced(problem=_unnamed(process), evidence={"process": process})


def _for_a_container(seen: Seen, host: Host, listener: Listener) -> bool:
    """Whether what answers is in a container. Docker holds the ports of a swarm itself, and all of them without its proxy."""
    if matches(DOCKER.processes, listener.process):
        return seen.port[1] not in _OF_DOCKER and not seen.recognised(DOCKER.recognised)
    if matches(f"{_CONTAINER_PROXIES}|{_CONTAINER_RUNTIMES}", listener.process):
        return True
    return any(matches(_CONTAINER_RUNTIMES, parent.name) for _, parent in host.parents(listener))


def _by_name(host: Host, process: str) -> List[Software]:
    """The products with such a process that are installed: MariaDB can be ``mysqld`` too."""
    products = [product for product in PRODUCTS if matches(product.processes, process)]
    installed = [(product, _installed(host, product)) for product in products]
    return [Software(product.name, NAME, {"process": process}, packages) for product, packages in installed if packages]


def _by_scan(seen: Seen, host: Host, listener: Optional[Listener]) -> List[Software]:
    """What the scan recognised, when the agent has it too."""
    if listener is None:
        # Nothing listens on the scanned address itself: the agent passes the port on, to a container or a machine.
        return [] if seen.address in host.addresses else list(_on_another_port(seen, host))
    if not says_nothing(listener.process):
        return []
    found = []
    for product in PRODUCTS:
        word = seen.recognised(product.recognised) if product.recognised else None
        # A program that something else runs is never what its interpreter isn't: Java doesn't run NGINX.
        fits = matches(product.runs_in, listener.process) if matches(_INTERPRETERS, listener.process) else not product.runs_in
        packages = _installed(host, product) if word and fits else ()
        if packages:
            found.append(Software(product.name, SCAN, _known(recognised=word, process=listener.process), packages))
    return found


def _on_another_port(seen: Seen, host: Host) -> Iterator[Software]:
    """What the scan recognised, and the agent answers with on a port with another number."""
    for product in PRODUCTS:
        word = seen.recognised(product.recognised) if product.recognised else None
        packages = _installed(host, product) if word else ()
        if not packages:
            continue
        pattern = f"{product.processes}|{product.runs_in}" if product.runs_in else product.processes
        ports = sorted(port for process, port in host.elsewhere if port[0] == seen.port[0] and matches(pattern, process))
        if ports:
            process = next(process for process, port in sorted(host.elsewhere) if port == ports[0] and matches(pattern, process))
            yield Software(product.name, SCAN, {"recognised": word, "process": process, "port": ports[0][1]}, packages)
    for part in PARTS if host.windows else ():
        word = seen.recognised(part.recognised) if part.recognised else None
        service = host.running(part.services or IIS.services) if word else None
        if service:
            yield Software(part.name, SCAN, {"recognised": word, "service": service}, part=part)


def says_nothing(process: str) -> bool:
    """Whether a process listens for something with another name."""
    return not process or matches(_STARTERS, process) or matches(_INTERPRETERS, process)


def _unnamed(process: str) -> str:
    """Why a process doesn't lead to its software."""
    if not process:
        return NO_PROCESS
    return HANDS_OVER if matches(_STARTERS, process) else INTERPRETER if matches(_INTERPRETERS, process) else NO_PACKAGE


# --- packages -----------------------------------------------------------------------------------------


def _installed(host: Host, product: Product) -> Tuple[Package, ...]:
    named = (package for package in host.packages if matches(product.packages, package.name))
    return tuple(package for package in named if package.kind not in _LIBRARIES and not _FOR_CLIENTS.search(package.name))


def _packaged(packages: Tuple[Package, ...], method: str, evidence: Dict[str, Any]) -> Software:
    """Software found by its folder, under the product's name when that is known."""
    first = packages[0].name
    name = next((product.name for product in PRODUCTS if matches(product.packages, first)), first)
    return Software(name, method, evidence, packages)


_PROGRAM = re.compile(r'\s*(?:"([^"]+)"|(.+?\.(?:exe|com|bat|cmd|sys))(?=\s|$)|(\S+)\s*$)', re.IGNORECASE)
_WINDOWS = re.compile(
    r"(?:[a-z]:\\windows|\\systemroot|%(?:systemroot|windir)%|\\\?\?\\[a-z]:\\windows|system32|syswow64)\\",
    re.IGNORECASE,
)
#: Folders of many programs, which a careless installer calls its own.
_SHARED = re.compile(
    r"[a-z]:|[a-z]:\\(?:windows(?:\\(?:system32|syswow64|installer))?|program files(?: \(x86\))?(?:\\common files)?|programdata|users)",
    re.IGNORECASE,
)


def program(command: str) -> str:
    """The file that a Windows service runs, from its command line. The arguments can hold passwords: what can't be told
    apart from them is left out too."""
    found = _PROGRAM.match(command or "")
    return next((part.strip() for part in found.groups() if part), "") if found else ""


def _file(path: str) -> str:
    return re.split(r"[\\/]", path)[-1].casefold()


def comes_with_windows(path: str) -> bool:
    """Whether a program is one of Windows' own. True when it isn't known: then the service's name has to do."""
    return not path or _WINDOWS.match(path) is not None


def _folder(path: str) -> str:
    return path.strip().strip('"').replace("/", "\\").rstrip("\\").casefold()


def _in_folder(path: str, packages: Iterable[Package]) -> Tuple[Package, ...]:
    """The packages in whose folder a program is, those with the innermost folder."""
    inside: Dict[int, List[Package]] = {}
    for package in packages:
        folder = _folder(package.folder)
        if folder and not _SHARED.fullmatch(folder) and _folder(path).startswith(f"{folder}\\"):
            inside.setdefault(len(folder), []).append(package)
    return tuple(sorted(inside[max(inside)])) if inside else ()


# --- what to ask for ----------------------------------------------------------------------------------


def product_patterns(seen: Seen, host: Host) -> Tuple[Set[str], Set[str]]:
    """The packages ``trace`` needs for a port, as patterns for their names and as names. More does no harm."""
    processes = {listener.process for listener in host.listeners.get(seen.port, ()) if listener.process}
    patterns = {
        product.packages
        for product in PRODUCTS
        if (product.recognised and seen.recognised(product.recognised))
        or any(matches(product.processes, process) for process in processes)
        or (product.behind_iis and host.windows and (host.running(product.behind_iis) or not host.reports_services))
    }
    return patterns, set() if host.windows else {process for process in processes if not says_nothing(process)}


def needs_folders(seen: Seen, host: Host) -> bool:
    """Whether ``trace`` needs the folders of the agent's packages for a port: a service of the process, or of one of
    its parents, doesn't come with Windows."""
    if not host.windows:
        return False
    pids = [pid for one in host.listeners.get(seen.port, ()) for pid in (one.pid, *(pid for pid, _ in host.parents(one)))]
    return any(not comes_with_windows(service.program) for pid in pids for service in host.services.get(pid or 0, ()))


def recognised_processes(seen: Seen) -> Set[str]:
    """Patterns for the processes that the scan's words are about."""
    products = [product for product in PRODUCTS if product.recognised and seen.recognised(product.recognised)]
    return {f"{product.processes}|{product.runs_in}" if product.runs_in else product.processes for product in products}


#: The services of Windows that ``trace`` looks for whatever process they are in.
NAMED_SERVICES: Tuple[str, ...] = tuple(
    sorted({part.services for part in PARTS if part.services} | {product.behind_iis for product in PRODUCTS if product.behind_iis}),
)


# --- vulnerabilities ----------------------------------------------------------------------------------


class Listed(NamedTuple):
    """A vulnerability, as Wazuh lists it for an agent."""

    cve: str
    #: Whether it is Windows', or a package's.
    of_system: bool
    package: str
    version: str = ""
    #: ``critical`` to ``low``. None while Wazuh has no rating.
    severity: Optional[str] = None
    cvss: Optional[float] = None
    description: str = ""
    #: The version that no longer has it.
    fixed_in: Optional[str] = None
    detected_at: Any = None
    #: What installed the package, as in ``Package``.
    kind: str = ""


def listed_for(software: Software, listed: Iterable[Listed]) -> List[Listed]:
    """The software's own of an agent's vulnerabilities, each once."""
    found: Dict[str, Listed] = {}
    for one in sorted(listed, key=lambda one: (one.cve, one.package, one.version)):
        if one.of_system == (software.part is not None) and one.cve not in found and _is_its(software, one):
            found[one.cve] = one
    return list(found.values())


def _is_its(software: Software, one: Listed) -> bool:
    if software.part is not None:
        return is_about(software.part, one.description)
    # A library can have a server's name.
    kinds = {package.kind for package in software.packages if package.name == one.package}
    return bool(kinds) and (not one.kind or "" in kinds or one.kind in kinds)


@lru_cache(maxsize=256)
def _words(phrases: str) -> "re.Pattern[str]":
    return re.compile(rf"(?<![a-z0-9])(?:{phrases})(?![a-z0-9])", re.IGNORECASE)


def is_about(part: Part, description: str) -> bool:
    """Whether a vulnerability's description names a part of Windows."""
    if part.not_described:
        description = _words(part.not_described).sub(" ", description)
    return _words(part.described).search(description) is not None


def description_pattern(part: Part) -> str:
    """A pattern for the indexer that finds at least the descriptions ``is_about`` takes."""
    return f".*({part.described}).*"


_FIXED = re.compile(r"Package less than (?!or equal to )(.+)")


def fixed_in(condition: str) -> Optional[str]:
    """The version that no longer has a vulnerability, from Wazuh's reason for listing it. None when it names none."""
    found = _FIXED.fullmatch(condition or "")
    return found[1].strip() or None if found else None


def versions(software: Software, vulnerabilities: Sequence[Listed]) -> List[str]:
    """The software's versions. The inventory can keep a package's old one beside the new one: then what its vulnerabilities
    are listed for is the one that counts."""
    listed = {one.version for one in vulnerabilities}
    installed: Dict[str, Set[str]] = {}
    for package in software.packages:
        installed.setdefault(package.name, set()).add(package.version)
    return sorted({version for theirs in installed.values() for version in (theirs & listed or theirs) if version})
