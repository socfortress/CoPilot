"""Which network cards an agent's machine has, and whether a Velociraptor client runs on it.

With several customers this decides whose machine an agent gets, so every doubt must read as "not the
same machine". The rules are pure; the reads replace Wazuh's answer. No network, no database.

Run with: cd backend && ../.venv/bin/python -m pytest tests/test_network_cards.py
"""

import asyncio
import os

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import pytest  # noqa: E402

import app.agents.services.network_cards as reads  # noqa: E402
from app.agents.velociraptor.schema.agents import VelociraptorClient  # noqa: E402
from app.agents.velociraptor.utils.matching import AgentRef  # noqa: E402
from app.agents.velociraptor.utils.network_cards import EARLIER_NAMES  # noqa: E402
from app.agents.velociraptor.utils.network_cards import REPEATED_ADDRESSES  # noqa: E402
from app.agents.velociraptor.utils.network_cards import ClientCards  # noqa: E402
from app.agents.velociraptor.utils.network_cards import cards_of  # noqa: E402


def card(number):
    """An address from the range kept for documentation (RFC 7042)."""
    return f"00:00:5e:00:53:{number:02x}"


# ---- which interfaces are network cards -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "adapter, is_card",
    [
        ("Intel(R) Ethernet Connection (13) I219-LM", True),
        ("Intel(R) Wi-Fi 6E AX211 160MHz", True),
        ("Bluetooth Device (Personal Area Network)", True),
        ("vmxnet3 Ethernet Adapter", True),
        ("Red Hat VirtIO Ethernet Adapter", True),
        ("Microsoft Hyper-V Network Adapter", True),
        ("Intel(R) Ethernet Virtual Function 700 Series", True),
        ("Microsoft Wi-Fi Direct Virtual Adapter", False),
        ("Hyper-V Virtual Ethernet Adapter", False),
        ("VMware Virtual Ethernet Adapter for VMnet8", False),
        ("VirtualBox Host-Only Ethernet Adapter", False),
        ("Fortinet SSL VPN Virtual Ethernet Adapter", False),
        ("OpenVPN Data Channel Offload", False),
        ("TAP-Windows Adapter V9", False),
        ("WireGuard Tunnel", False),
        ("Npcap Loopback Adapter", False),
        ("WAN Miniport (IP)", False),
    ],
)
def test_a_windows_card_is_told_by_its_description(adapter, is_card):
    assert bool(cards_of([{"name": "Ethernet 2", "adapter": adapter, "mac": card(1)}])) is is_card


@pytest.mark.parametrize("name", ["eth0", "ens192", "enp0s31f6", "enP8p1s0", "enX0", "eno1", "em1", "wlp2s0", "wwan0", "bond0", "en0"])
def test_a_linux_or_macos_card_is_told_by_its_name(name):
    # No description, or a blank one, depending on the agent's version.
    assert cards_of([{"name": name, "mac": card(1)}]) == cards_of([{"name": name, "adapter": " ", "mac": card(1)}]) == {card(1)}


@pytest.mark.parametrize(
    "name",
    [
        "lo",
        "docker0",
        "br-1a2b3c",
        "veth0a1b2c",
        "virbr0",
        "vnet0",
        "cali12ab",
        "cni0",
        "tap100i0",
        "vmbr0",
        "wg0",
        "tun0",
        "utun3",
        "awdl0",
    ],
)
def test_interfaces_made_by_software_are_not_cards(name):
    assert cards_of([{"name": name, "mac": card(1)}]) == frozenset()


def test_only_real_addresses_count():
    # The zeros are what a Wazuh 4.14.7 manager lists for a Linux machine's tunnels.
    answers = ["00:00:00:00:00:00", "00:00:00:00", ":".join(["00"] * 16), " ", "", None, 7, "01:00:5e:00:00:01", "ff:ff:ff:ff:ff:ff"]
    assert cards_of([{"name": "eth0", "mac": mac} for mac in answers]) == frozenset()
    assert cards_of([{"name": "eth0", "mac": "00:00:5E:00:53:AB "}]) == {"00:00:5e:00:53:ab"}
    assert cards_of([None, "eth0", {}, {"mac": card(1)}]) == frozenset()


# ---- whether a client runs on the machine ---------------------------------------------------------------------------


def client(hostname, *addresses):
    return VelociraptorClient(
        client_id="C.aaaaaaaaaaaaaaaa",
        agent_information={"version": "0.76.3", "name": "velociraptor", "build_time": "", "build_url": ""},
        os_info={
            "system": "windows",
            "hostname": hostname,
            "release": "",
            "machine": "",
            "fqdn": hostname,
            "mac_addresses": list(addresses) or None,
        },
        first_seen_at=0,
        last_seen_at=0,
        last_ip="",
        last_interrogate_flow_id="",
        last_interrogate_artifact_name="",
        labels=[],
        last_hunt_timestamp=0,
        last_event_table_version=0,
        last_label_timestamp=0,
    )


def same_machine(cards, velociraptor_client, *others):
    return ClientCards([velociraptor_client, *others]).same_machine(frozenset(cards), velociraptor_client)


@pytest.mark.parametrize(
    "cards, clients_cards, same",
    [
        ([card(1)], [card(1)], True),
        # What the client has besides doesn't matter: a VPN adapter, a container's.
        ([card(1)], ["02:50:41:00:00:01", card(1).upper(), card(9)], True),
        # A card more since the client enrolled.
        ([card(1), card(2), card(3)], [card(1), card(2)], True),
        # Half isn't enough: that one may be a fixed address we don't know of.
        ([card(1), card(2)], [card(1)], False),
        ([card(1), card(2), card(3)], [card(1)], False),
        ([card(1)], [card(2)], False),
        ([card(1)], [], False),
        ([], [card(1)], False),
        ([], [], False),
    ],
)
def test_more_than_half_of_the_agents_cards_must_be_the_clients(cards, clients_cards, same):
    assert same_machine(cards, client("DC01", *clients_cards)) is same


@pytest.mark.parametrize("start", REPEATED_ADDRESSES)
def test_an_address_two_customers_machines_can_have_proves_nothing(start):
    address = (start + ":01:02:03:04")[:17]
    assert same_machine([address], client("DC01", address)) is False
    # It stays one of the agent's cards, so one other shared address is still only half.
    assert same_machine([address, card(1)], client("DC01", address, card(1))) is False
    assert same_machine([address, card(1), card(2)], client("DC01", address, card(1), card(2))) is True


def test_an_address_many_machines_report_proves_nothing():
    dc01 = client("DC01", card(1))
    others = [client(f"PC-{number}", card(1)) for number in range(EARLIER_NAMES + 1)]
    # The machine's own earlier names: renamed, or installed again under another name.
    assert same_machine([card(1)], dc01, *others[:EARLIER_NAMES]) is True
    assert same_machine([card(1)], dc01, *others) is False
    # The same host name again is the machine enrolled twice, or another customer's: matching.py settles that.
    assert same_machine([card(1)], dc01, *[client("DC01", card(1))] * 5) is True


# ---- reading them from Wazuh ----------------------------------------------------------------------------------------


@pytest.fixture
def wazuh(monkeypatch):
    """Wazuh's inventory: the agents asked for, in order, and the answers to give."""

    class Wazuh:
        asked = []
        down = False
        refused = ()
        answer = None

        async def get(self, endpoint, params=None):
            agent_id = endpoint.removeprefix("/syscollector/").removesuffix("/netiface")
            self.asked.append(agent_id)
            if self.down:
                return {"success": False, "message": "timed out"}
            if agent_id in self.refused:
                url = f"https://wazuh.example:55000{endpoint}?limit=500"
                error = f"400 Client Error: Bad Request for url: {url}"
                return {"success": False, "message": f"Failed to send GET request to {endpoint} with error: {error}"}
            interfaces = [{"name": "eth0", "mac": card(int(agent_id) % 256)}]
            return {"success": True, "data": self.answer or {"data": {"affected_items": interfaces}}}

    fake = Wazuh()
    fake.asked = []
    monkeypatch.setattr(reads, "send_get_request", fake.get)
    monkeypatch.setattr(reads, "_known", {})
    return fake


def agents(*numbers):
    return [AgentRef(key=number, hostname=f"host-{number}", velociraptor_id=None, agent_id=f"{number:03}") for number in numbers]


def test_each_sync_reads_a_limited_number_of_agents_the_longest_unread_first(wazuh, monkeypatch):
    monkeypatch.setattr(reads, "READS_PER_SYNC", 2)
    assert asyncio.run(reads.network_cards(agents(1, 2, 3))) == {1: {card(1)}, 2: {card(2)}}
    # A new agent and the one left over come before those already read, whose cards are still known.
    assert asyncio.run(reads.network_cards(agents(1, 2, 3, 4))) == {number: {card(number)} for number in (1, 2, 3, 4)}
    asyncio.run(reads.network_cards(agents(1, 2, 3, 4)))
    assert [sorted(wazuh.asked[start : start + 2]) for start in (0, 2, 4)] == [["001", "002"], ["003", "004"], ["001", "002"]]


def test_a_re_registered_agent_is_read_again(wazuh):
    asyncio.run(reads.network_cards(agents(1)))
    again = AgentRef(key=1, hostname="host-1", velociraptor_id=None, agent_id="007")
    assert asyncio.run(reads.network_cards([again])) == {1: {card(7)}}


def test_wazuh_not_answering_ends_the_reads(wazuh):
    wazuh.down = True
    assert not any(asyncio.run(reads.network_cards(agents(*range(1, 10)))).values())
    assert len(wazuh.asked) == reads.FAILURES_IN_A_ROW
    # The next sync starts with the agents it didn't get to, so one agent's failure never blocks the rest.
    wazuh.down, wazuh.asked = False, []
    assert asyncio.run(reads.network_cards(agents(*range(1, 10)))) == {number: {card(number)} for number in range(1, 10)}
    assert set(wazuh.asked[-3:]).isdisjoint(wazuh.asked[:6]) and len(wazuh.asked) == 9


def test_wazuh_refusing_some_agents_does_not_end_the_reads(wazuh):
    """Wazuh answers 400 for an agent whose cluster node is gone. With more such agents than
    ``FAILURES_IN_A_ROW``, the reads used to stop there at every sync."""
    wazuh.refused = [f"{number:03}" for number in range(1, 6)]
    cards = asyncio.run(reads.network_cards(agents(*range(1, 10))))
    assert cards == {number: frozenset() if number < 6 else {card(number)} for number in range(1, 10)}


def test_the_reads_stop_when_they_take_too_long(wazuh, monkeypatch):
    monkeypatch.setattr(reads, "SECONDS_PER_SYNC", -1)
    assert asyncio.run(reads.network_cards(agents(1, 2))) == {}
    assert wazuh.asked == []


@pytest.mark.parametrize("answer", [{"data": {"affected_items": []}}, {"data": {"affected_items": None}}, {"data": None}, ["odd"], "odd"])
def test_an_answer_without_interfaces_is_no_cards(wazuh, answer):
    wazuh.answer = answer
    assert asyncio.run(reads.network_cards(agents(1))) == {1: frozenset()}


@pytest.mark.parametrize("agent_id", [None, "", "Unknown", "../agents"])
def test_only_a_wazuh_agent_id_goes_into_the_request(wazuh, agent_id):
    odd = AgentRef(key=1, hostname="host-1", velociraptor_id=None, agent_id=agent_id)
    assert asyncio.run(reads.network_cards([odd])) == {}
    assert wazuh.asked == []
