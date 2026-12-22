"""Deleting one agent deletes that agent only, when another agent carries the same Wazuh id (#1414).

A Wazuh agent id is unique per Wazuh manager only: two customers' agents can carry one, and so can a
stale row beside a new one after a manager was replaced. Real routers, real in-memory database, real
request parsing; token decoding and user lookup are replaced, and so are the Wazuh manager (its
agent check and deletion), Velociraptor and the audit writer: nothing leaves the process.

Pinned here:
- deleting an agent deletes its row by primary key and only its own child rows: the files collected from
  it for its customer, and, while no other row carries the id, every vulnerability with it; otherwise the
  vulnerabilities of its customer;
- every path: the single route (now through the shared deletion), the bulk routes and the healthcheck;
- a request names one agent: the customer, and within one customer the host name, narrow it; an id
  that more than one of the caller's agents still answers is refused, and another customer's agent is
  not found;
- the Wazuh manager's agent is deleted only while the manager names it as the row's host: another
  host's is left there and reported, an id it doesn't know has nothing to delete, and a manager that
  can't be asked deletes nothing;
- the sync giving an agent a new id gives it to the agent's own vulnerabilities only, and deletes those
  when the id may be another customer's machine's;
- no foreign key ties the child tables to ``agents.agent_id`` any more, and nothing else deletes agents.

Run with: cd backend && python -m pytest tests/test_agent_deletion_shared_id.py
"""

import asyncio
import os
import re
from datetime import datetime
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy import inspect as sa_inspect  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

import app.attack_surface.models.attack_surface  # noqa: E402,F401 — a customer's deletion looks for its scans
import app.auth.models.users  # noqa: E402,F401 — registers user/role tables
import app.connectors.talon.models.talon_v2  # noqa: E402,F401 — the service account's settings row
from app.agents.services import agent_rows  # noqa: E402
from app.agents.services import deletion  # noqa: E402
from app.agents.services import sync  # noqa: E402
from app.agents.wazuh.schema.agents import WazuhAgent  # noqa: E402
from app.agents.wazuh.services import agents as wazuh_agents  # noqa: E402
from app.agents.wazuh.services.agents import WazuhAgentCheck  # noqa: E402
from app.agents.wazuh.services.agents import WazuhAgentCheckFailed  # noqa: E402
from app.audit.models.audit import AuditResult  # noqa: E402
from app.auth.models.users import User  # noqa: E402
from app.auth.models.users import UserCustomerAccess  # noqa: E402
from app.auth.utils import AuthHandler  # noqa: E402
from app.db.db_session import get_db  # noqa: E402
from app.db.universal_models import AgentDataStore  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402
from app.db.universal_models import AgentVulnerabilities  # noqa: E402
from app.db.universal_models import Customers  # noqa: E402
from app.healthchecks.agents.services import unhealthy_delete  # noqa: E402

NOW = datetime(2026, 12, 5, 12, 0, 0)

USERS = {
    "admin": SimpleNamespace(id=1, username="admin", role_id=1),
    "ana": SimpleNamespace(id=2, username="ana", role_id=2),  # ACME's
    "gus": SimpleNamespace(id=3, username="gus", role_id=2),  # GLOBEX's
}
SCOPES = {"admin": ["admin"], "ana": ["analyst"], "gus": ["analyst"]}

TABLES = (
    "user",
    "role",
    "user_customer_access",
    "customers",
    "agents",
    "agent_datastore",
    "agent_vulnerabilities",
    "agent_automatic_tag",
    "agent_inventory_check",
    "criticality_rule",
    "agent_rule_level",
    "talon_connector_settings",
    "attack_surface_settings",
)

ACME_CLIENT = "C.aaaaaaaaaaaaaaaa"
GLOBEX_CLIENT = "C.bbbbbbbbbbbbbbbb"
LAPTOP_CLIENT = "C.cccccccccccccccc"
NEW_03_CLIENT = "C.dddddddddddddddd"

#: (agent_id, customer, hostname, Velociraptor client). 001 is two customers' id; 003 is two of
#: ACME's rows (a stale one beside a new one, as a replaced manager leaves them); 002 is nobody else's.
AGENTS = [
    ("001", "ACME", "web-01", ACME_CLIENT),
    ("001", "GLOBEX", "db-01", GLOBEX_CLIENT),
    ("002", "ACME", "laptop-7", LAPTOP_CLIENT),
    ("003", "ACME", "old-03", None),
    ("003", "ACME", "new-03", NEW_03_CLIENT),
]

#: (agent_id, customer_code, cve). 002's GLOBEX row: written before the agent moved to ACME.
VULNERABILITIES = [
    ("001", "ACME", "CVE-ACME"),
    ("001", "GLOBEX", "CVE-GLOBEX"),
    ("002", "ACME", "CVE-LAPTOP"),
    ("002", "GLOBEX", "CVE-LAPTOP-BEFORE-THE-MOVE"),
    ("003", "ACME", "CVE-03"),
]

#: (agent_id, velociraptor_id, flow, the host it was collected from). F.NOBODY is from a client neither
#: 001 has, and from before files named their agent: nobody can tell whose it is. F.LAPTOP-BEFORE is from
#: the laptop's client before Velociraptor was installed again.
DATA_STORE = [
    ("001", ACME_CLIENT, "F.ACME", "web-01"),
    ("001", GLOBEX_CLIENT, "F.GLOBEX", "db-01"),
    ("001", "C.eeeeeeeeeeeeeeee", "F.NOBODY", None),
    ("002", LAPTOP_CLIENT, "F.LAPTOP", "laptop-7"),
    ("002", "C.ffffffffffffffff", "F.LAPTOP-BEFORE", "laptop-7"),
    ("003", NEW_03_CLIENT, "F.NEW-03", "new-03"),
]


class Db:
    def __init__(self):
        self.engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.factory = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)

    async def create(self) -> "Db":
        tables = [SQLModel.metadata.tables[name] for name in TABLES]
        async with self.engine.begin() as conn:
            await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=tables))
        return self

    def session(self) -> AsyncSession:
        return self.factory()


def agent_row(agent_id, customer, hostname, client) -> Agents:
    return Agents(
        agent_id=agent_id,
        ip_address="10.0.0.1",
        os="Windows",
        hostname=hostname,
        label=customer or "default",
        wazuh_last_seen=NOW - timedelta(days=40),
        velociraptor_id=client,
        velociraptor_last_seen=NOW - timedelta(days=40) if client else None,
        wazuh_agent_version="4.9.0",
        velociraptor_agent_version="0.7.0" if client else None,
        customer_code=customer,
    )


def file_row(agent_id, client, flow, agent=None) -> AgentDataStore:
    """A file as CoPilot stores it, collected from ``agent``."""
    return AgentDataStore(
        agent_row_id=agent.id if agent else None,
        customer_code=agent.customer_code if agent else None,
        agent_id=agent_id,
        velociraptor_id=client,
        artifact_name="Generic.Client.Info",
        flow_id=flow,
        object_key=f"{agent_id}/{flow}/f.zip",
        file_name="f.zip",
        file_size=1,
        file_hash="h",
    )


async def seed(db: Db) -> None:
    async with db.session() as session:
        session.add_all(
            [
                User(id=1, username="admin", password="x" * 8, email="admin@example.com", role_id=1),
                User(id=2, username="ana", password="x" * 8, email="ana@example.com", role_id=2),
                User(id=3, username="gus", password="x" * 8, email="gus@example.com", role_id=2),
                Customers(customer_code="ACME", customer_name="Acme Corp"),
                Customers(customer_code="GLOBEX", customer_name="Globex"),
            ],
        )
        await session.commit()
        session.add(UserCustomerAccess(user_id=2, customer_code="ACME"))
        session.add(UserCustomerAccess(user_id=3, customer_code="GLOBEX"))
        agents = {None: None}
        for row in AGENTS:
            # One at a time: the row ids follow AGENTS' order.
            agent = agents[row[2]] = agent_row(*row)
            session.add(agent)
            await session.flush()
        session.add_all(
            [
                AgentVulnerabilities(agent_id=agent_id, customer_code=customer, cve_id=cve, title=cve, references="", discovered_at=NOW)
                for agent_id, customer, cve in VULNERABILITIES
            ],
        )
        session.add_all([file_row(agent_id, client, flow, agents[hostname]) for agent_id, client, flow, hostname in DATA_STORE])
        await session.commit()


async def state(db: Db) -> dict:
    """What is left: agents as (id, customer, host), vulnerabilities by CVE, files by flow."""
    async with db.session() as session:
        agents = (await session.execute(select(Agents.agent_id, Agents.customer_code, Agents.hostname).order_by(Agents.id))).all()
        cves = (await session.execute(select(AgentVulnerabilities.agent_id, AgentVulnerabilities.cve_id))).all()
        flows = (await session.execute(select(AgentDataStore.agent_id, AgentDataStore.flow_id))).all()
    return {
        "agents": [tuple(row) for row in agents],
        "cves": {cve: agent_id for agent_id, cve in cves},
        "flows": {flow: agent_id for agent_id, flow in flows},
    }


async def row_of(db: Db, hostname: str) -> Agents:
    async with db.session() as session:
        return (await session.execute(select(Agents).where(Agents.hostname == hostname))).scalars().one()


def run(scenario):
    async def _inner():
        db = await Db().create()
        try:
            await seed(db)
            return await scenario(db)
        finally:
            await db.engine.dispose()

    return asyncio.run(_inner())


ALL_CVES = {cve: agent_id for agent_id, _, cve in VULNERABILITIES}
ALL_FLOWS = {flow: agent_id for agent_id, _, flow, _ in DATA_STORE}


def without(mapping: dict, *keys) -> dict:
    return {key: value for key, value in mapping.items() if key not in keys}


# ── an agent's own child rows ───────────────────────────────────────────────────────────────────


async def _delete_rows(db: Db, hostname: str) -> None:
    agent = await row_of(db, hostname)
    async with db.session() as session:
        await agent_rows.delete_agent_rows(session, row_id=agent.id, agent_id=agent.agent_id, customer_code=agent.customer_code)
        await session.commit()


def test_an_id_no_other_agent_carries_takes_every_child_row_with_it():
    async def scenario(db):
        await _delete_rows(db, "laptop-7")
        return await state(db)

    left = run(scenario)
    assert ("002", "ACME", "laptop-7") not in left["agents"] and len(left["agents"]) == 4
    # Both of 002's vulnerabilities (one written under the customer it had before) and both files.
    assert left["cves"] == without(ALL_CVES, "CVE-LAPTOP", "CVE-LAPTOP-BEFORE-THE-MOVE")
    assert left["flows"] == without(ALL_FLOWS, "F.LAPTOP", "F.LAPTOP-BEFORE")


def test_a_shared_id_takes_only_the_rows_that_name_the_agent():
    async def scenario(db):
        await _delete_rows(db, "web-01")
        return await state(db)

    left = run(scenario)
    assert left["agents"] == [("001", "GLOBEX", "db-01"), ("002", "ACME", "laptop-7"), ("003", "ACME", "old-03"), ("003", "ACME", "new-03")]
    # ACME's vulnerability and file; GLOBEX's stay, and so does the file nobody can tell the owner of.
    assert left["cves"] == without(ALL_CVES, "CVE-ACME")
    assert left["flows"] == without(ALL_FLOWS, "F.ACME")


def test_a_stale_row_takes_none_of_the_other_rows_files():
    async def scenario(db):
        await _delete_rows(db, "old-03")
        return await state(db)

    left = run(scenario)
    assert ("003", "ACME", "old-03") not in left["agents"] and ("003", "ACME", "new-03") in left["agents"]
    assert left["flows"] == ALL_FLOWS
    # One customer's two agents with one id: their vulnerabilities can't be told apart (derived data,
    # read again by the next vulnerability sync).
    assert left["cves"] == without(ALL_CVES, "CVE-03")


# ── the routes: every path, one agent ───────────────────────────────────────────────────────────


class Upstreams:
    """The Wazuh manager and Velociraptor, recorded. The manager names every agent as the host
    CoPilot's row does unless told otherwise."""

    def __init__(self, *, wazuh_checks=None):
        self.checks, self.wazuh, self.velociraptor = [], [], []
        self.wazuh_checks = wazuh_checks or {}

    async def check_wazuh(self, agent_id, hostname):
        self.checks.append((agent_id, hostname))
        outcome = self.wazuh_checks.get((agent_id, hostname), WazuhAgentCheck.SAME_HOST)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def delete_wazuh(self, agent_id):
        self.wazuh.append(agent_id)

    async def delete_velociraptor(self, client_id):
        self.velociraptor.append(client_id)


def app_for(db: Db) -> FastAPI:
    from app.agents.routes.agents import agents_router
    from app.customers.routes.customers import customers_router

    api = FastAPI()
    api.include_router(customers_router, prefix="/customers")
    api.include_router(agents_router, prefix="/agents")

    async def _session():
        async with db.session() as session:
            yield session

    api.dependency_overrides[get_db] = _session
    return api


def call(scenario, *, upstreams=None):
    upstreams = upstreams or Upstreams()
    audit = AsyncMock()

    async def _inner():
        db = await Db().create()
        try:
            await seed(db)

            async def resolve_user(self, request, username):
                return USERS.get(username)

            with patch.object(AuthHandler, "decode_token", lambda self, token: (token, SCOPES.get(token, []))), patch.object(
                AuthHandler,
                "_resolve_user",
                resolve_user,
            ), patch.object(unhealthy_delete, "judgement_time", lambda: NOW), patch.object(
                deletion,
                "check_wazuh_agent",
                upstreams.check_wazuh,
            ), patch.object(
                deletion,
                "delete_agent_wazuh",
                upstreams.delete_wazuh,
            ), patch.object(
                deletion,
                "delete_agent_velociraptor",
                upstreams.delete_velociraptor,
            ), patch.object(
                deletion,
                "record_audit_event",
                audit,
            ):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_for(db)), base_url="http://test") as client:
                    return await scenario(client, db)
        finally:
            await db.engine.dispose()

    result = asyncio.run(_inner())
    return result, upstreams, audit


def as_user(name):
    return {"Authorization": f"Bearer {name}"}


def test_the_single_route_refuses_an_id_two_of_the_callers_agents_carry_and_deletes_nothing():
    async def scenario(client, db):
        response = await client.delete("/agents/001/delete", headers=as_user("admin"))
        return response, await state(db)

    (response, left), upstreams, audit = call(scenario)
    assert response.status_code == 409, response.text
    assert "customer_code" in response.json()["detail"] and "hostname" in response.json()["detail"]
    assert len(left["agents"]) == 5 and left["cves"] == ALL_CVES and left["flows"] == ALL_FLOWS
    assert (upstreams.checks, upstreams.wazuh, upstreams.velociraptor) == ([], [], [])
    assert audit.await_count == 0


def test_the_single_route_deletes_the_named_customers_agent_with_its_own_client_and_rows():
    async def scenario(client, db):
        response = await client.delete("/agents/001/delete", params={"customer_code": "GLOBEX"}, headers=as_user("admin"))
        return response, await state(db)

    (response, left), upstreams, audit = call(scenario)
    assert response.status_code == 200, response.text
    assert response.json() == {"success": True, "message": "Agent 001 deleted successfully"}
    assert ("001", "GLOBEX", "db-01") not in left["agents"] and ("001", "ACME", "web-01") in left["agents"]
    assert left["cves"] == without(ALL_CVES, "CVE-GLOBEX")
    assert left["flows"] == without(ALL_FLOWS, "F.GLOBEX")
    # The manager was asked about GLOBEX's host, and Velociraptor told to delete GLOBEX's client only:
    # the route used to look the client up again by the id alone, any customer's.
    assert upstreams.checks == [("001", "db-01")]
    assert upstreams.wazuh == ["001"]
    assert upstreams.velociraptor == [GLOBEX_CLIENT]
    # Audited like every other path, naming the agent deleted and no other.
    assert audit.await_count == 1
    row = audit.await_args.kwargs
    assert (row["entity_id"], row["customer_code"], row["result"]) == ("001", "GLOBEX", AuditResult.SUCCESS)
    assert row["old_value"]["hostname"] == "db-01" and row["old_value"]["velociraptor_id"] == GLOBEX_CLIENT
    assert row["new_value"] == {"via": "single"}


def test_an_analyst_deletes_their_customers_agent_and_never_sees_the_other_one():
    async def scenario(client, db):
        mine = await client.delete("/agents/001/delete", headers=as_user("ana"))
        theirs = await client.delete("/agents/001/delete", params={"customer_code": "GLOBEX"}, headers=as_user("ana"))
        return mine, theirs, await state(db)

    (mine, theirs, left), upstreams, _ = call(scenario)
    # Among ana's agents only ACME's carries 001: no ambiguity, and GLOBEX's stays.
    assert mine.status_code == 200, mine.text
    assert ("001", "GLOBEX", "db-01") in left["agents"] and ("001", "ACME", "web-01") not in left["agents"]
    assert left["cves"] == without(ALL_CVES, "CVE-ACME")
    assert left["flows"] == without(ALL_FLOWS, "F.ACME")
    assert upstreams.velociraptor == [ACME_CLIENT]
    # Another customer's agent is not found, like one that doesn't exist.
    assert theirs.status_code == 404 and "not found or access denied" in theirs.json()["detail"]


def test_within_one_customer_the_host_name_says_which_agent():
    async def scenario(client, db):
        ambiguous = await client.delete("/agents/003/delete", params={"customer_code": "ACME"}, headers=as_user("admin"))
        named = await client.delete("/agents/003/delete", params={"customer_code": "ACME", "hostname": "old-03"}, headers=as_user("admin"))
        return ambiguous, named, await state(db)

    (ambiguous, named, left), upstreams, _ = call(scenario)
    assert ambiguous.status_code == 409
    assert named.status_code == 200, named.text
    assert ("003", "ACME", "old-03") not in left["agents"] and ("003", "ACME", "new-03") in left["agents"]
    # The stale row had no client; the new one's file stays.
    assert upstreams.velociraptor == [] and left["flows"] == ALL_FLOWS


def test_the_bulk_route_names_each_agent_and_refuses_a_bare_id_two_agents_carry():
    async def scenario(client, db):
        response = await client.post(
            "/agents/bulk/delete",
            json={"agent_ids": ["001", "002"], "agents": [{"agent_id": "001", "customer_code": "GLOBEX", "hostname": "db-01"}]},
            headers=as_user("admin"),
        )
        return response, await state(db)

    (response, left), upstreams, audit = call(scenario)
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["total_requested"], body["successful_deletions"], body["failed_deletions"]) == (3, 2, 1)
    results = [(r["agent_id"], r["customer_code"], r["hostname"], r["success"]) for r in body["results"]]
    assert results == [
        ("001", None, None, False),
        ("002", "ACME", "laptop-7", True),
        ("001", "GLOBEX", "db-01", True),
    ]
    assert body["results"][0]["message"] == deletion.LOOKUP_MESSAGES[deletion.AMBIGUOUS]
    assert [a for a in left["agents"] if a[0] in ("001", "002")] == [("001", "ACME", "web-01")]
    assert left["cves"] == without(ALL_CVES, "CVE-GLOBEX", "CVE-LAPTOP", "CVE-LAPTOP-BEFORE-THE-MOVE")
    assert upstreams.velociraptor == [LAPTOP_CLIENT, GLOBEX_CLIENT]
    assert [(c.kwargs["customer_code"], c.kwargs["old_value"]["hostname"]) for c in audit.await_args_list] == [
        ("ACME", "laptop-7"),
        ("GLOBEX", "db-01"),
    ]


def test_the_bulk_delete_by_filter_deletes_each_row_alone():
    async def scenario(client, db):
        response = await client.post("/agents/bulk/delete/filter", json={"customer_code": "ACME"}, headers=as_user("admin"))
        return response, await state(db)

    (response, left), upstreams, _ = call(scenario)
    assert response.status_code == 200 and response.json()["successful_deletions"] == 4
    # GLOBEX's 001 and its rows stay: the key's cascade used to take its vulnerabilities, and the
    # delete by id its row.
    assert left["agents"] == [("001", "GLOBEX", "db-01")]
    assert left["cves"] == {"CVE-GLOBEX": "001"}
    assert left["flows"] == {"F.GLOBEX": "001", "F.NOBODY": "001"}


def test_the_healthcheck_deletes_the_customers_agent_only():
    async def scenario(client, db):
        response = await client.post(
            "/customers/GLOBEX/agents/healthcheck/wazuh/delete",
            json={"agent_ids": ["001"], "not_seen_for": {"value": 30, "unit": "days"}},
            headers=as_user("admin"),
        )
        return response, await state(db)

    (response, left), upstreams, _ = call(scenario)
    assert response.status_code == 200 and response.json()["deleted"] == 1, response.text
    assert ("001", "ACME", "web-01") in left["agents"] and ("001", "GLOBEX", "db-01") not in left["agents"]
    assert left["cves"] == without(ALL_CVES, "CVE-GLOBEX")
    assert upstreams.velociraptor == [GLOBEX_CLIENT]


def test_the_healthcheck_judges_the_oldest_of_one_customers_rows_with_an_id():
    async def scenario(client, db):
        response = await client.post(
            "/customers/ACME/agents/healthcheck/wazuh/delete/preview",
            json={"agent_ids": ["003"], "not_seen_for": {"value": 30, "unit": "days"}},
            headers=as_user("admin"),
        )
        return response

    response, _, _ = call(scenario)
    assert response.status_code == 200, response.text
    assert response.json()["agents"][0]["hostname"] == "old-03"


# ── the Wazuh manager's agent: deleted only while it is the row's host ─────────────────────────


def test_an_id_that_is_another_host_on_the_manager_is_left_there_and_reported():
    upstreams = Upstreams(wazuh_checks={("001", "db-01"): WazuhAgentCheck.OTHER_HOST})

    async def scenario(client, db):
        response = await client.delete("/agents/001/delete", params={"customer_code": "GLOBEX"}, headers=as_user("admin"))
        return response, await state(db)

    (response, left), upstreams, audit = call(scenario, upstreams=upstreams)
    assert response.status_code == 200, response.text
    assert response.json()["message"] == f"Agent 001 deleted from CoPilot; {deletion.WAZUH_OTHER_HOST}"
    assert upstreams.wazuh == [] and upstreams.velociraptor == [GLOBEX_CLIENT]
    assert ("001", "GLOBEX", "db-01") not in left["agents"]
    assert audit.await_args.kwargs["details"] == deletion.WAZUH_OTHER_HOST


def test_an_id_the_manager_does_not_know_has_nothing_to_delete_there():
    upstreams = Upstreams(wazuh_checks={("002", "laptop-7"): WazuhAgentCheck.ABSENT})

    async def scenario(client, db):
        return await client.delete("/agents/002/delete", headers=as_user("admin"))

    response, upstreams, audit = call(scenario, upstreams=upstreams)
    assert response.json() == {"success": True, "message": "Agent 002 deleted successfully"}
    assert upstreams.wazuh == [] and audit.await_args.kwargs["details"] is None


def test_a_manager_that_cannot_be_asked_deletes_nothing_there_and_its_words_stay_in_the_audit_row():
    failure = WazuhAgentCheckFailed("the Wazuh manager could not be asked about the agent")
    upstreams = Upstreams(wazuh_checks={("002", "laptop-7"): failure})

    async def scenario(client, db):
        response = await client.post("/agents/bulk/delete", json={"agents": [{"agent_id": "002"}]}, headers=as_user("admin"))
        return response, await state(db)

    (response, left), upstreams, audit = call(scenario, upstreams=upstreams)
    result = response.json()["results"][0]
    assert result["success"] is True
    assert result["message"] == f"Agent deleted from CoPilot; {deletion.WAZUH_UNCONFIRMED}"
    assert upstreams.wazuh == [] and ("002", "ACME", "laptop-7") not in left["agents"]
    assert "could not be asked" in audit.await_args.kwargs["details"]


def test_a_database_failure_is_a_fixed_text_and_the_database_says_why_in_the_audit_row_only():
    async def failing(db, agent):
        await db.rollback()
        raise RuntimeError("(pymysql.err.OperationalError) (1205, 'Lock wait timeout exceeded') [SQL: DELETE FROM agents]")

    async def scenario(client, db):
        with patch.object(deletion, "delete_agent_from_database", failing):
            return await client.delete("/agents/002/delete", headers=as_user("admin"))

    response, _, audit = call(scenario)
    assert response.status_code == 500
    assert deletion.DATABASE_FAILED in response.text and "SQL" not in response.text
    assert audit.await_args.kwargs["result"] == AuditResult.FAILURE
    assert "Lock wait timeout" in audit.await_args.kwargs["details"]


def test_a_copy_without_a_row_id_is_never_deleted_by_its_wazuh_id():
    ref = deletion.AgentRef(
        agent_id="002",
        customer_code="ACME",
        hostname="laptop-7",
        velociraptor_id=None,
        wazuh_last_seen=None,
        velociraptor_last_seen=None,
    )

    async def scenario(db):
        async with db.session() as session:
            with pytest.raises(ValueError):
                await deletion.delete_agent_from_database(session, ref)
        return await state(db)

    assert len(run(scenario)["agents"]) == 5


# ── asking the manager: check_wazuh_agent ───────────────────────────────────────────────────────


def wazuh_answer(items=(), failed=()):
    return {"success": True, "data": {"data": {"affected_items": list(items), "failed_items": list(failed)}}}


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (wazuh_answer([{"id": "001", "name": "db-01"}]), WazuhAgentCheck.SAME_HOST),
        (wazuh_answer([{"id": "001", "name": "web-01"}]), WazuhAgentCheck.OTHER_HOST),
        # Compared exactly, as the sync sets the row's host name from the manager's agent name.
        (wazuh_answer([{"id": "001", "name": "DB-01"}]), WazuhAgentCheck.OTHER_HOST),
        (wazuh_answer(failed=[{"error": {"code": 1701, "message": "Agent does not exist"}, "id": ["001"]}]), WazuhAgentCheck.ABSENT),
    ],
)
def test_the_check_reads_the_managers_agent_with_the_id(answer, expected):
    get = AsyncMock(return_value=answer)
    with patch.object(wazuh_agents, "send_get_request", get):
        assert asyncio.run(wazuh_agents.check_wazuh_agent("001", "db-01")) == expected
    get.assert_awaited_once_with(endpoint="/agents", params={"agents_list": "001"})


@pytest.mark.parametrize(
    "answer",
    [
        None,
        {"success": False, "message": "Failed to send GET request to /agents with error: timeout"},
        {"success": True, "data": "not json"},
        wazuh_answer(),
        wazuh_answer([{"id": "002", "name": "db-01"}]),
        wazuh_answer([{"id": "001", "name": None}]),
        wazuh_answer(failed=[{"error": {"code": 1000, "message": "Wazuh internal error"}, "id": ["001"]}]),
    ],
)
def test_the_check_refuses_to_guess(answer):
    with patch.object(wazuh_agents, "send_get_request", AsyncMock(return_value=answer)):
        with pytest.raises(WazuhAgentCheckFailed):
            asyncio.run(wazuh_agents.check_wazuh_agent("001", "db-01"))


@pytest.mark.parametrize(
    ("date_add", "registered_at"),
    [
        ({"dateAdd": "2026-10-01T08:00:00+00:00"}, datetime(2026, 10, 1, 8)),
        ({"dateAdd": "2026-10-01T08:00:00Z"}, datetime(2026, 10, 1, 8)),
        ({"dateAdd": "n/a"}, None),
        ({"dateAdd": None}, None),
        ({}, None),
    ],
)
def test_the_manager_says_when_an_agent_was_registered(date_add, registered_at):
    answer = wazuh_answer([{"id": "001", "name": "db-01", **date_add}])
    with patch.object(wazuh_agents, "send_get_request", AsyncMock(return_value=answer)):
        (agent,) = asyncio.run(wazuh_agents.collect_wazuh_agents()).agents
    assert (agent.agent_id, agent.registered_at) == ("001", registered_at)


# ── the sync: a re-registered agent's own vulnerabilities follow it ─────────────────────────────
#
# Its files keep the id they were collected under: tests/test_agent_files_owner.py.


#: After the agents above were last seen: another registration, if the manager names it.
REGISTERED_SINCE = NOW - timedelta(days=1)


def wazuh_agent(agent_id: str, hostname: str, registered_at=None) -> WazuhAgent:
    return WazuhAgent(
        agent_id=agent_id,
        agent_name=hostname,
        agent_ip="10.0.0.9",
        agent_os="Windows",
        agent_label="default",
        agent_last_seen="2026-12-05T11:00:00+00:00",
        registered_at=registered_at,
        wazuh_agent_version="4.9.0",
        wazuh_agent_status="active",
    )


async def resync(db: Db, hostname: str, new_id: str, customer_code, single_customer: bool = False, registered_at=None) -> None:
    async with db.session() as session:
        agent = (await session.execute(select(Agents).where(Agents.hostname == hostname))).scalars().one()
        await sync.update_wazuh_agent_in_db(session, agent, wazuh_agent(new_id, hostname, registered_at), customer_code, single_customer)


def test_the_sync_gives_the_new_id_to_every_vulnerability_of_an_id_no_other_agent_carries():
    async def scenario(db):
        await resync(db, "laptop-7", "005", "ACME")
        return await state(db)

    left = run(scenario)
    assert ("005", "ACME", "laptop-7") in left["agents"]
    assert left["cves"] == {**ALL_CVES, "CVE-LAPTOP": "005", "CVE-LAPTOP-BEFORE-THE-MOVE": "005"}


def test_the_sync_gives_the_new_id_to_the_agents_own_vulnerabilities_of_a_shared_id_only():
    async def scenario(db):
        await resync(db, "web-01", "007", "ACME")
        return await state(db)

    left = run(scenario)
    assert ("007", "ACME", "web-01") in left["agents"] and ("001", "GLOBEX", "db-01") in left["agents"]
    assert left["cves"] == {**ALL_CVES, "CVE-ACME": "007"}


@pytest.mark.parametrize(("agent_id", "registered_at"), [("007", None), ("001", REGISTERED_SINCE)])
@pytest.mark.parametrize("customer_code", ["GLOBEX", None])
def test_the_sync_deletes_the_vulnerabilities_of_a_machine_that_is_no_longer_the_agents(customer_code, agent_id, registered_at):
    async def scenario(db):
        # Written under ACME, the customer before the update; GLOBEX's own 001 keeps its own.
        await resync(db, "web-01", agent_id, customer_code, registered_at=registered_at)
        return await state(db)

    left = run(scenario)
    assert (agent_id, customer_code, "web-01") in left["agents"]
    assert left["cves"] == without(ALL_CVES, "CVE-ACME")


@pytest.mark.parametrize("registered_at", [None, REGISTERED_SINCE])
def test_the_sync_leaves_the_rows_alone_when_the_id_does_not_change(registered_at):
    async def scenario(db):
        await resync(db, "web-01", "001", "ACME", registered_at=registered_at)
        return await state(db)

    left = run(scenario)
    assert left["cves"] == ALL_CVES and left["flows"] == ALL_FLOWS


# ── nothing ties the child rows to agents.agent_id, and nothing else deletes agents ─────────────


def test_no_foreign_key_points_at_agents_agent_id():
    keys = {
        table.name: [key.target_fullname for key in table.foreign_keys if key.column.table.name == "agents"]
        for table in (AgentDataStore.__table__, AgentVulnerabilities.__table__)
    }
    assert keys == {"agent_datastore": ["agents.id"], "agent_vulnerabilities": []}
    assert AgentVulnerabilities.__table__.c.customer_code.foreign_keys  # its own key to customers stays
    for table in (AgentDataStore.__table__, AgentVulnerabilities.__table__):
        assert any(index.columns.keys() == ["agent_id"] for index in table.indexes), table.name


def test_the_relationships_only_read():
    for model, name in ((Agents, "vulnerabilities"), (Agents, "data_store"), (AgentDataStore, "agent"), (AgentVulnerabilities, "agent")):
        assert sa_inspect(model).relationships[name].viewonly, f"{model.__name__}.{name}"


def test_the_migration_drops_the_two_keys_and_its_downgrade_restores_them_as_they_were():
    import importlib.util

    versions = Path(__file__).resolve().parents[1] / "alembic" / "versions"

    def load(name):
        spec = importlib.util.spec_from_file_location(name, versions / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    migration = load("a1414a0b1c2d_drop_agent_id_foreign_keys")
    before = load("344a0d58f444_agent_fk")
    assert (migration.revision, migration.down_revision) == ("a1414a0b1c2d", "f1412a0b1c2d")
    assert migration.KEYS == before.TARGETS
    assert (migration.REFERRED, migration.COLUMN) == (before.REFERRED, before.COLUMN)


def test_only_agent_rows_deletes_agents():
    app_dir = Path(__file__).resolve().parents[1] / "app"
    pattern = re.compile(r"delete\(\s*Agents\s*\)|session\.delete\(\s*agent\b|DELETE FROM agents\b", re.IGNORECASE)
    offenders = [
        str(path.relative_to(app_dir))
        for path in app_dir.rglob("*.py")
        if pattern.search(path.read_text()) and path.relative_to(app_dir).as_posix() != "agents/services/agent_rows.py"
    ]
    assert offenders == []


def test_an_upstream_refusal_text_never_reaches_a_bulk_response():
    upstreams = Upstreams()

    async def refusing(agent_id):
        raise HTTPException(status_code=400, detail="Failed to delete agent 002 from Wazuh Manager: secret upstream words")

    upstreams.delete_wazuh = refusing

    async def scenario(client, db):
        return await client.post("/agents/bulk/delete", json={"agent_ids": ["002"]}, headers=as_user("admin"))

    response, _, audit = call(scenario, upstreams=upstreams)
    assert "secret upstream words" not in response.text
    assert response.json()["results"][0]["message"] == f"Agent deleted from CoPilot; {deletion.WAZUH_UNCONFIRMED}"
    assert "secret upstream words" in audit.await_args.kwargs["details"]
