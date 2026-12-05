"""An alert's priority from its severity and its assets' criticality (#1412).

Real routers, a real in-memory database, real request parsing; only token decoding and user lookup are
replaced (the harness of test_agent_asset_context).

Pinned here:
- the rule, cell by cell: the severity gives P1 (Critical) to P5 (Informational); a Critical asset
  raises it one step and a Low asset lowers it one step, within P1 to P5; High, Medium, Not set and
  no agent leave it; the highest criticality decides, and Not set or no agent never lets it be lowered;
- the SQL the list sorts and filters by gives the same number as the Python every response carries,
  for every severity (a NULL one reads as DEFAULT_ALERT_SEVERITY, whatever it is set to) and every
  kind of asset: matched, not matched yet, no agent, an agent moved to another customer, an agent
  with no customer, a deleted agent;
- only the stored match counts, and the agent's criticality is read live;
- an asset's match is stored when ingest creates it and when the create route does, among the alert's
  customer's agents only, and a lookup that fails leaves it for the job;
- the job matches the assets never matched (newest first, in batches) and checks open alerts' assets
  again: an agent moved away, a second agent with the same name (ambiguous), a deleted agent (the
  foreign key's SET NULL), a new agent; closed alerts' assets stay as they were;
- the list's priority filter and sort, and its total, use the same criteria and visibility as the
  page: other customers' alerts and alerts a tag-restricted analyst can't see stay out;
- single alerts and cases carry the priority; the alert's asset card marks the asset that decided it
  and an asset not matched yet.

Run with: cd backend && python -m pytest tests/test_alert_priority.py
"""

import asyncio
import os
from datetime import timedelta
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import delete  # noqa: E402
from sqlalchemy import event  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.agents.asset_context.services import agent_match  # noqa: E402
from app.auth.models.users import Role  # noqa: E402
from app.auth.models.users import User  # noqa: E402
from app.auth.models.users import UserCustomerAccess  # noqa: E402
from app.auth.models.users import UserTagAccess  # noqa: E402
from app.auth.utils import AuthHandler  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402
from app.db.universal_models import Customers  # noqa: E402
from app.incidents.models import AlertContext  # noqa: E402
from app.incidents.models import AlertTag  # noqa: E402
from app.incidents.models import AlertToTag  # noqa: E402
from app.incidents.models import Asset  # noqa: E402
from app.incidents.models import CaseAlertLink  # noqa: E402
from app.incidents.models import TagAccessSettings  # noqa: E402
from app.incidents.schema.incident_alert import CreatedAlertPayload  # noqa: E402
from app.incidents.services import alert_priority as rule  # noqa: E402
from app.incidents.services.alert_priority import AssetFact  # noqa: E402
from app.incidents.services.alert_priority import decide  # noqa: E402
from app.incidents.services.alert_priority import priority_number_sql  # noqa: E402
from app.incidents.services.db_operations import get_alert_by_id  # noqa: E402
from app.incidents.services.incident_alert import (  # noqa: E402
    create_asset_context_payload,
)
from tests.soc_management_support import add_alert  # noqa: E402
from tests.soc_management_support import add_case  # noqa: E402
from tests.test_agent_asset_context import ACCESS  # noqa: E402
from tests.test_agent_asset_context import AGENTS  # noqa: E402
from tests.test_agent_asset_context import PEOPLE  # noqa: E402
from tests.test_agent_asset_context import SCOPES  # noqa: E402
from tests.test_agent_asset_context import T0  # noqa: E402
from tests.test_agent_asset_context import USERS  # noqa: E402
from tests.test_agent_asset_context import Db  # noqa: E402
from tests.test_agent_asset_context import _agent  # noqa: E402
from tests.test_agent_asset_context import _app  # noqa: E402
from tests.test_agent_asset_context import as_user  # noqa: E402

# row id, agent id, host name, customer, criticality
PRIORITY_AGENTS = [
    (21, "021", "crit-host", "ACME", "Critical"),
    (22, "022", "high-host", "ACME", "High"),
    (23, "023", "med-host", "ACME", "Medium"),
    (24, "024", "low-host", "ACME", "Low"),
    (25, "025", "unset-host", "ACME", None),
    (26, "026", "low-host-2", "ACME", "Low"),
    (31, "031", "globex-crit", "GLOBEX", "Critical"),
    (32, "032", "moved-host", "GLOBEX", "Critical"),  # an ACME asset was matched to it before it moved
    (33, "033", "nowhere", None, "Critical"),  # no customer
]
ROLES = [(1, "admin"), (2, "analyst"), (3, "scheduler"), (4, "customer_user"), (5, "responder")]
ROW = {host: row for row, _id, host, _customer, _level in PRIORITY_AGENTS}
SEVERITIES = ("Critical", "High", "Medium", "Low", "Informational")


class FkDb(Db):
    """SQLite enforces foreign keys (ON DELETE SET NULL) only when asked to, per connection."""

    def __init__(self):
        super().__init__()

        @event.listens_for(self.engine.sync_engine, "connect")
        def _foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")


async def _seed(db) -> None:
    async with db.factory() as s:
        s.add_all(Role(id=role_id, name=name, description=name) for role_id, name in ROLES)
        await s.commit()
        s.add_all(User(id=uid, username=name, password="x" * 8, email=f"{name}@example.com", role_id=role) for uid, name, role, _ in PEOPLE)
        s.add_all([Customers(customer_code="ACME", customer_name="Acme"), Customers(customer_code="GLOBEX", customer_name="Globex")])
        await s.commit()
        s.add_all(UserCustomerAccess(user_id=uid, customer_code=code, read_only=read_only) for uid, code, read_only in ACCESS)
        s.add_all(_agent(*row) for row in AGENTS)
        for row_id, agent_id, host, customer, level in PRIORITY_AGENTS:
            agent = _agent(row_id, agent_id, host, customer, None)
            agent.criticality = level
            agent.critical_asset = level == "Critical"
            s.add(agent)
        await s.commit()


def run(scenario, *, foreign_keys=False):
    async def _inner():
        db = await (FkDb() if foreign_keys else Db()).create()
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


async def alert_of(db, severity="High", assets=(), *, customer="ACME", status="OPEN", minutes=0, tags=()):
    """An alert with ``assets``: (asset name, agent row id or None, how it was matched) each, ``how``
    None for an asset not matched yet; or a host name alone, matched to that priority agent."""
    async with db.factory() as s:
        alert = await add_alert(s, customer=customer, severity=severity, status=status, created=T0 + timedelta(minutes=minutes))
        context = AlertContext(source="wazuh", context={})
        s.add(context)
        await s.commit()
        for entry in assets:
            name, row_id, how = (entry, ROW[entry], "hostname") if isinstance(entry, str) else entry
            s.add(
                Asset(
                    alert_linked=alert.id,
                    asset_name=name,
                    customer_code=customer,
                    alert_context_id=context.id,
                    index_name="wazuh-alerts-4.x",
                    index_id="doc-1",
                    agent_row_id=row_id,
                    agent_match=how,
                    agent_matched_at=T0 if how else None,
                ),
            )
        for tag in tags:
            found = (await s.execute(select(AlertTag).where(AlertTag.tag == tag))).scalars().first()
            if found is None:
                found = AlertTag(tag=tag)
                s.add(found)
                await s.flush()
            s.add(AlertToTag(alert_id=alert.id, tag_id=found.id))
        await s.commit()
        return alert.id


async def sql_numbers(db, ids):
    async with db.factory() as s:
        from app.incidents.models import Alert

        rows = (await s.execute(select(Alert.id, priority_number_sql(Alert)).where(Alert.id.in_(ids)))).all()
        return {alert_id: number for alert_id, number in rows}


async def priorities(db, ids):
    async with db.factory() as s:
        return {alert_id: await get_alert_by_id(alert_id, s) for alert_id in ids}


async def assets_of(db, alert_id):
    async with db.factory() as s:
        return list((await s.execute(select(Asset).where(Asset.alert_linked == alert_id).order_by(Asset.id))).scalars().all())


def fact(level="Not set", *, asset_id=1, name="host", has_agent=True, pending=False):
    return AssetFact(
        asset_id=asset_id,
        asset_name=name,
        criticality=None if level == "Not set" else level,
        has_agent=has_agent,
        pending=pending,
    )


# --- the rule ---------------------------------------------------------------------------------------

# Rows: the severity. Columns: the deciding asset (Low, Not set, no agent, Medium, High, Critical).
GRID = {
    "Critical": ("P2", "P1", "P1", "P1", "P1", "P1"),
    "High": ("P3", "P2", "P2", "P2", "P2", "P1"),
    "Medium": ("P4", "P3", "P3", "P3", "P3", "P2"),
    "Low": ("P5", "P4", "P4", "P4", "P4", "P3"),
    "Informational": ("P5", "P5", "P5", "P5", "P5", "P4"),
}
COLUMNS = (fact("Low"), fact("Not set"), fact(has_agent=False), fact("Medium"), fact("High"), fact("Critical"))


@pytest.mark.parametrize("severity", SEVERITIES)
def test_every_cell_of_the_rule(severity):
    assert tuple(decide(severity, [column]).priority for column in COLUMNS) == GRID[severity]


def test_an_alert_with_no_asset_keeps_its_severity_s_priority():
    assert [decide(severity, []).priority for severity in SEVERITIES] == ["P1", "P2", "P3", "P4", "P5"]


@pytest.mark.parametrize(
    ("assets", "priority", "change", "level", "deciding"),
    [
        ([fact("Low", asset_id=1), fact("Critical", asset_id=2)], "P1", "raised", "Critical", 2),
        ([fact("Low", asset_id=1), fact("Low", asset_id=2)], "P3", "lowered", "Low", 1),
        ([fact("Low", asset_id=1), fact("Not set", asset_id=2)], "P2", None, None, None),  # Not set never lowers
        ([fact("Low", asset_id=1), fact(asset_id=2, has_agent=False)], "P2", None, None, None),  # nor no agent
        ([fact("Low", asset_id=1), fact("Critical", asset_id=2, has_agent=False, pending=True)], "P2", None, None, None),
        ([fact("Medium", asset_id=1), fact("Low", asset_id=2)], "P2", None, "Medium", 1),
        ([fact("High", asset_id=1), fact("Critical", asset_id=2), fact("Critical", asset_id=3)], "P1", "raised", "Critical", 2),
    ],
)
def test_the_highest_criticality_decides_and_not_set_or_no_agent_never_lowers(assets, priority, change, level, deciding):
    decision = decide("High", assets)
    assert (decision.priority, decision.change, decision.asset_criticality, decision.asset_id) == (priority, change, level, deciding)


def test_a_step_past_p1_or_p5_is_no_change():
    top, bottom = decide("Critical", [fact("Critical")]), decide("Informational", [fact("Low")])
    assert (top.priority, top.change, top.asset_criticality) == ("P1", None, "Critical")
    assert (bottom.priority, bottom.change, bottom.asset_criticality) == ("P5", None, "Low")


@pytest.mark.parametrize(
    ("severity", "assets", "reason"),
    [
        ("High", [fact("Critical", name="dc01")], "Raised from P2 (High severity): dc01 is a Critical asset."),
        ("High", [fact("Low", name="kiosk")], "Lowered from P2 (High severity): kiosk is a Low asset."),
        ("High", [fact("Low", name="a"), fact("Low", asset_id=2, name="b")], "Lowered from P2 (High severity): every asset is Low."),
        ("Critical", [fact("Critical", name="dc01")], "P1 from Critical severity; dc01 is a Critical asset."),
        ("Medium", [fact("High", name="db")], "P3 from Medium severity; db is a High asset."),
        ("High", [fact("Not set", name="web")], "P2 from High severity; web's criticality isn't set."),
        ("High", [fact(name="web", has_agent=False)], "P2 from High severity; web matches no agent."),
        (
            "High",
            [fact(name="a", has_agent=False), fact(asset_id=2, name="b", has_agent=False)],
            "P2 from High severity; no asset matches an agent.",
        ),
        ("High", [fact(name="web", has_agent=False, pending=True)], "P2 from High severity; web isn't matched to an agent yet."),
        (
            "High",
            [fact(name="a", has_agent=False, pending=True), fact(asset_id=2, name="b", has_agent=False, pending=True)],
            "P2 from High severity; its assets aren't matched to agents yet.",
        ),
        (
            "High",
            [fact("Low", name="kiosk"), fact(asset_id=2, name="ghost", has_agent=False)],
            "P2 from High severity; ghost matches no agent.",
        ),
        ("High", [], "P2 from High severity; the alert has no asset."),
    ],
)
def test_every_priority_says_why(severity, assets, reason):
    assert decide(severity, assets).reason == reason


def test_a_severity_nobody_gave_reads_as_the_deployment_default(monkeypatch):
    monkeypatch.delenv("DEFAULT_ALERT_SEVERITY", raising=False)
    assert decide(None, []).priority == "P2"
    monkeypatch.setenv("DEFAULT_ALERT_SEVERITY", "Low")
    assert (decide(None, []).priority, decide("bogus", [fact("Critical")]).priority) == ("P4", "P3")


def test_the_filter_reads_priorities_as_numbers():
    assert (rule.priority_numbers(["P3", "P1", "P3"]), rule.priority_numbers([]), rule.priority_numbers(None)) == ([1, 3], None, None)


# --- the SQL agrees with the Python -------------------------------------------------------------------

ASSET_SETS = {
    "no asset": [],
    "critical": ["crit-host"],
    "high": ["high-host"],
    "medium": ["med-host"],
    "low": ["low-host"],
    "not set": ["unset-host"],
    "no agent": [("ghost", None, "none")],
    "ambiguous": [("dup-host", None, "ambiguous")],
    "not matched yet": [("crit-host", None, None)],
    "all low": ["low-host", "low-host-2"],
    "low and not set": ["low-host", "unset-host"],
    "low and no agent": ["low-host", ("ghost", None, "none")],
    "low and critical": ["low-host", "crit-host"],
    "moved to another customer": ["moved-host"],
    "agent with no customer": ["nowhere"],
    "deleted agent": [("gone-host", None, "hostname")],
}


@pytest.mark.parametrize("default", [None, "Critical", "Informational"])
def test_the_sql_gives_every_alert_the_priority_its_response_carries(monkeypatch, default):
    if default:
        monkeypatch.setenv("DEFAULT_ALERT_SEVERITY", default)
    else:
        monkeypatch.delenv("DEFAULT_ALERT_SEVERITY", raising=False)

    async def scenario(client, db):
        made = {}
        for severity in (*SEVERITIES, None, "high", " Low ", "bogus"):
            for label, assets in ASSET_SETS.items():
                made[(severity, label)] = await alert_of(db, severity, assets)
        numbers = await sql_numbers(db, list(made.values()))
        outs = await priorities(db, list(made.values()))
        return made, numbers, outs

    made, numbers, outs = run(scenario)
    assert len(made) == 9 * len(ASSET_SETS)
    for key, alert_id in made.items():
        assert outs[alert_id].priority == f"P{numbers[alert_id]}", key
    fallback = rule.starting_number(default or "High")
    by_key = {key: numbers[alert_id] for key, alert_id in made.items()}
    assert by_key[(None, "no asset")] == fallback
    assert by_key[("bogus", "critical")] == max(1, fallback - 1)
    assert (by_key[("high", "low")], by_key[(" Low ", "critical")]) == (3, 3)
    for severity in SEVERITIES:
        start = rule.starting_number(severity)
        assert by_key[(severity, "low and not set")] == by_key[(severity, "low and no agent")] == start
        for label in ("moved to another customer", "agent with no customer", "deleted agent", "not matched yet", "ambiguous"):
            assert by_key[(severity, label)] == start, (severity, label)


def test_an_agent_counts_for_its_customer_s_code_whatever_its_case_and_otherwise_only_exactly():
    """In SQL as in Python (``same_customer``): a code with a trailing space, or none, isn't the agent's
    customer. MySQL's collations would read more codes as equal than SQLite does here:
    ``tests/e2e/alert_priority_mysql_e2e.py`` checks the two agree there too."""

    async def scenario(client, db):
        made = {code: await alert_of(db, "High", ["crit-host"], customer=code) for code in ("ACME", "acme", "ACME ", "")}
        return made, await sql_numbers(db, list(made.values())), await priorities(db, list(made.values()))

    made, numbers, outs = run(scenario)
    expected = {"ACME": 1, "acme": 1, "ACME ": 2, "": 2}
    for code, alert_id in made.items():
        assert (numbers[alert_id], outs[alert_id].priority) == (expected[code], f"P{expected[code]}"), repr(code)


def test_a_change_of_criticality_moves_the_priority_at_once():
    async def scenario(client, db):
        alert_id = await alert_of(db, "High", ["low-host"])
        before = (await priorities(db, [alert_id]))[alert_id]
        answer = await client.put("/agents/024/criticality", json={"criticality": "Critical"}, headers=as_user("ana"))
        after = (await priorities(db, [alert_id]))[alert_id]
        return before, answer.status_code, after, await sql_numbers(db, [alert_id])

    before, status, after, numbers = run(scenario)
    assert (before.priority, before.priority_change, status) == ("P3", "lowered", 200)
    assert (after.priority, after.priority_change, after.asset_criticality, list(numbers.values())) == ("P1", "raised", "Critical", [1])


# --- the match is stored when an asset is created ----------------------------------------------------


def _payload(host):
    return CreatedAlertPayload(
        alert_context_payload={"rule": "x"},
        asset_payload=host,
        timefield_payload="2026-11-01T08:00:00Z",
        alert_title_payload="Test",
        source="wazuh",
        index_name="wazuh-alerts-4.x",
        index_id="doc-1",
    )


def test_ingest_stores_the_asset_s_agent_among_the_alert_s_customer_s_agents():
    async def scenario(client, db):
        acme = await alert_of(db, "High")
        globex = await alert_of(db, "High", customer="GLOBEX")
        async with db.factory() as s:
            await create_asset_context_payload("ACME", _payload("web-01"), acme, s)
            await create_asset_context_payload("GLOBEX", _payload("web-01"), globex, s)  # ingest's lookup finds ACME's agent first
            await create_asset_context_payload("ACME", _payload("crit-host"), acme, s)
            await create_asset_context_payload("ACME", _payload("dup-host"), acme, s)  # ingest found agent 004: its id decides
            await create_asset_context_payload("ACME", _payload("Dup-Host"), acme, s)  # ingest found none; two by name
            await create_asset_context_payload("ACME", _payload("ghost"), acme, s)
        return await assets_of(db, acme), await assets_of(db, globex), (await priorities(db, [acme]))[acme]

    acme, globex, out = run(scenario)
    assert [(a.asset_name, a.agent_row_id, a.agent_match) for a in acme] == [
        ("web-01", 1, "agent_id"),
        ("crit-host", 21, "agent_id"),
        ("dup-host", 4, "agent_id"),
        ("Dup-Host", None, "ambiguous"),
        ("ghost", None, "none"),
    ]
    assert all(a.agent_matched_at is not None for a in acme)
    assert [(a.asset_name, a.agent_row_id, a.agent_match) for a in globex] == [("web-01", 3, "agent_id")]
    assert (out.priority, out.priority_change, out.asset_criticality) == ("P1", "raised", "Critical")


def test_a_lookup_that_fails_leaves_the_asset_for_the_job():
    async def scenario(client, db):
        alert_id = await alert_of(db, "High")

        async def broken(*args, **kwargs):
            raise RuntimeError("lookup failed")

        async with db.factory() as s:
            with patch.object(agent_match, "_candidates", broken):
                await create_asset_context_payload("ACME", _payload("crit-host"), alert_id, s)
        return await assets_of(db, alert_id)

    [asset] = run(scenario)
    assert (asset.asset_name, asset.agent_row_id, asset.agent_match, asset.agent_matched_at) == ("crit-host", None, None, None)


def test_the_create_route_matches_among_the_alert_s_customer_not_the_body_s():
    async def scenario(client, db):
        alert_id = await alert_of(db, "Medium")
        async with db.factory() as s:
            context = AlertContext(source="wazuh", context={})
            s.add(context)
            await s.commit()
        body = {
            "alert_linked": alert_id,
            "asset_name": "web-01",
            "alert_context_id": context.id,
            "agent_id": "001",
            "customer_code": "GLOBEX",
            "index_name": "wazuh-alerts-4.x",
            "index_id": "doc-1",
        }
        answer = await client.post("/incidents/db_operations/alert/asset", json=body, headers=as_user("admin"))
        return answer, await assets_of(db, alert_id)

    answer, [asset] = run(scenario)
    assert answer.status_code == 200
    assert (asset.agent_row_id, asset.agent_match) == (1, "agent_id")  # ACME's web-01, not GLOBEX's


# --- the job --------------------------------------------------------------------------------------


async def rematch(db, **kwargs):
    async with db.factory() as s:
        return await agent_match.rematch_assets(s, **kwargs)


def test_the_job_matches_assets_never_matched_newest_first_in_batches():
    async def scenario(client, db):
        old = await alert_of(db, "High", [("crit-host", None, None)], minutes=1)
        mid = await alert_of(db, "High", [("web-01", None, None)], minutes=2)
        new = await alert_of(db, "High", [("ghost", None, None)], minutes=3)
        first = await rematch(db, new_batch=2, open_batch=0)
        after_first = [await assets_of(db, alert_id) for alert_id in (old, mid, new)]
        second = await rematch(db, new_batch=2, open_batch=0)
        after_second = [await assets_of(db, alert_id) for alert_id in (old, mid, new)]
        return first, after_first, second, after_second, (await priorities(db, [old]))[old]

    first, after_first, second, after_second, out = run(scenario)
    assert (first.checked, first.changed, first.failed) == (2, 2, 0)
    assert [assets[0].agent_match for assets in after_first] == [None, "hostname", "none"]
    assert (second.checked, second.changed) == (1, 1)
    assert [(assets[0].agent_row_id, assets[0].agent_match) for assets in after_second] == [
        (21, "hostname"),
        (1, "hostname"),
        (None, "none"),
    ]
    assert out.priority == "P1"


def test_the_job_follows_agents_that_moved_were_duplicated_deleted_or_enrolled():
    later = T0 + timedelta(hours=1)

    async def scenario(client, db):
        moved = await alert_of(db, "High", ["crit-host"])
        duplicated = await alert_of(db, "High", ["high-host"])
        deleted = await alert_of(db, "High", ["med-host"])
        enrolled = await alert_of(db, "High", [("newbox", None, "none")])
        closed = await alert_of(db, "High", ["low-host"], status="CLOSED")
        async with db.factory() as s:
            agent = await s.get(Agents, ROW["crit-host"])
            agent.customer_code = "GLOBEX"  # what the Wazuh sync does when an agent changes customer
            # A Core delete, as the agent deletion routes leave it to the database: the foreign key sets NULL.
            await s.execute(delete(Agents).where(Agents.id == ROW["med-host"]))
            s.add(_agent(40, "040", "HIGH-HOST", "ACME", None))
            newbox = _agent(41, "041", "newbox", "ACME", None)
            newbox.criticality = "Critical"
            s.add(newbox)
            s.add(_agent(42, "042", "low-host", "GLOBEX", None))  # another customer's: changes nothing
            await s.execute(delete(Agents).where(Agents.id == ROW["low-host"]))
            await s.commit()
        ids = (moved, duplicated, deleted, enrolled, closed)
        before = await priorities(db, ids)
        dangling = (await assets_of(db, deleted))[0].agent_row_id
        result = await rematch(db, now=later)
        after = {alert_id: (await assets_of(db, alert_id))[0] for alert_id in ids}
        return ids, before, dangling, result, after, await priorities(db, ids)

    (moved, duplicated, deleted, enrolled, closed), before, dangling, result, after, outs = run(scenario, foreign_keys=True)
    # Read time already ignores the moved agent and the deleted one (SET NULL).
    assert dangling is None
    assert [before[alert_id].priority for alert_id in (moved, duplicated, deleted, enrolled)] == ["P2", "P2", "P2", "P2"]
    assert (result.checked, result.failed) == (4, 0)
    assert (after[moved].agent_row_id, after[moved].agent_match) == (None, "none")
    assert (after[duplicated].agent_row_id, after[duplicated].agent_match) == (None, "ambiguous")
    assert (after[deleted].agent_row_id, after[deleted].agent_match) == (None, "none")
    assert (after[enrolled].agent_row_id, after[enrolled].agent_match, after[enrolled].agent_matched_at) == (41, "hostname", later)
    assert (outs[enrolled].priority, outs[enrolled].priority_change) == ("P1", "raised")
    # A closed alert's asset is left as it was (here its agent is gone, so it reads as no agent).
    assert (after[closed].agent_match, after[closed].agent_matched_at, outs[closed].priority) == ("hostname", T0, "P2")


def test_an_open_alert_s_asset_is_checked_again_only_once_its_match_is_old():
    async def scenario(client, db):
        alert_id = await alert_of(db, "High", ["crit-host"])
        soon = await rematch(db, now=T0 + agent_match.RECHECK_AFTER - timedelta(seconds=1))
        later = await rematch(db, now=T0 + agent_match.RECHECK_AFTER + timedelta(seconds=1))
        return soon, later, (await assets_of(db, alert_id))[0]

    soon, later, asset = run(scenario)
    assert (soon.checked, later.checked, later.changed) == (0, 1, 0)
    assert (asset.agent_row_id, asset.agent_match, asset.agent_matched_at) == (
        21,
        "hostname",
        T0 + agent_match.RECHECK_AFTER + timedelta(seconds=1),
    )


def test_the_job_never_raises():
    from app.schedulers.services import invoke_alert_asset_matching as job

    async def broken(session):
        raise RuntimeError("database gone")

    with patch.object(job, "rematch_assets", broken):
        asyncio.run(job.invoke_alert_asset_matching())


# --- the list's filter, sort and count ----------------------------------------------------------------


async def list_alerts(client, who="admin", **params):
    answer = await client.get("/incidents/db_operations/alerts/filter", params=params, headers=as_user(who))
    assert answer.status_code == 200, answer.text
    body = answer.json()
    return [alert["id"] for alert in body["alerts"]], body["total_filtered"], body["alerts"]


async def board(db):
    """Eight alerts, by id: their priorities are P1, P1, P2, P4, P4, P4, P1 (GLOBEX), P2."""
    return [
        await alert_of(db, "High", ["crit-host"], minutes=1),  # 1: P1, raised
        await alert_of(db, "Critical", [], minutes=2),  # 2: P1
        await alert_of(db, "High", ["unset-host"], minutes=3),  # 3: P2
        await alert_of(db, "Medium", ["low-host"], minutes=4, status="CLOSED"),  # 4: P4, lowered
        await alert_of(db, "Low", ["high-host"], minutes=5, tags=["other"]),  # 5: P4
        await alert_of(db, "Informational", ["crit-host"], minutes=6),  # 6: P4, raised
        await alert_of(db, "High", ["globex-crit"], customer="GLOBEX", minutes=7),  # 7: P1
        await alert_of(db, None, [], minutes=8, tags=["restricted"]),  # 8: P2 (the default severity)
    ]


def test_the_list_sorts_by_priority_newest_first_within_each(monkeypatch):
    monkeypatch.delenv("DEFAULT_ALERT_SEVERITY", raising=False)

    async def scenario(client, db):
        a = await board(db)
        return (
            a,
            await list_alerts(client, sort_by="priority"),
            await list_alerts(client),
            await list_alerts(client, sort_by="priority", page=2, page_size=3),
            await list_alerts(client, sort_by="priority", order="asc"),
        )

    a, by_priority, by_default, second_page, ignoring_order = run(scenario)
    assert by_priority[0] == [a[6], a[1], a[0], a[7], a[2], a[5], a[4], a[3]] and by_priority[1] == 8
    assert by_default[0] == list(reversed(a))
    assert second_page[0] == [a[7], a[2], a[5]] and second_page[1] == 8
    assert ignoring_order[0] == by_priority[0]
    first = {alert["id"]: alert for alert in by_priority[2]}[a[0]]
    assert (first["priority"], first["priority_change"], first["asset_criticality"], first["priority_reason"]) == (
        "P1",
        "raised",
        "Critical",
        "Raised from P2 (High severity): crit-host is a Critical asset.",
    )
    assert [alert["priority"] for alert in by_default[2]] == ["P2", "P1", "P4", "P4", "P4", "P2", "P1", "P1"]


def test_the_priority_filter_and_its_total_combine_with_the_other_criteria(monkeypatch):
    monkeypatch.delenv("DEFAULT_ALERT_SEVERITY", raising=False)

    async def scenario(client, db):
        a = await board(db)
        return (
            a,
            await list_alerts(client, priority="P4"),
            await list_alerts(client, priority=["P1", "P2"], customer_codes="ACME"),
            await list_alerts(client, priority="P4", status=["OPEN", "IN_PROGRESS"]),
            await list_alerts(client, asset_name="crit-host", sort_by="priority"),
            await list_alerts(client, priority="P1", asset_name="crit-host", tags="other"),
            await list_alerts(client, priority="P3"),
        )

    a, p4, p1_p2_acme, p4_open, crit_host, nothing, p3 = run(scenario)
    assert p4[:2] == ([a[5], a[4], a[3]], 3)
    assert p1_p2_acme[:2] == ([a[7], a[2], a[1], a[0]], 4)
    assert p4_open[:2] == ([a[5], a[4]], 2)
    assert crit_host[:2] == ([a[0], a[5]], 2)
    assert nothing[:2] == ([], 0)
    assert p3[:2] == ([], 0)


def test_other_customers_alerts_stay_out_of_the_filter_the_sort_and_the_count(monkeypatch):
    monkeypatch.delenv("DEFAULT_ALERT_SEVERITY", raising=False)

    async def scenario(client, db):
        a = await board(db)
        return (
            a,
            await list_alerts(client, who="gina", priority="P1"),
            await list_alerts(client, who="gina", sort_by="priority"),
            await list_alerts(client, who="ana", priority="P1", customer_codes="GLOBEX"),
            await list_alerts(client, who="nobody", sort_by="priority"),
        )

    a, gina_p1, gina_sorted, ana_globex, nobody = run(scenario)
    assert gina_p1[:2] == ([a[6]], 1)
    assert gina_sorted[:2] == ([a[6]], 1)
    assert ana_globex[:2] == ([], 0)
    assert nobody[:2] == ([], 0)


def test_a_tag_restricted_analyst_s_filter_and_count_hold_only_what_they_may_see(monkeypatch):
    monkeypatch.delenv("DEFAULT_ALERT_SEVERITY", raising=False)

    async def scenario(client, db):
        a = await board(db)
        async with db.factory() as s:
            restricted = (await s.execute(select(AlertTag).where(AlertTag.tag == "restricted"))).scalars().one()
            s.add(TagAccessSettings(id=1, enabled=True, untagged_alert_behavior="admin_only"))
            s.add(UserTagAccess(user_id=USERS["ana"].id, tag_id=restricted.id))
            await s.commit()
        return (
            a,
            await list_alerts(client, who="ana", priority=["P1", "P2"], sort_by="priority"),
            await list_alerts(client, who="ana", sort_by="priority"),
            await list_alerts(client, who="ana", priority="P4"),
        )

    a, p1_p2, everything, p4 = run(scenario)
    assert p1_p2[:2] == ([a[7]], 1)
    assert everything[:2] == ([a[7]], 1)
    assert p4[:2] == ([], 0)


def test_an_unknown_priority_or_sort_is_refused():
    async def scenario(client, db):
        return [
            (await client.get("/incidents/db_operations/alerts/filter", params=params, headers=as_user("admin"))).status_code
            for params in ({"priority": "P0"}, {"priority": "high"}, {"sort_by": "severity"})
        ]

    assert run(scenario) == [422, 422, 422]


# --- single alerts, cases and the asset card ---------------------------------------------------------


def test_an_alert_and_a_case_carry_the_priority():
    async def scenario(client, db):
        alert_id = await alert_of(db, "Medium", ["low-host"])
        async with db.factory() as s:
            case = await add_case(s)
            s.add(CaseAlertLink(case_id=case.id, alert_id=alert_id))
            await s.commit()
        one = await client.get(f"/incidents/db_operations/alert/{alert_id}", headers=as_user("ana"))
        case_answer = await client.get(f"/incidents/db_operations/case/{case.id}", headers=as_user("ana"))
        return one.json(), case_answer.json()

    one, case = run(scenario)
    [alert] = one["alerts"]
    assert (alert["priority"], alert["priority_change"], alert["asset_criticality"]) == ("P4", "lowered", "Low")
    [case_alert] = case["cases"][0]["alerts"]
    assert (case_alert["priority"], case_alert["priority_reason"]) == ("P4", "Lowered from P3 (Medium severity): low-host is a Low asset.")


def test_every_function_that_answers_with_alerts_or_cases_attaches_the_priority():
    """``AlertOut`` and ``CaseOut`` are built only in ``db_operations``; each function that builds them
    must fill in the priority before it answers, or that list shows alerts without one."""
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "app" / "incidents" / "services" / "db_operations.py").read_text()
    helpers = {"build_alert_out", "_case_to_out"}  # build one; their callers attach
    builders = ("build_alert_out(", "AlertOut(", "_case_to_out(", "CaseOut(")
    missing, checked = [], 0
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or node.name in helpers:
            continue
        body = ast.get_source_segment(source, node)
        if any(builder in body for builder in builders):
            checked += 1
            if "attach_priority(" not in body and "attach_case_priority(" not in body:
                missing.append(node.name)
    assert checked >= 19 and missing == [], missing


def test_the_asset_card_marks_the_asset_that_decided_and_one_not_matched_yet():
    async def scenario(client, db):
        decided = await alert_of(db, "High", ["unset-host", "crit-host", ("low-host", None, None)])
        waiting = await alert_of(db, "High", [("crit-host", None, None)])
        all_low = await alert_of(db, "High", ["low-host", "low-host-2"])
        high = await alert_of(db, "High", ["med-host", "high-host", "unset-host"])
        cards = []
        for alert_id in (decided, waiting, all_low, high):
            answer = await client.get(f"/incidents/db_operations/alert/{alert_id}/asset-context", headers=as_user("ana"))
            assert answer.status_code == 200
            cards.append(answer.json()["assets"])
        return cards, await priorities(db, [decided, waiting]), (decided, waiting)

    (decided_card, waiting_card, all_low_card, high_card), outs, (decided, waiting) = run(scenario)
    # Lowered: it takes every asset being Low, so every one is marked. Otherwise the highest level.
    assert [(a["asset_name"], a["decides_priority"]) for a in all_low_card] == [("low-host", True), ("low-host-2", True)]
    assert [(a["asset_name"], a["decides_priority"]) for a in high_card] == [
        ("med-host", False),
        ("high-host", True),
        ("unset-host", False),
    ]
    assert [(a["asset_name"], a["criticality"], a["decides_priority"], a["match_pending"]) for a in decided_card] == [
        ("unset-host", None, False, False),
        ("crit-host", "Critical", True, False),
        ("low-host", "Low", False, True),  # looked up now, not counted yet
    ]
    assert outs[decided].priority == "P1"
    # The lookup finds a Critical agent, but until the job stores it the priority stays the severity's.
    [entry] = waiting_card
    assert (entry["criticality"], entry["match"], entry["match_pending"], entry["decides_priority"]) == (
        "Critical",
        "hostname",
        True,
        False,
    )
    assert (outs[waiting].priority, outs[waiting].priority_reason) == (
        "P2",
        "P2 from High severity; crit-host isn't matched to an agent yet.",
    )


def test_the_card_shows_no_agent_for_one_that_moved_away():
    async def scenario(client, db):
        alert_id = await alert_of(db, "High", ["moved-host"])
        answer = await client.get(f"/incidents/db_operations/alert/{alert_id}/asset-context", headers=as_user("ana"))
        return answer.json()["assets"]

    [entry] = run(scenario)
    assert (entry["match"], entry["agent_id"], entry["criticality"], entry["decides_priority"]) == ("none", None, None, False)
