"""What Wazuh and Velociraptor know of the agents that could answer on a scanned port (#1468), for the rules in
``utils/agent_matching.py``.

**Only what a scan makes interesting is read**: agents with a scanned address on a network card or in Wazuh's own
list, those that connect from one, those with a name a port gave, and those that were matched or named before. It is
read for every customer at once, and each customer is told of its own agents only. Whoever could be matched has to be
among them: what isn't asked about this time would be known the next, and the match could come and go every run.

**A document names its agent by Wazuh id and host name** (``asset_context/services/inventory.py``). When two
agents in CoPilot have both, or two Wazuh clusters report them, nothing says whose it is, and it counts for
neither.

**All of Wazuh's part is read, or ``read_agents`` raises**: an address that is missing would look like one the
agent has lost. Velociraptor may fail: ``Agents.clients_read`` says so then.
"""

import ipaddress
from collections import Counter
from collections import defaultdict
from dataclasses import dataclass
from dataclasses import field
from typing import Any
from typing import AsyncIterator
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import Mapping
from typing import Optional
from typing import Sequence
from typing import Set
from typing import Tuple

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.services.asset_context import same_customer
from app.agents.asset_context.services.inventory import EVERY_ADDRESS
from app.agents.asset_context.services.inventory import LISTENING_TCP
from app.agents.asset_context.services.inventory import Pair
from app.agents.asset_context.services.inventory import agents_with
from app.agents.asset_context.services.inventory import any_name
from app.agents.asset_context.services.inventory import documents
from app.agents.asset_context.utils.software import NAME_MAX
from app.agents.asset_context.utils.software import is_loopback
from app.agents.asset_context.utils.text import reported
from app.agents.services.agent_rows import has_velociraptor_client
from app.agents.services.sync import is_velociraptor_verified
from app.agents.services.velociraptor_client import ROOT_ORG
from app.agents.services.velociraptor_client import split_client_id
from app.agents.vulnerabilities.services.findings import indexer
from app.attack_surface.services.common import in_turns
from app.attack_surface.services.findings import batches
from app.attack_surface.utils.agent_matching import VELOCIRAPTOR
from app.attack_surface.utils.agent_matching import WAZUH
from app.attack_surface.utils.agent_matching import Agent
from app.attack_surface.utils.agent_matching import Agents
from app.attack_surface.utils.agent_matching import Port
from app.attack_surface.utils.host_names import NETBIOS_LENGTH
from app.attack_surface.utils.host_names import HostName
from app.attack_surface.utils.host_names import parse
from app.connectors.velociraptor.utils.universal import UniversalService
from app.db.universal_models import Agents as AgentRow
from app.middleware.document_access import agent_pair_filters

#: How much one search names.
ADDRESSES, NAMES, PAIRS = 1000, 100, 1000

LISTENING_UDP = [{"terms": {"network.transport": ["udp", "udp6"]}}]
CLIENTS = "SELECT client_id, last_ip FROM clients()"
#: After this many Velociraptor orgs that couldn't be asked, the rest isn't: each can take half a minute.
MAX_SILENT = 3

#: A Velociraptor client: its id without the org, and the org, in lower case.
Client = Tuple[str, str]


@dataclass
class Question:
    """What a customer's open ports make CoPilot ask about its agents."""

    addresses: Set[str] = field(default_factory=set)
    names: Set[HostName] = field(default_factory=set)
    ports: Set[Port] = field(default_factory=set)
    #: Those to ask about whatever is found, by ``agents.id``.
    agents: Set[int] = field(default_factory=set)


@dataclass
class _Host:
    """An agent, as the inventory has it."""

    names: Set[str] = field(default_factory=set)
    clusters: Set[str] = field(default_factory=set)
    cards: Set[str] = field(default_factory=set)
    connects_from: Set[str] = field(default_factory=set)
    #: Port -> what listens there: how well the socket's address fits, and the process.
    sockets: Dict[Port, List[Tuple[int, str]]] = field(default_factory=lambda: defaultdict(list))
    #: Whether any card, or any port, of it is listed.
    has_cards: bool = False
    has_ports: bool = False


async def read_fleet(session: AsyncSession) -> List[Any]:
    """Every agent in CoPilot. An agent of any customer can share another's Wazuh id and host name."""
    columns = (
        AgentRow.id,
        AgentRow.agent_id,
        AgentRow.hostname,
        AgentRow.ip_address,
        AgentRow.customer_code,
        AgentRow.wazuh_last_seen,
        AgentRow.velociraptor_id,
        AgentRow.velociraptor_org,
    )
    return list((await session.execute(select(*columns).order_by(AgentRow.id))).all())


def _at(source: Any, path: str) -> Any:
    for part in path.split("."):
        source = source.get(part) if isinstance(source, dict) else None
    return source


def _address(value: Any) -> Optional[str]:
    """An address as the scans write it, or None when it isn't one."""
    try:
        ip = ipaddress.ip_address(str(value).strip())
    except ValueError:
        return None
    return str(getattr(ip, "ipv4_mapped", None) or ip)


async def read_agents(
    fleet: Sequence[Any],
    questions: Mapping[str, Question],
    ask_clients: bool = True,
    client_seconds: Optional[int] = None,
) -> Dict[str, Agents]:
    """Each customer's agents, with what is known of those its question is about. ``fleet``: ``read_fleet``'s.
    ``ask_clients``: whether to ask Velociraptor too, and ``client_seconds`` how long it has when someone waits.
    Don't hold a transaction open: this can take minutes."""
    by_customer: Dict[str, List[Any]] = defaultdict(list)
    for row in fleet:
        by_customer[(row.customer_code or "").casefold()].append(row)
    theirs = {code: by_customer[code.casefold()] for code in questions}
    agents = [row for rows in theirs.values() for row in rows]
    everything = Question()
    for question in questions.values():
        for name, wanted in vars(question).items():
            getattr(everything, name).update(wanted)

    connecting, silent_orgs = await _read_clients(fleet, agents, everything.addresses, client_seconds) if ask_clients else ({}, None)
    shared = Counter([(row.agent_id, row.hostname) async for row in in_turns(fleet)])
    called = {name.host[:NETBIOS_LENGTH] for name in everything.names}
    labels: Dict[int, Optional[HostName]] = {}
    listed: Dict[int, FrozenSet[str]] = {}
    pairs: Dict[Pair, Any] = {}
    async for row in in_turns(agents):
        labels[row.id] = label = parse(row.hostname)
        if label and label.host[:NETBIOS_LENGTH] in called:
            everything.agents.add(row.id)
        if (address := _address(row.ip_address)) in everything.addresses:
            listed[row.id] = frozenset([address])
        if shared[(row.agent_id, row.hostname)] == 1:
            pairs[(row.agent_id, row.hostname)] = row
    everything.agents.update(connecting, listed)
    hosts = await _read_inventory(pairs, everything)

    def agent(row: Any) -> Agent:
        host = hosts.get((row.agent_id, row.hostname), _Host())
        # The address in Wazuh's list of agents, for one whose cards the inventory doesn't have.
        cards = frozenset(host.cards) if host.has_cards else listed.get(row.id)
        connects_from = {address: WAZUH for address in host.connects_from}
        if row.id in connecting:
            connects_from[connecting[row.id]] = VELOCIRAPTOR
        listens = {port: min(sockets, key=_best)[1] for port, sockets in host.sockets.items()} if host.has_ports else None
        machine = parse(next(iter(host.names))) if len(host.names) == 1 else None
        return Agent(row.id, row.wazuh_last_seen, labels[row.id], machine, cards, connects_from, listens)

    known = {code: Agents(clients_read=silent_orgs is not None) for code in theirs}
    async for code, row in in_turns((code, row) for code, rows in theirs.items() for row in rows):
        known[code].add(agent(row))
        # Velociraptor has to answer for every org its agents are in.
        if silent_orgs and has_velociraptor_client(row.velociraptor_id):
            known[code].clients_read &= _client(row.velociraptor_id, row.velociraptor_org)[1] not in silent_orgs
    return known


def known_by_name(fleet: Iterable[Any], code: str) -> Agents:
    """A customer's agents when nobody could be asked about them."""
    rows = [row for row in fleet if same_customer(row.customer_code, code)]
    return Agents((Agent(row.id, row.wazuh_last_seen, parse(row.hostname)) for row in rows), clients_read=False)


# --- Wazuh ------------------------------------------------------------------------------------------


def _pattern(name: HostName) -> str:
    """A regular expression for the ways the inventory can write a computer's name. It finds a few others too:
    ``same_computer`` decides."""
    cut = len(name.host) == NETBIOS_LENGTH and not name.domain
    # The hyphen comes first: the indexer takes "_-]" for a range, and refuses the search. A range of letters minds
    # their case there, whatever the search says.
    hosts = name.host + "[-a-zA-Z0-9_]*" if cut else "|".join(sorted({name.host, name.host[:NETBIOS_LENGTH]}))
    return rf"({hosts})(\..*)?"


async def _agents_at(client: Any, kind: str, path: str, addresses: Set[str]) -> AsyncIterator[Tuple[Pair, str]]:
    """The agents with one of the addresses in a field of their documents, and which."""
    for batch in batches(sorted(addresses), ADDRESSES):
        async for pair, source in documents(client, kind, [{"terms": {path: batch}}], path):
            address = _address(_at(source, path))
            if address in addresses:
                yield pair, address


async def _read_inventory(agents: Mapping[Pair, Any], question: Question) -> Dict[Pair, _Host]:
    """What the inventory says of the agents the question is about, by Wazuh id and host name."""
    hosts: Dict[Pair, _Host] = defaultdict(_Host)
    if not agents:
        return hosts
    async with indexer() as client:
        async for pair, address in _agents_at(client, "networks", "network.ip", question.addresses):
            hosts[pair].cards.add(address)
        async for pair, address in _agents_at(client, "system", "agent.host.ip", question.addresses):
            hosts[pair].connects_from.add(address)
        named: Set[Pair] = set()
        for batch in batches(sorted({_pattern(name) for name in question.names}), NAMES):
            named.update([pair async for pair, _ in documents(client, "system", [any_name("host.hostname", batch)])])

        wanted = sorted(pair for pair, row in agents.items() if pair in hosts or pair in named or row.id in question.agents)
        for batch in batches(wanted, PAIRS):
            own = agent_pair_filters(batch)
            async for pair, source in documents(client, "system", own, "host.hostname", "wazuh.cluster.name"):
                hosts[pair].names.add(str(_at(source, "host.hostname") or ""))
                hosts[pair].clusters.add(str(_at(source, "wazuh.cluster.name") or ""))
            for transport, sockets in (("tcp", LISTENING_TCP), ("udp", LISTENING_UDP)):
                numbers = sorted(number for kind, number in question.ports if kind == transport)
                if numbers:
                    clauses = [*own, *sockets, {"terms": {"source.port": numbers}}]
                    async for pair, source in documents(client, "ports", clauses, "process.name", "source"):
                        _add_socket(hosts[pair], transport, source, question.addresses)
            for pair in await agents_with(client, "networks", [*own, {"exists": {"field": "network.ip"}}]):
                hosts[pair].has_cards = True
            for pair in await agents_with(client, "ports", [*own, *LISTENING_TCP]):
                hosts[pair].has_ports = True
    return {pair: hosts[pair] for pair in wanted if len(hosts[pair].clusters) < 2}


def _add_socket(host: _Host, transport: str, source: dict, addresses: Set[str]) -> None:
    address = str(_at(source, "source.ip") or "")
    if is_loopback(address):
        return
    fit = 0 if _address(address) in addresses else 1 if address in EVERY_ADDRESS else 2
    process = reported(_at(source, "process.name") or "", NAME_MAX)
    host.sockets[(transport, int(_at(source, "source.port")))].append((fit, process))


def _best(socket: Tuple[int, str]) -> Tuple[int, bool, str]:
    """Of several that listen on a port, each on an address of its own: the one on a scanned address, then the one
    on every address."""
    fit, process = socket
    return fit, not process, process


# --- Velociraptor -----------------------------------------------------------------------------------


def _client(client_id: str, org: Optional[str]) -> Client:
    bare, named = split_client_id(client_id)
    return bare, named if named != ROOT_ORG else (org or ROOT_ORG).lower()


def _connects_from(last_ip: Any) -> Optional[str]:
    """Velociraptor keeps the port too: ``203.0.113.10:50123``, or ``[2001:db8::1]:50123``."""
    text = str(last_ip or "")
    return _address(text) or _address(text.rpartition(":")[0].strip("[]"))


async def _read_clients(
    fleet: Iterable[Any],
    agents: Iterable[Any],
    addresses: Set[str],
    seconds: Optional[int],
) -> Tuple[Dict[int, str], Set[str]]:
    """The agents whose Velociraptor client connects from one of the addresses, by ``agents.id``, and the orgs
    that couldn't be asked. A client that two agents have is nobody's. ``seconds``: how long someone waits for it."""
    asked_about = {row.id for row in agents}
    owners: Counter = Counter()
    clients: Dict[Client, int] = {}
    orgs: Dict[str, str] = {}
    async for row in in_turns(fleet):
        if has_velociraptor_client(row.velociraptor_id):
            client = _client(row.velociraptor_id, row.velociraptor_org)
            owners[client] += 1
            if row.id in asked_about:
                clients[client], orgs[client[1]] = row.id, row.velociraptor_org or ROOT_ORG
    found: Dict[int, str] = {}
    silent: Set[str] = set()
    if not (clients and addresses and await is_velociraptor_verified()):
        return found, silent
    velociraptor = None
    for org, asked in sorted(orgs.items()):
        if len(silent) >= (1 if seconds else MAX_SILENT):
            silent.add(org)
            continue
        try:
            velociraptor = velociraptor or await UniversalService.create("Velociraptor")
            answer = await velociraptor.execute_query_async(CLIENTS, org_id=asked, timeout=seconds)
        except Exception as e:  # noqa: BLE001 - what it said before stays
            logger.warning(f"Matching ports to agents: Velociraptor didn't list the clients of org {asked}: {type(e).__name__}")
            silent.add(org)
            continue
        async for listed in in_turns(answer["results"]):
            client, address = _client(str(listed.get("client_id")), asked), _connects_from(listed.get("last_ip"))
            if address in addresses and owners[client] == 1 and client in clients:
                found[clients[client]] = address
    return found, silent
