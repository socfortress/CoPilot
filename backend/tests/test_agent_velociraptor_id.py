"""Who may set an agent's Velociraptor client by hand, and to which client.

Everything CoPilot does on an agent's machine goes to its stored client, and an id set by hand is pinned
(#1195).

Real router, real in-memory database, real request parsing; token decoding and user lookup are replaced.
Nothing here reaches Velociraptor.

Pinned here:
- anyone but an admin (by the database role) sets only a client CoPilot can tell is the agent's
  customer's, and every refusal reads the same and writes nothing but an audit row;
- an admin sets any client, and hears when another agent has it too;
- "server" is nobody's client;
- the request names one agent: its customer and host name narrow a shared agent id;
- while CoPilot has other customers, only an admin hands an agent back to the sync.

Run with: cd backend && python -m pytest tests/test_agent_velociraptor_id.py
"""

import asyncio
import os
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy import update  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

import app.auth.models.users  # noqa: E402,F401 — registers user/role tables
import app.connectors.talon.models.talon_v2  # noqa: E402,F401 — the service account's settings row
from app.agents.services import velociraptor_client  # noqa: E402
from app.agents.services.velociraptor_client import NOT_CONFIRMED  # noqa: E402
from app.agents.services.velociraptor_client import UNPIN_ADMIN_ONLY  # noqa: E402
from app.auth.models.users import User  # noqa: E402
from app.auth.models.users import UserCustomerAccess  # noqa: E402
from app.auth.utils import AuthHandler  # noqa: E402
from app.db.db_session import get_db  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402
from app.db.universal_models import Customers  # noqa: E402

NOW = datetime(2026, 12, 6, 12, 0, 0)

#: username: (role id, the token's scopes, customers). "former" was an admin until after signing in.
USERS = {
    "admin": (1, ["admin"], []),
    "ana": (2, ["analyst"], ["ACME"]),
    "both": (2, ["analyst"], ["ACME", "GLOBEX"]),
    "former": (2, ["admin"], ["ACME"]),
    "rex": (5, ["responder", "analyst"], ["ACME"]),
    "talon-analyst": (2, ["analyst"], ["ACME"]),
}

TABLES = ("user", "role", "user_customer_access", "customers", "agents", "talon_connector_settings")

WEB, DB, APP, FILES = "C.aaaaaaaaaaaaaa01", "C.bbbbbbbbbbbbbb01", "C.aaaaaaaaaaaaaa02-OACME", "C.bbbbbbbbbbbbbb02-OGLOBEX"
INFRA = "C.cccccccccccccc01-OACME"
#: On no agent.
NEW = "C.dddddddddddddd01"

#: (agent_id, customer, hostname, client, the org the sync stored). Both customers have clients in the
#: root org and in OSHARED, each has an org of its own, and 001 is an id of both. new-03 has no client.
AGENTS = [
    ("001", "ACME", "web-01", WEB, "root"),
    ("001", "GLOBEX", "db-01", DB, "root"),
    ("002", "ACME", "app-02", APP, "OACME"),
    ("003", "ACME", "new-03", None, None),
    ("004", "GLOBEX", "files-04", FILES, "OGLOBEX"),
    ("005", "ACME", "shared-05", "C.aaaaaaaaaaaaaa05-OSHARED", "OSHARED"),
    ("006", "GLOBEX", "shared-06", "C.bbbbbbbbbbbbbb06-OSHARED", "OSHARED"),
    ("007", None, "infra-07", INFRA, "OACME"),
    # An org whose name ends like another: being in east-OMEGA says nothing about OMEGA.
    ("008", "ACME", "east-08", "C.aaaaaaaaaaaaaa08-east-OMEGA", "east-OMEGA"),
    ("009", "ACME", "old-09", "n/a", None),
]


class Db:
    def __init__(self):
        self.engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.factory = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)

    async def create(self, agents, customers) -> "Db":
        tables = [SQLModel.metadata.tables[name] for name in TABLES]
        async with self.engine.begin() as conn:
            await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=tables))
        async with self.session() as session:
            session.add_all([Customers(customer_code=code, customer_name=code.title()) for code in customers])
            for user_id, (name, (role, _, codes)) in enumerate(USERS.items(), start=1):
                session.add(User(id=user_id, username=name, password="x" * 8, email=f"{name}@example.com", role_id=role))
                session.add_all([UserCustomerAccess(user_id=user_id, customer_code=code) for code in codes if code in customers])
            for row in agents:
                session.add(agent_row(*row))
                await session.flush()  # one at a time: the row ids follow the list's order
            await session.commit()
        return self

    def session(self) -> AsyncSession:
        return self.factory()

    async def clients(self) -> dict:
        """What every agent has now, by host name: (client, pinned)."""
        async with self.session() as session:
            rows = await session.execute(select(Agents.hostname, Agents.velociraptor_id, Agents.velociraptor_id_pinned))
            return {hostname: (client, pinned) for hostname, client, pinned in rows.all()}


def agent_row(agent_id, customer, hostname, client, org, pinned=False) -> Agents:
    return Agents(
        agent_id=agent_id,
        ip_address="10.0.0.1",
        os="Windows",
        hostname=hostname,
        label=customer or "",
        wazuh_last_seen=NOW,
        velociraptor_id=client,
        velociraptor_org=org,
        velociraptor_id_pinned=pinned,
        wazuh_agent_version="4.9.0",
        customer_code=customer,
    )


def before(agents=AGENTS) -> dict:
    return {row[2]: (row[3], row[5] if len(row) > 5 else False) for row in agents}


def call(scenario, *, agents=AGENTS, customers=("ACME", "GLOBEX")):
    from app.agents.routes.agents import agents_router

    async def _inner():
        db = await Db().create(agents, customers)
        api = FastAPI()
        api.include_router(agents_router, prefix="/agents")

        async def _session():
            async with db.session() as session:
                yield session

        async def resolve_user(self, request, username):
            async with db.session() as session:
                return (await session.execute(select(User).where(User.username == username))).scalars().first()

        api.dependency_overrides[get_db] = _session
        try:
            with patch.object(AuthHandler, "decode_token", lambda self, token: (token, USERS[token][1])), patch.object(
                AuthHandler,
                "_resolve_user",
                resolve_user,
            ):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://test") as client:
                    return await scenario(client, db)
        finally:
            await db.engine.dispose()

    return asyncio.run(_inner())


def set_client(user, agent_id, client_id, *, agents=AGENTS, customers=("ACME", "GLOBEX"), **which):
    """PUT the client as ``user``; the response and what every agent has afterwards."""

    async def scenario(client, db):
        response = await client.put(
            f"/agents/{agent_id}/update",
            params={"velociraptor_id": client_id, **which},
            headers={"Authorization": f"Bearer {user}"},
        )
        return response, await db.clients()

    return call(scenario, agents=agents, customers=customers)


def unpin(user, agent_id, *, agents, customers=("ACME", "GLOBEX"), **which):
    async def scenario(client, db):
        response = await client.put(f"/agents/{agent_id}/velociraptor/unpin", params=which, headers={"Authorization": f"Bearer {user}"})
        return response, await db.clients()

    return call(scenario, agents=agents, customers=customers)


# ── anyone but an admin: a client CoPilot can tell is the agent's customer's ────────────────────

NOT_ACMES = [
    pytest.param(DB, id="another customer's agent has it"),
    pytest.param(DB.upper(), id="written in capitals"),
    pytest.param(f"{DB}-OACME", id="another customer's client, given ACME's org"),
    pytest.param(FILES, id="another customer's agent has it, in its own org"),
    pytest.param(INFRA, id="on an agent of no customer"),
    pytest.param(NEW, id="on no agent, in the root org"),
    pytest.param(f"{NEW}-root", id="the root org by name"),
    pytest.param(f"{NEW}-ROOT", id="the root org by name, in capitals"),
    pytest.param(f"{NEW}-OGLOBEX", id="another customer's org"),
    pytest.param(f"{NEW}-OSHARED", id="an org two customers share"),
    pytest.param(f"{NEW}-OMEGA", id="an org whose name only ends one of ACME's"),
    pytest.param(f"{NEW}-ONOBODY", id="an org with no agents"),
]


@pytest.mark.parametrize("client_id", NOT_ACMES)
def test_an_analyst_cannot_set_a_client_that_may_be_another_customers(client_id, audit_rows):
    response, now = set_client("ana", "003", client_id)
    assert response.status_code == 403
    # The same words every time: they never say whose the client is, or whether it exists.
    assert response.json() == {"detail": NOT_CONFIRMED}
    assert now == before()
    (row,) = audit_rows
    assert (row.action, row.result, row.actor_username, row.customer_code) == ("agent.velociraptor_id_change", "failure", "ana", "ACME")
    assert row.new_value == {"velociraptor_id": client_id}


@pytest.mark.parametrize("user", ["rex", "both", "former"])
def test_a_responder_an_analyst_of_both_customers_and_a_demoted_admin_are_refused_too(user, audit_rows):
    # "both" may act on GLOBEX's db-01, but everyone else with ACME may not.
    response, now = set_client(user, "003", DB)
    assert response.status_code == 403 and response.json() == {"detail": NOT_CONFIRMED}
    assert now == before()
    # The audit log, which admins read, does say whose it is.
    assert audit_rows[0].details == "the client is on db-01 (GLOBEX)"


def test_an_analyst_sets_a_client_in_the_customers_own_org(audit_rows):
    response, now = set_client("ana", "003", f"{NEW}-OACME")
    assert response.status_code == 200, response.text
    assert response.json() == {"success": True, "message": f"Agent 003 updated with Velociraptor ID: {NEW}-OACME", "warning": None}
    assert now == {**before(), "new-03": (f"{NEW}-OACME", True)}
    (row,) = audit_rows
    assert (row.result, row.entity_type, row.entity_id, row.customer_code) == ("success", "agent", "003", "ACME")
    assert row.old_value == {"velociraptor_id": None, "velociraptor_id_pinned": False}
    assert row.new_value == {"velociraptor_id": f"{NEW}-OACME", "velociraptor_id_pinned": True}


def test_an_org_stops_being_the_customers_own_once_another_customer_is_in_it():
    # GLOBEX's agent is there by the org the sync stored; its id was typed without one.
    agents = [*AGENTS, ("010", "GLOBEX", "lost-10", "C.bbbbbbbbbbbbbb10", "OACME")]
    response, now = set_client("ana", "003", f"{NEW}-OACME", agents=agents)
    assert response.status_code == 403 and now == before(agents)


@pytest.mark.parametrize("client_id", [NEW, f"{NEW}-root"])
def test_the_root_org_is_never_one_customers_own(client_id):
    # Only ACME's agents are matched there, but GLOBEX's clients enroll there too until it has an org.
    agents = [row for row in AGENTS if row[1] == "ACME"]
    response, now = set_client("ana", "003", client_id, agents=agents)
    assert response.status_code == 403 and now == before(agents)


def test_an_analyst_pins_the_client_the_agent_has():
    response, now = set_client("ana", "001", WEB)
    assert response.status_code == 200, response.text
    assert now == {**before(), "web-01": (WEB, True)}


def test_not_when_another_customers_agent_has_it_too():
    agents = [*AGENTS, ("010", "GLOBEX", "web-01-copy", WEB, "root")]
    response, now = set_client("ana", "001", WEB, agents=agents)
    assert response.status_code == 403 and now == before(agents)


def test_an_analyst_moves_a_client_between_the_customers_own_agents():
    # An endpoint that came back as a new Wazuh agent: ACME's people already reach this machine.
    response, now = set_client("ana", "003", WEB)
    assert response.status_code == 200, response.text
    assert now["new-03"] == (WEB, True)
    assert response.json()["warning"].startswith("This Velociraptor client is also on web-01 (ACME).")


ONE_CUSTOMER = [row for row in AGENTS if row[1] != "GLOBEX"]


def test_with_one_customer_an_analyst_sets_any_client():
    response, now = set_client("ana", "003", NEW, agents=ONE_CUSTOMER, customers=("ACME",))
    assert response.status_code == 200, response.text
    assert now == {**before(ONE_CUSTOMER), "new-03": (NEW, True)}


def test_but_not_one_on_an_agent_only_admins_see():
    response, now = set_client("ana", "003", INFRA, agents=ONE_CUSTOMER, customers=("ACME",))
    assert response.status_code == 403 and now == before(ONE_CUSTOMER)


# ── an admin: any client, with a word when another agent has it ─────────────────────────────────


@pytest.mark.parametrize("client_id", [NEW, f"{NEW}-OGLOBEX", f"{NEW}-ONOBODY"])
def test_an_admin_sets_any_client(client_id):
    response, now = set_client("admin", "003", client_id)
    assert response.status_code == 200, response.text
    assert response.json()["warning"] is None
    assert now == {**before(), "new-03": (client_id, True)}


def test_an_admin_hears_which_agents_have_it_already():
    response, now = set_client("admin", "003", DB)
    assert response.status_code == 200, response.text
    assert now == {**before(), "new-03": (DB, True)}
    assert response.json()["warning"] == (
        "This Velociraptor client is also on db-01 (GLOBEX). One client is one machine: check which agent it belongs to."
    )


def test_the_warning_names_five_agents_at_most():
    agents = [*AGENTS, *[(f"1{n}", None if n else "GLOBEX", f"dup-{n}", NEW, "root") for n in range(7)]]
    response, _ = set_client("admin", "003", NEW, agents=agents)
    named = "dup-0 (GLOBEX), dup-1 (no customer), dup-2 (no customer), dup-3 (no customer), dup-4 (no customer), 2 more. "
    assert f"also on {named}" in response.json()["warning"]


@pytest.mark.parametrize("client_id", ["server", "n/a", "", "C.", "C.aaaa' OR 1=1", "web-01"])
def test_only_an_endpoints_client_id_is_taken_from_anyone(client_id, audit_rows):
    response, now = set_client("admin", "003", client_id)
    assert response.status_code == 400 and response.json() == {"detail": "Invalid Velociraptor client id"}
    assert now == before() and audit_rows == []


# ── the agent ───────────────────────────────────────────────────────────────────────────────────


def test_a_shared_agent_id_is_never_guessed():
    response, now = set_client("admin", "001", NEW)
    assert response.status_code == 409 and now == before()

    response, now = set_client("admin", "001", NEW, customer_code="GLOBEX", hostname="db-01")
    assert response.status_code == 200, response.text
    assert now == {**before(), "db-01": (NEW, True)}


@pytest.mark.parametrize("agent_id, which", [("004", {}), ("001", {"customer_code": "GLOBEX"}), ("999", {})])
def test_another_customers_agent_and_an_unknown_one_read_the_same(agent_id, which, audit_rows):
    response, now = set_client("ana", agent_id, f"{NEW}-OACME", **which)
    assert response.status_code == 403 and "GLOBEX" not in response.text
    assert now == before() and audit_rows == []


def test_an_unknown_agent_is_a_404_to_an_admin():
    response, _ = set_client("admin", "999", NEW)
    assert response.status_code == 404


def test_the_talon_service_account_sets_and_unpins_nothing():
    response, now = set_client("talon-analyst", "003", f"{NEW}-OACME")
    assert response.status_code == 403 and now == before()
    response, now = unpin("talon-analyst", "010", agents=ONE_PINNED, customers=("ACME",))
    assert response.status_code == 403 and now["pinned-10"] == (NEW, True)


# ── the write ───────────────────────────────────────────────────────────────────────────────────


def test_saving_the_client_again_changes_and_audits_nothing(audit_rows):
    response, now = set_client("ana", "010", NEW, agents=PINNED)
    assert response.status_code == 200, response.text
    assert now == before(PINNED) and audit_rows == []


def test_the_client_asked_for_is_the_one_pinned_whatever_the_sync_wrote_meanwhile():
    async def scenario(client, db):
        async with db.session() as session:
            agent = (await session.execute(select(Agents).where(Agents.hostname == "web-01"))).scalars().one()
            await session.commit()
            async with db.session() as the_sync:
                await the_sync.execute(update(Agents).where(Agents.hostname == "web-01").values(velociraptor_id=NEW))
                await the_sync.commit()
            admin = SimpleNamespace(id=1, username="admin", role_id=1)
            await velociraptor_client.set_velociraptor_client(agent, WEB, admin, session)
        return await db.clients()

    assert call(scenario)["web-01"] == (WEB, True)


# ── unpinning ───────────────────────────────────────────────────────────────────────────────────

PINNED = [*AGENTS, ("010", "ACME", "pinned-10", NEW, "root", True)]
ONE_PINNED = [row for row in PINNED if row[1] != "GLOBEX"]


@pytest.mark.parametrize("user", ["ana", "rex", "former"])
def test_with_other_customers_only_an_admin_unpins(user, audit_rows):
    response, now = unpin(user, "010", agents=PINNED)
    assert response.status_code == 403 and response.json() == {"detail": UNPIN_ADMIN_ONLY}
    assert now == before(PINNED)
    assert [(row.action, row.result) for row in audit_rows] == [("agent.velociraptor_id_change", "failure")]


@pytest.mark.parametrize("user, agents, customers", [("admin", PINNED, ("ACME", "GLOBEX")), ("ana", ONE_PINNED, ("ACME",))])
def test_an_admin_or_the_only_customers_analyst_unpins_and_the_client_stays(user, agents, customers, audit_rows):
    response, now = unpin(user, "010", agents=agents, customers=customers)
    assert response.status_code == 200, response.text
    assert now == {**before(agents), "pinned-10": (NEW, False)}
    (row,) = audit_rows
    assert (row.result, row.old_value, row.new_value) == ("success", {"velociraptor_id_pinned": True}, {"velociraptor_id_pinned": False})


def test_unpinning_names_one_agent_too():
    agents = [*PINNED, ("010", "GLOBEX", "pinned-10-g", f"{NEW}-OGLOBEX", "OGLOBEX", True)]
    response, now = unpin("admin", "010", agents=agents)
    assert response.status_code == 409 and now == before(agents)
    response, now = unpin("admin", "010", agents=agents, customer_code="GLOBEX", hostname="pinned-10-g")
    assert response.status_code == 200, response.text
    assert now == {**before(agents), "pinned-10-g": (f"{NEW}-OGLOBEX", False)}
