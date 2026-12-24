"""Which software an agent runs, worked out from Wazuh's inventory of it (#1434). Pure.

``SOFTWARE`` is the whole list: tags only come from it, so an endpoint can't invent one. (Two more say where an
agent can be reached: ``PUBLIC_IP``, and ``EXPOSED``, which external scans decide.)

Software counts when one of its services is running, or when its process holds a listening TCP port.
Installed isn't enough. Agents older than Wazuh 4.14 report no services, so their ports are all there is;
ports also find what runs without a service. A container's processes don't hold the host's ports, so they
never pass for the host's own.

The patterns are regular expressions that the indexer's ``regexp`` query and Python (``PATTERN_FLAGS``) read
the same way, both ignoring case: what is asked for and what counts are one definition. So no ``\\d``, no
anchors, no lookarounds, and in brackets a hyphen comes first (the indexer takes ``_-]`` for a range).
"""

import ipaddress
import re
from dataclasses import dataclass
from dataclasses import field
from dataclasses import replace
from functools import lru_cache
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Mapping
from typing import Optional
from typing import Sequence
from typing import Tuple

from app.agents.asset_context.utils import text

#: How far an agent could be checked.
FULL = "full"
NO_SERVICES = "no_services"
NO_INVENTORY = "none"
AMBIGUOUS = "ambiguous"
UNCHECKED = "unchecked"

#: A tag goes once the agent has reported on this many days without the software.
MISSING_DAYS = 7
#: What one tag's evidence names at most.
NAMES_MAX = 5
PORTS_MAX = 5
NAME_MAX = 64

#: Runs on every Windows machine, and on every Linux one with systemd: an agent that doesn't report it
#: didn't report its services, or only some of them.
ALWAYS_RUNNING = "rpcss|systemd-journald"

PATTERN_FLAGS = re.IGNORECASE | re.ASCII | re.DOTALL

#: A tag: its key, and its value ('' for a label).
Tag = Tuple[str, str]


@dataclass(frozen=True)
class Software:
    key: str
    value: str = ""
    #: What the evidence calls it, when not by the value.
    name: str = ""
    services: str = ""
    processes: str = ""
    #: Only these ports of the process count, and it has to hold them all.
    ports: Tuple[int, ...] = ()
    #: False: the process only says which ports the running service answers on.
    process_is_enough: bool = True
    #: Its server package, for the version.
    packages: str = ""

    @property
    def tag(self) -> Tag:
        return self.key, self.value


_MYSQL = Software(
    "database",
    "MySQL",
    services="mysql[0-9]*|mysqld|mysqld?@.+",
    processes=r"mysqld(\.exe)?",
    packages="mysql-server(-[0-9.]+)?|mysql-community-server|mysql server [0-9.]+",
)
_MARIADB = Software(
    "database",
    "MariaDB",
    services="mariadb[0-9]*|mariadb@.+",
    processes=r"mariadbd(\.exe)?",
    packages="mariadb-server(-[0-9.]+)?|mariadb [0-9.]+.*",
)
#: MariaDB up to 10.4 runs as mysqld, and its older Windows installers call the service MySQL.
_OLD_MARIADB = replace(
    _MARIADB,
    services=f"{_MARIADB.services}|{_MYSQL.services}",
    processes=f"{_MARIADB.processes}|{_MYSQL.processes}",
)

SOFTWARE: Tuple[Software, ...] = (
    Software("domain-controller", name="Domain controller", services="ntds|samba-ad-dc", processes=r"lsass\.exe", ports=(88, 389)),
    Software(
        "database",
        "SQL Server",
        # A named instance is MSSQL$NAME. Windows' own internal database has a # in its name.
        services=r"mssqlserver|mssql\$[^#]+|mssql-server",
        processes=r"sqlservr(\.exe)?",
        packages="mssql-server|sql server 20[0-9][0-9]( r2)? database engine services",
    ),
    _MYSQL,
    _MARIADB,
    Software(
        "database",
        "PostgreSQL",
        services="postgresql|postgresql[-@].+",
        processes=r"postgres(\.exe)?|postmaster",
        packages="postgresql-[0-9.]+|postgresql[0-9]*-server|postgresql [0-9.]+.*",
    ),
    Software("database", "Oracle", services="oracleservice.+", processes=r"tnslsnr(\.exe)?"),
    Software(
        "database",
        "MongoDB",
        services="mongod|mongodb",
        processes=r"mongod(\.exe)?",
        packages="mongodb-org-server|mongodb-server|mongodb [0-9.]+.*",
    ),
    # http.sys holds IIS's ports, and those of other Windows services too.
    Software("web-server", "IIS", services="w3svc", processes="system", ports=(80, 443), process_is_enough=False),
    Software(
        "web-server",
        "Apache",
        services=r"apache[0-9.]+|apache2@.+|httpd(@.+)?",
        processes=r"apache2|httpd(\.exe)?",
        packages="apache2|httpd|apache http server [0-9.]+.*",
    ),
    Software("web-server", "NGINX", services="nginx", processes=r"nginx(\.exe)?", packages="nginx"),
    Software(
        "app-server",
        "Tomcat",
        services="tomcat.*",
        processes=r"tomcat[0-9]+\.exe",
        packages="tomcat[0-9]*|apache tomcat [0-9.]+.*",
    ),
    Software("dns-server", name="DNS server", services="dns|named|named-chroot|bind9", processes=r"dns\.exe|named"),
    Software("dhcp-server", name="DHCP server", services="dhcpserver|isc-dhcp-server|dhcpd|kea-dhcp4(-server)?"),
    Software(
        "mail-server",
        "Exchange",
        services="msexchangetransport",
        processes=r"edgetransport\.exe",
        packages="microsoft exchange server 20[0-9][0-9].*",
    ),
    Software("certificate-authority", name="Certificate authority", services="certsvc", processes=r"certsrv\.exe"),
    Software("virtualization-host", "Hyper-V", services="vmms", processes=r"vmms\.exe"),
    Software("container-host", "Docker", services="docker", processes="docker-proxy", packages=r"docker-ce|docker\.io|moby-engine"),
)

#: A public IPv4 address on a network card, and a TCP port listening on it.
PUBLIC_IP: Tag = ("public-ip", "")
#: A port that external scans found open, and the agent answers on it (#1468). Nothing in the inventory says so.
EXPOSED: Tag = ("internet-exposed", "")
#: What the evidence of ``EXPOSED`` names at most, and how many of each one's ports.
ADDRESSES_MAX = 5

_NAMES: Dict[Tag, str] = {
    PUBLIC_IP: "Public IP",
    EXPOSED: "Exposed to the internet",
    **{software.tag: software.name or software.value for software in SOFTWARE},
}


@dataclass
class Inventory:
    """What the inventory says about one agent, cut down to what the list needs."""

    platform: str = ""
    #: The Wazuh clusters that report an agent with this id and name.
    clusters: List[str] = field(default_factory=list)
    #: Running services.
    services: List[str] = field(default_factory=list)
    #: Listening TCP ports of the listed processes: process, address, port.
    listeners: List[Tuple[str, str, int]] = field(default_factory=list)
    #: Server packages: name, version.
    packages: List[Tuple[str, str]] = field(default_factory=list)
    public_addresses: List[str] = field(default_factory=list)
    #: TCP ports listening on a public address or on every address.
    public_ports: List[int] = field(default_factory=list)
    #: Whether any listening TCP port, or any IPv4 address, is reported at all.
    has_ports: bool = False
    has_addresses: bool = False


@lru_cache(maxsize=65_536)
def matches(pattern: str, name: str) -> bool:
    return bool(pattern) and re.fullmatch(pattern, name, PATTERN_FLAGS) is not None


def inventory_status(inventory: Optional[Inventory]) -> str:
    if inventory is None:
        return NO_INVENTORY
    if len(set(inventory.clusters)) > 1:
        return AMBIGUOUS
    # Nothing in the list runs as a service on macOS.
    if inventory.platform == "darwin" or any(matches(ALWAYS_RUNNING, name) for name in inventory.services):
        return FULL
    return NO_SERVICES


def is_public_ipv4(address: Any) -> bool:
    try:
        ip = ipaddress.IPv4Address(str(address))
    except ValueError:
        return False
    return ip.is_global and not ip.is_multicast


# ── finding ──────────────────────────────────────────────────────────────────────────────────────


def find_software(inventory: Inventory) -> Dict[Tag, dict]:
    """The agent's automatic tags, each with its evidence (``describe`` puts it into words)."""
    found = {}
    for software in _candidates(inventory):
        services = [name for name in inventory.services if matches(software.services, name)]
        held = [
            (process, address, port)
            for process, address, port in inventory.listeners
            if matches(software.processes, process) and (not software.ports or port in software.ports)
        ]
        by_process = software.process_is_enough and held and set(software.ports) <= {port for _, _, port in held}
        if services or by_process:
            found[software.tag] = _evidence(
                services=_reported(services),
                processes=[] if services else _reported(process for process, _, _ in held),
                listening=[(address, port) for _, address, port in held],
                version=_version(software, inventory),
            )
    if inventory.public_addresses and inventory.public_ports:
        found[PUBLIC_IP] = _evidence(
            addresses=sorted(set(inventory.public_addresses))[:NAMES_MAX],
            listening=[("", port) for port in inventory.public_ports],
        )
    return found


def _candidates(inventory: Inventory) -> Sequence[Software]:
    """The list. On an agent with MariaDB and no MySQL package, MySQL's names are MariaDB's."""
    mariadb = (
        any(matches(_MARIADB.services, name) for name in inventory.services)
        or any(matches(_MARIADB.processes, process) for process, _, _ in inventory.listeners)
        or _installed(_MARIADB, inventory)
    )
    if not mariadb or _installed(_MYSQL, inventory):
        return SOFTWARE
    return [_OLD_MARIADB if software is _MARIADB else software for software in SOFTWARE if software is not _MYSQL]


def _installed(software: Software, inventory: Inventory) -> bool:
    return any(matches(software.packages, name) for name, _ in inventory.packages)


def _version(software: Software, inventory: Inventory) -> str:
    """The version of its package; '' when there is none, or several and nothing says which one runs."""
    versions = set()
    for name, version in inventory.packages:
        if matches(software.packages, name):
            # "SQL Server 2022 Database Engine Services" keeps its first version number through updates.
            year = re.search(r"\b20[0-9]{2}(?: R2)?\b", name)
            number = re.match(r"(?:[0-9]+:)?([0-9]+(?:\.[0-9]+)*)", version)
            versions.add(year.group() if year else number.group(1) if number else "")
    versions.discard("")
    return text.reported(versions.pop(), NAME_MAX) if len(versions) == 1 else ""


def _reported(names: Iterable[str]) -> List[str]:
    unique = {name.casefold(): name for name in (text.reported(name, NAME_MAX) for name in names) if name}
    return [unique[folded] for folded in sorted(unique)][:NAMES_MAX]


def _evidence(listening: Iterable[Tuple[str, int]] = (), **details: Any) -> dict:
    """What the tag's row keeps. Ports that only answer on the machine itself count when there are no others."""
    listening = list(listening)
    network = sorted({port for address, port in listening if not is_loopback(address)})
    ports = network or sorted({port for _, port in listening})
    evidence = {
        **details,
        "ports": ports[:PORTS_MAX],
        "more_ports": len(ports[PORTS_MAX:]),
        "local": bool(ports) and not network,
    }
    return {name: value for name, value in evidence.items() if value}


@lru_cache(maxsize=4096)
def is_loopback(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return (getattr(ip, "ipv4_mapped", None) or ip).is_loopback


def exposed_evidence(reached: Mapping[str, Iterable[Tuple[str, int]]]) -> dict:
    """What the ``EXPOSED`` tag's row keeps. ``reached``: the addresses and websites the agent answers on, each with
    its ports (``tcp`` or ``udp``, and the number)."""

    def in_order(place: str) -> Tuple[int, int, str]:
        try:
            ip = ipaddress.ip_address(place)
        except ValueError:
            return 7, 0, place  # after every address
        return ip.version, int(ip), place

    places = [
        {"at": place, "ports": [f"UDP {port}" if transport == "udp" else port for transport, port in sorted(reached[place])]}
        for place in sorted(reached, key=in_order)
    ]
    shown = [
        {"at": place["at"], "ports": place["ports"][:PORTS_MAX], "more_ports": len(place["ports"][PORTS_MAX:])}
        for place in places[:ADDRESSES_MAX]
    ]
    return {"reached": shown, "more_reached": len(places[ADDRESSES_MAX:])}


def listens_on_network(evidence: dict) -> Optional[bool]:
    """Whether the software answers other machines; None when no port of it is known."""
    return not evidence.get("local") if evidence.get("ports") else None


# ── missing ──────────────────────────────────────────────────────────────────────────────────────


def could_be_found(evidence: dict, inventory: Inventory) -> bool:
    """Whether the inventory would show the software if it still ran, going by how it was found. Without
    this, missing data would read as software that is gone."""
    if evidence.get("services"):
        return inventory_status(inventory) == FULL
    if evidence.get("addresses"):
        return inventory.has_addresses and inventory.has_ports
    return inventory.has_ports


# ── words ────────────────────────────────────────────────────────────────────────────────────────


def describe(key: str, value: str, evidence: dict, missing_days: int = 0) -> str:
    """A tag's evidence as a sentence, in the past tense while the software is missing: ``PostgreSQL 17.12:
    postgresql-x64-17 is running and listens on port 5432``."""
    if (key, value) == EXPOSED:
        return _describe_exposed(evidence)
    addresses, services = evidence.get("addresses"), evidence.get("services")
    names = addresses or services or evidence.get("processes") or []
    ports = evidence.get("ports") or []
    port_count = len(ports) + int(evidence.get("more_ports") or 0)
    ports_text = f"port{'s' if port_count > 1 else ''} {_list(ports, port_count)}"
    several = len(names) > 1
    if missing_days:
        be, listen, ports_listen = "were" if several else "was", "listened", "listened"
    else:
        be, listen = ("are", "listen") if several else ("is", "listens")
        ports_listen = "listen" if port_count > 1 else "listens"

    if addresses:
        cards, them = ("network cards", "them") if several else ("a network card", "it")
        facts = f"{be} on {cards}, and {ports_text} {ports_listen} on {them}"
    else:
        facts = " and ".join([f"{be} running"] * bool(services) + [f"{listen} on {ports_text}"] * bool(ports))
        if evidence.get("local"):
            facts += ", on this machine only"
    title = " ".join(part for part in (_NAMES.get((key, value)) or value or key, evidence.get("version")) if part)
    sentence = f"{title}: {_list(names)} {facts}"
    if not missing_days:
        return sentence
    days = "day" if missing_days == 1 else f"{missing_days} days"
    return f"{sentence}. Not found on the last {days} the agent reported; the tag goes after {MISSING_DAYS} days"


def _describe_exposed(evidence: dict) -> str:
    """``Exposed to the internet: external scans reach it at 203.0.113.10 on ports 80 and 443``."""
    places = []
    for place in evidence.get("reached") or []:
        count = len(place["ports"]) + place["more_ports"]
        places.append(f"at {place['at']} on port{'s' if count > 1 else ''} {_list(place['ports'], count)}")
    if evidence.get("more_reached"):
        places.append(f"at {evidence['more_reached']} more address{'es' if evidence['more_reached'] > 1 else ''}")
    return f"{_NAMES[EXPOSED]}: external scans reach it {', and '.join(places)}"


def _list(items: Sequence[Any], count: Optional[int] = None) -> str:
    """``80``, ``80 and 443``, or ``22, 80, 443 and 6 more``."""
    words = [str(item) for item in items]
    if count and count > len(words):
        words.append(f"{count - len(words)} more")
    return " and ".join(part for part in (", ".join(words[:-1]), words[-1]) if part) if words else ""
