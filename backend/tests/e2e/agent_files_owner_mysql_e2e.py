"""E2E for migration 539e6a04250b (whose each collected file is) on real MySQL 8.0 and 8.4.
NOT collected by pytest: run by hand. It needs Docker, starts its own throwaway servers on
127.0.0.1:13320 and removes them after (the helpers of ``agent_id_keys_mysql_e2e.py``).

    cd backend && PYTHONPATH=$PWD ../.venv/bin/python tests/e2e/agent_files_owner_mysql_e2e.py

About 15 minutes (``mysql:8.0.46-debian`` has no arm64 build, so on Apple silicon it runs emulated).
``E2E_SERVERS=8.4`` runs one server.

What it proves, with the function CoPilot runs at startup (``apply_migrations``):
- on a database one release behind, each existing file gets the agent and customer it is known to be
  from, in place (no table is copied: the InnoDB table ids stay); a second start changes nothing;
- the models and the database agree on ``agent_datastore``;
- CoPilot's own code on MySQL: another customer's machine that takes an agent's name shows none of its
  files, even with the same Wazuh id; a move by Wazuh groups takes them along, and a deleted agent leaves
  another customer's;
- the downgrade gives each file its agent's present id and takes the columns away, and an upgrade that
  had stopped after the first column goes on;
- a new database gets the same table;
- 50,000 files: how long the upgrade and a page of one agent's files take.
"""

import sys
import time
from datetime import datetime

from tests.e2e import agent_id_keys_mysql_e2e as mysql

check, query, bulk = mysql.check, mysql.query, mysql.bulk

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy import delete  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

from alembic.autogenerate import compare_metadata  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402
from app.agents.services import sync  # noqa: E402
from app.agents.services.agent_rows import file_rows  # noqa: E402
from app.agents.wazuh.schema.agents import WazuhAgent  # noqa: E402
from app.audit.services import audit as audit_service  # noqa: E402
from app.db.db_setup import apply_migrations  # noqa: E402
from app.db.universal_models import AgentDataStore  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402

REVISION, PREVIOUS = "539e6a04250b", "a1414a0b1c2d"
ACME, GLOBEX = "E2E_ACME", "E2E_GLOBEX"
TABLES = ("agent_datastore", "agents")
COLUMNS = ("agent_row_id", "customer_code")

# host name: (agent id, customer, Velociraptor client). 001 is two customers' id.
AGENTS = {
    "web-01": ("001", ACME, "C.aaaaaaaaaaaaaaaa"),
    "db-01": ("001", GLOBEX, "C.bbbbbbbbbbbbbbbb"),
    "laptop-7": ("002", ACME, "C.cccccccccccccccc"),
    "spare-3": ("003", None, "C.dddddddddddddddd"),
    "moved-5": ("005", GLOBEX, "C.eeeeeeeeeeeeeeee"),
}
# flow: (agent id, client, the id it is stored under, the agent and customer the migration finds)
FILES = {
    "F.WEB": ("001", "C.aaaaaaaaaaaaaaaa", "001", ("web-01", ACME)),
    "F.DB": ("001", "C.bbbbbbbbbbbbbbbb", "001", ("db-01", GLOBEX)),
    "F.001-NOBODY": ("001", "C.ffffffffffffffff", "001", (None, None)),
    "F.LAPTOP": ("002", "C.cccccccccccccccc", "002", ("laptop-7", ACME)),
    "F.LAPTOP-BEFORE": ("002", "C.ffffffffffffffff", "002", ("laptop-7", ACME)),
    "F.SPARE": ("003", "C.dddddddddddddddd", "003", ("spare-3", None)),
    "F.MOVED": ("005", "C.eeeeeeeeeeeeeeee", "005", ("moved-5", GLOBEX)),
    "F.MOVED-BEFORE": ("005", "C.eeeeeeeeeeeeeeee", "004", (None, None)),
    "F.005-OF-ACME": ("005", "C.cccccccccccccccc", "005", (None, None)),
    "F.GONE": ("404", "C.ffffffffffffffff", "404", (None, None)),
}
COLLECTED, REGISTERED_SINCE = datetime(2026, 11, 1, 8), datetime(2026, 12, 1, 8)


def version():
    return query("SELECT version_num FROM alembic_version")[0][0]


def startup():
    """What CoPilot's backend does to the database when it starts; the seconds it took."""
    begun = time.monotonic()
    apply_migrations()
    return round(time.monotonic() - begun, 1)


def table_ids():
    return {
        t: query("SELECT TABLE_ID FROM information_schema.INNODB_TABLES WHERE NAME = %s", (f"copilot/{t}",), who=mysql.ROOT) for t in TABLES
    }


def columns():
    sql = "SELECT column_name FROM information_schema.columns WHERE table_schema='copilot' AND table_name='agent_datastore'"
    return {row[0] for row in query(sql)} & set(COLUMNS)


def key():
    """The key on agent_row_id: (table it points at, column, delete rule)."""
    return query(
        "SELECT k.referenced_table_name, k.referenced_column_name, rc.delete_rule FROM information_schema.key_column_usage k "
        "JOIN information_schema.referential_constraints rc ON rc.constraint_schema = k.constraint_schema "
        "AND rc.constraint_name = k.constraint_name AND rc.table_name = k.table_name "
        "WHERE k.table_schema = 'copilot' AND k.table_name = 'agent_datastore' AND k.column_name = 'agent_row_id'",
    )


def model_differences():
    """Alembic's comparison of the model with the database: agent_datastore's keys and indexes, and the two columns."""

    def ours(obj, name, type_, reflected, compare_to):
        if type_ == "table":
            return name == "agent_datastore"
        return type_ != "column" or name in COLUMNS

    engine = create_engine(mysql.URL)
    try:
        with engine.connect() as conn:
            return compare_metadata(MigrationContext.configure(conn, opts={"include_object": ours}), SQLModel.metadata)
    finally:
        engine.dispose()


def seed():
    bulk("customers", [{"customer_code": code, "customer_name": code} for code in (ACME, GLOBEX)])
    bulk(
        "agents",
        [
            {
                "agent_id": agent_id,
                "hostname": hostname,
                "customer_code": customer,
                "velociraptor_id": client,
                "wazuh_last_seen": COLLECTED,
            }
            for hostname, (agent_id, customer, client) in AGENTS.items()
        ],
    )
    bulk(
        "agent_datastore",
        [
            {
                "flow_id": flow,
                "agent_id": agent_id,
                "velociraptor_id": client,
                "object_key": f"{stored_under}/{flow}/f.zip",
                "collection_time": COLLECTED,
            }
            for flow, (agent_id, client, stored_under, _) in FILES.items()
        ],
    )


def owners():
    """{flow: (the host name of its agent's row, its customer)}"""
    rows = query("SELECT f.flow_id, a.hostname, f.customer_code FROM agent_datastore f LEFT JOIN agents a ON a.id = f.agent_row_id")
    return {flow: (hostname, customer) for flow, hostname, customer in rows}


def agent_ids():
    return dict(query("SELECT flow_id, agent_id FROM agent_datastore"))


def resync(hostname, agent_id, customer, registered_at=None):
    async def work(session):
        agent = (await session.execute(select(Agents).where(Agents.hostname == hostname))).scalars().one()
        wazuh = WazuhAgent(
            agent_id=agent_id,
            agent_name=hostname,
            agent_ip="10.0.0.9",
            agent_os="Windows",
            agent_label="default",
            agent_last_seen="2026-12-06T11:00:00+00:00",
            registered_at=registered_at,
            wazuh_agent_version="4.9.0",
            wazuh_agent_status="active",
        )
        await sync.update_wazuh_agent_in_db(session, agent, wazuh, customer)

    mysql.aio(work)


def shown(hostname, admin=False):
    """The files the agent shows, and the milliseconds the query took."""

    async def work(session):
        agent = (await session.execute(select(Agents).where(Agents.hostname == hostname))).scalars().one()
        begun = time.monotonic()
        files = (await session.execute(select(AgentDataStore).where(file_rows(agent, admin=admin)))).scalars().all()
        return sorted(file.flow_id for file in files), round((time.monotonic() - begun) * 1000)

    return mysql.aio(work)


def new_database():
    query("DROP DATABASE copilot", who=mysql.ROOT)
    query("CREATE DATABASE copilot", who=mysql.ROOT)


def run(image, platform):
    print(f"\n{image}{' (emulated)' if platform else ''}")
    mysql.start(image, platform)
    try:
        mysql.alembic("upgrade", PREVIOUS)
        seed()
        expected, ids = {flow: file[3] for flow, file in FILES.items()}, table_ids()
        seconds = startup()
        check("a start on the release before brings the database up to date", columns() == set(COLUMNS), f"{version()}, {seconds} s")
        check("each file has the agent and customer it is known to be from", owners() == expected, str(owners()))
        check("no table was copied (their InnoDB table ids stay)", table_ids() == ids, f"{ids} -> {table_ids()}")
        check("the key points at agents.id and sets NULL", key() == (("agents", "id", "SET NULL"),), str(key()))
        differences = model_differences()
        check("the model and the database agree", differences == [], str(differences))
        head = version()
        startup()
        check("a second start changes nothing", (version(), owners()) == (head, expected), version())

        resync("web-01", "007", GLOBEX)
        check("another customer's machine shows none of the files", shown("web-01")[0] == shown("web-01", admin=True)[0] == [])
        check("...which keep their customer and id", owners()["F.WEB"] == ("web-01", ACME) and agent_ids()["F.WEB"] == "001")
        resync("laptop-7", "008", ACME)
        check("an agent registered again keeps its files", shown("laptop-7")[0] == ["F.LAPTOP", "F.LAPTOP-BEFORE"], str(shown("laptop-7")))
        resync("moved-5", "005", ACME)
        check("a move by Wazuh groups takes the files along", owners()["F.MOVED"] == ("moved-5", ACME), str(owners()["F.MOVED"]))
        check("a file of no customer is for admins", (shown("spare-3")[0], shown("spare-3", admin=True)[0]) == ([], ["F.SPARE"]))
        check(
            "...and so is one nobody can tell the owner of",
            shown("moved-5")[0] == ["F.MOVED"] and shown("moved-5", admin=True)[0] == ["F.005-OF-ACME", "F.MOVED", "F.MOVED-BEFORE"],
            str(shown("moved-5", admin=True)),
        )
        for customer in (None, ACME):
            resync("db-01", "001", customer, REGISTERED_SINCE)
        check("another customer's machine with the same Wazuh id shows none of the files", shown("db-01")[0] == [], str(shown("db-01")))
        mysql.delete("db-01")
        check("...and deleting it leaves them", owners()["F.DB"] == (None, GLOBEX), str(owners()["F.DB"]))

        before = agent_ids()
        mysql.alembic("downgrade", PREVIOUS)
        check("the downgrade takes the columns and the key away", columns() == set() and key() == (), str((columns(), key())))
        check(
            "...and gives each file its agent's present id, but not another customer's",
            agent_ids() == {**before, "F.LAPTOP": "008", "F.LAPTOP-BEFORE": "008"},
            str(agent_ids()),
        )
        query("ALTER TABLE agent_datastore ADD COLUMN agent_row_id INT NULL")
        startup()
        check("an upgrade that had stopped after the first column goes on", version() == head and model_differences() == [], version())

        linked = owners()["F.MOVED"]
        mysql.aio(lambda session: raw_delete(session, "moved-5"))
        check("the key leaves a deleted agent's files without one", (linked, owners()["F.MOVED"]) == (("moved-5", ACME), (None, ACME)))

        new_database()
        startup()
        check("a new database gets the same table", version() == head and model_differences() == [], version())
        mysql.alembic("downgrade", PREVIOUS)
        many(5_000, 50_000)
        seconds = startup()
        files, milliseconds = shown("host-77")
        check("50,000 files: each has its agent", len(files) == 10 and (None, None) not in owners().values(), f"{seconds} s")
        check("...and one agent's are read quickly", milliseconds < 2000, f"{milliseconds} ms")
    finally:
        mysql.stop()


async def raw_delete(session, hostname):
    """Past CoPilot's own code, which clears the link itself."""
    await session.execute(delete(Agents).where(Agents.hostname == hostname))
    await session.commit()


def many(agents, files):
    bulk("customers", [{"customer_code": GLOBEX, "customer_name": GLOBEX}])
    numbers = range(1_000, 1_000 + agents)
    bulk(
        "agents",
        [{"agent_id": f"{n}", "hostname": f"host-{n - 1_000}", "customer_code": GLOBEX, "velociraptor_id": f"C.{n:016x}"} for n in numbers],
    )
    rows = [(f"{1_000 + n % agents}", f"F.{n}") for n in range(files)]
    bulk(
        "agent_datastore",
        [
            {"flow_id": flow, "agent_id": id_, "velociraptor_id": f"C.{int(id_):016x}", "object_key": f"{id_}/{flow}/f.zip"}
            for id_, flow in rows
        ],
    )


def main() -> int:
    async def no_audit(entries):
        """The sync's audit rows would open a session on the app's engine, in a loop of their own."""

    audit_service._persist = no_audit
    try:
        for image, platform in mysql.SERVERS:
            run(image, platform)
    finally:
        mysql.stop()
    failed = [name for name, passed in mysql.results if not passed]
    print(f"\n{len(mysql.results) - len(failed)}/{len(mysql.results)} checks passed")
    for name in failed:
        print(f"  FAILED: {name}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
