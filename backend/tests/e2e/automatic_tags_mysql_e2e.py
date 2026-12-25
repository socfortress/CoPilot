"""E2E for the automatic tags (#1434) on real MySQL 8.0 and 8.4: migration b1434a0c1d2e and the job.
NOT collected by pytest: run by hand. It needs Docker, starts its own throwaway servers on
127.0.0.1:13320 and removes them after (the helpers of ``agent_id_keys_mysql_e2e.py``).

    cd backend && PYTHONPATH=$PWD ../.venv/bin/python tests/e2e/automatic_tags_mysql_e2e.py

About 10 minutes (``mysql:8.0.46-debian`` has no arm64 build, so on Apple silicon it runs emulated).
``E2E_SERVERS=8.4`` runs one server.

What it proves, with CoPilot's own code:
- a start (``apply_migrations``) on a database one release behind adds the two tables and touches no
  other; a second start changes nothing; the models and the database agree; the downgrade takes both
  away, and a new database gets them;
- 25,000 agents of 10 customers: how long a run takes, the statements it needs, and how long it keeps the
  backend's event loop busy;
- two runs at once store each tag once, and the next run finishes what either left;
- an agent another transaction holds (as a Talon response action does) delays its chunk by 5 seconds and
  leaves it for the next run; every other agent is done, and no pooled connection keeps the short wait;
- editing many agents (#1430) during a run: the edit goes through, and so does the run;
- the lists and the tag filter answer quickly for all of them, also just after so many tags were added,
  when MySQL's statistics still say there are none;
- a deleted agent takes its tags and check along, a deleted customer its tags.
"""

import asyncio
import sys
import time
from datetime import datetime
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from tests.e2e import agent_id_keys_mysql_e2e as mysql

check, query, fill_table = mysql.check, mysql.query, mysql.bulk

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy import event  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

from alembic.autogenerate import compare_metadata  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402
from app.agents.asset_context.schema.bulk import BulkEditBody  # noqa: E402
from app.agents.asset_context.schema.bulk import BulkPreviewBody  # noqa: E402
from app.agents.asset_context.services import asset_context  # noqa: E402
from app.agents.asset_context.services import automatic_tags  # noqa: E402
from app.agents.asset_context.services import bulk  # noqa: E402
from app.agents.asset_context.utils.software import Inventory  # noqa: E402
from app.connectors.talon.services.talon_action_execution import (  # noqa: E402
    host_lock_queries,
)
from app.db.db_setup import apply_migrations  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402

PREVIOUS = "539e6a04250b"
NEW_TABLES = {"agent_automatic_tag", "agent_inventory_check"}
CUSTOMERS = [f"E2E_{n}" for n in range(10)]
PER_CUSTOMER = 2500
AGENTS = len(CUSTOMERS) * PER_CUSTOMER
ADMIN = SimpleNamespace(id=1, username="e2e-admin", role_id=1)
NOW = datetime(2026, 12, 8, 10, 0)


def tables():
    """{table: its InnoDB id}. A table that is copied gets a new one."""
    return dict(query("SELECT NAME, TABLE_ID FROM information_schema.INNODB_TABLES WHERE NAME LIKE 'copilot/%%'", (), who=mysql.ROOT))


def new_tables(names=NEW_TABLES):
    return {name.removeprefix("copilot/") for name in tables()} & names


def model_differences(names=NEW_TABLES):
    """Alembic's comparison of these models with the database."""

    def ours(obj, name, type_, reflected, compare_to):
        return type_ != "table" or name in names

    engine = create_engine(mysql.URL)
    try:
        with engine.connect() as conn:
            return compare_metadata(MigrationContext.configure(conn, opts={"include_object": ours}), SQLModel.metadata)
    finally:
        engine.dispose()


def seed():
    fill_table("customers", [{"customer_code": code, "customer_name": code} for code in CUSTOMERS])
    agents = [
        {"agent_id": f"{n:05}", "hostname": f"{code}-{n:05}", "customer_code": code, "os": "Windows", "wazuh_last_seen": NOW}
        for code in CUSTOMERS
        for n in range(PER_CUSTOMER)
    ]
    fill_table("agents", agents)


def fleet(server="W3SVC"):
    """Every third agent is a web server, every fourth a database server; every fifth sends no services."""
    found = {}
    for code in CUSTOMERS:
        for n in range(PER_CUSTOMER):
            services = [] if n % 5 == 4 else ["RpcSs"] + [server] * (n % 3 == 0) + ["MSSQLSERVER"] * (n % 4 == 0)
            listeners = [("sqlservr.exe", "0.0.0.0", 1433), ("sqlservr.exe", "::", 1433)] * (n % 4 == 0)
            found[(f"{n:05}", f"{code}-{n:05}")] = Inventory("windows", ["wazuh"], services, listeners, has_ports=True, has_addresses=True)
    return found


def stored():
    """How many tags and checks there are, and how many tags are stored twice."""
    (tags,), (twice,) = query(
        "SELECT COUNT(*) FROM agent_automatic_tag UNION ALL SELECT COUNT(*) - COUNT(DISTINCT agent_row_id, tag_key, tag_value) FROM agent_automatic_tag",
    )
    return tags, query("SELECT COUNT(*) FROM agent_inventory_check")[0][0], twice


class Server:
    patience = 1  # an emulated server gets a multiple of every ``within``

    def __init__(self):
        self.engine = create_async_engine(mysql.SQLALCHEMY_DATABASE_URI, pool_size=10, pool_pre_ping=True)
        self.sessions = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)
        self.statements = 0
        event.listen(self.engine.sync_engine, "before_cursor_execute", self.count)

    def count(self, *_args):
        self.statements += 1

    async def run(self, inventory, now=NOW):
        async def read():
            return inventory

        with patch.object(automatic_tags, "read_inventory", read):
            async with self.sessions() as session:
                return await automatic_tags.refresh(session, now)

    async def measured(self, label, work, passed, within=60):
        """Run ``work()`` and check its answer and that it took at most ``within`` seconds; say how long it
        took and how long the event loop was busy."""
        stop, self.statements = asyncio.Event(), 0

        async def longest_block():
            worst = 0.0
            while not stop.is_set():
                begun = time.perf_counter()
                await asyncio.sleep(0.005)
                worst = max(worst, time.perf_counter() - begun - 0.005)
            return round(worst * 1000)

        ticker, begun = asyncio.create_task(longest_block()), time.perf_counter()
        answer = await work()
        took = time.perf_counter() - begun
        stop.set()
        details = f"{took:.1f} s, {self.statements} statements, event loop busy for at most {await ticker} ms"
        check(label, passed(answer) and took <= within * self.patience, details)
        return answer


def expected_tags():
    """(Web servers, database servers) among the agents that fleet() describes."""
    web = sum(n % 3 == 0 and n % 5 != 4 for n in range(PER_CUSTOMER)) * len(CUSTOMERS)
    return web, sum(n % 4 == 0 for n in range(PER_CUSTOMER)) * len(CUSTOMERS)


async def size(server):
    tags, now = sum(expected_tags()), fleet()
    print(f"  ({AGENTS:,} agents, {tags:,} tags)")
    await server.measured("the first run", lambda: server.run(now), lambda run: (run.agents, run.added, run.failed) == (AGENTS, tags, 0))
    await reads(server)
    check("...everything is stored", stored() == (tags, AGENTS, 0), str(stored()))
    later, (web, _) = NOW + timedelta(minutes=30), expected_tags()
    await server.measured("a run that finds the same", lambda: server.run(now, later), lambda run: run[2:] == (0, 0, 0))
    changed = fleet("nginx")
    run = await server.measured(
        "every web server's service stops, and NGINX starts",
        lambda: server.run(changed, later),
        lambda run: (run.added, run.removed, run.failed) == (web, 0, 0),
    )
    missing = query("SELECT COUNT(*), MAX(missing_days), MAX(missing_on) FROM agent_automatic_tag WHERE missing_days > 0")[0]
    check("...one day is counted", missing == (web, 1, NOW.date()), f"{missing} {run}")


async def reads(server):
    async with server.sessions() as session:

        async def filtered(*tags):
            query = select(Agents.id).where(*asset_context.attribute_filters(tags=list(tags)))
            return (await session.execute(query)).scalars().all()

        _, databases = expected_tags()
        await server.measured("the tag filter", lambda: filtered("database=sql server"), lambda found: len(found) == databases, within=5)
        both = lambda: filtered("web-server=IIS", "database")  # noqa: E731
        await server.measured("...with two tags", both, lambda found: 0 < len(found) < databases, within=5)
        with patch.object(asset_context, "now_utc", lambda: NOW + timedelta(hours=1)):
            summaries = await server.measured(
                "every agent's summary",
                lambda: asset_context.summaries(ADMIN, session),
                lambda found: sum(entry.inventory == "no_services" for entry in found) == AGENTS // 5,
                within=15,
            )
            print(f"  ({len(summaries):,} of them)")
            options = lambda: asset_context.options(ADMIN, session)  # noqa: E731
            await server.measured("the options", options, lambda found: len(found["automatic_tags"]) == 2, within=5)


async def two_at_once(server):
    query("DELETE FROM agent_automatic_tag")
    query("DELETE FROM agent_inventory_check")
    tags = sum(expected_tags())
    both = await asyncio.gather(server.run(fleet()), server.run(fleet()))
    check(
        "two runs at once store each tag once",
        stored() == (tags, AGENTS, 0),
        f"{stored()}; left for the next run: {[run.failed for run in both]}",
    )
    third = await server.run(fleet(), NOW + timedelta(minutes=30))
    check("...and the next run has nothing to add", third[2:] == (0, 0, 0), str(third))


async def a_busy_agent(server):
    query("DELETE FROM agent_automatic_tag")
    agent = query("SELECT id, hostname FROM agents WHERE customer_code = %s AND agent_id = '00012'", (CUSTOMERS[3],))[0]
    async with server.sessions() as talon:
        for lock in host_lock_queries(agent[1], "C.0123456789abcdef"):
            await talon.execute(lock)
        begun = time.perf_counter()
        run = await server.run(fleet())
        took = time.perf_counter() - begun
    (held,), (total,) = query(
        "SELECT COUNT(*) FROM agent_automatic_tag WHERE agent_row_id = %s UNION ALL SELECT COUNT(*) FROM agent_automatic_tag",
        (agent[0],),
    )
    check(
        "an agent a Talon action holds leaves its chunk for the next run",
        (run.failed, held) == (automatic_tags.CHUNK, 0),
        f"{took:.1f} s",
    )
    check("...and every other agent is done", total == run.added > 0, f"{total} tags, {run}")
    waits = set()
    async with server.sessions() as a, server.sessions() as b, server.sessions() as c:
        for session in (a, b, c):
            waits.add((await session.execute(text("SELECT @@SESSION.innodb_lock_wait_timeout"))).scalar())
    check("...and no pooled connection keeps the short wait", waits == {50}, str(waits))
    await server.run(fleet())
    check("...which the next run completes", stored() == (sum(expected_tags()), AGENTS, 0), str(stored()))


async def edits_meanwhile(server):
    """Someone edits 2,000 agents, again and again, while the job writes every agent's tags."""
    query("DELETE FROM agent_automatic_tag")
    agents = [{"agent_id": f"{n:05}", "customer_code": CUSTOMERS[0], "hostname": f"{CUSTOMERS[0]}-{n:05}"} for n in range(2000)]
    done = asyncio.Event()

    async def edit():
        updated = []
        while not done.is_set() or not updated:
            changes = {"criticality": ("High", "Low")[len(updated) % 2], "tags": {"add": [{"key": f"round-{len(updated)}"}]}}
            async with server.sessions() as session:
                review = (await bulk.preview(BulkPreviewBody(agents=agents, changes=changes), ADMIN, session)).review
            async with server.sessions() as session:
                updated.append((await bulk.apply(BulkEditBody(agents=agents, changes=changes, review=review), ADMIN, session)).updated)
        return updated

    editing = asyncio.create_task(edit())
    run = await server.run(fleet())
    done.set()
    edits = await editing
    check("editing 2,000 agents during a run: every edit goes through", set(edits) == {2000}, f"{len(edits)} edits")
    check("...and so does the run", run.failed == 0 and stored() == (sum(expected_tags()), AGENTS, 0), f"{run}")


def cascades():
    row = query("SELECT agent_row_id FROM agent_automatic_tag LIMIT 1")[0][0]
    query("DELETE FROM agents WHERE id = %s", (row,))
    left = query(
        "SELECT (SELECT COUNT(*) FROM agent_automatic_tag WHERE agent_row_id = %s) + (SELECT COUNT(*) FROM agent_inventory_check WHERE agent_row_id = %s)",
        (row, row),
    )
    check("a deleted agent takes its tags and its check along", left[0][0] == 0)
    query("UPDATE agents SET customer_code = NULL WHERE customer_code = %s", (CUSTOMERS[9],))
    query("DELETE FROM customers WHERE customer_code = %s", (CUSTOMERS[9],))
    check(
        "a deleted customer takes its tags along",
        query("SELECT COUNT(*) FROM agent_automatic_tag WHERE customer_code = %s", (CUSTOMERS[9],))[0][0] == 0,
    )


def migration():
    mysql.alembic("upgrade", PREVIOUS)
    seed()
    before = tables()
    begun = time.monotonic()
    apply_migrations()
    head, seconds = query("SELECT version_num FROM alembic_version")[0][0], time.monotonic() - begun
    after = tables()
    check("a start on the release before adds the two tables", new_tables() == NEW_TABLES, f"{head}, {seconds:.1f} s")
    check("...and touches no other", {name: after.get(name) for name in before} == before)
    check("the models and the database agree", model_differences() == [], str(model_differences()))
    apply_migrations()
    check("a second start changes nothing", tables() == after)
    mysql.alembic("downgrade", PREVIOUS)
    check("the downgrade takes both away, and nothing else", tables() == before)
    apply_migrations()
    check("...and the next start brings them back", new_tables() == NEW_TABLES and model_differences() == [])


def a_new_database():
    query("DROP DATABASE copilot", who=mysql.ROOT)
    query("CREATE DATABASE copilot", who=mysql.ROOT)
    apply_migrations()
    check("a new database gets the same tables", new_tables() == NEW_TABLES and model_differences() == [])


async def scenarios():
    server = Server()
    try:
        for scenario in (size, two_at_once, a_busy_agent, edits_meanwhile):
            await scenario(server)
    finally:
        await server.engine.dispose()


def main():
    for image, platform in mysql.SERVERS:
        print(f"\n{image}{' (emulated)' if platform else ''}")
        try:
            mysql.start(image, platform)
            migration()
            asyncio.run(scenarios())
            cascades()
            a_new_database()
        finally:
            mysql.stop()
    failed = [label for label, passed in mysql.results if not passed]
    print(f"\n{len(mysql.results) - len(failed)} passed, {len(failed)} failed")
    sys.exit(1 if failed or not mysql.results else 0)


if __name__ == "__main__":
    main()
