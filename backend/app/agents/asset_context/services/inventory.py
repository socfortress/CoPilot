"""Reading what ``utils/software.py`` needs from Wazuh's inventory (``wazuh-states-inventory-*``, Wazuh
4.13 and newer; services since 4.14), for every agent at once.

It asks for the listed names only: one Windows 11 host reports 681 services. A document names its agent by
Wazuh id and host name, which is how the job finds the agent it is about; it has no customer and no time.

All of it is read, or ``read_inventory`` raises: half an inventory would look like software that stopped.
An index that doesn't exist (an older Wazuh) is empty, not an error.

``documents``, ``agents_with`` and ``any_name`` are also what the scans' side of it reads the inventory with: which
agents answer on a port, and with what software (``attack_surface/services/{agent,software}_facts.py``). They read the
vulnerabilities that Wazuh lists too.
"""

import asyncio
from typing import Any
from typing import AsyncIterator
from typing import Dict
from typing import Iterable
from typing import List
from typing import Set
from typing import Tuple

from app.agents.asset_context.utils.software import ALWAYS_RUNNING
from app.agents.asset_context.utils.software import SOFTWARE
from app.agents.asset_context.utils.software import Inventory
from app.agents.asset_context.utils.software import Software
from app.agents.asset_context.utils.software import is_public_ipv4
from app.agents.vulnerabilities.services.findings import EXPORT_BATCH
from app.agents.vulnerabilities.services.findings import EXPORT_SCROLL
from app.agents.vulnerabilities.services.findings import EXPORT_TIMEOUT_SECONDS
from app.agents.vulnerabilities.services.findings import FINDINGS_INDEX
from app.agents.vulnerabilities.services.findings import agents_agg
from app.agents.vulnerabilities.services.findings import indexer
from app.agents.vulnerabilities.services.findings import read_all
from app.middleware.document_access import agent_pair_filters

INDEX = "wazuh-states-inventory-{}-*"
#: What Wazuh found in an agent isn't its inventory, and is read the same way.
VULNERABILITIES = "vulnerabilities"

#: Documents gone through before the event loop gets a turn: a page has thousands.
DOCUMENTS_PER_TURN = 100

#: An agent as a document names it: Wazuh id and host name.
Pair = Tuple[str, str]

LISTENING_TCP = [
    {"term": {"interface.state": "listening"}},
    {"terms": {"network.transport": ["tcp", "tcp6"]}},
    {"exists": {"field": "source.port"}},
]
IPV4 = [{"term": {"network.type": "IPv4"}}]
PRIVATE_RANGES = ["10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16"]
#: What a port that answers on every address listens on.
EVERY_ADDRESS = ("0.0.0.0", "::")


def _name(field: str, pattern: str) -> dict:
    return {"regexp": {field: {"value": pattern, "case_insensitive": True, "flags": "NONE"}}}


def any_name(field: str, patterns: Iterable[str]) -> dict:
    """A clause matching any of the patterns. One query each: a regular expression has a length limit."""
    return {"bool": {"should": [_name(field, pattern) for pattern in patterns if pattern]}}


def _not_private(field: str) -> dict:
    """Only to read less: ``is_public_ipv4`` decides."""
    return {"bool": {"must_not": [{"terms": {field: PRIVATE_RANGES}}]}}


def _held_by(software: Software) -> dict:
    """A clause matching the ports that count for the software. Every Windows machine's ``System`` and
    ``lsass.exe`` hold others, which would be most of what is read."""
    ports = [{"terms": {"source.port": list(software.ports)}}] if software.ports else []
    return {"bool": {"filter": [_name("process.name", software.processes), *ports]}}


async def _search(client: Any, kind: str, body: dict, **options: Any) -> dict:
    return await client.search(
        index=FINDINGS_INDEX if kind == VULNERABILITIES else INDEX.format(kind),
        body=body,
        ignore_unavailable=True,
        allow_no_indices=True,
        allow_partial_search_results=False,
        request_timeout=EXPORT_TIMEOUT_SECONDS,
        **options,
    )


async def documents(client: Any, kind: str, clauses: List[dict], *fields: str) -> AsyncIterator[Tuple[Pair, dict]]:
    """Every document the clauses match, with its agent."""
    body = {
        "size": EXPORT_BATCH,
        "query": {"bool": {"filter": clauses}},
        "_source": ["agent.id", "agent.name", *fields],
        "sort": ["_doc"],
        "track_total_hits": True,
    }
    page = await _search(client, kind, body, scroll=EXPORT_SCROLL)
    async for batch in read_all(client, page, f"{kind} of the inventory"):
        for number, source in enumerate(batch, start=1):
            agent = source.get("agent") or {}
            yield (str(agent.get("id")), str(agent.get("name"))), source
            if number % DOCUMENTS_PER_TURN == 0:
                await asyncio.sleep(0)


async def agents_with(client: Any, kind: str, clauses: List[dict]) -> Set[Pair]:
    """The agents with any document the clauses match."""
    agents: Set[Pair] = set()
    after = None
    while True:
        answer = await _search(client, kind, {"size": 0, "query": {"bool": {"filter": clauses}}, "aggs": {"agents": agents_agg(after)}})
        found = (answer.get("aggregations") or {}).get("agents") or {}
        agents.update((bucket["key"]["id"], bucket["key"]["name"]) for bucket in found.get("buckets") or [])
        after = found.get("after_key")
        if not after:
            return agents


def _running(service: dict) -> bool:
    """``RUNNING`` on Windows; ``active`` and ``running`` on Linux, where ``exited`` is active too."""
    state, sub_state = str(service.get("state")).lower(), str(service.get("sub_state")).lower()
    return state == "running" or (state == "active" and sub_state == "running")


async def read_inventory() -> Dict[Pair, Inventory]:
    """The inventory of every agent the indexer knows. Raises when any of it couldn't be read."""
    found: Dict[Pair, Inventory] = {}

    def of(agent: Pair) -> Inventory:
        return found.setdefault(agent, Inventory())

    async with indexer() as client:
        async for agent, source in documents(client, "system", [], "host.os.platform", "wazuh.cluster.name"):
            of(agent).platform = str(((source.get("host") or {}).get("os") or {}).get("platform") or "").lower()
            of(agent).clusters.append(str(((source.get("wazuh") or {}).get("cluster") or {}).get("name") or ""))

        named = any_name("service.id", [ALWAYS_RUNNING, *(software.services for software in SOFTWARE)])
        running = any_name("service.state", ["running|active"])
        async for agent, source in documents(client, "services", [running, named], "service"):
            service = source.get("service") or {}
            if _running(service):
                of(agent).services.append(str(service.get("id")))

        listed = {"bool": {"should": [_held_by(software) for software in SOFTWARE if software.processes]}}
        async for agent, source in documents(client, "ports", [*LISTENING_TCP, listed], "process.name", "source"):
            of(agent).listeners.append((str(source["process"]["name"]), *_socket(source)))

        listed = any_name("package.name", [software.packages for software in SOFTWARE])
        async for agent, source in documents(client, "packages", [listed], "package.name", "package.version"):
            of(agent).packages.append((str(source["package"]["name"]), str(source["package"].get("version") or "")))

        async for agent, source in documents(client, "networks", [*IPV4, _not_private("network.ip")], "network.ip"):
            address = (source.get("network") or {}).get("ip")
            if is_public_ipv4(address):
                of(agent).public_addresses.append(address)

        public = [agent for agent, inventory in found.items() if inventory.public_addresses]
        if public:
            clauses = [*LISTENING_TCP, *agent_pair_filters(public), _not_private("source.ip")]
            async for agent, source in documents(client, "ports", clauses, "source"):
                address, port = _socket(source)
                if address in EVERY_ADDRESS or address in of(agent).public_addresses:
                    of(agent).public_ports.append(port)

        for agent in await agents_with(client, "ports", LISTENING_TCP):
            of(agent).has_ports = True
        for agent in await agents_with(client, "networks", IPV4):
            of(agent).has_addresses = True
    return found


def _socket(source: dict) -> Tuple[str, int]:
    return str(source["source"].get("ip") or ""), int(source["source"]["port"])
