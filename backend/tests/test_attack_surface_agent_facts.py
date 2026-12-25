"""What is read of the agents that could answer on a scanned port (#1468): from Wazuh's inventory, behind
``inventory_support.FakeInventory``, and from Velociraptor, behind a stand-in. No database."""

import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.agents.vulnerabilities.services import findings
from app.attack_surface.services import agent_facts
from app.attack_surface.services.agent_facts import Question
from app.attack_surface.utils.host_names import parse
from tests.inventory_support import FakeInventory
from tests.inventory_support import host

SEEN = datetime(2026, 12, 21, 3)
HERE, THERE, V6 = "203.0.113.10", "203.0.113.11", "2001:db8::10"
HTTPS, RDP, DNS = ("tcp", 443), ("tcp", 3389), ("udp", 53)


def row(row_id, hostname, customer="ACME", agent_id=None, address="10.0.0.5", client=None, org=None):
    return SimpleNamespace(
        id=row_id,
        agent_id=agent_id or f"{row_id:03d}",
        hostname=hostname,
        ip_address=address,
        customer_code=customer,
        wazuh_last_seen=SEEN,
        velociraptor_id=client,
        velociraptor_org=org,
    )


def ask(*addresses, names=(), ports=(HTTPS, RDP, DNS), agents=()):
    return Question(set(addresses), {parse(name) for name in names}, set(ports), set(agents))


class Velociraptor:
    """org -> its clients: id and last address, or an exception."""

    def __init__(self, orgs):
        self.orgs = orgs
        self.asked = []

    async def create(self, name):
        assert name == "Velociraptor"
        return self

    async def execute_query_async(self, query, org_id, timeout=None):
        assert query == agent_facts.CLIENTS
        self.asked.append(org_id)
        self.patience = timeout
        clients = self.orgs[org_id]
        if isinstance(clients, Exception):
            raise clients
        return {"success": True, "results": [{"client_id": client, "last_ip": address} for client, address in clients]}


@pytest.fixture
def read(monkeypatch):
    """Read one customer's agents, or several customers'."""

    def _read(fleet, question, *hosts, clients=None, verified=True, ask_clients=True, client_seconds=None, **problems):
        read.inventory = FakeInventory(*hosts, **problems)
        read.velociraptor = Velociraptor(clients or {})

        async def connect(name):
            return read.inventory

        async def is_verified():
            return verified

        monkeypatch.setattr(findings, "create_wazuh_indexer_client_async", connect)
        monkeypatch.setattr(agent_facts, "is_velociraptor_verified", is_verified)
        monkeypatch.setattr(agent_facts, "UniversalService", read.velociraptor)
        questions = question if isinstance(question, dict) else {"ACME": question}
        found = asyncio.run(agent_facts.read_agents(fleet, questions, ask_clients, client_seconds))
        return found if isinstance(question, dict) else found["ACME"]

    read = _read
    return _read


# --- Wazuh --------------------------------------------------------------------------------------------


def test_an_agent_with_a_scanned_address(read):
    web = host("001", "web-01", "debian", addresses=[HERE, V6], listening=[("nginx", "0.0.0.0", 443), ("java", "0.0.0.0", 8443)])
    agents = read([row(1, "web-01")], ask(HERE, V6, THERE), web)
    assert [found.row_id for found in agents.on_card(HERE)] == [found.row_id for found in agents.on_card(V6)] == [1]
    assert not agents.on_card(THERE)
    agent = agents.by_id[1]
    assert (agent.cards, agent.last_seen) == ({HERE, V6}, SEEN)
    # Only the ports the scans found are read. Every host of the harness has one for DNS.
    assert agent.listens == {HTTPS: "nginx", DNS: "named"}


def test_an_address_is_read_however_it_is_written(read):
    agents = read([row(1, "web-01")], ask(V6), host("001", "web-01", addresses=["2001:0DB8:0:0::10"]))
    assert agents.by_id[1].cards == {V6}


def test_an_agent_without_the_address_is_known_not_to_have_it(read):
    server = host("001", "srv-01", hostname="SRV01.corp.example")
    agents = read([row(1, "srv-01"), row(2, "silent")], ask(HERE, names=["SRV01"], agents=[2]), server)
    assert agents.by_id[1].cards == frozenset()
    # Wazuh lists nothing at all of this one.
    assert (agents.by_id[2].cards, agents.by_id[2].listens, agents.by_id[2].machine) == (None, None, None)


def test_a_computer_is_found_by_the_name_it_gives_itself(read):
    fleet = [row(1, "acme-dc"), row(2, "SRV02"), row(3, "other"), row(4, "acme-files"), row(5, "acme-files-east")]
    hosts = [
        host("001", "acme-dc", hostname="DC01.corp.example"),
        host("002", "SRV02", hostname="SRV02"),
        host("003", "other", hostname="dc010"),
        host("004", "acme-files", hostname="acme-fileserver-02"),
        # Windows writes them in capitals.
        host("005", "acme-files-east", hostname="ACME-FILESERVER-EAST"),
    ]
    agents = read(fleet, ask(HERE, names=["dc01", "srv02.corp.example", "ACME-FILESERVER"]), *hosts)
    machines = {row_id: str(agent.machine) for row_id, agent in agents.by_id.items() if agent.machine}
    assert machines == {1: "dc01.corp.example", 2: "srv02", 4: "acme-fileserver-02", 5: "acme-fileserver-east"}
    assert [agent.row_id for agent in agents.with_host(parse("DC01"))] == [1]
    assert [agent.row_id for agent in agents.with_host(parse("ACME-FILESERVER"))] == [4, 5]


def test_an_agent_wazuh_calls_by_the_name_is_asked_for_its_own(read):
    # Another computer: the name the port gave isn't its own.
    agents = read([row(1, "srv01")], ask(HERE, names=["SRV01"]), host("001", "srv01", hostname="old-laptop"))
    assert str(agents.by_id[1].machine) == "old-laptop"


def test_where_wazuh_takes_an_agent_from(read):
    agents = read([row(1, "web-01")], ask(HERE), host("001", "web-01", connects_from=HERE, listening=[("nginx", "::", 443)]))
    [agent] = agents.connecting_from(HERE)
    assert (dict(agent.connects_from), agent.cards, agent.listens[HTTPS]) == ({HERE: "wazuh"}, frozenset(), "nginx")


def test_what_listens_on_a_port(read):
    listening = [
        ("elsewhere", "10.0.0.5", 443),
        ("everywhere", "0.0.0.0", 443),
        ("here\u202e", HERE, 443),
        ("", "0.0.0.0", 3389),
        ("svchost.exe", "::", 3389),
    ]
    web = host("001", "web-01", addresses=[HERE], listening=listening)
    assert read([row(1, "web-01")], ask(HERE), web).by_id[1].listens == {HTTPS: "here", RDP: "svchost.exe", DNS: "named"}
    # Only the machine itself reaches these.
    local = host("001", "web-01", addresses=[HERE], listening=[("nginx", "127.0.0.1", 443), ("nginx", "::1", 443)])
    assert read([row(1, "web-01")], ask(HERE, ports=[HTTPS]), local).by_id[1].listens == {}


def test_an_older_wazuh_has_no_inventory(read):
    """Its list of agents has one address of each."""
    agents = read([row(1, "web-01", address=HERE), row(2, "srv-01"), row(3, "odd", address="any")], ask(HERE))
    assert [agent.row_id for agent in agents.on_card(HERE)] == [1]
    assert (agents.by_id[2].cards, agents.by_id[3].cards) == (None, None)
    # The inventory knows better. It is asked though nothing else points at the agent: it would know better only
    # once the agent was matched, and the match would come and go.
    moved = host("001", "web-01", addresses=[THERE])
    assert read([row(1, "web-01", address=HERE)], ask(HERE), moved).by_id[1].cards == frozenset()


def test_documents_that_could_be_two_agents_are_nobody_s(read):
    web = host("001", "web-01", addresses=[HERE])
    # Another customer's agent has the same id and host name.
    agents = read([row(1, "web-01"), row(2, "web-01", "GLOBEX", agent_id="001")], ask(HERE), web)
    assert not agents.on_card(HERE)
    # Two Wazuh clusters report one.
    assert not read([row(1, "web-01")], ask(HERE), web, host("001", "web-01", cluster="other")).on_card(HERE)


def test_each_customer_gets_its_own_agents(read):
    fleet = [row(1, "web-01"), row(2, "web-02", "GLOBEX"), row(3, "web-03", "INITECH"), row(4, "web-04", None), row(5, "web-05", "acme")]
    hosts = [host(f"{i:03d}", f"web-{i:02d}", addresses=[HERE]) for i in range(1, 6)]
    found = read(fleet, {"ACME": ask(HERE), "GLOBEX": ask(THERE)}, *hosts)
    assert {code: [agent.row_id for agent in agents.on_card(HERE)] for code, agents in found.items()} == {"ACME": [1, 5], "GLOBEX": [2]}
    # Of the others, whose address it is was all that was read.
    assert read.inventory.clients["ports"].indexer.asked_agents() == {"001", "002", "005"}


@pytest.mark.parametrize("problem", [{"unreadable": "networks"}, {"unreadable": "ports"}, {"unreadable": "system"}])
def test_part_of_the_inventory_is_none_of_it(read, problem):
    with pytest.raises(ConnectionError):
        read([row(1, "web-01")], ask(HERE), host("001", "web-01", addresses=[HERE]), **problem)


def test_nothing_is_asked_without_agents(read):
    assert not read([], ask(HERE), unreadable="networks").by_id


def test_many_addresses_names_and_agents_are_asked_in_parts(read, monkeypatch):
    for limit in ("ADDRESSES", "NAMES", "PAIRS"):
        monkeypatch.setattr(agent_facts, limit, 2)
    addresses = [f"203.0.113.{i}" for i in range(1, 8)]
    fleet = [row(i, f"web-{i:02d}") for i in range(1, 8)] + [row(i, f"srv-{i:02d}") for i in range(11, 16)]
    hosts = [host(f"{i:03d}", f"web-{i:02d}", addresses=[f"203.0.113.{i}"], listening=[("nginx", "::", 443)]) for i in range(1, 8)]
    hosts += [host(f"{i:03d}", f"srv-{i:02d}", hostname=f"dc{i}") for i in range(11, 16)]
    agents = read(fleet, ask(*addresses, names=[f"DC{i}" for i in range(11, 16)]), *hosts)
    assert [agents.on_card(address)[0].row_id for address in addresses] == [1, 2, 3, 4, 5, 6, 7]
    assert all(agents.by_id[i].listens[HTTPS] == "nginx" for i in range(1, 8))
    assert [str(agents.by_id[i].machine) for i in range(11, 16)] == ["dc11", "dc12", "dc13", "dc14", "dc15"]


# --- Velociraptor -------------------------------------------------------------------------------------

CLIENT, OTHER = "C.0123456789abcdef", "C.fedcba9876543210"


def test_where_a_client_connects_from(read):
    fleet = [
        row(1, "web-01", client=CLIENT, org="root"),
        row(2, "web-02", client=OTHER),
        row(3, "web-03", client="Unknown"),
        row(4, "web-04"),
    ]
    clients = {"root": [(CLIENT, f"{HERE}:50123"), (OTHER, f"[{V6}]:50123"), ("C.0000000000000000", f"{HERE}:1")]}
    web = host("001", "web-01", listening=[("nginx", "0.0.0.0", 443)])
    agents = read(fleet, ask(HERE, V6), web, clients=clients)
    assert [agent.row_id for agent in agents.connecting_from(HERE)] == [1]
    assert [agent.row_id for agent in agents.connecting_from(V6)] == [2]
    # Its ports are read then, though nothing else pointed at it.
    assert (dict(agents.by_id[1].connects_from), agents.by_id[1].listens[HTTPS]) == ({HERE: "velociraptor"}, "nginx")
    assert agents.clients_read


def test_a_client_of_an_org_of_its_own(read):
    fleet = [
        row(1, "web-01", client=f"{CLIENT}-O123", org="O123"),
        row(2, "web-02", client=OTHER, org="O123"),
        row(3, "web-03", client=OTHER),
    ]
    clients = {"O123": [(f"{CLIENT}-O123", f"{HERE}:1"), (OTHER, f"{THERE}:1")], "root": [(OTHER, f"{HERE}:2")]}
    agents = read(fleet, ask(HERE, THERE), clients=clients)
    assert [agent.row_id for agent in agents.connecting_from(HERE)] == [1, 3]
    assert [agent.row_id for agent in agents.connecting_from(THERE)] == [2]


def test_a_client_that_two_agents_have_is_nobody_s(read):
    fleet = [row(1, "web-01", client=CLIENT), row(2, "web-02", "GLOBEX", client=CLIENT.lower())]
    assert not read(fleet, ask(HERE), clients={"root": [(CLIENT, f"{HERE}:1")]}).connecting_from(HERE)


def test_velociraptor_that_doesn_t_answer(read, monkeypatch):
    fleet = [row(1, "web-01", client=CLIENT), row(2, "db-01", "GLOBEX", client=f"{OTHER}-O1", org="O1")]
    clients = {"root": [(CLIENT, f"{HERE}:1")], "O1": HTTPException(status_code=403, detail="Permission denied")}
    found = read(fleet, {"ACME": ask(HERE), "GLOBEX": ask(HERE)}, clients=clients)
    # Each customer is only as well known as the orgs its own agents are in.
    assert (found["ACME"].clients_read, found["GLOBEX"].clients_read) == (True, False)
    assert [agent.row_id for agent in found["ACME"].connecting_from(HERE)] == [1]


@pytest.mark.parametrize("seconds, asked", [(None, ["O1", "O2", "O3"]), (4, ["O1"])])
def test_velociraptor_that_answers_nobody_is_soon_left_alone(read, seconds, asked):
    """After three of its orgs. Someone who waits for the answer waits for one, and not for long."""
    fleet = [row(i, f"web-{i}", client=f"C.{i:016x}-O{i}", org=f"O{i}") for i in range(1, 9)]
    clients = {f"O{i}": HTTPException(status_code=504, detail="slow") for i in range(1, 9)}
    assert not read(fleet, ask(HERE), clients=clients, client_seconds=seconds).clients_read
    assert (read.velociraptor.asked, read.velociraptor.patience) == (asked, seconds)


def test_velociraptor_is_asked_only_when_it_helps(read):
    fleet = [row(1, "web-01", client=CLIENT)]
    # Not set up: there is nothing to wait for.
    assert read(fleet, ask(HERE), verified=False).clients_read
    # Nobody wanted to know.
    assert not read(fleet, ask(HERE), ask_clients=False).clients_read
