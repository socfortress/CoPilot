"""Building per-customer identity graphs from agent rows, inventory docs and EDR rosters (no I/O)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from app.correlation.services.identity_source import add_agent_rows
from app.correlation.services.identity_source import add_edr_endpoints
from app.correlation.services.identity_source import add_inventory_interfaces
from app.correlation.services.identity_source import add_inventory_networks
from app.correlation.services.identity_source import finalize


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
