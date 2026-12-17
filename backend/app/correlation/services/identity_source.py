"""Building per-customer identity graphs from the data CoPilot and Wazuh already hold.

The domain's ``IdentityGraph`` merges the identifiers that name one machine; this service
feeds it from three sources, strongest first:

- **CoPilot's ``agents`` table** — the authoritative roster. Each row ties a hostname to a
  Wazuh ``agent_id`` and a current ``ip_address``, under a ``customer_code``. This alone
  resolves every alert whose host is an enrolled agent.
- **Wazuh inventory state** (``wazuh-states-inventory-networks|interfaces-*``) — adds
  the addresses and MACs a host currently holds, so an alert that carries an IP the agent
  row does not list (a second NIC, a VPN address) still resolves, and a MAC can bridge an
  EDR's name for the machine to the agent's. Those indices are named after the Wazuh
  cluster, not a customer, and a document names its agent but no customer: only the
  documents of the customer's own agents are read, by exact (Wazuh id, name) pair
  (``document_access.agent_pair_filters``), as the Exposure page and the automatic tags do.
- **EDR rosters** (Sophos endpoints, Trellix machines) — added by the caller the same way
  when those connectors are present.

Everything here is a pure transform over rows/documents except ``load_identities``, which
reads them. Building is separated from reading so the mapping is unit-tested without a
database or an indexer.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Mapping
from typing import Optional
from typing import Tuple

from app.correlation.domain.identity import IdentityBuilder
from app.correlation.domain.identity import IdentityGraph
from app.correlation.domain.profiles import lookup

#: The inventory state indices, by what they contribute. Named after the Wazuh cluster, never a
#: customer: each read is filtered to the customer's agents.
INVENTORY_NETWORKS = "wazuh-states-inventory-networks-*"
INVENTORY_INTERFACES = "wazuh-states-inventory-interfaces-*"
#: At most this many inventory documents per kind and customer (best effort: the agent rows alone
#: resolve every enrolled host).
INVENTORY_LIMIT = 10000


def _builders(existing: Optional[Dict[str, IdentityBuilder]]) -> Dict[str, IdentityBuilder]:
    return existing if existing is not None else defaultdict(IdentityBuilder)


def add_agent_rows(rows: Iterable[Any], builders: Optional[Dict[str, IdentityBuilder]] = None) -> Dict[str, IdentityBuilder]:
    """Add CoPilot ``agents`` rows: hostname + ``wazuh:<agent_id>`` as a device, ``ip_address`` as a current sighting.

    A row's ``ip_address`` is a snapshot with no time, so it is added undated: the graph uses
    it only when no dated sighting contradicts it (see ``IdentityGraph.resolve_ip``).
    """
    builders = _builders(builders)
    for row in rows:
        customer = getattr(row, "customer_code", None) or "unknown"
        agent_id = str(getattr(row, "agent_id", "") or "").strip()
        hostname = getattr(row, "hostname", None)
        edr_ids = [f"wazuh:{agent_id}"] if agent_id and agent_id != "000" else []
        builder = builders[customer]
        builder.device(source="agents", hosts=[hostname] if hostname else [], edr_ids=edr_ids)
        ip = getattr(row, "ip_address", None)
        if ip:
            builder.sighting(ip, source="agents", day=None, hosts=[hostname] if hostname else [], edr_ids=edr_ids)
    return builders


def add_inventory_networks(
    customer: str,
    docs: Iterable[Mapping[str, Any]],
    builders: Optional[Dict[str, IdentityBuilder]] = None,
) -> Dict[str, IdentityBuilder]:
    """Add ``wazuh-states-inventory-networks`` docs: ``agent.name`` currently holds ``network.ip``."""
    builders = _builders(builders)
    for doc in docs:
        host = lookup(doc, "agent.name") or lookup(doc, "agent_name")
        ip = lookup(doc, "network.ip") or lookup(doc, "network_ip")
        if host and ip:
            builders[customer].sighting(ip, source="inventory", day=None, hosts=[host])
    return builders


def add_inventory_interfaces(
    customer: str,
    docs: Iterable[Mapping[str, Any]],
    builders: Optional[Dict[str, IdentityBuilder]] = None,
) -> Dict[str, IdentityBuilder]:
    """Add ``wazuh-states-inventory-interfaces`` docs: ``agent.name`` has MAC ``host.mac``."""
    builders = _builders(builders)
    for doc in docs:
        host = lookup(doc, "agent.name") or lookup(doc, "agent_name")
        mac = lookup(doc, "host.mac") or lookup(doc, "host_mac")
        if host and mac:
            builders[customer].device(source="inventory", hosts=[host], macs=[mac])
    return builders


def add_edr_endpoints(
    customer: str,
    endpoints: Iterable[Mapping[str, Any]],
    namespace: str,
    builders: Optional[Dict[str, IdentityBuilder]] = None,
) -> Dict[str, IdentityBuilder]:
    """Add an EDR roster: each ``{name, id, ip?, mac?}`` is one device (``<namespace>:<id>``).

    Used for Sophos (``namespace="sophos"``, name=``sophos_endpoint_name``,
    id=``sophos_endpoint_id``) and Trellix (``namespace="trellix"``, name=``MachineName``,
    id=``AgentGUID``, mac=``RawMACAddress``).
    """
    builders = _builders(builders)
    for endpoint in endpoints:
        edr_id = endpoint.get("id")
        builder = builders[customer]
        hosts = [endpoint["name"]] if endpoint.get("name") else []
        edr_ids = [f"{namespace}:{str(edr_id).strip().strip('{}').lower()}"] if edr_id else []
        macs = [endpoint["mac"]] if endpoint.get("mac") else []
        builder.device(source=namespace, hosts=hosts, edr_ids=edr_ids, macs=macs)
        if endpoint.get("ip"):
            builder.sighting(endpoint["ip"], source=namespace, day=None, hosts=hosts, edr_ids=edr_ids)
    return builders


def finalize(builders: Mapping[str, IdentityBuilder]) -> Dict[str, IdentityGraph]:
    """Turn the per-customer builders into immutable graphs."""
    return {customer: builder.build() for customer, builder in builders.items()}


def agent_pairs(rows: Iterable[Any]) -> Dict[str, List[Tuple[str, str]]]:
    """Each customer's agents as Wazuh's state indices name them: ``(agent id, host name)``."""
    pairs: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    for row in rows:
        customer = getattr(row, "customer_code", None)
        agent_id = str(getattr(row, "agent_id", "") or "").strip()
        hostname = getattr(row, "hostname", None)
        if customer and agent_id and hostname:
            pairs[customer].append((agent_id, hostname))
    return pairs


async def load_identities(session, es, customers: Iterable[str]) -> Dict[str, IdentityGraph]:
    """Read the agent roster and Wazuh inventory for ``customers`` and build their graphs.

    Thin I/O around the pure builders above. ``session`` is a CoPilot DB session, ``es`` a
    Wazuh indexer client. Inventory is best-effort and only ever the customer's own agents'
    (a customer without agents reads none): a customer whose inventory can't be read just
    resolves by agent roster alone.
    """
    from sqlalchemy import select

    from app.db.universal_models import Agents
    from app.middleware.document_access import agent_pair_filters

    codes = list(customers)
    rows = (await session.execute(select(Agents).where(Agents.customer_code.in_(codes)))).scalars().all()
    builders = add_agent_rows(rows)
    pairs = agent_pairs(rows)
    for customer in codes:
        if not pairs.get(customer):
            continue
        query = {"query": {"bool": {"filter": agent_pair_filters(pairs[customer])}}}
        for pattern, adder in ((INVENTORY_NETWORKS, add_inventory_networks), (INVENTORY_INTERFACES, add_inventory_interfaces)):
            try:
                result = await es.search(
                    index=pattern,
                    size=INVENTORY_LIMIT,
                    body=query,
                    request_timeout=60,
                    ignore_unavailable=True,
                    allow_no_indices=True,
                )
                adder(customer, [hit["_source"] for hit in result["hits"]["hits"]], builders)
            except Exception:
                continue
    return finalize(builders)
