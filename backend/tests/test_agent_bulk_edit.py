"""Editing the criticality and asset context of many agents at once (#1430), under
``/api/agents/asset-context/bulk``.

Real routers, a real in-memory database and real request parsing, on test_agent_asset_context's harness.

Pinned here:
- a field left out stays as it is, null clears it, and services and tags are only added and removed;
- the edit writes exactly what the review said, notes and everything else untouched, and
  ``critical_asset`` stays in step;
- all or nothing: an agent that changed since the review, or a failure halfway, leaves every agent as it was;
- the audit rows commit with the change (the old values are kept nowhere else), with the edit's id;
- an agent is found among the caller's customers' agents, by id, customer and host name together; what
  a portal user reads goes to one customer's agents at a time;
- the number of statements doesn't grow with the number of agents.

MySQL's locks and collations: tests/e2e/agent_bulk_edit_mysql_e2e.py.

Run with: cd backend && python -m pytest tests/test_agent_bulk_edit.py
"""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.exc import OperationalError

import app.audit.models.audit  # noqa: F401 — registers audit_log
from app.agents.asset_context.schema.bulk import MAX_AGENTS
from app.agents.asset_context.schema.bulk import MAX_ITEMS
from app.agents.asset_context.schema.bulk import AssetChanges
from app.agents.asset_context.schema.bulk import BulkPreviewBody
from app.agents.asset_context.services import asset_context as svc
from app.agents.asset_context.services import bulk
from app.agents.asset_context.utils.bulk import Changes
from app.agents.asset_context.utils.bulk import Held
from app.agents.asset_context.utils.bulk import HeldTag
from app.agents.asset_context.utils.bulk import plan
from app.audit.models.audit import AuditLog
from app.db.universal_models import AgentAssetContext
from app.db.universal_models import AgentAssetTag
from app.db.universal_models import Agents
from tests import test_agent_asset_context as single
from tests.test_agent_asset_context import as_user
from tests.test_agent_asset_context import level
from tests.test_agent_asset_context import move
from tests.test_agent_asset_context import read
from tests.test_agent_asset_context import rows
from tests.test_agent_asset_context import save
from tests.test_agent_asset_context import stored_agent
from tests.test_agent_asset_context import tag

URL = "/agents/asset-context/bulk"
WEB = {"agent_id": "001", "customer_code": "ACME", "hostname": "web-01"}
DC = {"agent_id": "002", "customer_code": "ACME", "hostname": "dc01"}
DUP = {"agent_id": "004", "customer_code": "ACME", "hostname": "dup-host"}
GLOBEX_WEB = {"agent_id": "001", "customer_code": "GLOBEX", "hostname": "web-01"}
GLOBEX_DB = {"agent_id": "006", "customer_code": "GLOBEX", "hostname": "globex-db"}
ORPHAN = {"agent_id": "007", "customer_code": None, "hostname": "orphan"}


def call(scenario):
    with patch.object(single, "TABLES", (*single.TABLES, "audit_log")):
        return single.call(scenario)


async def preview(client, agents, changes, who="ana", **more):
    return await client.post(f"{URL}/preview", json={"agents": agents, "changes": changes, **more}, headers=as_user(who))


async def apply(client, agents, changes, review, who="ana", **more):
    body = {"agents": agents, "changes": changes, "review": review, **more}
    return await client.post(URL, json=body, headers=as_user(who))


async def edit(client, agents, changes, who="ana", **more):
    """The review, then the edit it stands for."""
    response = await preview(client, agents, changes, who, **more)
    assert response.status_code == 200, response.text
    review = response.json()["review"]
    applied = await apply(client, agents, changes, review["review"], who, **more)
    assert applied.status_code == 200, applied.text
    return review, applied.json()


def reasons(body):
    return {(agent["agent_id"], agent["customer_code"]): agent["reason"] for agent in body["left_out"]}


async def everything(db):
    """Every agent's level, context and tags, and the audit rows, as stored."""
    agents = {agent.id: (agent.criticality, agent.critical_asset) for agent in await rows(db, Agents)}
    contexts = {row.agent_row_id: row.model_dump() for row in await rows(db, AgentAssetContext)}
    tags = sorted((row.agent_row_id, row.tag_key, row.tag_value) for row in await rows(db, AgentAssetTag))
    return agents, contexts, tags, len(await rows(db, AuditLog))


# --- the request ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"services": {"add": []}, "tags": {}},
        {"notes": "about one machine"},
        {"criticality": "urgent"},
        {"role": "   "},  # clearing is null, never a blank
        {"owner": "<b>IT</b>"},
        {"services": ["DNS"]},
        {"services": {"add": [f"svc{n}" for n in range(MAX_ITEMS + 1)]}},
        {"services": {"add": ["DNS"], "remove": ["dns"]}},
        {"tags": {"add": [{"key": f"t{n}"} for n in range(MAX_ITEMS + 1)]}},
        {"tags": {"add": [{"key": "PCI"}], "remove": [{"key": "pci"}]}},
        {"tags": {"add": [{"key": "env=prod"}]}},
    ],
)
def test_changes_that_can_t_be_meant_are_refused(changes):
    with pytest.raises(ValidationError):
        AssetChanges.model_validate(changes)


def test_a_field_left_out_is_not_asked_for_and_null_clears_it():
    changes = AssetChanges.model_validate({"criticality": "high", "owner": None, "tags": {"add": [{"key": "env", "value": "prod"}]}})
    asked = changes.asked(only_missing=False)
    assert asked.fields == {"criticality": "High", "owner": None}
    assert asked.add_tags == (("env", "prod"),)


def test_an_edit_names_one_to_2000_agents():
    agents, changes = [{"agent_id": str(n)} for n in range(MAX_AGENTS + 1)], {"criticality": "Low"}
    for bad in ([], agents):
        with pytest.raises(ValidationError):
            BulkPreviewBody.model_validate({"agents": bad, "changes": changes})
    assert len(BulkPreviewBody.model_validate({"agents": agents[:-1], "changes": changes}).agents) == MAX_AGENTS


def test_a_tag_mysql_reads_as_one_already_there_is_not_added():
    """The table's unique key ignores accents under MySQL's usual collations."""
    held = Held(1, "001", "web-01", "ACME", tags=(HeldTag(7, "site", "Zurich"),))
    zuerich, zurich = ("site", "Zürich"), ("site", "zurich")
    assert not plan(held, Changes(add_tags=(zuerich,))).changes
    assert plan(held, Changes(add_tags=(("city", "Zürich"), ("city", "Zurich")))).add_tags == (("city", "Zürich"),)
    respelled = plan(held, Changes(add_tags=(zuerich,), remove_tags=(zurich,)))
    assert (respelled.add_tags, [tag.id for tag in respelled.remove_tags]) == ((zuerich,), [7])


# --- the review and the edit ----------------------------------------------------------------------


def test_the_edit_writes_what_the_review_said():
    async def scenario(client, db):
        # dc01: Critical, described, tagged. web-01: Low, nothing recorded. dup-host: nothing at all.
        await save(client)
        await level(client, "Critical")
        await tag(client, "env", "test")
        await tag(client, "PCI")
        await level(client, "Low", agent_id="001")
        before = (await read(client)).json()["asset_context"]
        changes = {
            "criticality": "Low",
            "role": "Workstation",
            "owner": None,
            "services": {"add": ["dns", "Print Spooler"], "remove": ["AD DS"]},
            "tags": {"add": [{"key": "pci"}, {"key": "site", "value": "denver"}], "remove": [{"key": "ENV", "value": "Test"}]},
        }
        review, applied = await edit(client, [DC, WEB, DUP], changes)

        assert (review["agents"], review["changing"], review["left_out"]) == (3, 3, [])
        assert review["customers"] == [{"customer_code": "ACME", "agents": 3}]
        counts = {
            f["field"]: (
                f["value"],
                f["filled"],
                f["replaced"],
                f["unchanged"],
                f["kept"],
                [(v["value"], v["agents"]) for v in f["replaced_values"]],
            )
            for f in review["fields"]
        }
        assert counts == {
            "criticality": ("Low", 1, 1, 1, 0, [("Critical", 1)]),
            "role": ("Workstation", 2, 1, 0, 0, [("Domain controller", 1)]),
            "owner": (None, 0, 1, 2, 0, [("IT Infrastructure", 1)]),
        }
        assert [(i["field"], i["action"], i["value"], i["changed"], i["unchanged"]) for i in review["items"]] == [
            ("services", "add", "dns", 2, 1),
            ("services", "add", "Print Spooler", 3, 0),
            ("services", "remove", "AD DS", 1, 2),
            ("tags", "add", "pci", 2, 1),
            ("tags", "add", "site=denver", 3, 0),
            ("tags", "remove", "ENV=Test", 1, 2),
        ]
        assert [(agent["hostname"], agent["criticality"]) for agent in review["lowered"]] == [("dc01", "Critical")]
        assert (applied["updated"], applied["left_out"]) == (3, [])

        dc = (await read(client)).json()["asset_context"]
        assert (dc["criticality"], dc["critical_asset"], dc["role"], dc["owner"]) == ("Low", False, "Workstation", None)
        assert dc["services"] == ["DNS", "Print Spooler"]  # its own spelling kept
        assert sorted((t["key"], t["value"]) for t in dc["tags"]) == [("PCI", ""), ("site", "denver")]
        # Not asked for, so untouched; and an edit made from an older copy is now refused.
        assert (dc["business_unit"], dc["notes"]) == (before["business_unit"], before["notes"])
        assert (before["version"], dc["version"], dc["updated_by"]) == (1, 2, "ana")
        assert (await save(client, version=1)).status_code == 409
        web = (await read(client, "001")).json()["asset_context"]
        assert (web["criticality"], web["role"], web["services"], web["version"]) == ("Low", "Workstation", ["dns", "Print Spooler"], 1)
        assert (await stored_agent(db, 5)).criticality is None  # DUP-HOST, another agent

    call(scenario)


def test_critical_asset_follows_the_criticality():
    async def scenario(client, db):
        await edit(client, [WEB, DC], {"criticality": "Critical"})
        assert [(a.criticality, a.critical_asset) for a in (await stored_agent(db, 1), await stored_agent(db, 2))] == [
            ("Critical", True),
        ] * 2
        review, _ = await edit(client, [WEB, DC], {"criticality": None})
        assert [(a.criticality, a.critical_asset) for a in (await stored_agent(db, 1), await stored_agent(db, 2))] == [(None, False)] * 2
        # Clearing a level lowers it too: an agent nobody assessed ranks below Low.
        assert (review["lowered_total"], [agent["hostname"] for agent in review["lowered"]]) == (2, ["dc01", "web-01"])

    call(scenario)


def test_only_missing_keeps_what_is_set():
    async def scenario(client, db):
        await save(client)
        await level(client, "High")
        changes = {"criticality": "Low", "role": "Workstation", "business_unit": None, "services": {"add": ["RDP"]}}
        review, applied = await edit(client, [DC, WEB], changes, only_missing=True)
        assert {f["field"]: (f["filled"], f["replaced"], f["unchanged"], f["kept"]) for f in review["fields"]} == {
            "criticality": (1, 0, 0, 1),
            "role": (1, 0, 0, 1),
            "business_unit": (0, 0, 1, 1),
        }
        assert (review["lowered"], applied["updated"]) == ([], 2)
        dc, web = [(await read(client, agent_id)).json()["asset_context"] for agent_id in ("002", "001")]
        assert (dc["criticality"], dc["role"], dc["business_unit"]) == ("High", "Domain controller", "Corporate IT")
        assert (web["criticality"], web["role"]) == ("Low", "Workstation")
        assert (dc["services"], web["services"]) == (["AD DS", "DNS", "RDP"], ["RDP"])  # services are only ever added

    call(scenario)


def test_an_edit_that_changes_nothing_writes_nothing():
    async def scenario(client, db):
        await save(client)
        before = await everything(db)
        review, applied = await edit(client, [DC, DC], {"role": "Domain controller", "services": {"add": ["dns"]}})
        assert (review["agents"], review["changing"]) == (1, 0)  # named twice, one agent
        assert (applied["updated"], applied["edit_id"]) == (0, None)
        assert await everything(db) == before

    call(scenario)


def test_an_agent_that_would_hold_too_much_is_left_out():
    async def scenario(client, db):
        await save(client, services=[f"svc{n}" for n in range(32)])
        review, _ = await edit(client, [DC, WEB], {"criticality": "High", "services": {"add": ["one more"]}})
        assert (review["agents"], reasons(review)) == (1, {("002", "ACME"): "too_many_services"})
        assert (await stored_agent(db, 2)).criticality is None  # left out of the whole edit

        for n in range(svc.MAX_TAGS):
            await tag(client, f"t{n}", agent_id="001")
        review, applied = await edit(client, [DC, WEB], {"tags": {"add": [{"key": "one more"}]}})
        assert reasons(review) == reasons(applied) == {("001", "ACME"): "too_many_tags"}
        # A tag removed makes room for one.
        review, _ = await edit(client, [WEB], {"tags": {"add": [{"key": "one more"}], "remove": [{"key": "t0"}]}})
        assert (review["changing"], review["left_out"]) == (1, [])

    call(scenario)


# --- all or nothing -------------------------------------------------------------------------------


async def _delete_web(client, db):
    async with db.factory() as s:
        await s.delete(await s.get(Agents, 1))
        await s.commit()


async def _rename_web(client, db):
    async with db.factory() as s:
        (await s.get(Agents, 1)).hostname = "web-02"
        await s.commit()


async def _enrol_the_missing_one(client, db):
    async with db.factory() as s:
        s.add(single._agent(99, "099", "new-host", "ACME", None))
        await s.commit()


@pytest.mark.parametrize(
    "meanwhile",
    [
        lambda client, db: level(client, "Critical"),
        lambda client, db: save(client, version=1, owner="Somebody else"),
        lambda client, db: tag(client, "PCI"),
        lambda client, db: move(db, 1, "GLOBEX"),
        _delete_web,
        _rename_web,
        _enrol_the_missing_one,
    ],
    ids=["criticality", "context", "tag", "customer", "deleted", "renamed", "enrolled"],
)
def test_an_agent_that_changed_since_the_review_stops_the_edit(meanwhile):
    async def scenario(client, db):
        await save(client)
        agents = [WEB, DC, {"agent_id": "099", "hostname": "new-host"}]
        changes = {"criticality": "Low", "role": "Workstation", "tags": {"add": [{"key": "site", "value": "denver"}]}}
        review = (await preview(client, agents, changes)).json()["review"]
        assert reasons(review) == {("099", None): "not_found"}
        await meanwhile(client, db)
        before = await everything(db)
        refused = await apply(client, agents, changes, review["review"])
        assert (refused.status_code, refused.json()["detail"]) == (409, bulk.CHANGED)
        assert await everything(db) == before

    call(scenario)


def test_an_agent_that_moves_as_the_edit_starts_is_refused():
    """Between finding the agents and locking them. The review's value can't be what stops it: it guards
    against a stale review, not against the caller."""

    async def scenario(client, db):
        @asynccontextmanager
        async def lock_wait(session, seconds):
            await move(db, 1, "GLOBEX")
            yield

        with patch.object(bulk, "review_token", lambda *_args: "any"), patch.object(bulk, "lock_wait", lock_wait):
            refused = await apply(client, [WEB, DC], {"criticality": "Low"}, "any")
        assert (refused.status_code, refused.json()["detail"]) == (409, bulk.CHANGED)
        assert [(await stored_agent(db, row_id)).criticality for row_id in (1, 2)] == [None, None]

    call(scenario)


def test_the_review_covers_the_changes_too():
    async def scenario(client, db):
        review = (await preview(client, [WEB], {"criticality": "Low"})).json()["review"]["review"]
        before = await everything(db)
        assert (await apply(client, [WEB], {"criticality": "Critical"}, review)).status_code == 409
        assert (await apply(client, [WEB, DC], {"criticality": "Low"}, review)).status_code == 409
        assert (await apply(client, [WEB], {"criticality": "Low"}, review, only_missing=True)).status_code == 409
        assert await everything(db) == before

    call(scenario)


def _database_error(kind, code):
    return kind("INSERT", {}, SimpleNamespace(args=(code, "from the database")))


@pytest.mark.parametrize(
    ("error", "detail"),
    [
        (_database_error(IntegrityError, 1062), bulk.TAG_CLASH),
        (_database_error(OperationalError, 1205), bulk.BUSY),  # a row another change holds
        (_database_error(OperationalError, 1213), bulk.BUSY),  # a deadlock
        (_database_error(OperationalError, 1114), None),  # the table is full: not the caller's to fix
    ],
)
def test_a_failure_halfway_writes_nothing(error, detail):
    async def scenario(client, db):
        await save(client)
        changes = {"criticality": "Low", "role": "Workstation", "tags": {"add": [{"key": "PCI"}]}}
        review = (await preview(client, [WEB, DC], changes)).json()["review"]["review"]
        before = await everything(db)

        async def fail(*_args):  # the last write, after every agent's
            raise error

        with patch.object(bulk, "add_audit_events", fail):
            if detail is None:
                with pytest.raises(OperationalError):
                    await apply(client, [WEB, DC], changes, review)
            else:
                refused = await apply(client, [WEB, DC], changes, review)
                assert (refused.status_code, refused.json()["detail"]) == (409, detail)
        assert await everything(db) == before

    call(scenario)


# --- the audit rows -------------------------------------------------------------------------------


def test_each_changed_agent_is_audited_in_the_same_transaction(audit_rows):
    async def scenario(client, db):
        await save(client)
        await tag(client, "env", "test")
        audit_rows.clear()
        changes = {
            "criticality": "High",
            "role": "Web server",
            "services": {"remove": ["DNS"]},
            "tags": {"add": [{"key": "PCI"}, {"key": "site", "value": "denver"}], "remove": [{"key": "env", "value": "test"}]},
        }
        await level(client, "High", agent_id="004")
        audit_rows.clear()
        _, applied = await edit(client, [DC, DUP], changes)
        assert audit_rows == []  # none through the best-effort writer
        written = await rows(db, AuditLog)
        assert {(row.actor_username, row.customer_code, row.entity_type, row.result) for row in written} == {
            ("ana", "ACME", "agent", "success"),
        }
        assert {(row.entity_id, row.details) for row in written} == {
            ("002", f"Bulk edit {applied['edit_id']} of 2 agent(s): dc01"),
            ("004", f"Bulk edit {applied['edit_id']} of 2 agent(s): dup-host"),
        }
        assert [(row.action, row.old_value, row.new_value) for row in written if row.entity_id == "002"] == [
            (
                "agent.criticality_change",
                {"criticality": None, "critical_asset": False},
                {"criticality": "High", "critical_asset": False, "via": "bulk"},
            ),
            (
                "agent.asset_context_update",
                {"role": "Domain controller", "services": ["AD DS", "DNS"]},
                {"role": "Web server", "services": ["AD DS"], "via": "bulk"},
            ),
            ("agent.asset_tag_add", None, {"tags": ["PCI", "site=denver"], "via": "bulk"}),
            ("agent.asset_tag_remove", {"tags": ["env=test"]}, {"via": "bulk"}),
        ]
        # Only what changed on this one: it was High already and had no tag to lose.
        assert [row.action for row in written if row.entity_id == "004"] == ["agent.asset_context_update", "agent.asset_tag_add"]

    call(scenario)


# --- tenancy --------------------------------------------------------------------------------------


def test_another_customer_s_agent_is_not_found():
    async def scenario(client, db):
        agents, changes = [WEB, GLOBEX_WEB, GLOBEX_DB, ORPHAN, {"agent_id": "404"}], {"criticality": "High"}
        review, applied = await edit(client, agents, changes)
        missing = {("001", "GLOBEX"), ("006", "GLOBEX"), ("007", None), ("404", None)}
        assert reasons(review) == reasons(applied) == {agent: "not_found" for agent in missing}
        assert [(await stored_agent(db, row_id)).criticality for row_id in (1, 3, 6, 7)] == ["High", None, None, None]

        review, applied = await edit(client, [WEB, GLOBEX_DB], changes, who="nobody")  # an analyst with no customer
        assert (review["agents"], len(review["left_out"]), applied["updated"]) == (0, 2, 0)

    call(scenario)


def test_an_agent_id_two_agents_share_names_the_one_meant():
    async def scenario(client, db):
        # A stale row beside a new one of the same customer, after its Wazuh manager was replaced.
        async with db.factory() as s:
            s.add(single._agent(90, "002", "old-dc", "ACME", None))
            await s.commit()
        await edit(client, [DC], {"criticality": "Critical"})
        assert [(await stored_agent(db, row_id)).criticality for row_id in (2, 90)] == ["Critical", None]

        # The scoped analyst can only mean their own; the admin has to say which.
        review, _ = await edit(client, [{"agent_id": "001"}], {"criticality": "Low"})
        assert review["agents"] == 1
        review, _ = await edit(
            client,
            [{"agent_id": "001"}, {"agent_id": "001", "hostname": "web-01"}],
            {"criticality": "High"},
            who="admin",
        )
        assert (review["agents"], [agent["reason"] for agent in review["left_out"]]) == (0, ["ambiguous"] * 2)
        await edit(client, [GLOBEX_WEB], {"criticality": "High"}, who="admin")
        assert [(await stored_agent(db, row_id)).criticality for row_id in (1, 3)] == ["Low", "High"]

    call(scenario)


def test_what_portal_users_read_goes_to_one_customer_at_a_time():
    async def scenario(client, db):
        both = [WEB, GLOBEX_DB]
        for changes in ({"role": "Server"}, {"owner": None}, {"business_unit": "IT"}, {"services": {"remove": ["DNS"]}}):
            for refused in (await preview(client, both, changes, "admin"), await apply(client, both, changes, "any", "admin")):
                assert (refused.status_code, refused.json()["detail"]) == (400, bulk.ONE_CUSTOMER)
        review, applied = await edit(client, both, {"criticality": "High", "tags": {"add": [{"key": "PCI"}]}}, who="admin")
        assert (len(review["customers"]), applied["updated"]) == (2, 2)
        assert {(row.agent_row_id, row.customer_code) for row in await rows(db, AgentAssetTag)} == {(1, "ACME"), (6, "GLOBEX")}

    call(scenario)


def test_an_agent_without_a_customer_only_gets_a_criticality():
    async def scenario(client, db):
        review, _ = await edit(client, [ORPHAN], {"criticality": "High"}, who="admin")
        assert review["customers"] == [{"customer_code": None, "agents": 1}]
        review, _ = await edit(client, [ORPHAN, WEB], {"criticality": "Low", "role": "Kiosk"}, who="admin")
        assert (review["agents"], reasons(review)) == (1, {("007", None): "no_customer"})
        assert (await stored_agent(db, 7)).criticality == "High"

    call(scenario)


def test_context_of_a_previous_customer_is_neither_shown_nor_kept():
    async def scenario(client, db):
        await save(client)
        await tag(client, "PCI")
        await move(db, 2, "GLOBEX")
        moved = {**DC, "customer_code": "GLOBEX"}
        # A criticality alone leaves it where it is, as the single route does.
        await edit(client, [moved], {"criticality": "Low"}, who="gina")
        assert len(await rows(db, AgentAssetContext)) == 1

        changes = {"role": "Database server", "services": {"remove": ["DNS"]}, "tags": {"add": [{"key": "PCI"}]}}
        review, applied = await edit(client, [moved], changes, who="gina")
        (role,) = review["fields"]
        assert (role["filled"], role["replaced_values"]) == (1, [])
        assert [(item["value"], item["changed"]) for item in review["items"]] == [("DNS", 0), ("PCI", 1)]
        (context,), (pci,) = await rows(db, AgentAssetContext), await rows(db, AgentAssetTag)
        assert (context.customer_code, context.role, context.services, context.notes) == ("GLOBEX", "Database server", [], None)
        assert (pci.customer_code, pci.created_by_username) == ("GLOBEX", "gina")
        details = {row.details for row in await rows(db, AuditLog) if applied["edit_id"] in row.details}
        assert details == {f"Bulk edit {applied['edit_id']} of 1 agent(s): dc01; {svc.STALE_DETAILS}"}

    call(scenario)


def test_who_may_edit():
    async def scenario(client, db):
        changes = {"criticality": "Low"}
        for who in ("ron", "admin"):
            await edit(client, [DC], {"criticality": "High" if who == "ron" else "Low"}, who=who)
        for who in ("jane", "talon-analyst"):
            for refused in (await preview(client, [DC], changes, who), await apply(client, [DC], changes, "any", who)):
                assert refused.status_code == 403
                assert who == "jane" or refused.json()["detail"] == svc.TALON_REFUSED

    call(scenario)


# --- size -----------------------------------------------------------------------------------------


def test_the_number_of_statements_doesn_t_grow_with_the_agents():
    async def scenario(client, db):
        async with db.factory() as s:
            s.add_all(single._agent(n, f"{n}", f"ws-{n}", "ACME", None) for n in range(1000, 2010))
            await s.commit()
        statements = []
        event.listen(db.engine.sync_engine, "before_cursor_execute", lambda *args: statements.append(args[2]))
        counts = []
        for first, number in ((1000, 10), (1010, 1000)):
            agents = [{"agent_id": f"{n}", "customer_code": "ACME", "hostname": f"ws-{n}"} for n in range(first, first + number)]
            for changes in (  # everything added, then every kind of write at once
                {"role": "Workstation", "tags": {"add": [{"key": "new"}]}},
                {
                    "criticality": "Low",
                    "role": "Laptop",
                    "services": {"add": ["RDP"]},
                    "tags": {"add": [{"key": "a"}, {"key": "b"}], "remove": [{"key": "new"}]},
                },
            ):
                statements.clear()
                _, applied = await edit(client, agents, changes)
                assert applied["updated"] == number
                counts.append(len(statements))
        assert counts[:2] == counts[2:]

    call(scenario)
