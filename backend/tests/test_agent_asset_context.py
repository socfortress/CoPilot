"""An agent's asset context (#1410): its criticality, role, hosted services, owner, business unit, tags
and notes under ``/api/agents``; an alert's assets with theirs; and the portal's read-only view.

Real routers, a real in-memory database, real request parsing; only token decoding and user lookup are
replaced (as in test_customer_knowledge).

Pinned here:
- the rules, pure: a level reads case-insensitively and Not set is never Low; text is one clean line
  (notes keep their line breaks) with no angle brackets, control or invisible characters; services and
  tags are each kept once;
- ``critical_asset`` is always ``criticality == "Critical"``, whichever route set it, and nothing but
  the criticality service writes either (a scan of the backend's source);
- admin, analyst and responder read and write the context; a portal user sets the criticality only,
  a read-only one nothing; the Talon service account reads and changes nothing;
- an agent is found among the caller's customers' agents only, an agent id two customers share
  included; another customer's agent is the same 404 as none; an agent without a customer gets none;
- context written for an agent's previous customer is never shown nor matched, and goes at the
  agent's next write;
- an edit made from a stale copy is a 409, a save that changes nothing writes nothing, and every
  change is audited with the old and new values;
- the agent list filters by criticality, role and tags, and a filter it can't read is a 400; the
  summaries and options cover the caller's customers only, without notes;
- an alert's assets are matched to agents of the alert's customer only, by agent id and host name,
  host name, then Velociraptor client id, and two matches show nothing rather than a guess;
- the portal gets criticality, role, services, owner and business unit, never notes or tags, and its
  list filters and exports the criticality.

Run with: cd backend && python -m pytest tests/test_agent_asset_context.py
"""

import asyncio
import os
import re
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from pydantic import ValidationError  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402
from sqlmodel import select  # noqa: E402

import app.connectors.talon.models.talon_v2  # noqa: E402,F401 — registers talon_connector_settings
from app.agents.asset_context.schema.asset_context import AssetContextBody  # noqa: E402
from app.agents.asset_context.schema.asset_context import CriticalityBody  # noqa: E402
from app.agents.asset_context.services import asset_context as svc  # noqa: E402
from app.agents.asset_context.utils import text  # noqa: E402
from app.agents.asset_context.utils.criticality import criticality_rank  # noqa: E402
from app.agents.asset_context.utils.criticality import is_critical  # noqa: E402
from app.agents.asset_context.utils.criticality import (  # noqa: E402
    normalize_criticality,
)
from app.auth.models.users import User  # noqa: E402
from app.auth.models.users import UserCustomerAccess  # noqa: E402
from app.auth.services.read_only import READ_ONLY  # noqa: E402
from app.auth.utils import AuthHandler  # noqa: E402
from app.db.db_session import get_db  # noqa: E402
from app.db.universal_models import AgentAssetContext  # noqa: E402
from app.db.universal_models import AgentAssetTag  # noqa: E402
from app.db.universal_models import AgentInventoryCheck  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402
from app.db.universal_models import CustomerKnowledgeItem  # noqa: E402
from app.db.universal_models import Customers  # noqa: E402
from app.incidents.models import AlertContext  # noqa: E402
from app.incidents.models import Asset  # noqa: E402
from app.time_utils import now_utc  # noqa: E402
from tests.soc_management_support import _tables  # noqa: E402
from tests.soc_management_support import add_alert  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 11, 1, 8, 0)

# id, username, role id, token scopes
PEOPLE = [
    (1, "admin", 1, ["admin"]),
    (2, "ana", 2, ["analyst"]),  # ACME
    (3, "gina", 2, ["analyst"]),  # GLOBEX
    (4, "ron", 5, ["responder", "analyst"]),  # ACME
    (5, "nobody", 2, ["analyst"]),  # no customer
    (6, "talon-analyst", 2, ["analyst"]),  # ACME: the Talon service account
    (10, "jane", 4, ["customer_user"]),  # ACME
    (11, "reader", 4, ["customer_user"]),  # ACME, read-only
]
USERS = {name: SimpleNamespace(id=uid, username=name, role_id=role) for uid, name, role, _scopes in PEOPLE}
SCOPES = {name: scopes for _uid, name, _role, scopes in PEOPLE}
# user id, customer, read-only
ACCESS = [(2, "ACME", False), (3, "GLOBEX", False), (4, "ACME", False), (6, "ACME", False), (10, "ACME", False), (11, "ACME", True)]
# row id, agent id, host name, customer, Velociraptor client id
AGENTS = [
    (1, "001", "web-01", "ACME", "C.1111111111111111"),
    (2, "002", "dc01", "ACME", "C.2222222222222222"),
    (3, "001", "web-01", "GLOBEX", "C.3333333333333333"),  # another manager's 001, with the same host name
    (4, "004", "dup-host", "ACME", None),
    (5, "005", "DUP-HOST", "ACME", None),
    (6, "006", "globex-db", "GLOBEX", None),
    (7, "007", "orphan", None, None),
]
TABLES = ("agent_asset_context", "agent_asset_tag", "customer_knowledge_item", "talon_connector_settings")

CONTEXT = {
    "role": "Domain controller",
    "services": ["AD DS", "DNS"],
    "owner": "IT Infrastructure",
    "business_unit": "Corporate IT",
    "notes": "Tier 0.\nPatch on Sundays.",
}


# --- the rules ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "level"),
    [("high", "High"), (" CRITICAL ", "Critical"), ("Low", "Low"), ("", None), ("urgent", None), (None, None), (3, None)],
)
def test_a_level_reads_case_insensitively_and_anything_else_is_not_set(value, level):
    assert normalize_criticality(value) == level


def test_not_set_ranks_apart_below_low():
    assert [criticality_rank(value) for value in (None, "bogus", "Low", "Medium", "High", "Critical")] == [0, 0, 1, 2, 3, 4]
    assert [is_critical(value) for value in (None, "High", "critical")] == [False, False, True]


@pytest.mark.parametrize(
    "value",
    [
        "<b>web</b>",
        "a​b",  # zero-width space
        "a‮b",  # bidi override
        "a\x00b",
        "a\x85b",  # C1 control
        "a b",  # line separator
        "ab",  # private use
    ],
)
def test_text_can_t_hide_what_it_says(value):
    with pytest.raises(text.TextProblem) as caught:
        text.one_line(value, text.ROLE_MAX)
    assert str(caught.value) == text.UNSAFE
    with pytest.raises(text.TextProblem):
        text.notes_text(value)


def test_a_single_line_field_is_one_clean_line():
    assert text.one_line("  Domain \t controller\n", text.ROLE_MAX) == "Domain controller"
    assert text.one_line("   ", text.ROLE_MAX) is None
    with pytest.raises(text.TextProblem) as caught:
        text.one_line("x" * 65, text.ROLE_MAX)
    assert str(caught.value) == text.too_long(64)


def test_notes_keep_their_line_breaks_and_tabs():
    assert text.notes_text("  first\r\nsecond\rthird\tcolumn  ") == "first\nsecond\nthird\tcolumn"
    assert text.notes_text("\n \n") is None
    with pytest.raises(text.TextProblem):
        text.notes_text("x" * (text.NOTES_MAX + 1))


def test_services_are_kept_once_in_the_order_given():
    assert text.service_list(["DNS", " ", "AD DS", "dns", "Kerberos  KDC"]) == ["DNS", "AD DS", "Kerberos KDC"]
    with pytest.raises(text.TextProblem) as caught:
        text.service_list([f"svc{n}" for n in range(text.SERVICES_MAX + 1)])
    assert str(caught.value) == text.TOO_MANY_SERVICES


def test_a_tag_is_a_label_or_a_key_and_a_value():
    assert (text.tag_key(" PCI "), text.tag_value(None), text.tag_value(" prod ")) == ("PCI", "", "prod")
    for key, problem in (("env=prod", text.EQUALS_IN_KEY), ("  ", text.EMPTY_KEY), (None, text.EMPTY_KEY)):
        with pytest.raises(text.TextProblem) as caught:
            text.tag_key(key)
        assert str(caught.value) == problem


def test_a_criticality_body_names_a_level_or_null():
    assert CriticalityBody.model_validate({"criticality": "high"}).criticality == "High"
    assert CriticalityBody.model_validate({"criticality": None}).criticality is None
    for bad in ({}, {"criticality": "urgent"}, {"criticality": 3}, {"criticality": "High", "critical_asset": True}):
        with pytest.raises(ValidationError):
            CriticalityBody.model_validate(bad)


def test_a_refusal_names_the_rule_never_the_value():
    with pytest.raises(ValidationError) as caught:
        AssetContextBody.model_validate({"role": "<script>steal()</script>", "expected_version": 0})
    (error,) = caught.value.errors()
    assert error["loc"] == ("role",) and error["msg"].endswith(text.UNSAFE) and "steal" not in error["msg"]


def test_an_edit_says_which_version_it_was_made_from():
    for bad in ({}, {"expected_version": -1}, {"expected_version": 0, "tags": []}):
        with pytest.raises(ValidationError):
            AssetContextBody.model_validate(bad)
    assert AssetContextBody.model_validate({"expected_version": 0}).services == []


# --- the harness ----------------------------------------------------------------------------------


class Db:
    def __init__(self):
        self.engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.factory = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)

    async def create(self) -> "Db":
        tables = _tables() + [SQLModel.metadata.tables[name] for name in TABLES]
        async with self.engine.begin() as conn:
            await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=tables))
        return self


def _agent(row_id, agent_id, hostname, customer, client) -> Agents:
    return Agents(
        id=row_id,
        agent_id=agent_id,
        hostname=hostname,
        customer_code=customer,
        velociraptor_id=client,
        ip_address="10.0.0.1",
        os="Windows Server 2022",
        label=hostname,
        wazuh_last_seen=T0,
        wazuh_agent_version="v4.9.0",
        wazuh_agent_status="active",
    )


async def _seed(db: Db) -> None:
    async with db.factory() as s:
        s.add_all(User(id=uid, username=name, password="x" * 8, email=f"{name}@example.com", role_id=role) for uid, name, role, _ in PEOPLE)
        s.add_all([Customers(customer_code="ACME", customer_name="Acme"), Customers(customer_code="GLOBEX", customer_name="Globex")])
        await s.commit()
        s.add_all(UserCustomerAccess(user_id=uid, customer_code=code, read_only=read_only) for uid, code, read_only in ACCESS)
        s.add_all(_agent(*row) for row in AGENTS)
        await s.commit()


def _app(db: Db) -> FastAPI:
    from app.customer_portal.routes.agents import customer_portal_agents_router
    from app.routers import agents
    from app.routers import incidents

    api = FastAPI()
    api.include_router(agents.router)
    api.include_router(incidents.router)
    api.include_router(customer_portal_agents_router, prefix="/customer_portal")

    async def _session():
        async with db.factory() as session:
            yield session

    api.dependency_overrides[get_db] = _session
    return api


def call(scenario):
    async def _inner():
        db = await Db().create()
        try:
            await _seed(db)
            transport = httpx.ASGITransport(app=_app(db))

            async def resolve_user(self, request, username):
                return USERS.get(username)

            with patch.object(AuthHandler, "decode_token", lambda self, token: (token, SCOPES.get(token, []))), patch.object(
                AuthHandler,
                "_resolve_user",
                resolve_user,
            ):
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    return await scenario(client, db)
        finally:
            await db.engine.dispose()

    return asyncio.run(_inner())


def as_user(name):
    return {"Authorization": f"Bearer {name}"}


async def save(client, agent_id="002", who="ana", version=0, **fields):
    return await client.put(
        f"/agents/{agent_id}/asset-context",
        json={**CONTEXT, **fields, "expected_version": version},
        headers=as_user(who),
    )


async def tag(client, key, value=None, agent_id="002", who="ana"):
    body = {"key": key} if value is None else {"key": key, "value": value}
    return await client.post(f"/agents/{agent_id}/asset-context/tags", json=body, headers=as_user(who))


async def level(client, value, agent_id="002", who="ana"):
    return await client.put(f"/agents/{agent_id}/criticality", json={"criticality": value}, headers=as_user(who))


async def read(client, agent_id="002", who="ana"):
    return await client.get(f"/agents/{agent_id}/asset-context", headers=as_user(who))


async def rows(db, model):
    async with db.factory() as s:
        return list((await s.execute(select(model))).scalars().all())


async def stored_agent(db, row_id):
    async with db.factory() as s:
        return await s.get(Agents, row_id)


async def move(db, row_id, customer):
    """What the Wazuh sync does when an agent changes customer."""
    async with db.factory() as s:
        agent = await s.get(Agents, row_id)
        agent.customer_code = customer
        await s.commit()


async def all_checked(db):
    """Every agent fully checked for automatic tags (#1434): the summaries also list the ones that weren't."""
    async with db.factory() as s:
        s.add_all(AgentInventoryCheck(agent_row_id=agent[0], status="full", checked_at=now_utc()) for agent in AGENTS)
        await s.commit()


async def describe_fleet(client):
    """ACME's dc01 (Critical) and web-01 (High), and GLOBEX's globex-db, described."""
    await save(client, agent_id="002")
    await level(client, "Critical", agent_id="002")
    await tag(client, "env", "prod", agent_id="002")
    await tag(client, "PCI", agent_id="002")
    await save(client, agent_id="001", role="Web server", services=["IIS"], owner="Web team", business_unit="Sales", notes="secret note")
    await level(client, "High", agent_id="001")
    await tag(client, "env", "staging", agent_id="001")
    await save(client, agent_id="006", who="gina", role="domain CONTROLLER", services=["MSSQL"], owner="DBA", business_unit="Finance")
    await tag(client, "Env", "Prod", agent_id="006", who="gina")


def changes(audit_rows, action):
    return [row for row in audit_rows if row.action == action]


# --- reading and saving ---------------------------------------------------------------------------


def test_an_agent_nobody_has_described_reads_as_not_set():
    async def scenario(client, db):
        return (await read(client)).json()["asset_context"]

    context = call(scenario)
    assert (context["agent_id"], context["hostname"], context["customer_code"]) == ("002", "dc01", "ACME")
    assert (context["criticality"], context["critical_asset"], context["version"]) == (None, False, 0)
    assert (context["role"], context["services"], context["notes"], context["tags"], context["knowledge_roles"]) == (None, [], None, [], [])


def test_a_save_records_the_context_and_who_saved_it(audit_rows):
    async def scenario(client, db):
        answer = await save(client, services=["AD DS", "DNS", "dns", " "])
        return answer, await rows(db, AgentAssetContext)

    answer, (row,) = call(scenario)
    context = answer.json()["asset_context"]
    assert answer.status_code == 200 and (context["version"], context["updated_by"]) == (1, "ana")
    assert context["services"] == ["AD DS", "DNS"] and context["notes"] == "Tier 0.\nPatch on Sundays."
    assert (row.agent_row_id, row.customer_code, row.role, row.version) == (2, "ACME", "Domain controller", 1)
    (audit,) = changes(audit_rows, "agent.asset_context_update")
    assert (audit.customer_code, audit.entity_type, audit.entity_id, audit.actor_username) == ("ACME", "agent", "002", "ana")
    assert audit.old_value is None and audit.new_value == {**CONTEXT} and audit.source_ip


def test_a_save_replaces_the_whole_context(audit_rows):
    async def scenario(client, db):
        await save(client)
        answer = await client.put("/agents/002/asset-context", json={"role": "File server", "expected_version": 1}, headers=as_user("ron"))
        return answer.json()["asset_context"]

    context = call(scenario)
    assert (context["role"], context["services"], context["owner"], context["business_unit"], context["notes"]) == (
        "File server",
        [],
        None,
        None,
        None,
    )
    assert (context["version"], context["updated_by"]) == (2, "ron")
    update = changes(audit_rows, "agent.asset_context_update")[-1]
    assert (update.old_value["role"], update.new_value["role"], update.new_value["notes"]) == ("Domain controller", "File server", None)


def test_an_edit_from_a_stale_copy_is_a_409_and_changes_nothing():
    async def scenario(client, db):
        await save(client)
        stale = await save(client, version=0, role="File server")
        ahead = await save(client, version=5, role="File server")
        return stale, ahead, await rows(db, AgentAssetContext)

    stale, ahead, (row,) = call(scenario)
    assert stale.status_code == ahead.status_code == 409 and stale.json()["detail"] == svc.VERSION_CHANGED
    assert (row.role, row.version) == ("Domain controller", 1)


def test_a_save_that_changes_nothing_writes_nothing(audit_rows):
    async def scenario(client, db):
        await save(client)
        again = await save(client, version=1, role="  Domain   controller ", notes="Tier 0.\r\nPatch on Sundays.  ")
        return again, await rows(db, AgentAssetContext)

    again, (row,) = call(scenario)
    assert again.status_code == 200 and again.json()["asset_context"]["version"] == 1 and row.version == 1
    assert [row.action for row in audit_rows if row.action.startswith("agent.")] == ["agent.asset_context_update"]


def test_an_agent_without_a_customer_gets_no_context():
    async def scenario(client, db):
        saved = await save(client, agent_id="007", who="admin")
        tagged = await tag(client, "PCI", agent_id="007", who="admin")
        shown = await read(client, agent_id="007", who="admin")
        return saved, tagged, shown, await rows(db, AgentAssetContext) + await rows(db, AgentAssetTag)

    saved, tagged, shown, stored = call(scenario)
    assert (saved.status_code, tagged.status_code, shown.status_code, stored) == (409, 409, 200, [])
    assert saved.json()["detail"] == tagged.json()["detail"] == svc.NO_CUSTOMER


def test_the_soc_reads_and_writes_the_context_a_portal_user_neither():
    async def scenario(client, db):
        answers = {}
        for who in ("admin", "ana", "ron", "jane", "reader"):
            answers[who] = ((await read(client, who=who)).status_code, (await tag(client, f"by-{who}", who=who)).status_code)
        return answers

    assert call(scenario) == {"admin": (200, 200), "ana": (200, 200), "ron": (200, 200), "jane": (403, 403), "reader": (403, 403)}


def test_the_talon_service_account_reads_but_changes_nothing(audit_rows):
    async def scenario(client, db):
        shown = await read(client, who="talon-analyst")
        writes = [
            await save(client, who="talon-analyst"),
            await tag(client, "PCI", who="talon-analyst"),
            await level(client, "Critical", who="talon-analyst"),
            await client.post("/agents/002/critical", headers=as_user("talon-analyst")),
            await client.post("/agents/002/noncritical", headers=as_user("talon-analyst")),
            await client.delete("/agents/002/asset-context", headers=as_user("talon-analyst")),
        ]
        return shown, writes, await stored_agent(db, 2), await rows(db, AgentAssetContext) + await rows(db, AgentAssetTag)

    shown, writes, agent, stored = call(scenario)
    assert shown.status_code == 200
    assert [write.status_code for write in writes] == [403] * 6 and {write.json()["detail"] for write in writes} == {svc.TALON_REFUSED}
    assert (agent.criticality, agent.critical_asset, stored) == (None, False, [])
    assert not [row for row in audit_rows if row.action.startswith("agent.")]


# --- tenancy --------------------------------------------------------------------------------------


def test_an_agent_id_two_customers_share_resolves_within_the_caller_s_customers():
    async def scenario(client, db):
        saved = await save(client, agent_id="001", who="gina", role="Web server")
        seen = {who: (await read(client, agent_id="001", who=who)).json()["asset_context"] for who in ("admin", "ana", "gina")}
        return saved, seen, await rows(db, AgentAssetContext)

    saved, seen, (row,) = call(scenario)
    assert saved.status_code == 200 and (row.agent_row_id, row.customer_code) == (3, "GLOBEX")
    assert (seen["gina"]["customer_code"], seen["gina"]["role"]) == ("GLOBEX", "Web server")
    assert (seen["ana"]["customer_code"], seen["ana"]["role"]) == ("ACME", None)
    # An admin sees every customer's: the lowest row id, as the agent page reads it.
    assert (seen["admin"]["customer_code"], seen["admin"]["role"]) == ("ACME", None)


def test_the_agent_list_names_the_customer_of_a_shared_agent_id():
    async def scenario(client, db):
        url = "/agents/001/criticality"
        body = {"criticality": "High"}
        answers = {
            # The list shows both 001s to an admin: the card of GLOBEX's names its customer.
            "admin_globex": await client.put(url, params={"customer_code": "GLOBEX"}, json=body, headers=as_user("admin")),
            # It narrows what the caller may see, never widens it.
            "ana_globex": await client.put(url, params={"customer_code": "GLOBEX"}, json=body, headers=as_user("ana")),
            "admin_unknown": await client.put(url, params={"customer_code": "NOPE"}, json=body, headers=as_user("admin")),
        }
        return answers, [await stored_agent(db, row_id) for row_id in (1, 3)]

    answers, (acme, globex) = call(scenario)
    assert answers["admin_globex"].status_code == 200 and answers["admin_globex"].json()["criticality"] == "High"
    assert (globex.criticality, globex.critical_asset, acme.criticality) == ("High", False, None)
    assert answers["ana_globex"].status_code == 404 and answers["admin_unknown"].status_code == 404
    assert answers["ana_globex"].json()["detail"] == answers["admin_unknown"].json()["detail"] == svc.AGENT_NOT_FOUND


def test_another_customer_s_agent_is_the_same_404_as_none(audit_rows):
    async def scenario(client, db):
        answers = [
            await read(client, who="gina"),
            await save(client, who="gina"),
            await tag(client, "PCI", who="gina"),
            await level(client, "High", who="gina"),
            await client.post("/agents/002/critical", headers=as_user("gina")),
            await client.delete("/agents/002/asset-context", headers=as_user("gina")),
            await read(client, who="nobody"),
            await read(client, agent_id="999", who="admin"),
        ]
        return answers, await stored_agent(db, 2), await rows(db, AgentAssetContext) + await rows(db, AgentAssetTag)

    answers, agent, stored = call(scenario)
    assert [answer.status_code for answer in answers] == [404] * 8
    assert {answer.json()["detail"] for answer in answers} == {svc.AGENT_NOT_FOUND}
    assert (agent.criticality, stored, audit_rows) == (None, [], [])


def test_context_written_for_a_previous_customer_is_never_shown_and_goes_at_the_next_write(audit_rows):
    async def scenario(client, db):
        await all_checked(db)
        await save(client, agent_id="006", who="gina", role="Database")
        await tag(client, "PCI", agent_id="006", who="gina")
        await move(db, 6, "ACME")
        shown = {who: await read(client, agent_id="006", who=who) for who in ("admin", "ana", "gina")}
        matched = (await client.get("/agents?role=database", headers=as_user("admin"))).json()["agents"]
        tagged = (await client.get("/agents?tag=PCI", headers=as_user("admin"))).json()["agents"]
        listed = (await client.get("/agents/asset-context/summaries", headers=as_user("admin"))).json()["summaries"]
        kept = await rows(db, AgentAssetContext) + await rows(db, AgentAssetTag)
        saved = await save(client, agent_id="006", who="ana", role="Reporting")
        return shown, matched, tagged, listed, kept, saved, await rows(db, AgentAssetContext), await rows(db, AgentAssetTag)

    shown, matched, tagged, listed, kept, saved, contexts, tags = call(scenario)
    assert shown["gina"].status_code == 404  # no longer GLOBEX's agent
    for who in ("admin", "ana"):
        context = shown[who].json()["asset_context"]
        assert (context["customer_code"], context["role"], context["tags"], context["version"]) == ("ACME", None, [], 0)
    assert (matched, tagged, listed) == ([], [], [])
    assert {row.customer_code for row in kept} == {"GLOBEX"}
    assert saved.status_code == 200 and saved.json()["asset_context"]["version"] == 1
    assert [(row.customer_code, row.role) for row in contexts] == [("ACME", "Reporting")] and tags == []
    update = changes(audit_rows, "agent.asset_context_update")[-1]
    assert (update.customer_code, update.old_value, update.details) == ("ACME", None, svc.STALE_DETAILS)


# --- tags and clearing ----------------------------------------------------------------------------


def test_tags_are_labels_or_key_value_pairs_each_once(audit_rows):
    async def scenario(client, db):
        answers = [
            await tag(client, "PCI"),
            await tag(client, "env", "prod"),
            await tag(client, "env", "dev"),
            await tag(client, "pci"),
            await tag(client, "ENV", "Prod"),
            await tag(client, "env=prod"),
            await tag(client, "<b>"),
        ]
        return answers, (await read(client)).json()["asset_context"]

    answers, context = call(scenario)
    assert [answer.status_code for answer in answers] == [200, 200, 200, 422, 422, 422, 422]
    assert answers[3].json()["detail"] == answers[4].json()["detail"] == svc.DUPLICATE_TAG
    assert [(t["key"], t["value"], t["created_by"]) for t in context["tags"]] == [
        ("PCI", "", "ana"),
        ("env", "prod", "ana"),
        ("env", "dev", "ana"),
    ]
    assert [row.new_value for row in changes(audit_rows, "agent.asset_tag_add")] == [
        {"key": "PCI", "value": ""},
        {"key": "env", "value": "prod"},
        {"key": "env", "value": "dev"},
    ]


def test_an_agent_holds_at_most_50_tags():
    async def scenario(client, db):
        async with db.factory() as s:
            s.add_all(
                AgentAssetTag(agent_row_id=2, customer_code="ACME", tag_key=f"t{n}", tag_value="", created_at=T0)
                for n in range(svc.MAX_TAGS)
            )
            await s.commit()
        return await tag(client, "one-more")

    answer = call(scenario)
    assert answer.status_code == 422 and answer.json()["detail"] == svc.TOO_MANY_TAGS


def test_a_tag_is_removed_only_through_its_own_agent(audit_rows):
    async def scenario(client, db):
        mine = (await tag(client, "PCI")).json()["asset_context"]["tags"][0]["id"]
        theirs = (await tag(client, "PCI", agent_id="006", who="gina")).json()["asset_context"]["tags"][0]["id"]
        refused = [
            await client.delete(f"/agents/001/asset-context/tags/{mine}", headers=as_user("ana")),  # another agent's
            await client.delete(f"/agents/002/asset-context/tags/{theirs}", headers=as_user("ana")),  # another customer's
            await client.delete("/agents/002/asset-context/tags/9999", headers=as_user("ana")),
        ]
        removed = await client.delete(f"/agents/002/asset-context/tags/{mine}", headers=as_user("ana"))
        return refused, removed, await rows(db, AgentAssetTag)

    refused, removed, left = call(scenario)
    assert [answer.status_code for answer in refused] == [404] * 3 and {a.json()["detail"] for a in refused} == {svc.TAG_NOT_FOUND}
    assert removed.status_code == 200 and removed.json()["asset_context"]["tags"] == []
    assert [(row.agent_row_id, row.customer_code) for row in left] == [(6, "GLOBEX")]
    (gone,) = changes(audit_rows, "agent.asset_tag_remove")
    assert (gone.entity_id, gone.old_value, gone.new_value) == ("002", {"key": "PCI", "value": ""}, None)


def test_clearing_the_context_keeps_the_criticality(audit_rows):
    async def scenario(client, db):
        await level(client, "High")
        await save(client)
        await tag(client, "PCI")
        cleared = await client.delete("/agents/002/asset-context", headers=as_user("ana"))
        again = await client.delete("/agents/002/asset-context", headers=as_user("ana"))
        return cleared, again, await rows(db, AgentAssetContext) + await rows(db, AgentAssetTag)

    cleared, again, stored = call(scenario)
    context = cleared.json()["asset_context"]
    assert cleared.status_code == again.status_code == 200 and stored == []
    assert (context["criticality"], context["version"], context["role"], context["tags"]) == ("High", 0, None, [])
    (audit,) = changes(audit_rows, "agent.asset_context_delete")
    assert audit.old_value == {**CONTEXT, "tags": [{"key": "PCI", "value": ""}]} and audit.new_value is None


# --- criticality ----------------------------------------------------------------------------------


def test_critical_asset_follows_the_level_and_every_change_is_audited(audit_rows):
    async def scenario(client, db):
        seen = []
        for value in ("high", "Critical", "Critical", None, "Low"):
            answer = (await level(client, value)).json()
            agent = await stored_agent(db, 2)
            seen.append((answer["message"], answer["criticality"], answer["critical_asset"], agent.criticality, agent.critical_asset))
        return seen

    assert call(scenario) == [
        ("Criticality updated", "High", False, "High", False),
        ("Criticality updated", "Critical", True, "Critical", True),
        ("Criticality unchanged", "Critical", True, "Critical", True),
        ("Criticality updated", None, False, None, False),
        ("Criticality updated", "Low", False, "Low", False),
    ]
    audited = changes(audit_rows, "agent.criticality_change")
    assert len(audited) == 4  # the unchanged write wrote nothing
    assert (audited[0].old_value, audited[0].new_value) == (
        {"criticality": None, "critical_asset": False},
        {"criticality": "High", "critical_asset": False, "via": "criticality"},
    )
    assert (audited[0].customer_code, audited[0].entity_type, audited[0].entity_id) == ("ACME", "agent", "002")


def test_the_older_routes_speak_in_critical(audit_rows):
    async def scenario(client, db):
        seen = []
        for change in ("critical", "noncritical", "High", "noncritical", "critical"):
            if change in ("critical", "noncritical"):
                answer = await client.post(f"/agents/002/{change}", headers=as_user("ana"))
            else:
                answer = await level(client, change)
            agent = await stored_agent(db, 2)
            seen.append((answer.status_code, agent.criticality, agent.critical_asset))
        return seen

    # /noncritical clears Critical only: High stays High.
    assert call(scenario) == [
        (200, "Critical", True),
        (200, None, False),
        (200, "High", False),
        (200, "High", False),
        (200, "Critical", True),
    ]
    assert [row.new_value["via"] for row in changes(audit_rows, "agent.criticality_change")] == [
        "critical",
        "noncritical",
        "criticality",
        "critical",
    ]


def test_noncritical_clears_a_flag_a_hand_edit_left_set():
    async def scenario(client, db):
        async with db.factory() as s:
            agent = await s.get(Agents, 2)
            agent.criticality, agent.critical_asset = "High", True
            await s.commit()
        answer = await client.post("/agents/002/noncritical", headers=as_user("ana"))
        return answer, await stored_agent(db, 2)

    answer, agent = call(scenario)
    assert answer.status_code == 200 and (agent.criticality, agent.critical_asset) == ("High", False)


def test_a_portal_user_sets_criticality_unless_read_only(audit_rows):
    async def scenario(client, db):
        answers = [
            await level(client, "Medium", who="jane"),
            await level(client, "High", who="reader"),
            await client.post("/agents/002/critical", headers=as_user("reader")),
            await level(client, "High", agent_id="006", who="jane"),
        ]
        return answers, await stored_agent(db, 2), await stored_agent(db, 6)

    (mine, reader, reader_legacy, other), agent, globex = call(scenario)
    assert mine.status_code == 200 and mine.json()["criticality"] == "Medium"
    assert reader.status_code == reader_legacy.status_code == 403 and reader.json()["detail"] == READ_ONLY
    assert other.status_code == 404
    assert (agent.criticality, globex.criticality) == ("Medium", None)
    assert [row.actor_username for row in changes(audit_rows, "agent.criticality_change")] == ["jane"]


def test_a_criticality_request_must_name_a_level_or_null():
    async def scenario(client, db):
        bodies = ({}, {"criticality": "urgent"}, {"criticality": "High", "critical_asset": True})
        return [(await client.put("/agents/002/criticality", json=body, headers=as_user("ana"))).status_code for body in bodies]

    assert call(scenario) == [422, 422, 422]


# --- lists and filters ----------------------------------------------------------------------------


def test_the_agent_list_filters_by_criticality_role_and_tags():
    async def scenario(client, db):
        await describe_fleet(client)

        async def ids(query, who="admin"):
            answer = await client.get(f"/agents?{query}", headers=as_user(who))
            assert answer.status_code == 200, answer.text
            return sorted(agent["id"] for agent in answer.json()["agents"])

        return {
            "critical": await ids("criticality=Critical"),
            "high_or_critical": await ids("criticality=high,critical"),
            "repeated": await ids("criticality=High&criticality=Critical"),
            "not_set": await ids("criticality=NOT_SET"),
            "role": await ids("role=DOMAIN%20controller"),
            "role_for_ana": await ids("role=domain%20controller", who="ana"),
            "env": await ids("tag=env"),
            "env_prod": await ids("tag=env%3Dprod"),
            "env_prod_and_pci": await ids("tag=env%3Dprod&tag=pci"),
            "nothing": await ids("tag=nope"),
        }

    assert call(scenario) == {
        "critical": [2],
        "high_or_critical": [1, 2],
        "repeated": [1, 2],
        "not_set": [3, 4, 5, 6, 7],
        "role": [2, 6],
        "role_for_ana": [2],
        "env": [1, 2, 6],
        "env_prod": [2, 6],
        "env_prod_and_pci": [2],
        "nothing": [],
    }


@pytest.mark.parametrize(
    ("query", "detail"),
    [
        ("criticality=urgent", svc.BAD_CRITICALITY_FILTER),
        ("tag=%3Dprod", svc.BAD_TAG_FILTER),
        ("tag=" + "k" * 65, svc.BAD_TAG_FILTER),
        ("&".join(f"tag=t{n}" for n in range(svc.MAX_TAG_FILTERS + 1)), svc.TOO_MANY_TAG_FILTERS),
        ("role=" + "r" * 65, "role can be at most 64 characters"),
    ],
)
def test_a_filter_that_can_t_be_read_is_a_400(query, detail):
    async def scenario(client, db):
        return await client.get(f"/agents?{query}", headers=as_user("admin"))

    answer = call(scenario)
    assert answer.status_code == 400 and answer.json()["detail"] == detail


def test_the_summaries_cover_the_caller_s_customers_and_carry_no_notes():
    async def scenario(client, db):
        await all_checked(db)
        await describe_fleet(client)
        seen = {}
        for who, query in (
            ("admin", ""),
            ("ana", ""),
            ("gina", ""),
            ("nobody", ""),
            ("ana", "?customer_codes=GLOBEX"),
            ("admin", "?customer_codes=GLOBEX"),
        ):
            seen[(who, query)] = (await client.get(f"/agents/asset-context/summaries{query}", headers=as_user(who))).json()["summaries"]
        return seen

    seen = call(scenario)
    assert [(s["agent_id"], s["customer_code"]) for s in seen[("admin", "")]] == [("001", "ACME"), ("002", "ACME"), ("006", "GLOBEX")]
    assert [s["agent_id"] for s in seen[("ana", "")]] == ["001", "002"]
    assert [(s["agent_id"], s["customer_code"]) for s in seen[("gina", "")]] == [("006", "GLOBEX")]
    assert seen[("nobody", "")] == [] and seen[("ana", "?customer_codes=GLOBEX")] == []
    assert [s["agent_id"] for s in seen[("admin", "?customer_codes=GLOBEX")]] == ["006"]
    dc01 = seen[("admin", "")][1]
    assert (dc01["criticality"], dc01["role"], dc01["services"]) == ("Critical", "Domain controller", ["AD DS", "DNS"])
    assert dc01["tags"] == [{"key": "env", "value": "prod"}, {"key": "PCI", "value": ""}]
    assert all("notes" not in summary for summaries in seen.values() for summary in summaries)


def test_the_options_are_the_values_in_use_once_each():
    async def scenario(client, db):
        await describe_fleet(client)
        return [(await client.get("/agents/asset-context/options", headers=as_user(who))).json() for who in ("admin", "ana", "nobody")]

    admin, ana, nobody = call(scenario)
    assert admin["roles"] == ["Domain controller", "Web server"]  # "domain CONTROLLER" is the same role
    assert admin["services"] == ["AD DS", "DNS", "IIS", "MSSQL"]
    assert admin["tags"] == [{"key": "env", "values": ["prod", "staging"]}, {"key": "PCI", "values": []}]
    assert (ana["owners"], ana["business_units"]) == (["IT Infrastructure", "Web team"], ["Corporate IT", "Sales"])
    assert "MSSQL" not in ana["services"] and ana["tags"] == [{"key": "env", "values": ["prod", "staging"]}, {"key": "PCI", "values": []}]
    assert (nobody["roles"], nobody["services"], nobody["tags"]) == ([], [], [])


# --- an alert's assets ----------------------------------------------------------------------------


async def alert_with(db, assets, customer="ACME"):
    """An alert of ``customer`` with ``assets``: (asset name, agent id, Velociraptor client id) each."""
    async with db.factory() as s:
        alert = await add_alert(s, customer=customer)
        context = AlertContext(source="wazuh", context={})
        s.add(context)
        await s.commit()
        for name, agent_id, client in assets:
            s.add(
                Asset(
                    alert_linked=alert.id,
                    asset_name=name,
                    agent_id=agent_id,
                    velociraptor_id=client,
                    customer_code=customer,
                    alert_context_id=context.id,
                    index_name="wazuh-alerts-4.x",
                    index_id="doc-1",
                ),
            )
        await s.commit()
        return alert.id


def fact(customer, host, role="domain_controller", *, status="approved", expires_at=None, crown_jewel=False) -> CustomerKnowledgeItem:
    return CustomerKnowledgeItem(
        customer_code=customer,
        branch="assets",
        kind="asset_role",
        value={"host": host, "role": role, "crown_jewel": crown_jewel},
        status=status,
        source="soc",
        expires_at=expires_at,
    )


def test_an_alert_s_assets_carry_their_agents_context():
    async def scenario(client, db):
        await describe_fleet(client)
        async with db.factory() as s:
            s.add_all(
                [
                    fact("ACME", "DC01", crown_jewel=True),
                    fact("ACME", "printer-9", role="printer"),
                    fact("ACME", "dc01", role="file_server", status="pending"),
                    fact("ACME", "dc01", role="backup", expires_at=datetime(2020, 1, 1)),
                    fact("GLOBEX", "dc01", role="database"),
                ],
            )
            await s.commit()
        alert_id = await alert_with(
            db,
            [
                ("web-01", "001", None),  # ACME's web-01, not GLOBEX's with the same id and name
                ("DC01", "006", None),  # another customer's agent id: the host name decides
                ("renamed", None, "C.2222222222222222"),  # by the Velociraptor client id
                ("dup-host", None, None),  # two of ACME's agents answer to it
                ("globex-db", "006", None),  # GLOBEX's host: never an ACME alert's agent
                ("printer-9", None, "n/a"),  # no agent, and a placeholder client id matches nothing
            ],
        )
        return await client.get(f"/incidents/db_operations/alert/{alert_id}/asset-context", headers=as_user("ana"))

    answer = call(scenario)
    assert answer.status_code == 200
    web, dc, renamed, dup, globex, printer = answer.json()["assets"]
    assert (web["match"], web["agent_id"], web["criticality"], web["role"], web["notes"]) == (
        "agent_id",
        "001",
        "High",
        "Web server",
        "secret note",
    )
    assert web["tags"] == [{"key": "env", "value": "staging"}]
    assert (dc["match"], dc["agent_id"], dc["hostname"], dc["criticality"], dc["services"]) == (
        "hostname",
        "002",
        "dc01",
        "Critical",
        ["AD DS", "DNS"],
    )
    assert [(role["role"], role["crown_jewel"]) for role in dc["knowledge_roles"]] == [("domain_controller", True)]
    assert (renamed["match"], renamed["agent_id"]) == ("velociraptor_id", "002")
    assert [role["role"] for role in renamed["knowledge_roles"]] == ["domain_controller"]  # by the agent's host name
    assert (dup["match"], dup["agent_id"], dup["criticality"], dup["tags"]) == ("ambiguous", None, None, [])
    assert (globex["match"], globex["agent_id"], globex["role"], globex["knowledge_roles"]) == ("none", None, None, [])
    assert (printer["match"], [role["role"] for role in printer["knowledge_roles"]]) == ("none", ["printer"])


def test_an_alert_s_asset_context_is_read_as_the_alert_is():
    async def scenario(client, db):
        alert_id = await alert_with(db, [("web-01", "001", None)])
        url = f"/incidents/db_operations/alert/{alert_id}/asset-context"
        answers = [(await client.get(url, headers=as_user(who))).status_code for who in ("admin", "ana", "gina", "nobody", "jane")]
        return answers + [(await client.get("/incidents/db_operations/alert/999/asset-context", headers=as_user("admin"))).status_code]

    assert call(scenario) == [200, 200, 403, 403, 403, 404]


# --- the Customer Portal --------------------------------------------------------------------------


def test_the_portal_sees_criticality_role_services_owner_and_unit_only():
    async def scenario(client, db):
        await describe_fleet(client)
        mine = await client.get("/customer_portal/agents/002/asset-context", headers=as_user("jane"))
        reader = await client.get("/customer_portal/agents/001/asset-context", headers=as_user("reader"))
        other = await client.get("/customer_portal/agents/006/asset-context", headers=as_user("jane"))
        await move(db, 6, "ACME")  # GLOBEX's context stays GLOBEX's
        moved = await client.get("/customer_portal/agents/006/asset-context", headers=as_user("jane"))
        return mine, reader, other, moved

    mine, reader, other, moved = call(scenario)
    context = mine.json()["asset_context"]
    assert set(context) == {"agent_id", "criticality", "role", "services", "owner", "business_unit"}
    assert (context["criticality"], context["role"], context["services"], context["owner"]) == (
        "Critical",
        "Domain controller",
        ["AD DS", "DNS"],
        "IT Infrastructure",
    )
    assert reader.status_code == 200 and reader.json()["asset_context"]["role"] == "Web server"
    assert other.status_code == 404
    assert moved.status_code == 200 and moved.json()["asset_context"]["role"] is None


def test_the_portal_list_filters_by_criticality_and_its_export_says_it():
    async def scenario(client, db):
        await level(client, "High", agent_id="001")
        await level(client, "Critical", agent_id="002")
        found = {}
        for query in ("criticality=High", "criticality=critical&criticality=NOT_SET", "critical=true", "criticality=bogus"):
            answer = (await client.get(f"/customer_portal/agents?{query}", headers=as_user("jane"))).json()
            found[query] = (sorted(agent["id"] for agent in answer["agents"]), answer["stats"]["critical"])
        export = await client.get("/customer_portal/agents/export?criticality=High&criticality=not_set", headers=as_user("jane"))
        return found, export.text

    found, export = call(scenario)
    assert found["criticality=High"] == ([1], 1)
    assert found["criticality=critical&criticality=NOT_SET"] == ([2, 4, 5], 1)
    assert found["critical=true"] == ([2], 1)
    assert found["criticality=bogus"] == ([1, 2, 4, 5], 1)  # an unknown level filters nothing out
    header, *lines = export.strip().splitlines()
    assert header.split(",")[-1] == "Criticality"
    assert sorted(line.split(",")[-1] for line in lines) == ["High", "Not set", "Not set"]


# --- one writer -----------------------------------------------------------------------------------

WRITER = BACKEND / "app" / "agents" / "asset_context" / "services" / "criticality.py"
ASSIGNMENT = re.compile(r"\.\s*(critical_asset|criticality)\s*=(?!=)")
SETATTR = re.compile(r"setattr\([^)]*[\"'](critical_asset|criticality)[\"']")
RAW_SQL = re.compile(r"\bSET\s+(critical_asset|criticality)\s*=", re.IGNORECASE)
KEYWORD = re.compile(r"\b(critical_asset|criticality)\s*=(?!=)")


def _call_arguments(source: str, opener: str):
    """The text between the parentheses of every ``opener`` call (``opener`` ends with ``(``)."""
    position = source.find(opener)
    while position != -1:
        begin = index = position + len(opener)
        depth = 1
        while index < len(source) and depth:
            depth += {"(": 1, ")": -1}.get(source[index], 0)
            index += 1
        yield source[begin : index - 1]
        position = source.find(opener, index)


def test_only_the_criticality_service_writes_criticality_or_critical_asset():
    # talon-analyst reads critical_asset: it must never disagree with criticality, so every write of
    # either goes through the one function that writes both.
    offenders = []
    for path in sorted((BACKEND / "app").rglob("*.py")):
        if path == WRITER:
            continue
        source = path.read_text()
        if "critical" not in source:
            continue
        found = [match.group(0) for pattern in (ASSIGNMENT, SETATTR, RAW_SQL) for match in pattern.finditer(source)]
        for opener in (".values(", "Agents("):
            found += [arguments for arguments in _call_arguments(source, opener) if KEYWORD.search(arguments)]
        if found:
            offenders.append(f"{path.relative_to(BACKEND)}: {found}")
    assert offenders == []
    assert ASSIGNMENT.search(WRITER.read_text()) is None and "update(Agents)" in WRITER.read_text()
