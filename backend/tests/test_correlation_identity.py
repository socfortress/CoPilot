"""Which identifiers name the same machine: strong keys merge, addresses resolve only at a time (no I/O)."""

from datetime import date
from datetime import datetime

from app.correlation.domain.identity import IdentityBuilder
from app.correlation.domain.identity import IdentityGraph


def test_an_agent_id_bridges_a_wazuh_name_and_an_edr_name():
    b = IdentityBuilder()
    b.device(source="wazuh", hosts=["WS-0142"], edr_ids=["wazuh:017"])
    b.device(source="sophos", hosts=["ws-0142.corp.example"], edr_ids=["sophos:abc"])
    g = b.build()
    assert g.resolve_host("ws-0142") == g.resolve_edr("wazuh:017") == g.resolve_edr("sophos:abc") == "host:ws-0142"


def test_a_mac_bridges_two_sources_that_name_the_machine_differently():
    b = IdentityBuilder()
    b.device(source="trellix", hosts=["LAPTOP-7"], edr_ids=["trellix:guid-1"], macs=["00-1A-2B-3C-4D-5E"])
    b.device(source="inventory", hosts=["laptop-7-new"], macs=["00:1a:2b:3c:4d:5e"])
    g = b.build()
    assert g.resolve_host("laptop-7") == g.resolve_host("laptop-7-new")


def test_a_mac_one_source_reports_under_two_names_is_shared_and_merges_nothing():
    b = IdentityBuilder()
    b.device(source="trellix", hosts=["DESK-1"], macs=["00:1a:2b:3c:4d:5e"])
    b.device(source="trellix", hosts=["DESK-2"], macs=["00:1a:2b:3c:4d:5e"])  # a dock passed between desks
    g = b.build()
    assert g.resolve_host("desk-1") != g.resolve_host("desk-2")
    assert "00:1a:2b:3c:4d:5e" in g.shared_macs


def test_generic_names_never_merge_two_machines():
    b = IdentityBuilder()
    b.device(source="sophos", hosts=["localhost"], edr_ids=["sophos:a"])
    b.device(source="sophos", hosts=["localhost"], edr_ids=["sophos:b"])
    g = b.build()
    assert g.resolve_edr("sophos:a") != g.resolve_edr("sophos:b")
    assert g.resolve_host("localhost") is None


def test_an_address_resolves_only_to_who_had_it_then():
    b = IdentityBuilder()
    b.sighting("10.0.0.5", source="wazuh", day=date(2026, 10, 1), hosts=["ws-a"])
    b.sighting("10.0.0.5", source="wazuh", day=date(2026, 10, 10), hosts=["ws-b"])  # DHCP gave it to someone else
    g = b.build()
    assert g.resolve_ip("10.0.0.5", datetime(2026, 10, 1, 12)).asset == "host:ws-a"
    assert g.resolve_ip("10.0.0.5", datetime(2026, 10, 10, 12)).asset == "host:ws-b"
    unseen = g.resolve_ip("10.0.0.5", datetime(2026, 10, 5, 12))
    assert unseen.asset is None and unseen.via == "unresolved"


def test_an_address_two_machines_had_the_same_day_is_ambiguous():
    b = IdentityBuilder()
    b.sighting("10.0.0.5", source="wazuh", day=date(2026, 10, 1), hosts=["ws-a"])
    b.sighting("10.0.0.5", source="sophos", day=date(2026, 10, 1), hosts=["ws-b"])
    resolution = b.build().resolve_ip("10.0.0.5", datetime(2026, 10, 1, 12))
    assert resolution.asset is None and resolution.via == "ambiguous"


def test_an_inventory_snapshot_is_used_only_without_dated_sightings():
    b = IdentityBuilder()
    b.sighting("10.0.0.9", source="inventory", day=None, hosts=["srv-1"])
    g = b.build()
    resolution = g.resolve_ip("10.0.0.9", datetime(2026, 10, 1))
    assert resolution.asset == "host:srv-1" and resolution.via == "ip_inventory"


def test_an_empty_graph_resolves_nothing():
    g = IdentityGraph.empty()
    assert g.resolve_host("ws-01") is None
    assert g.resolve_ip("10.0.0.5", datetime(2026, 10, 1)).asset is None
