"""What Wazuh knows of the software on agents' ports, and what it lists as vulnerable in it (#1468), for the rules in
``utils/port_software.py``.

Only what a port makes interesting is read: its sockets, the processes behind them up to the service that started them,
the packages those could be, and the vulnerabilities of just that software. An agent has hundreds of each.

**A process's arguments can hold passwords**, so they are never asked for. A service of Windows has its program and its
arguments in one field: they are cut off as soon as it is read, and nothing logs it.

**A document names its agent by Wazuh id and host name** (``agent_facts.py``). When two Wazuh clusters report one, nothing
says whose software it is. The caller leaves out the agents that share both with another one.

**All of it is read, or ``read_software`` raises**: half a list of vulnerabilities would look like good news.
"""

import asyncio
from collections import defaultdict
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from datetime import timezone
from typing import Any
from typing import Collection
from typing import Dict
from typing import Iterable
from typing import List
from typing import Mapping
from typing import Optional
from typing import Set

from app.agents.asset_context.services.inventory import LISTENING_TCP
from app.agents.asset_context.services.inventory import VULNERABILITIES
from app.agents.asset_context.services.inventory import Pair
from app.agents.asset_context.services.inventory import agents_with
from app.agents.asset_context.services.inventory import any_name
from app.agents.asset_context.services.inventory import documents
from app.agents.asset_context.utils.software import NAME_MAX
from app.agents.asset_context.utils.software import is_loopback
from app.agents.asset_context.utils.text import reported
from app.attack_surface.services.agent_facts import LISTENING_UDP
from app.attack_surface.services.agent_facts import _address
from app.attack_surface.services.agent_facts import _at
from app.attack_surface.utils.port_software import AMBIGUOUS
from app.attack_surface.utils.port_software import MAX_PARENTS
from app.attack_surface.utils.port_software import NAMED_SERVICES
from app.attack_surface.utils.port_software import SYSTEM_PID
from app.attack_surface.utils.port_software import Host
from app.attack_surface.utils.port_software import Listed
from app.attack_surface.utils.port_software import Listener
from app.attack_surface.utils.port_software import Package
from app.attack_surface.utils.port_software import Process
from app.attack_surface.utils.port_software import Seen
from app.attack_surface.utils.port_software import Service
from app.attack_surface.utils.port_software import Software
from app.attack_surface.utils.port_software import Traced
from app.attack_surface.utils.port_software import description_pattern
from app.attack_surface.utils.port_software import fixed_in
from app.attack_surface.utils.port_software import is_about
from app.attack_surface.utils.port_software import listed_for
from app.attack_surface.utils.port_software import needs_folders
from app.attack_surface.utils.port_software import product_patterns
from app.attack_surface.utils.port_software import program
from app.attack_surface.utils.port_software import recognised_processes
from app.attack_surface.utils.port_software import trace
from app.middleware.document_access import agent_pair_filters

#: How many agents one search is about, and so how much is in memory at once.
AGENTS = 250
#: The longest name that is kept.
TEXT_MAX = 255
SEVERITIES = ("critical", "high", "medium", "low")

_OF_SYSTEM = {"term": {"vulnerability.category": "OS"}}
_FIELDS = [
    "package.name",
    "package.version",
    "package.type",
    "vulnerability.id",
    "vulnerability.category",
    "vulnerability.severity",
    "vulnerability.score.base",
    "vulnerability.description",
    "vulnerability.detected_at",
    "vulnerability.scanner.condition",
]


@dataclass
class Known:
    """What was found out about an agent."""

    #: The version of Windows, for its parts.
    version: str = ""
    #: The software behind each of the ports asked about.
    ports: Dict[Seen, Traced] = field(default_factory=dict)
    #: All of it by its identity, and what Wazuh lists in it.
    software: Dict[str, Software] = field(default_factory=dict)
    listed: Dict[str, List[Listed]] = field(default_factory=dict)
    #: Whether Wazuh lists any vulnerability of the agent, in whatever it has.
    any_listed: bool = False


async def read_software(client: Any, asked: Mapping[Pair, Collection[Seen]]) -> Dict[Pair, Known]:
    """The software behind these ports of each agent, and its vulnerabilities. At most ``AGENTS`` of them at a time.
    Don't hold a transaction open: this can take a while."""
    hosts, ambiguous = await _read_hosts(client, asked)
    found: Dict[Pair, Known] = {}
    for pair, ports in asked.items():
        host = hosts.get(pair, Host())
        traced = {seen: Traced(problem=AMBIGUOUS) if pair in ambiguous else trace(seen, host) for seen in ports}
        software = {one.identity: one for behind in traced.values() for one in behind.software}
        found[pair] = Known(host.version, traced, software)
        await asyncio.sleep(0)
    await _read_vulnerabilities(client, {pair: known for pair, known in found.items() if known.software})
    return found


# --- the agent ------------------------------------------------------------------------------------------


def _number(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and value > 0 else None


def _any(clauses: Iterable[dict]) -> List[dict]:
    """One of them at least."""
    return [{"bool": {"should": list(clauses)}}]


async def _read_hosts(client: Any, asked: Mapping[Pair, Collection[Seen]]) -> Any:
    """What the inventory says of the agents, and those that two clusters report."""
    hosts: Dict[Pair, Host] = {}
    clusters: Dict[Pair, Set[str]] = defaultdict(set)
    fields = ("host.os.platform", "host.os.version", "wazuh.cluster.name")
    async for pair, source in documents(client, "system", agent_pair_filters(asked), *fields):
        windows = str(_at(source, "host.os.platform") or "").lower() == "windows"
        hosts[pair] = Host(windows=windows, version=reported(_at(source, "host.os.version") or "", TEXT_MAX))
        clusters[pair].add(str(_at(source, "wazuh.cluster.name") or ""))
    ambiguous = {pair for pair, names in clusters.items() if len(names) > 1}
    hosts = {pair: host for pair, host in hosts.items() if pair not in ambiguous}
    if hosts:
        await _read_sockets(client, hosts, asked)
        await _read_processes(client, hosts)
        await _read_services(client, {pair: host for pair, host in hosts.items() if host.windows})
        await _read_packages(client, hosts, asked)
    return hosts, ambiguous


def _socket(source: dict) -> Any:
    """The port a document is about, and what listens there."""
    transport = str(_at(source, "network.transport")).removesuffix("6")
    address = str(_at(source, "source.ip") or "")
    process = reported(_at(source, "process.name") or "", NAME_MAX)
    return (transport, int(_at(source, "source.port"))), Listener(
        _address(address) or address,
        process,
        _number(_at(source, "process.pid")),
    )


async def _read_sockets(client: Any, hosts: Dict[Pair, Host], asked: Mapping[Pair, Collection[Seen]]) -> None:
    """What listens on the ports. Of an agent with nothing there, also where else it runs what the scan recognised."""
    fields = ("network.transport", "process.name", "process.pid", "source.ip", "source.port")
    listening = (("tcp", LISTENING_TCP), ("udp", LISTENING_UDP))
    for transport, sockets in listening:
        numbers = sorted({seen.port[1] for pair in hosts for seen in asked[pair] if seen.port[0] == transport})
        if numbers:
            clauses = [*agent_pair_filters(hosts), *sockets, {"terms": {"source.port": numbers}}]
            async for pair, source in documents(client, "ports", clauses, *fields):
                port, listener = _socket(source)
                if not is_loopback(listener.address):
                    hosts[pair].listeners.setdefault(port, []).append(listener)

    absent = {pair: [seen for seen in asked[pair] if seen.port not in host.listeners] for pair, host in hosts.items()}
    absent = {pair: missing for pair, missing in absent.items() if missing}
    if not absent:
        return
    own = agent_pair_filters(absent)
    patterns = sorted({pattern for missing in absent.values() for seen in missing for pattern in recognised_processes(seen)})
    if patterns:
        held = [*_any({"bool": {"filter": sockets}} for _, sockets in listening), {"exists": {"field": "source.port"}}]
        async for pair, source in documents(client, "ports", [*own, *held, any_name("process.name", patterns)], *fields):
            port, listener = _socket(source)
            if not is_loopback(listener.address):
                hosts[pair].elsewhere.append((listener.process, port))
    addresses = sorted({seen.address for missing in absent.values() for seen in missing if seen.address})
    if addresses:
        async for pair, source in documents(client, "networks", [*own, {"terms": {"network.ip": addresses}}], "network.ip"):
            hosts[pair].addresses.add(_address(_at(source, "network.ip")) or "")
    for pair in await agents_with(client, "ports", [*own, *LISTENING_TCP]):
        hosts[pair].has_ports = True


async def _read_processes(client: Any, hosts: Dict[Pair, Host]) -> None:
    """The processes that listen, and their parents, a generation at a time."""

    def missing(host: Host, numbers: Iterable[Optional[int]]) -> Set[int]:
        # The first ones are the system's own.
        return {number for number in numbers if number and number > SYSTEM_PID and number not in host.processes}

    wanted = {pair: missing(host, (one.pid for found in host.listeners.values() for one in found)) for pair, host in hosts.items()}
    for _ in range(MAX_PARENTS + 1):
        wanted = {pair: numbers for pair, numbers in wanted.items() if numbers}
        if not wanted:
            return
        clauses = [*agent_pair_filters(wanted), {"terms": {"process.pid": sorted(set().union(*wanted.values()))}}]
        async for pair, source in documents(
            client,
            "processes",
            clauses,
            "process.name",
            "process.pid",
            "process.parent.pid",
            "process.start",
        ):
            number = _at(source, "process.pid")
            if number in wanted[pair]:
                name = reported(_at(source, "process.name") or "", NAME_MAX)
                parent, started = _number(_at(source, "process.parent.pid")), str(_at(source, "process.start") or "")
                process, before = Process(name, parent, started), hosts[pair].processes.get(number)
                if before is None or started > before.started:  # two of one ID: the older has ended
                    hosts[pair].processes[number] = process
        found = {pair: [hosts[pair].processes.get(number) for number in numbers] for pair, numbers in wanted.items()}
        wanted = {pair: missing(hosts[pair], (one.parent for one in processes if one)) for pair, processes in found.items()}


async def _read_services(client: Any, hosts: Dict[Pair, Host]) -> None:
    """The running services of Windows: those of the processes, and those that matter whatever process they are in."""
    if not hosts:
        return
    numbers = {one.pid for host in hosts.values() for found in host.listeners.values() for one in found if one.pid}
    numbers |= {number for host in hosts.values() for number in host.processes}
    theirs = _any([{"terms": {"process.pid": sorted(numbers)}}, any_name("service.id", NAMED_SERVICES)])
    clauses = [*agent_pair_filters(hosts), any_name("service.state", ["running"]), *theirs]
    async for pair, source in documents(client, "services", clauses, "service.id", "process.pid", "process.executable"):
        service = Service(reported(_at(source, "service.id") or "", TEXT_MAX), program(str(_at(source, "process.executable") or "")))
        hosts[pair].services.setdefault(_number(_at(source, "process.pid")) or 0, []).append(service)


async def _read_packages(client: Any, hosts: Dict[Pair, Host], asked: Mapping[Pair, Collection[Seen]]) -> None:
    """The packages that could be behind the ports."""
    patterns: Set[str] = set()
    names: Set[str] = set()
    folders: Set[Pair] = set()
    for pair, host in hosts.items():
        for seen in asked[pair]:
            more_patterns, more_names = product_patterns(seen, host)
            patterns |= more_patterns
            names |= more_names
            if needs_folders(seen, host):
                folders.add(pair)
        await asyncio.sleep(0)
    found: Dict[Pair, Set[Package]] = defaultdict(set)

    async def read(clauses: List[dict]) -> None:
        fields = ("package.name", "package.version", "package.path", "package.type")
        async for pair, source in documents(client, "packages", clauses, *fields):
            # As they are written: a vulnerability names its package by it.
            found[pair].add(Package(*(str(_at(source, name) or "") for name in fields)))

    wanted = [any_name("package.name", sorted(patterns))] if patterns else []
    if names:
        wanted.append({"terms": {"package.name": sorted(names | {name.lower() for name in names})}})
    if wanted:
        await read([*agent_pair_filters(hosts), *_any(wanted)])
    if folders:
        await read([*agent_pair_filters(folders), {"exists": {"field": "package.path"}}])
    for pair, packages in found.items():
        hosts[pair].packages = sorted(packages)


# --- its vulnerabilities ----------------------------------------------------------------------------------


async def _read_vulnerabilities(client: Any, found: Mapping[Pair, Known]) -> None:
    """What Wazuh lists in the software of each agent."""
    if not found:
        return
    names = {pair: {package.name for one in known.software.values() for package in one.packages} for pair, known in found.items()}
    parts = {pair: {one.part for one in known.software.values() if one.part} for pair, known in found.items()}
    wanted: List[dict] = []
    if any(names.values()):
        in_packages = {"terms": {"package.name": sorted(set().union(*names.values()))}}
        wanted.append({"bool": {"filter": [in_packages], "must_not": [_OF_SYSTEM]}})
    if any(parts.values()):
        # A long description isn't indexed. It is read, and then found to be about the part or not.
        unread = {"bool": {"must_not": [{"exists": {"field": "vulnerability.description"}}]}}
        described = any_name("vulnerability.description", sorted(map(description_pattern, set().union(*parts.values()))))
        wanted.append({"bool": {"filter": [_OF_SYSTEM, *_any([described, unread])]}})
    listed: Dict[Pair, List[Listed]] = defaultdict(list)
    async for pair, source in documents(client, VULNERABILITIES, [*agent_pair_filters(found), *_any(wanted)], *_FIELDS):
        text = str(_at(source, "vulnerability.description") or "")
        of_system = str(_at(source, "vulnerability.category") or "").lower() == "os"
        name = str(_at(source, "package.name") or "")
        if any(is_about(part, text) for part in parts[pair]) if of_system else name in names[pair]:
            one = _listed(source, name, of_system, text)
            if one:
                listed[pair].append(one)
    for pair, known in found.items():
        known.listed = {identity: listed_for(one, listed[pair]) for identity, one in known.software.items()}
        known.any_listed = bool(listed[pair])
        await asyncio.sleep(0)
    # Nothing in the software of these: whether there is anything in the rest of what they have.
    clean = [pair for pair, known in found.items() if not known.any_listed]
    if clean:
        for pair in await agents_with(client, VULNERABILITIES, agent_pair_filters(clean)):
            found[pair].any_listed = True


def _listed(source: dict, name: str, of_system: bool, text: str) -> Optional[Listed]:
    cve = reported(_at(source, "vulnerability.id") or "", NAME_MAX)
    severity = str(_at(source, "vulnerability.severity") or "").lower()
    if not cve:
        return None
    return Listed(
        cve=cve,
        of_system=of_system,
        package=name,
        version=str(_at(source, "package.version") or ""),
        severity=severity if severity in SEVERITIES else None,
        cvss=_score(_at(source, "vulnerability.score.base")),
        description=text,
        fixed_in=fixed_in(str(_at(source, "vulnerability.scanner.condition") or "")),
        detected_at=_moment(_at(source, "vulnerability.detected_at")),
        kind=str(_at(source, "package.type") or ""),
    )


def _score(value: Any) -> Optional[float]:
    """A CVSS score. Wazuh writes a negative one when there is none."""
    return round(float(value), 1) if isinstance(value, (int, float)) and 0 <= value <= 10 else None


def _moment(value: Any) -> Optional[datetime]:
    """A date of Wazuh's as the columns hold it: naive UTC, in whole seconds. A zero, of whatever calendar, is none."""
    try:
        found = datetime.fromisoformat(str(value)).replace(microsecond=0)
        found = found.astimezone(timezone.utc).replace(tzinfo=None) if found.tzinfo else found
    except (ValueError, OverflowError):
        return None
    return found if found.year > 1970 else None
