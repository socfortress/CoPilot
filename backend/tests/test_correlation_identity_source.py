"""Building per-customer identity graphs from agent rows, inventory docs and EDR rosters, and reading them
(over a fake session and indexer: no database, no network)."""

import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from app.correlation.services.identity_source import INVENTORY_INTERFACES
from app.correlation.services.identity_source import INVENTORY_NETWORKS
from app.correlation.services.identity_source import add_agent_rows
from app.correlation.services.identity_source import add_edr_endpoints
from app.correlation.services.identity_source import add_inventory_interfaces
from app.correlation.services.identity_source import add_inventory_networks
from app.correlation.services.identity_source import agent_pairs
from app.correlation.services.identity_source import finalize
from app.correlation.services.identity_source import load_identities
from app.middleware.document_access import agent_pair_filters


@dataclass
class AgentRow:
    agent_id: str
    hostname: str
    ip_address: str
    customer_code: Optional[str] = "00001"


def test_agent_rows_resolve_an_alerts_host_by_name_agent_id_and_current_ip():
    graphs = finalize(add_agent_rows([AgentRow("104", "WS-01", "10.0.0.5")]))
    g = graphs["00001"]
    assert g.resolve_host("ws-01") == g.resolve_edr("wazuh:104")
    assert g.resolve_ip("10.0.0.5", datetime(2026, 10, 28)).asset == "host:ws-01"


def test_each_customer_gets_its_own_graph():
    graphs = finalize(add_agent_rows([AgentRow("1", "WS-A", "10.0.0.1", "acme"), AgentRow("2", "WS-B", "10.0.0.2", "globex")]))
    assert set(graphs) == {"acme", "globex"}
    assert graphs["acme"].resolve_host("ws-b") is None


def test_the_manager_agent_000_is_not_an_edr_device():
    graphs = finalize(add_agent_rows([AgentRow("000", "wazuh-manager", "10.0.0.9")]))
    assert graphs["00001"].resolve_edr("wazuh:000") is None  # 000 is the manager, never a key


def test_inventory_adds_a_second_address_the_agent_row_does_not_list():
    builders = add_agent_rows([AgentRow("104", "WS-01", "10.0.0.5")])
    add_inventory_networks("00001", [{"agent": {"name": "WS-01"}, "network": {"ip": "10.9.9.9"}}], builders)
    g = finalize(builders)["00001"]
    assert g.resolve_ip("10.9.9.9", datetime(2026, 10, 28)).asset == "host:ws-01"  # the VPN/second-NIC address


def test_a_mac_from_inventory_bridges_an_edr_name_to_the_agent():
    builders = add_agent_rows([AgentRow("104", "WS-01", "10.0.0.5")])
    add_inventory_interfaces("00001", [{"agent": {"name": "WS-01"}, "host": {"mac": "00:1A:2B:3C:4D:5E"}}], builders)
    add_edr_endpoints("00001", [{"name": "ws-01-renamed", "id": "{guid}", "mac": "00-1a-2b-3c-4d-5e"}], "trellix", builders)
    g = finalize(builders)["00001"]
    assert g.resolve_host("ws-01") == g.resolve_edr("trellix:guid")  # same device, different names, joined by MAC


def test_an_edr_endpoint_resolves_by_its_own_id():
    graphs = finalize(add_edr_endpoints("00001", [{"name": "WS-01", "id": "AbC", "ip": "10.0.0.5"}], "sophos"))
    assert graphs["00001"].resolve_edr("sophos:abc") == "host:ws-01"


# --- reading the roster and the inventory --------------------------------------------


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def scalars(self):
        return self

    def all(self):
        return list(self.rows)


class _Session:
    """Answers the agents query with the rows it was given (the customer's own, as the query asks)."""

    def __init__(self, rows):
        self.rows = rows

    async def execute(self, statement):
        return _Rows(self.rows)


class _InventoryES:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []

    async def search(self, index, body, **kw):
        self.calls.append((index, body))
        if self.fail:
            raise RuntimeError("indexer down")
        if index == INVENTORY_NETWORKS:
            return {"hits": {"hits": [{"_source": {"agent": {"name": "WS-01"}, "network": {"ip": "10.9.9.9"}}}]}}
        return {"hits": {"hits": []}}


def test_agent_pairs_are_each_customers_wazuh_id_and_name():
    rows = [AgentRow("104", "WS-01", "10.0.0.5", "acme"), AgentRow("7", "WS-01", "10.0.0.5", "globex"), AgentRow("", "WS-X", "", "acme")]
    assert agent_pairs(rows) == {"acme": [("104", "WS-01")], "globex": [("7", "WS-01")]}


def test_the_inventory_is_read_only_for_the_customers_own_agents():
    # The state indices are named after the Wazuh cluster and hold every customer's agents: the read
    # is filtered by the customer's exact (Wazuh id, name) pairs, never by a pattern named after it.
    rows = [AgentRow("104", "WS-01", "10.0.0.5", "acme"), AgentRow("105", "WS-02", "10.0.0.6", "acme")]
    es = _InventoryES()
    graphs = asyncio.run(load_identities(_Session(rows), es, ["acme"]))
    assert [index for index, _ in es.calls] == [INVENTORY_NETWORKS, INVENTORY_INTERFACES]
    expected = agent_pair_filters([("104", "WS-01"), ("105", "WS-02")])
    assert all(body == {"query": {"bool": {"filter": expected}}} for _, body in es.calls)
    assert graphs["acme"].resolve_ip("10.9.9.9", datetime(2026, 10, 28)).asset == "host:ws-01"


def test_a_customer_without_agents_reads_no_inventory():
    es = _InventoryES()
    graphs = asyncio.run(load_identities(_Session([]), es, ["acme"]))
    assert es.calls == []  # no agents, nothing of the customer's to read
    assert graphs == {}


def test_an_inventory_that_cannot_be_read_leaves_the_agent_roster():
    es = _InventoryES(fail=True)
    graphs = asyncio.run(load_identities(_Session([AgentRow("104", "WS-01", "10.0.0.5", "acme")]), es, ["acme"]))
    assert len(es.calls) == 2
    assert graphs["acme"].resolve_host("ws-01") is not None
