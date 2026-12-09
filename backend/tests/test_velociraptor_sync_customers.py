"""The agent sync never gives an agent another customer's machine.

Collections, commands and quarantine go to an agent's stored Velociraptor client. Both syncs run here
as the scheduler runs them, on in-memory SQLite; Wazuh and Velociraptor are lists. No network, no MySQL.

Run with: cd backend && ../.venv/bin/python -m pytest tests/test_velociraptor_sync_customers.py
"""

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import datetime

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import pytest  # noqa: E402
from sqlalchemy import update  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402
from sqlmodel import select  # noqa: E402

import app.agents.services.network_cards as reads  # noqa: E402
import app.agents.services.sync as sync  # noqa: E402
from app.agents.velociraptor.schema.agents import Organization  # noqa: E402
from app.agents.velociraptor.schema.agents import VelociraptorClients  # noqa: E402
from app.agents.velociraptor.schema.agents import (  # noqa: E402
    VelociraptorOrganizations,
)
from app.agents.wazuh.schema.agents import WazuhAgentsList  # noqa: E402
from app.db.universal_models import AgentAutomaticTag  # noqa: E402
from app.db.universal_models import AgentInventoryCheck  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402
from app.db.universal_models import Customers  # noqa: E402
from tests.test_agent_customer_from_groups import wazuh_agent  # noqa: E402
from tests.test_velociraptor_client_matching import make_client  # noqa: E402

ACME_CLIENT = "C.aaaaaaaaaaaaaaaa"
GLOBEX_CLIENT = "C.bbbbbbbbbbbbbbbb"
ACME_CARD = "00:00:5e:00:53:0a"
GLOBEX_CARD = "00:00:5e:00:53:0b"
ACME_DC01 = make_client(ACME_CLIENT, "DC01", cards=[ACME_CARD])
GLOBEX_DC01 = make_client(GLOBEX_CLIENT, "DC01", cards=[GLOBEX_CARD])
TABLES = (
    "customers",
    "agents",
    "agent_vulnerabilities",
    "agent_datastore",
    "agent_automatic_tag",
    "agent_inventory_check",
    "criticality_rule",
    "agent_rule_level",
)


class Stack:
    """CoPilot's database, and what Wazuh and Velociraptor answer."""

    def __init__(self, factory):
        self.session = factory
        self.wazuh = []  # (agent id, host name, groups, when it was registered)
        self.cards = {}  # by agent id
        self.cards_asked = []
        self.clients = []
        self.while_reading_cards = None

    async def add_customers(self, *codes):
        async with self.session() as session:
            session.add_all([Customers(customer_code=code, customer_name=code) for code in codes])
            await session.commit()

    async def add_agent(self, agent_id, hostname, customer_code, **velociraptor):
        async with self.session() as session:
            row = Agents(
                agent_id=agent_id,
                ip_address="192.0.2.10",
                os="Microsoft Windows Server 2022",
                hostname=hostname,
                label="default",
                wazuh_last_seen=datetime(2026, 11, 1),
                wazuh_agent_version="Wazuh v4.14.1",
                customer_code=customer_code,
                **velociraptor,
            )
            session.add(row)
            await session.commit()

    async def agent(self, hostname="DC01"):
        async with self.session() as session:
            return (await session.execute(select(Agents).where(Agents.hostname == hostname))).scalars().one()

    async def find_software(self):
        """DC01 checked for automatic tags while it was Acme's (#1434)."""
        row = (await self.agent()).id
        async with self.session() as session:
            session.add(AgentAutomaticTag(agent_row_id=row, customer_code="acme", tag_key="domain-controller"))
            session.add(AgentInventoryCheck(agent_row_id=row, status="full"))
            await session.commit()

    async def software(self):
        """How many automatic tags and checks are left."""
        async with self.session() as session:
            return [len((await session.execute(select(model))).scalars().all()) for model in (AgentAutomaticTag, AgentInventoryCheck)]

    async def sync(self):
        await sync.sync_agents_wazuh()
        return await sync.sync_agents_velociraptor()

    async def read_cards(self, endpoint, params=None):
        agent_id = endpoint.split("/")[2]
        self.cards_asked.append(agent_id)
        if self.while_reading_cards:
            await self.while_reading_cards()
        if agent_id not in self.cards:
            return {"success": False, "message": "timed out"}
        return {"success": True, "data": {"data": {"affected_items": [{"name": "eth0", "mac": self.cards[agent_id]}]}}}


def run(monkeypatch, scenario):
    async def _run():
        engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        tables = [SQLModel.metadata.tables[name] for name in TABLES]
        async with engine.begin() as connection:
            await connection.run_sync(lambda sync_connection: SQLModel.metadata.create_all(sync_connection, tables=tables))
        stack = Stack(async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False))

        @asynccontextmanager
        async def db_session():
            async with stack.session() as session:
                yield session

        async def verified():
            return True

        async def wazuh_agents():
            return WazuhAgentsList(agents=[wazuh_agent(*agent) for agent in stack.wazuh], success=True, message="ok")

        async def organizations():
            return VelociraptorOrganizations(organizations=[Organization(Name="root", OrgId="root")])

        async def clients(org_id):
            return VelociraptorClients(clients=stack.clients)

        monkeypatch.setattr(sync, "get_db_session", db_session)
        monkeypatch.setattr(sync, "is_velociraptor_verified", verified)
        monkeypatch.setattr(sync, "fetch_wazuh_agents", wazuh_agents)
        monkeypatch.setattr(sync, "fetch_velociraptor_organizations", organizations)
        monkeypatch.setattr(sync, "fetch_velociraptor_clients", clients)
        monkeypatch.setattr(reads, "send_get_request", stack.read_cards)
        monkeypatch.setattr(reads, "_known", {})
        try:
            await scenario(stack)
        finally:
            await engine.dispose()

    asyncio.run(_run())


# ---- a new match ----------------------------------------------------------------------------------------------------


def test_an_agent_gets_the_client_on_its_own_machine_only(monkeypatch):
    async def scenario(stack):
        await stack.add_customers("acme", "globex")
        stack.wazuh = [("001", "DC01", ["Windows_acme"])]
        stack.cards = {"001": ACME_CARD}

        # Acme's DC01 isn't in Velociraptor yet; Globex's is.
        stack.clients = [GLOBEX_DC01]
        response = await stack.sync()
        assert (await stack.agent()).velociraptor_id is None
        assert "needs review: DC01" in response.message

        stack.clients = [GLOBEX_DC01, ACME_DC01]
        await stack.sync()
        agent = await stack.agent()
        assert (agent.velociraptor_id, agent.velociraptor_org, agent.velociraptor_id_pinned) == (ACME_CLIENT, "root", False)

    run(monkeypatch, scenario)


def test_wazuh_is_asked_only_about_agents_that_need_it(monkeypatch):
    async def scenario(stack):
        await stack.add_customers("acme", "globex")
        await stack.add_agent("001", "DC01", "acme", velociraptor_id=ACME_CLIENT)
        stack.wazuh = [("001", "DC01", ["Windows_acme"]), ("002", "WEB01", ["Windows_acme"]), ("003", "SQL01", ["Windows_globex"])]
        stack.clients = [ACME_DC01, GLOBEX_DC01, make_client("C.cccccccccccccccc", "SQL01", cards=[GLOBEX_CARD])]
        # Wazuh doesn't answer about SQL01: it waits, and DC01's match is refreshed all the same.
        await stack.sync()
        assert stack.cards_asked == ["003"]
        assert (await stack.agent("SQL01")).velociraptor_id is None
        dc01 = await stack.agent("DC01")
        assert dc01.velociraptor_id == ACME_CLIENT and dc01.velociraptor_last_seen is not None

    run(monkeypatch, scenario)


@pytest.mark.parametrize(
    "customers, matched",
    [
        (["acme"], True),
        # A fresh CoPilot on a stack that already has several customers' machines.
        ([], False),
    ],
)
def test_the_host_name_is_enough_while_there_is_one_customer(monkeypatch, customers, matched):
    async def scenario(stack):
        await stack.add_customers(*customers)
        stack.wazuh = [("001", "DC01", ["Windows_acme"])]
        stack.clients = [GLOBEX_DC01]
        await stack.sync()
        assert (await stack.agent()).velociraptor_id == (GLOBEX_CLIENT if matched else None)
        assert stack.cards_asked == ([] if matched else ["001"])

    run(monkeypatch, scenario)


def test_an_id_set_by_hand_during_the_sync_stays(monkeypatch):
    async def scenario(stack):
        await stack.add_customers("acme", "globex")
        stack.wazuh = [("001", "DC01", ["Windows_acme"])]
        stack.cards = {"001": ACME_CARD}
        stack.clients = [ACME_DC01, GLOBEX_DC01]

        async def set_by_hand():
            async with stack.session() as session:
                await session.execute(update(Agents).values(velociraptor_id="C.dddddddddddddddd", velociraptor_id_pinned=True))
                await session.commit()

        stack.while_reading_cards = set_by_hand
        await stack.sync()
        agent = await stack.agent()
        assert (agent.velociraptor_id, agent.velociraptor_id_pinned) == ("C.dddddddddddddddd", True)

    run(monkeypatch, scenario)


# ---- another machine takes the agent's name in Wazuh ----------------------------------------------------------------


@pytest.mark.parametrize(
    "customers, before, agent_id, groups, kept",
    [
        # Globex's DC01 registered once Acme's was gone.
        (["acme", "globex"], "acme", "002", ["Windows_globex"], False),
        # No customer yet: it may turn out to be Globex's.
        (["acme", "globex"], "acme", "002", ["default"], False),
        (["acme", "globex"], None, "002", ["Windows_globex"], False),
        (["acme", "globex"], None, "002", ["default"], False),
        # Acme's agent was installed again.
        (["acme", "globex"], "acme", "002", ["Windows_acme"], True),
        # The same registration, moved to another customer's group by an admin.
        (["acme", "globex"], "acme", "001", ["Windows_globex"], True),
        (["acme", "globex"], None, "001", ["Windows_acme"], True),
        (["acme"], "acme", "002", ["default"], True),
    ],
)
def test_an_agent_drops_the_client_of_a_machine_that_is_no_longer_its_own(
    monkeypatch,
    audit_rows,
    customers,
    before,
    agent_id,
    groups,
    kept,
):
    async def scenario(stack):
        await stack.add_customers(*customers)
        await stack.add_agent(
            "001",
            "DC01",
            before,
            velociraptor_id=ACME_CLIENT,
            velociraptor_id_pinned=True,
            velociraptor_org="root",
            velociraptor_last_seen=datetime(2026, 11, 1),
            velociraptor_agent_version="0.76.3",
            quarantined=True,
        )
        await stack.find_software()
        stack.wazuh = [(agent_id, "DC01", groups)]
        stack.clients = [ACME_DC01]
        await stack.sync()

        agent = await stack.agent()
        assert agent.agent_id == agent_id
        assert await stack.software() == ([1, 1] if kept else [0, 0])  # the same goes for the software found on it
        assert (agent.velociraptor_id, agent.velociraptor_id_pinned, agent.quarantined) == (
            (ACME_CLIENT, True, True) if kept else (None, False, False)
        )
        if kept:
            assert audit_rows == []
            return
        assert (agent.velociraptor_org, agent.velociraptor_last_seen, agent.velociraptor_agent_version) == (None, None, None)
        (row,) = audit_rows
        assert (row.action, row.actor_username, row.customer_code, row.entity_id) == (
            "agent.velociraptor_id_change",
            "agent sync",
            before,
            agent_id,
        )
        assert row.old_value == {"velociraptor_id": ACME_CLIENT, "velociraptor_id_pinned": True}

    run(monkeypatch, scenario)


@pytest.mark.parametrize(
    "customers, before, agent_id, groups, cleared",
    [
        (["acme", "globex"], "acme", "002", ["Windows_globex"], True),
        # It may be Acme's own machine, not back in its group yet.
        (["acme", "globex"], "acme", "002", ["default"], False),
        (["acme", "globex"], None, "002", ["Windows_globex"], False),
        (["acme", "globex"], "acme", "002", ["Windows_acme"], False),
        (["acme", "globex"], "acme", "001", ["Windows_globex"], False),
        (["acme"], "acme", "002", ["default"], False),
    ],
)
def test_another_customers_machine_does_not_take_over_the_criticality(
    monkeypatch,
    audit_rows,
    customers,
    before,
    agent_id,
    groups,
    cleared,
):
    async def scenario(stack):
        await stack.add_customers(*customers)
        await stack.add_agent("001", "DC01", before, criticality="Critical", critical_asset=True)
        stack.wazuh = [(agent_id, "DC01", groups)]
        await stack.sync()

        agent = await stack.agent()
        assert agent.agent_id == agent_id
        assert (agent.criticality, agent.critical_asset) == ((None, False) if cleared else ("Critical", True))
        if not cleared:
            assert audit_rows == []
            return
        (row,) = audit_rows
        assert (row.action, row.actor_username, row.customer_code, row.entity_id) == (
            "agent.criticality_change",
            "agent sync",
            "acme",
            "002",
        )
        assert row.old_value == {"criticality": "Critical", "critical_asset": True}
        assert row.new_value == {"criticality": None, "critical_asset": False, "via": "sync"}

    run(monkeypatch, scenario)


@pytest.mark.parametrize(
    "registered_at, kept",
    [
        # Before CoPilot last saw it (2026-11-01): moved to Globex's group by an admin.
        (datetime(2026, 10, 1), True),
        (datetime(2026, 11, 2), False),
        # Wazuh doesn't say: the id has to do.
        (None, True),
    ],
)
def test_another_machine_can_get_the_same_wazuh_id(monkeypatch, audit_rows, registered_at, kept):
    """The highest id is free again once its agent is removed, and a rebuilt manager starts at 001."""

    async def scenario(stack):
        await stack.add_customers("acme", "globex")
        await stack.add_agent("001", "DC01", "acme", velociraptor_id=ACME_CLIENT, criticality="Critical", critical_asset=True)
        stack.wazuh = [("001", "DC01", ["Windows_globex"], registered_at)]
        stack.clients = [ACME_DC01]
        await stack.sync()

        agent = await stack.agent()
        assert (agent.customer_code, agent.velociraptor_id, agent.criticality, agent.critical_asset) == (
            ("globex", ACME_CLIENT, "Critical", True) if kept else ("globex", None, None, False)
        )
        assert [row.action for row in audit_rows] == ([] if kept else ["agent.velociraptor_id_change", "agent.criticality_change"])

    run(monkeypatch, scenario)


def test_the_new_machine_gets_its_own_client(monkeypatch):
    async def scenario(stack):
        await stack.add_customers("acme", "globex")
        await stack.add_agent("001", "DC01", "acme", velociraptor_id=ACME_CLIENT)
        stack.wazuh = [("002", "DC01", ["Windows_globex"])]
        stack.cards = {"002": GLOBEX_CARD}
        stack.clients = [ACME_DC01, GLOBEX_DC01]
        await stack.sync()
        agent = await stack.agent()
        assert (agent.customer_code, agent.velociraptor_id) == ("globex", GLOBEX_CLIENT)

    run(monkeypatch, scenario)
