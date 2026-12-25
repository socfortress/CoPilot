"""E2E for #1468 against a real indexer — NOT collected by pytest; run by hand.

Which agents answer on a scanned port is told from Wazuh's inventory (``services/agent_facts.py``).
``tests/inventory_support`` answers those searches for the other tests; this runs them on a real OpenSearch, three
shards, with the fields typed as Wazuh 4.14 types them (``strict``), and checks that:

  A) for every read the unit tests make, it says what the stand-in says;
  B) a computer is found by the name a port gave, however the inventory writes it;
  C) an indexer without inventory is no inventory, not an error;
  D) a large fleet is read in good time.

Start a disposable OpenSearch as ``customer_portal_exposure_indexer_e2e.py`` says, then:

    .venv/bin/python tests/e2e/attack_surface_agents_indexer_e2e.py [agents for D, default 3000]

No MySQL. Without an OpenSearch at E2E_OPENSEARCH_URL it says so and exits 0.
"""

import asyncio
import os
import sys
import time
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "e2e-test-secret-not-the-default")

import pytest  # noqa: E402
from elasticsearch7 import AsyncElasticsearch  # noqa: E402

from app.agents.vulnerabilities.services import findings  # noqa: E402
from app.attack_surface.services import agent_facts  # noqa: E402
from app.attack_surface.services import agent_matching  # noqa: E402
from app.attack_surface.utils.host_names import parse  # noqa: E402
from app.attack_surface.utils.host_names import same_computer  # noqa: E402
from tests.e2e.automatic_tags_indexer_e2e import forget  # noqa: E402
from tests.e2e.automatic_tags_indexer_e2e import real_client  # noqa: E402
from tests.e2e.automatic_tags_indexer_e2e import store  # noqa: E402
from tests.e2e.customer_portal_exposure_indexer_e2e import URL  # noqa: E402
from tests.e2e.customer_portal_exposure_indexer_e2e import reachable  # noqa: E402
from tests.inventory_support import KINDS  # noqa: E402
from tests.inventory_support import host  # noqa: E402
from tests.test_attack_surface_agent_facts import HTTPS  # noqa: E402
from tests.test_attack_surface_agent_facts import ask  # noqa: E402
from tests.test_attack_surface_agent_facts import row  # noqa: E402

TESTS = ("facts", "matching", "decisions")
read_agents, read_clients = agent_facts.read_agents, agent_facts._read_clients

#: How ports give a computer's name, and how the inventory can have it.
GIVEN = "web01 WEB01 web01.corp.example web01.lab.example srv_01 acme-fileserver ACME-FILESERVER.corp.example acme-fileserver-02 a 10-20".split()
KNOWN = """
    web01 WEB01 Web01.Corp.Example web01.lab.example web011 xweb01 web01x.corp.example web01-corp srv_01 SRV-01 srvx01 acme-fileserver
    ACME-FILESERVER-02 acme-fileserver-02.corp.example acme-fileserve acme-fileserver.corp.example.net a A.b ab 10-20 10.20
""".split()
results = []


def check(name, passed, detail=""):
    results.append((name, passed, detail))
    print(f"  {'PASS' if passed else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not passed else ""))


def shown(found):
    """What was read, for comparing."""
    return {code: (agents.clients_read, agents.by_id) for code, agents in found.items()}


class Twice:
    """A pytest plugin: what a test reads is read again on the real indexer, from the same documents. Velociraptor
    isn't asked again."""

    def __init__(self):
        self.reads = 0
        self.different = []
        self.failed = []

    @pytest.fixture(autouse=True)
    def _twice(self, monkeypatch, request):
        said = []

        async def ask_velociraptor(*args):
            said.append(await read_clients(*args))
            return said[-1]

        async def ask_nobody(*_):
            return said[-1]

        async def both(fleet, questions, *more, **named):
            with patch.object(agent_facts, "_read_clients", ask_velociraptor):
                found = await read_agents(fleet, questions, *more, **named)
            stand_in = await findings.create_wazuh_indexer_client_async("Wazuh-Indexer")
            inventory = {kind: [{**doc} for doc in stand_in.clients[kind].indexer.docs] for kind in KINDS}
            for documents in inventory.values():
                for document in documents:
                    document.pop("_id")
            admin = await real_client("")
            try:
                await store(admin, lambda: [inventory])
            finally:
                await admin.close()
            with (
                patch.object(findings, "create_wazuh_indexer_client_async", real_client),
                patch.object(agent_facts, "_read_clients", ask_nobody),
            ):
                real = await read_agents(fleet, questions, *more, **named)
            self.reads += 1
            if shown(real) != shown(found):
                self.different.append(f"{request.node.name}: {shown(real)} vs {shown(found)}")
            return found

        for module in (agent_facts, agent_matching):
            monkeypatch.setattr(module, "read_agents", both)

    def pytest_runtest_logreport(self, report):
        if report.failed:
            self.failed.append(report.nodeid)


async def read(fleet, question):
    with patch.object(findings, "create_wazuh_indexer_client_async", real_client):
        return (await read_agents(fleet, {"ACME": question}, ask_clients=False))["ACME"]


async def names_and_sizes(fleet_size):
    admin = AsyncElasticsearch([URL], timeout=120)
    try:
        print("\n=== B) names ===")
        fleet = [row(i, f"agent-{i}", agent_id=f"{i:03d}") for i in range(1, len(KNOWN) + 1)]
        await store(admin, lambda: [host(f"{i:03d}", f"agent-{i}", hostname=known) for i, known in enumerate(KNOWN, 1)])
        for given in GIVEN:
            agents = await read(fleet, ask("203.0.113.10", names=[given]))
            called = sorted(str(agent.machine) for agent in agents.with_host(parse(given)))
            wanted = sorted(str(parse(known)) for known in KNOWN if parse(known) and same_computer(parse(given), parse(known)))
            check(given, called == wanted and wanted != [], f"{called} vs {wanted}")

        print(f"\n=== D) {fleet_size:,} agents ===")

        def servers():
            for i in range(fleet_size):
                address = f"198.18.{i // 250}.{i % 250 + 1}"
                open_ports = [("svchost.exe", "0.0.0.0", 49664 + n) for n in range(15)] + [("nginx", "0.0.0.0", 443)]
                yield host(f"{i:05d}", f"srv-{i:05d}", addresses=[address], listening=open_ports)

        stored = await store(admin, servers)
        fleet = [row(i, f"srv-{i:05d}", agent_id=f"{i:05d}") for i in range(fleet_size)]
        addresses = [f"198.18.{i // 250}.{i % 250 + 1}" for i in range(fleet_size)]
        started = time.perf_counter()
        agents = await read(fleet, ask(*addresses, names=[f"SRV-{i:05d}" for i in range(0, fleet_size, 10)]))
        print(
            f"  {stored:,} documents; {fleet_size:,} addresses and {fleet_size // 10:,} names read in {time.perf_counter() - started:.1f} s",
        )
        check(
            "every address leads to its agent",
            all([agent.row_id for agent in agents.on_card(a)] == [i] for i, a in enumerate(addresses)),
        )
        check("...with what listens there", all(agent.listens[HTTPS] == "nginx" for agent in agents.by_id.values()))
    finally:
        await forget(admin)
        await admin.close()

    print("\n=== C) no inventory ===")
    agents = await read([row(1, "web-01", address="203.0.113.10")], ask("203.0.113.10", names=["web-01"]))
    check("the address Wazuh's list has is what is left", [agent.row_id for agent in agents.on_card("203.0.113.10")] == [1])


def main(fleet_size):
    if not asyncio.run(reachable()):
        print(f"SKIPPED: no OpenSearch at {URL} (see the docstring to start one)")
        return True
    print("\n=== A) what the unit tests read ===")
    twice = Twice()
    files = [f"tests/test_attack_surface_agent_{name}.py" for name in TESTS]
    ended = pytest.main(["-q", "-p", "no:cacheprovider", *files], plugins=[twice])
    check("the tests pass", ended == 0, twice.failed)
    check(f"{twice.reads} reads say the same", twice.reads > 50 and not twice.different, "; ".join(twice.different)[:3000])
    asyncio.run(names_and_sizes(fleet_size))

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{'=' * 60}\nRESULT: {passed}/{len(results)} checks passed")
    for name, ok, detail in results:
        if not ok:
            print(f"  FAILED: {name} [{str(detail)[:1500]}]")
    return passed == len(results)


if __name__ == "__main__":
    sys.exit(0 if main(int(sys.argv[1]) if len(sys.argv) > 1 else 3000) else 1)
