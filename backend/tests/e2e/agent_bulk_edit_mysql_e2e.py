"""E2E for editing many agents at once, and importing an asset list (#1430), on real MySQL 8.0 and 8.4.
NOT collected by pytest: run by hand. It needs Docker, starts its own throwaway servers on
127.0.0.1:13320 and removes them after (the helpers of ``agent_id_keys_mysql_e2e.py``).

    cd backend && PYTHONPATH=$PWD ../.venv/bin/python tests/e2e/agent_bulk_edit_mysql_e2e.py

About 5 minutes (``mysql:8.0.46-debian`` has no arm64 build, so on Apple silicon it runs emulated).
``E2E_SERVERS=8.4`` runs one server.

What it proves, with CoPilot's own code and 25,000 agents of 10 customers:
- an edit of 2,000 agents takes as many statements as one of 10; how long it takes, and how long it
  keeps the backend's event loop busy;
- until it commits, it holds up nobody who works on another agent, even one right beside its own: not a
  criticality, a first context, a tag or a new agent;
- of two edits of the same agents at once, the second sees what the first wrote and is refused; edits
  that overlap in any order never deadlock;
- a context saved on one of its agents' pages while it runs undoes nothing: that save is refused (a 409,
  or for the agent's first context a deadlock MySQL ends in the edit's favour);
- an agent another transaction holds (as a Talon response action does) stops the edit after 5 seconds,
  with nothing written, and the pooled connection keeps the server's own lock wait;
- a tag MySQL reads as one the agent already has is not added, and one only MySQL knows to be the same
  refuses the whole edit;
- an imported asset list of 2,000 agents takes as many statements as one of 10;
- an agent a Talon action holds stops an import only if the list changes it; and of an import and an
  edit of the same agents at once, the second is refused.
"""

import asyncio
import codecs
import csv
import io
import sys
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import patch

from tests.e2e import agent_id_keys_mysql_e2e as mysql

check, query, fill_table = mysql.check, mysql.query, mysql.bulk

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import event  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

from app.agents.asset_context.schema.asset_context import AssetContextBody  # noqa: E402
from app.agents.asset_context.schema.bulk import BulkEditBody  # noqa: E402
from app.agents.asset_context.schema.bulk import BulkPreviewBody  # noqa: E402
from app.agents.asset_context.services import asset_context as single  # noqa: E402
from app.agents.asset_context.services import asset_import  # noqa: E402
from app.agents.asset_context.services import bulk  # noqa: E402
from app.audit.services import audit as audit_service  # noqa: E402
from app.connectors.talon.services.talon_action_execution import (  # noqa: E402
    host_lock_queries,
)

CUSTOMERS = [f"E2E_{n}" for n in range(10)]
PER_CUSTOMER = 2500
ADMIN = SimpleNamespace(id=1, username="e2e-admin", role_id=1)


def name(customer, n):
    return {"agent_id": f"{n:05d}", "customer_code": customer, "hostname": f"{customer}-ws-{n:05d}"}


def seed():
    """Every second agent has a context and three tags."""
    fill_table("customers", [{"customer_code": code, "customer_name": code} for code in CUSTOMERS])
    agents = [{**name(code, n), "os": "Microsoft Windows 11 Pro", "criticality": None} for code in CUSTOMERS for n in range(PER_CUSTOMER)]
    fill_table("agents", agents)
    described = query("SELECT id, customer_code FROM agents WHERE id % 2 = 0")
    fill_table("agent_asset_context", [{"agent_row_id": i, "customer_code": c, "role": "Old", "services": '["RDP"]'} for i, c in described])
    tags = [{"agent_row_id": i, "customer_code": c, "tag_key": key, "tag_value": ""} for i, c in described for key in ("a", "b", "c")]
    fill_table("agent_asset_tag", tags)


class Server:
    """CoPilot's services on the server, each call in a session of its own, as a request has."""

    def __init__(self):
        self.engine = create_async_engine(mysql.SQLALCHEMY_DATABASE_URI, pool_size=10, pool_pre_ping=True)
        self.sessions = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)
        self.statements = []
        event.listen(self.engine.sync_engine, "before_cursor_execute", lambda *args: self.statements.append(args[2]))

    async def review(self, agents, changes):
        async with self.sessions() as session:
            return await bulk.preview(BulkPreviewBody(agents=agents, changes=changes), ADMIN, session)

    async def apply(self, agents, changes, review):
        """How many agents it changed, or the text it was refused with."""
        async with self.sessions() as session:
            try:
                body = BulkEditBody(agents=agents, changes=changes, review=review)
                return (await bulk.apply(body, ADMIN, session)).updated
            except HTTPException as e:
                return e.detail

    async def import_review(self, customer, data):
        async with self.sessions() as session:
            return await asset_import.preview(customer, data, False, session)

    async def import_apply(self, customer, data, review):
        """How many agents the import changed, or the text it was refused with."""
        async with self.sessions() as session:
            try:
                return (await asset_import.apply(customer, data, False, review, ADMIN, session)).updated
            except HTTPException as e:
                return e.detail

    async def save(self, agent, version, **fields):
        """A single save on the agent's page: its new version, or what it was refused with."""
        async with self.sessions() as session:
            try:
                body = AssetContextBody(expected_version=version, **fields)
                with patch.object(single, "visible_agent", _visible(agent)):
                    return (await single.save_context(agent["agent_id"], body, ADMIN, session)).version
            except HTTPException as e:
                return e.detail
            except OperationalError as e:
                return e.orig.args[0]


def _visible(agent):
    """``save_context`` takes an agent id only; here ten customers share each."""
    find = single.visible_agent
    return lambda agent_id, user, session: find(agent_id, user, session, customer_code=agent["customer_code"])


@asynccontextmanager
async def paused(step):
    """Hold the next edit right before ``step``. Gives (reached, go on), two events."""
    reached, go_on = asyncio.Event(), asyncio.Event()
    original = getattr(bulk, step)

    async def wait(*args, **kwargs):
        if not reached.is_set():
            reached.set()
            await go_on.wait()
        return await original(*args, **kwargs)

    with patch.object(bulk, step, wait):
        try:
            yield reached, go_on
        finally:
            go_on.set()


async def longest_block(stop):
    """The longest the event loop kept a 5 ms timer waiting, in milliseconds."""
    worst = 0.0
    while not stop.is_set():
        begun = time.perf_counter()
        await asyncio.sleep(0.005)
        worst = max(worst, time.perf_counter() - begun - 0.005)
    return round(worst * 1000)


async def size(server):
    counts = []
    for customer, number, level in ((CUSTOMERS[0], 10, "Low"), (CUSTOMERS[0], 2000, "High")):
        agents = [name(customer, n) for n in range(number)]
        tags = {"add": [{"key": "site", "value": f"denver-{number}"}], "remove": [{"key": "a"}]}
        changes = {"criticality": level, "role": f"Workstation {number}", "services": {"add": [f"svc {number}"]}, "tags": tags}
        stop = asyncio.Event()
        ticker = asyncio.create_task(longest_block(stop))
        begun = time.perf_counter()
        review = await server.review(agents, changes)
        reviewed = time.perf_counter()
        server.statements.clear()
        updated = await server.apply(agents, changes, review.review)
        applied = time.perf_counter()
        counts.append(len(server.statements))
        stop.set()
        check(
            f"{number} agents: every kind of change at once",
            updated == number,
            f"review {reviewed - begun:.2f} s, edit {applied - reviewed:.2f} s, loop busy at most {await ticker} ms, {counts[-1]} statements",
        )
    check("2,000 agents take as many statements as 10", counts[0] == counts[1], str(counts))
    rows = query("SELECT COUNT(*), SUM(criticality='High') FROM agents WHERE customer_code=%s AND critical_asset=0", (CUSTOMERS[0],))
    contexts = query("SELECT COUNT(*) FROM agent_asset_context WHERE role='Workstation 2000' AND customer_code=%s", (CUSTOMERS[0],))
    check("...and all of it is stored", (rows[0][1], contexts[0][0]) == (2000, 2000), f"{rows} {contexts}")
    audited = query(
        "SELECT action, COUNT(*), COUNT(DISTINCT details) FROM audit_log WHERE new_value->>'$.via'='bulk' GROUP BY action ORDER BY 1",
    )
    check("...with its audit rows", len(audited) == 4, str(audited))


def elsewhere(sql, args=None):
    """None if ``sql`` gets through within a second on another connection, else the MySQL error."""
    with mysql.pymysql.connect(**mysql.APP, connect_timeout=10, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("SET SESSION innodb_lock_wait_timeout = 1")
        try:
            cur.execute(sql, args)
            return None
        except mysql.pymysql.MySQLError as e:
            return e.args[0]


async def others_go_on(server):
    """Odd numbers are edited, all without a context yet; the even ones beside them aren't."""
    customer = CUSTOMERS[1]
    first = query("SELECT id, agent_id FROM agents WHERE customer_code=%s ORDER BY id LIMIT 2", (customer,))
    bare = next(int(agent_id) for row_id, agent_id in first if row_id % 2)  # the first agent without a context
    query("DELETE FROM agent_asset_context WHERE customer_code=%s", (customer,))
    edited, beside = [[name(customer, n) for n in range(start, 400, 2)] for start in (bare, bare + 1)]
    ids = {hostname: row_id for row_id, hostname in query("SELECT id, hostname FROM agents WHERE customer_code=%s", (customer,))}
    changes = {"criticality": "Low", "role": "Workstation", "tags": {"add": [{"key": "PCI"}]}}
    review = await server.review(edited, changes)
    context = "INSERT INTO agent_asset_context (agent_row_id, customer_code, services, version, created_at, updated_at) VALUES (%s, %s, '[]', 1, NOW(), NOW())"
    tag = "INSERT INTO agent_asset_tag (agent_row_id, customer_code, tag_key, tag_value, created_at) VALUES (%s, %s, 'x', '', NOW())"
    columns = [
        row[0] for row in query("SELECT column_name FROM information_schema.columns WHERE table_schema='copilot' AND table_name='agents'")
    ]
    kept = [column for column in columns if column not in ("id", "agent_id", "hostname")]
    new = (
        f"INSERT INTO agents (agent_id, hostname, {', '.join(kept)}) SELECT 'new', 'new-host', {', '.join(kept)} FROM agents WHERE id = %s"
    )
    async with paused("add_audit_events") as (reached, go_on):  # everything written, nothing committed
        edit = asyncio.create_task(server.apply(edited, changes, review.review))
        await reached.wait()
        neighbour = ids[beside[50]["hostname"]]
        blocked = {
            what: await asyncio.to_thread(elsewhere, sql, args)
            for what, sql, args in (
                ("criticality", "UPDATE agents SET criticality='High' WHERE id=%s", (neighbour,)),
                ("first context", context, (neighbour, customer)),
                ("tag", tag, (neighbour, customer)),
                ("new agent", new, (neighbour,)),
            )
        }
        check("an open edit holds up nobody who works on the agent beside its own", not any(blocked.values()), str(blocked))
        saved = await server.save(beside[60], 0, role="Kiosk")
        check("...a first context saved on an agent's page included", saved == 1, str(saved))
        held = await asyncio.to_thread(elsewhere, "UPDATE agents SET criticality='High' WHERE id=%s", (ids[edited[50]["hostname"]],))
        check("...while its own agents are locked", held == 1205, str(held))
        go_on.set()
        check("...and then it commits", await edit == len(edited), str(edit.result()))


async def two_at_once(server):
    agents = [name(CUSTOMERS[2], n) for n in range(300)]
    first, second = {"criticality": "Critical", "owner": "First"}, {"criticality": "Low", "owner": "Second"}
    reviews = [(await server.review(agents, changes)).review for changes in (first, second)]
    async with paused("add_audit_events") as (reached, go_on):
        one = asyncio.create_task(server.apply(agents, first, reviews[0]))
        await reached.wait()
        two = asyncio.create_task(server.apply(agents, second, reviews[1]))
        await asyncio.sleep(1)
        waited = not two.done()
        go_on.set()
        outcome = (await one, await two)
    stored = query(
        "SELECT DISTINCT a.criticality, a.critical_asset, c.owner FROM agents a JOIN agent_asset_context c ON c.agent_row_id=a.id WHERE a.customer_code=%s AND a.agent_id < '00300'",
        (CUSTOMERS[2],),
    )
    check(
        "the second of two edits waits, sees the first one's values and is refused",
        waited and outcome == (300, bulk.CHANGED),
        str(outcome),
    )
    check("...and the first one's stay", stored == (("Critical", 1, "First"),), str(stored))

    outcomes = []
    for n in range(15):
        ranges = (range(0, 200), range(299, 99, -1), range(50, 250))
        edits = [
            ([agents[i] for i in which], {"business_unit": f"{n}-{who}", "tags": {"add": [{"key": f"{n}-{who}"}]}})
            for who, which in enumerate(ranges)
        ]
        reviewed = [(which, changes, (await server.review(which, changes)).review) for which, changes in edits]
        outcomes += await asyncio.gather(*(server.apply(*edit) for edit in reviewed))
    refused = [outcome for outcome in outcomes if outcome != 200]
    check(
        "45 overlapping edits, 3 at a time, in any order: no deadlock",
        set(refused) <= {bulk.CHANGED},
        f"{len(refused)} refused, {set(refused)}",
    )
    tags = query("SELECT COUNT(*) FROM agent_asset_tag WHERE customer_code=%s AND tag_key REGEXP '^[0-9]+-[0-2]$'", (CUSTOMERS[2],))[0][0]
    check("...and each one wrote all of its agents or none", tags == 200 * (len(outcomes) - len(refused)), str(tags))


async def a_save_meanwhile(server):
    """Someone saves one of the agents' contexts on its own page while the edit runs."""
    customer = CUSTOMERS[3]
    described, bare = [
        [name(customer, int(a)) for (a,) in query(sql, (customer,))]
        for sql in (
            "SELECT agent_id FROM agents WHERE customer_code=%s AND id %% 2 = 0 ORDER BY id LIMIT 100",
            "SELECT agent_id FROM agents WHERE customer_code=%s AND id %% 2 = 1 ORDER BY id LIMIT 100",
        )
    ]
    changes = {"role": "Workstation"}
    for what, agents, version in (("an existing context", described, 1), ("a first context", bare, 0)):
        review = (await server.review(agents, changes)).review
        async with paused("write_plans") as (reached, go_on):  # the agents locked, nothing written
            edit = asyncio.create_task(server.apply(agents, changes, review))
            await reached.wait()
            save = asyncio.create_task(server.save(agents[50], version, role="Kiosk"))
            await asyncio.sleep(1)
            go_on.set()
            outcome = (await edit, await save)
        roles = dict(
            query(
                "SELECT role, COUNT(*) FROM agent_asset_context c JOIN agents a ON a.id=c.agent_row_id WHERE a.customer_code=%s AND a.agent_id IN %s GROUP BY role",
                (customer, [agent["agent_id"] for agent in agents]),
            ),
        )
        check(
            f"{what} saved during the edit undoes nothing",
            roles == {"Workstation": 100},
            f"edit {outcome[0]}, save {outcome[1]}, {roles}",
        )


async def a_busy_agent(server):
    agents = [name(CUSTOMERS[4], n) for n in range(50)]
    changes = {"criticality": "High", "role": "Workstation"}
    review = (await server.review(agents, changes)).review
    audited = query("SELECT COUNT(*) FROM audit_log")[0][0]
    async with server.sessions() as talon:
        for lock in host_lock_queries(agents[20]["hostname"], "C.0123456789abcdef"):
            await talon.execute(lock)
        begun = time.perf_counter()
        refused = await server.apply(agents, changes, review)
        waited = time.perf_counter() - begun
    check(
        "an agent a Talon action holds stops the edit after 5 seconds",
        refused == bulk.BUSY and 4.5 < waited < 8,
        f"{waited:.1f} s: {refused}",
    )
    left = query("SELECT COUNT(*) FROM agents WHERE customer_code=%s AND criticality IS NOT NULL", (CUSTOMERS[4],))[0][0]
    check("...with nothing written", (left, query("SELECT COUNT(*) FROM audit_log")[0][0]) == (0, audited), str(left))
    waits = set()
    async with server.sessions() as a, server.sessions() as b, server.sessions() as c:
        for session in (a, b, c):
            waits.add((await session.execute(text("SELECT @@SESSION.innodb_lock_wait_timeout"))).scalar())
    check("...and no pooled connection keeps the short wait", waits == {50}, str(waits))
    check("...and it works once the agent is free", await server.apply(agents, changes, review) == 50)


async def spellings(server):
    agents = [name(CUSTOMERS[5], n) for n in range(3)]
    add = {"tags": {"add": [{"key": "site", "value": "Zurich"}, {"key": "city", "value": "Lodz"}]}}
    await server.apply(agents[:1], add, (await server.review(agents[:1], add)).review)
    zuerich = {"tags": {"add": [{"key": "Site", "value": "Zürich"}]}}
    review = await server.review(agents, zuerich)
    updated = await server.apply(agents, zuerich, review.review)
    check("site=Zürich is not added to an agent with site=Zurich", (review.changing, updated) == (2, 2), str((review.changing, updated)))
    lodz = {"criticality": "High", "tags": {"add": [{"key": "city", "value": "Łódź"}]}}
    refused = await server.apply(agents, lodz, (await server.review(agents, lodz)).review)
    levels = query("SELECT COUNT(*) FROM agents WHERE customer_code=%s AND criticality IS NOT NULL", (CUSTOMERS[5],))[0][0]
    check(
        "a tag only MySQL reads as the same refuses the whole edit",
        (refused, levels) == (bulk.TAG_CLASH, 0),
        f"{refused}; {levels} changed",
    )


def asset_list(*rows, header=("hostname", "agent_id", "criticality", "owner", "tags")) -> bytes:
    """An asset list as Excel's "CSV UTF-8" writes it."""
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n").writerows([header, *rows])
    return codecs.BOM_UTF8 + out.getvalue().encode()


async def an_import_at_scale(server):
    customer = CUSTOMERS[6]
    counts = []
    for number, level in ((10, "Low"), (2000, "High")):
        data = asset_list(
            *(
                [agent["hostname"], "", level, f"Owner {number}", f"site=denver-{number}"]
                for agent in map(lambda n: name(customer, n), range(number))
            ),
        )
        stop = asyncio.Event()
        ticker = asyncio.create_task(longest_block(stop))
        begun = time.perf_counter()
        review = await server.import_review(customer, data)
        reviewed = time.perf_counter()
        server.statements.clear()
        updated = await server.import_apply(customer, data, review.review)
        applied = time.perf_counter()
        counts.append(len(server.statements))
        stop.set()
        check(
            f"an asset list of {number} agents",
            updated == number == review.changing,
            f"review {reviewed - begun:.2f} s, import {applied - reviewed:.2f} s, loop busy at most {await ticker} ms, {counts[-1]} statements",
        )
    check("2,000 rows take as many statements as 10", counts[0] == counts[1], str(counts))
    stored = query(
        "SELECT COUNT(*) FROM agents a JOIN agent_asset_context c ON c.agent_row_id=a.id WHERE a.customer_code=%s AND a.criticality='High' AND c.owner='Owner 2000'",
        (customer,),
    )[0][0]
    audited = query("SELECT COUNT(DISTINCT entity_id) FROM audit_log WHERE new_value->>'$.via'='import' AND customer_code=%s", (customer,))[
        0
    ][0]
    check("...all of it stored, with its audit rows", (stored, audited) == (2000, 2000), f"{stored} stored, {audited} audited")


async def an_import_and_a_busy_agent(server):
    """A Talon action holds one agent of the list: first one the list leaves as it is, then one it changes."""
    customer = CUSTOMERS[7]
    agents = [name(customer, n) for n in range(50)]
    last_ten = asset_list(*([agent["hostname"], "", "High", "", ""] for agent in agents[40:]))
    await server.import_apply(customer, last_ten, (await server.import_review(customer, last_ten)).review)
    data = asset_list(*([agent["hostname"], "", "High", "", ""] for agent in agents))  # the last 10 are High already
    for held in (agents[45], agents[20]):
        review = (await server.import_review(customer, data)).review
        async with server.sessions() as talon:
            for lock in host_lock_queries(held["hostname"], "C.0123456789abcdef"):
                await talon.execute(lock)
            begun = time.perf_counter()
            outcome = await server.import_apply(customer, data, review)
            waited = time.perf_counter() - begun
        levels = query("SELECT COUNT(*) FROM agents WHERE customer_code=%s AND criticality IS NOT NULL", (customer,))[0][0]
        if held is agents[45]:
            check(
                "an agent a Talon action holds doesn't stop an import that leaves it as it is",
                (outcome, levels) == (40, 50) and waited < 2,
                f"{waited:.1f} s: {outcome}; {levels} with a level",
            )
            query("UPDATE agents SET criticality=NULL, critical_asset=0 WHERE customer_code=%s AND agent_id < '00040'", (customer,))
        else:
            check(
                "...one it changes stops it after 5 seconds, with nothing written",
                outcome == bulk.BUSY and 4.5 < waited < 8 and levels == 10,
                f"{waited:.1f} s: {outcome}; {levels} with a level",
            )


async def an_import_and_an_edit_at_once(server):
    customer = CUSTOMERS[8]
    agents = [name(customer, n) for n in range(300)]
    data = asset_list(*([agent["hostname"], "", "Critical", "Imported", ""] for agent in agents))
    imported = (await server.import_review(customer, data)).review
    changes = {"criticality": "Low", "owner": "Edited"}
    edited = (await server.review(agents, changes)).review
    async with paused("add_audit_events") as (reached, go_on):  # the import written, not committed
        one = asyncio.create_task(server.import_apply(customer, data, imported))
        await reached.wait()
        two = asyncio.create_task(server.apply(agents, changes, edited))
        await asyncio.sleep(1)
        waited = not two.done()
        go_on.set()
        outcome = (await one, await two)
    stored = query(
        "SELECT DISTINCT a.criticality, c.owner FROM agents a JOIN agent_asset_context c ON c.agent_row_id=a.id WHERE a.customer_code=%s AND a.agent_id < '00300'",
        (customer,),
    )
    check(
        "an edit of the agents an import is writing waits, and is refused",
        waited and outcome == (300, bulk.CHANGED) and stored == (("Critical", "Imported"),),
        f"{outcome}; {stored}",
    )


async def scenarios():
    server = Server()

    async def no_audit(entries):  # the single routes' rows: they'd go to the engine .env names
        return None

    try:
        with patch.object(audit_service, "_persist", no_audit):
            scenarios = (size, others_go_on, two_at_once, a_save_meanwhile, a_busy_agent, spellings)
            for scenario in (*scenarios, an_import_at_scale, an_import_and_a_busy_agent, an_import_and_an_edit_at_once):
                await scenario(server)
    finally:
        await server.engine.dispose()


def main():
    for image, platform in mysql.SERVERS:
        print(f"\n{image}")
        try:
            mysql.start(image, platform)
            mysql.alembic("upgrade", "head")
            seed()
            asyncio.run(scenarios())
        finally:
            mysql.stop()
    failed = [label for label, passed in mysql.results if not passed]
    print(f"\n{len(mysql.results) - len(failed)} passed, {len(failed)} failed")
    sys.exit(1 if failed or not mysql.results else 0)


if __name__ == "__main__":
    main()
