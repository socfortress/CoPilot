"""E2E for #1414 (deleting an agent deletes that agent only) on real MySQL 8.0 and 8.4.
NOT collected by pytest: run by hand. It needs Docker, starts its own throwaway servers on
127.0.0.1:13320 and removes them after.

    cd backend && PYTHONPATH=$PWD ../.venv/bin/python tests/e2e/agent_id_keys_mysql_e2e.py

About 10 minutes (``mysql:8.0.46-debian`` has no arm64 build, so on Apple silicon it runs emulated).
``E2E_SERVERS=8.4`` runs one server.

What it proves, on ``mysql:8.0.46-debian`` (docker-compose.yml's image before MySQL 8.4) and on
``mysql:8.4.13`` at its defaults (``restrict_fk_on_non_standard_key`` ON, so only Alembic's own
sessions may make a key to ``agents.agent_id``):
- before a1414a0b1c2d, with two customers' agents sharing the Wazuh id 001, InnoDB applies the keys to
  both: deleting one agent's row is refused while the other's data store row has the id (1451), and
  once the data store rows are gone it takes the other customer's vulnerabilities (the bug);
- a1414a0b1c2d drops both keys in place (neither table is copied: their InnoDB table ids stay) and keeps
  the indexes on agent_id; no foreign key points at a non-unique index any more, so on 8.4 at its
  defaults an ALTER on ``agents`` works again (before, ERROR 1553);
- at the head, the models and the database agree on the two tables (Alembic's own comparison finds no
  key or index to change);
- CoPilot's own code on MySQL: deleting one agent of a shared id takes its row and its own child rows
  only, and of an id nobody else carries every child row; the sync giving an agent a new id gives it to
  the agent's own vulnerabilities only while another agent carries the old id, and to every one with it
  otherwise; its files keep the id they were collected under (``agent_files_owner_mysql_e2e.py``);
- the downgrade puts both keys back as 344a0d58f444 made them, in place, keeping a row whose agent is
  gone; the upgrade runs again.
"""

import asyncio
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

PORT = 13320
os.environ.setdefault("MYSQL_URL", f"127.0.0.1:{PORT}")
os.environ.setdefault("MYSQL_USER", "copilot")
os.environ.setdefault("MYSQL_PASSWORD", "e2epass")
os.environ.setdefault("MYSQL_ROOT_PASSWORD", "e2eroot")
os.environ.setdefault("JWT_SECRET", "e2e-test-secret-not-the-default")
assert os.environ["MYSQL_URL"] == f"127.0.0.1:{PORT}", "refusing to run against anything but this script's own server"

import pymysql  # noqa: E402
from sqlalchemy import column as sa_column  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy import insert  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy import table as sa_table  # noqa: E402
from sqlalchemy import types as sa_types  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

import app.auth.models.users  # noqa: E402,F401  (registers user, role and the access tables)
from alembic import command  # noqa: E402
from alembic.autogenerate import compare_metadata  # noqa: E402
from alembic.config import Config  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402
from app.agents.services import sync  # noqa: E402
from app.agents.services.deletion import AgentRef  # noqa: E402
from app.agents.services.deletion import delete_agent_from_database  # noqa: E402
from app.agents.wazuh.schema.agents import WazuhAgent  # noqa: E402
from app.db.db_session import SQLALCHEMY_DATABASE_URI  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402

BACKEND = Path(__file__).resolve().parents[2]
REVISION, PREVIOUS = "a1414a0b1c2d", "f1412a0b1c2d"
SERVERS = [
    ("mysql:8.0.46-debian", "linux/amd64"),
    ("mysql:8.4.13", None),
]
if os.environ.get("E2E_SERVERS"):
    SERVERS = [server for server in SERVERS if server[0].split(":")[1].startswith(os.environ["E2E_SERVERS"])]
CONTAINER, VOLUME = "copilot-e2e-agent-id-keys", "copilot-e2e-agent-id-keys"
ROOT = {"host": "127.0.0.1", "port": PORT, "user": "root", "password": os.environ["MYSQL_ROOT_PASSWORD"]}
APP = {"host": "127.0.0.1", "port": PORT, "user": "copilot", "password": os.environ["MYSQL_PASSWORD"], "database": "copilot"}
URL = SQLALCHEMY_DATABASE_URI.replace("+aiomysql", "+pymysql")
TABLES = ("agent_vulnerabilities", "agent_datastore")
KEYS = {
    "agent_vulnerabilities": ("fk_agent_vulnerabilities_agent_id", "CASCADE"),
    "agent_datastore": ("fk_agent_datastore_agent_id", ("RESTRICT", "NO ACTION")),
}

# host name: (agent id, customer, Velociraptor client). 001 and 002 are each two customers' ids.
AGENTS = {
    "web-01": ("001", "E2E_ACME", "C.aaaaaaaaaaaaaaaa"),
    "db-01": ("001", "E2E_GLOBEX", "C.bbbbbbbbbbbbbbbb"),
    "laptop-7": ("002", "E2E_ACME", "C.cccccccccccccccc"),
    "db-02": ("002", "E2E_GLOBEX", "C.dddddddddddddddd"),
}
# cve: (agent id, customer); flow: (agent id, client)
VULNERABILITIES = {
    "CVE-WEB-01": ("001", "E2E_ACME"),
    "CVE-DB-01": ("001", "E2E_GLOBEX"),
    "CVE-LAPTOP-7": ("002", "E2E_ACME"),
    "CVE-DB-02": ("002", "E2E_GLOBEX"),
}
FILES = {
    "F.WEB-01": ("001", "C.aaaaaaaaaaaaaaaa"),
    "F.DB-01": ("001", "C.bbbbbbbbbbbbbbbb"),
    "F.LAPTOP-7": ("002", "C.cccccccccccccccc"),
    "F.DB-02": ("002", "C.dddddddddddddddd"),
}

results = []


def check(name, passed, detail=""):
    results.append((name, passed))
    print(f"  {'PASS' if passed else 'FAIL'}  {name}" + (f"  [{detail}]" if detail != "" else ""))


def docker(*args, check_rc=True):
    return subprocess.run(["docker", *args], check=check_rc, capture_output=True)


def start(image, platform):
    stop()
    env = ["-e", "MYSQL_ROOT_PASSWORD=" + ROOT["password"], "-e", "MYSQL_DATABASE=copilot"]
    env += ["-e", "MYSQL_USER=copilot", "-e", "MYSQL_PASSWORD=" + APP["password"]]
    platform_args = ["--platform", platform] if platform else []
    docker("run", "-d", "--name", CONTAINER, *platform_args, "-p", f"127.0.0.1:{PORT}:3306", "-v", f"{VOLUME}:/var/lib/mysql", *env, image)
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        try:
            pymysql.connect(**APP, connect_timeout=3).close()
            return
        except pymysql.MySQLError:
            time.sleep(2)
    sys.exit(f"{image} did not accept connections in time")


def stop():
    docker("rm", "-f", CONTAINER, check_rc=False)
    docker("volume", "rm", VOLUME, check_rc=False)


def query(sql, args=None, who=APP):
    with pymysql.connect(**who, connect_timeout=10, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchall()


def refused(sql):
    """None if ``sql`` runs as the app's user on a fresh connection, else the MySQL error number."""
    try:
        query(sql)
        return None
    except pymysql.MySQLError as e:
        return e.args[0]


def non_standard_keys():
    """Foreign keys whose referenced column is not alone in a unique index, by referenced column
    (``tests/e2e/unique_tenant_keys_e2e.py``'s query)."""
    return dict(
        query(
            "SELECT CONCAT(k.referenced_table_name, '.', k.referenced_column_name), COUNT(*) FROM information_schema.key_column_usage k "
            "WHERE k.table_schema='copilot' AND k.referenced_table_name IS NOT NULL AND NOT EXISTS (SELECT 1 FROM "
            "information_schema.statistics s WHERE s.table_schema='copilot' AND s.table_name=k.referenced_table_name AND s.non_unique=0 "
            "AND s.column_name=k.referenced_column_name AND s.seq_in_index=1 AND NOT EXISTS (SELECT 1 FROM "
            "information_schema.statistics s2 WHERE s2.table_schema='copilot' AND s2.table_name=s.table_name "
            "AND s2.index_name=s.index_name AND s2.seq_in_index=2)) GROUP BY 1 ORDER BY 1",
        ),
    )


def alembic(action, target):
    cfg = Config()
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    cfg.set_main_option("sqlalchemy.url", URL)
    getattr(command, action)(cfg, target)
    return query("SELECT version_num FROM alembic_version")[0][0]


def keys():
    """{table: (constraint, update rule, delete rule)} of the keys pointing at agents.agent_id."""
    rows = query(
        "SELECT rc.table_name, rc.constraint_name, rc.update_rule, rc.delete_rule FROM information_schema.referential_constraints rc "
        "JOIN information_schema.key_column_usage k ON k.constraint_schema = rc.constraint_schema AND k.constraint_name = rc.constraint_name "
        "AND k.table_name = rc.table_name "
        "WHERE rc.constraint_schema = 'copilot' AND rc.referenced_table_name = 'agents' AND k.referenced_column_name = 'agent_id'",
    )
    return {table: (name, update, delete) for table, name, update, delete in rows}


def table_ids():
    return {
        table: query("SELECT TABLE_ID FROM information_schema.INNODB_TABLES WHERE NAME = %s", (f"copilot/{table}",), who=ROOT)[0][0]
        for table in TABLES
    }


def agent_id_indexes():
    return {
        table: {
            row[0]
            for row in query(
                "SELECT index_name FROM information_schema.statistics WHERE table_schema='copilot' AND table_name=%s "
                "AND column_name='agent_id' AND seq_in_index=1",
                (table,),
            )
        }
        for table in TABLES
    }


def model_differences():
    """Alembic's comparison of the two models with the database: their keys and indexes only."""

    def ours(obj, name, type_, reflected, compare_to):
        if type_ == "table":
            return name in TABLES
        table = getattr(getattr(obj, "table", None), "name", None) or getattr(getattr(obj, "parent", None), "name", None)
        return table in TABLES and type_ in ("foreign_key_constraint", "index")

    engine = create_engine(URL)
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(conn, opts={"include_object": ours})
            return compare_metadata(context, SQLModel.metadata)
    finally:
        engine.dispose()


def fill(column):
    """A value for a required column: the model's own default when it is a plain value, else one of its type."""
    if column.default is not None and column.default.is_scalar:
        return column.default.arg
    kind = getattr(column.type, "impl", column.type)  # a TypeDecorator (SQLModel's AutoString) wraps its storage type
    if isinstance(kind, sa_types.DateTime):
        return "2026-11-01 08:00:00"
    if isinstance(kind, sa_types.Date):
        return "2026-11-01"
    if isinstance(kind, (sa_types.Integer, sa_types.Numeric, sa_types.Boolean)):
        return 0
    if isinstance(kind, sa_types.JSON):
        return "[]"
    return "e2e"


def bulk(table, rows):
    """Insert ``rows`` (dicts with the same keys), filling every NOT NULL column without a server default
    that they leave out as the model declares it (a1414a0b1c2d adds no column, so the model is the table)."""
    model = SQLModel.metadata.tables[table]
    given = list(rows[0])
    required = [
        column
        for column in model.columns
        if not column.nullable and column.server_default is None and not column.primary_key and column.name not in given
    ]
    fixed = {column.name: fill(column) for column in required}
    target = sa_table(table, *(sa_column(name) for name in [*fixed, *given]))
    engine = create_engine(URL)
    try:
        with engine.begin() as conn:
            conn.execute(insert(target), [{**fixed, **row} for row in rows])
    finally:
        engine.dispose()


def seed():
    bulk("customers", [{"customer_code": code, "customer_name": code} for code in ("E2E_ACME", "E2E_GLOBEX")])
    bulk(
        "agents",
        [
            {
                "agent_id": agent_id,
                "hostname": hostname,
                "customer_code": customer,
                "velociraptor_id": client,
                "wazuh_last_seen": "2026-11-01 08:00:00",
            }
            for hostname, (agent_id, customer, client) in AGENTS.items()
        ],
    )
    bulk(
        "agent_vulnerabilities",
        [{"cve_id": cve, "agent_id": agent_id, "customer_code": customer} for cve, (agent_id, customer) in VULNERABILITIES.items()],
    )
    bulk(
        "agent_datastore",
        [
            {"flow_id": flow, "agent_id": agent_id, "velociraptor_id": client, "object_key": f"{agent_id}/{flow}/f.zip"}
            for flow, (agent_id, client) in FILES.items()
        ],
    )


def row_id(hostname):
    return query("SELECT id FROM agents WHERE hostname = %s", (hostname,))[0][0]


def owners():
    """Where every child row points: {cve or flow: agent id}, and the agents left by host name."""
    cves = dict(query("SELECT cve_id, agent_id FROM agent_vulnerabilities WHERE cve_id LIKE 'CVE-%'"))
    flows = dict(query("SELECT flow_id, agent_id FROM agent_datastore WHERE flow_id LIKE 'F.%'"))
    agents = dict(query("SELECT hostname, agent_id FROM agents"))
    return {**cves, **flows}, agents


def the_bug_before_the_migration():
    """On the old keys, in a transaction rolled back: the RESTRICT, then the cascade, across customers."""
    acme = row_id("web-01")
    conn = pymysql.connect(**APP, connect_timeout=10, autocommit=False)
    try:
        with conn.cursor() as cur:
            try:
                cur.execute("DELETE FROM agents WHERE id = %s", (acme,))
                refused = None
            except pymysql.MySQLError as e:
                refused = e.args[0]
            conn.rollback()
            check("old keys: deleting ACME's agent is refused over GLOBEX's file with the same id", refused == 1451, f"ERROR {refused}")
            # What the old code did: every data store row with the id, then the agent's row.
            cur.execute("DELETE FROM agent_datastore WHERE agent_id = '001'")
            cur.execute("DELETE FROM agents WHERE id = %s", (acme,))
            cur.execute("SELECT cve_id FROM agent_vulnerabilities WHERE agent_id = '001'")
            left = {row[0] for row in cur.fetchall()}
            check("old keys: ...and once the files are gone, the cascade takes GLOBEX's vulnerabilities too", left == set(), str(left))
        conn.rollback()
    finally:
        conn.close()


def aio(work):
    async def inner():
        engine = create_async_engine(SQLALCHEMY_DATABASE_URI)
        try:
            async with AsyncSession(engine, expire_on_commit=False) as session:
                return await work(session)
        finally:
            await engine.dispose()

    return asyncio.run(inner())


def delete(hostname):
    async def work(session):
        agent = (await session.execute(select(Agents).where(Agents.hostname == hostname))).scalars().one()
        await delete_agent_from_database(session, AgentRef.of(agent))

    aio(work)


def resync(hostname, new_id):
    async def work(session):
        agent = (await session.execute(select(Agents).where(Agents.hostname == hostname))).scalars().one()
        wazuh = WazuhAgent(
            agent_id=new_id,
            agent_name=hostname,
            agent_ip="10.0.0.9",
            agent_os="Windows",
            agent_label="default",
            agent_last_seen=datetime(2026, 12, 5, 11, 0, 0).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
            wazuh_agent_version="4.9.0",
            wazuh_agent_status="active",
        )
        await sync.update_wazuh_agent_in_db(session, agent, wazuh, agent.customer_code)

    aio(work)


def run(image, platform):
    print(f"\n{image}{' (emulated)' if platform else ''}")
    start(image, platform)
    try:
        version = alembic("upgrade", PREVIOUS)
        check("the chain applies up to the revision before", version == PREVIOUS, version)
        before = keys()
        check(
            "before: both keys point at agents.agent_id, ON UPDATE CASCADE",
            set(before) == set(TABLES) and all(rule[1] == "CASCADE" for rule in before.values()),
            str(before),
        )
        seed()
        the_bug_before_the_migration()
        check(
            "before: they are the only keys to a non-unique index",
            non_standard_keys() == {"agents.agent_id": 2},
            str(non_standard_keys()),
        )
        if image.startswith("mysql:8.4"):
            error = refused("ALTER TABLE agents ADD COLUMN e2e_alter INT NULL")
            check("8.4 at its defaults: they make every ALTER on agents fail", error == 1553, f"ERROR {error}")

        ids, indexes = table_ids(), agent_id_indexes()
        version = alembic("upgrade", REVISION)
        check("a1414a0b1c2d applies", version == REVISION, version)
        check("both keys are gone", keys() == {}, str(keys()))
        check("neither table was copied (their InnoDB table ids stay)", table_ids() == ids, f"{ids} -> {table_ids()}")
        check(
            "the indexes on agent_id stay",
            agent_id_indexes() == indexes and all(f"ix_{table}_agent_id" in indexes[table] for table in TABLES),
            str(agent_id_indexes()),
        )
        check("no foreign key points at a non-unique index any more", non_standard_keys() == {}, str(non_standard_keys()))
        if image.startswith("mysql:8.4"):
            error = refused("ALTER TABLE agents ADD COLUMN e2e_alter INT NULL")
            check("8.4 at its defaults: an ALTER on agents works", error is None, f"ERROR {error}")
            query("ALTER TABLE agents DROP COLUMN e2e_alter")

        alembic("upgrade", "head")
        differences = model_differences()
        check("at the head the models and the database agree on the two tables' keys and indexes", differences == [], str(differences))

        # CoPilot's own code on MySQL. 001 and 002 are each two customers' ids.
        delete("web-01")
        rows, agents = owners()
        check(
            "deleting ACME's 001 takes its row and its own rows only",
            "web-01" not in agents and agents.get("db-01") == "001" and "CVE-WEB-01" not in rows and "F.WEB-01" not in rows,
            str((rows, agents)),
        )
        check("...and leaves GLOBEX's 001 rows", rows.get("CVE-DB-01") == "001" and rows.get("F.DB-01") == "001", str(rows))

        resync("laptop-7", "005")
        rows, agents = owners()
        check(
            "the sync renumbering ACME's 002 renumbers its own vulnerabilities only",
            agents.get("laptop-7") == "005" and rows.get("CVE-LAPTOP-7") == "005" and rows.get("CVE-DB-02") == "002",
            str((rows, agents)),
        )
        check("...and no file", rows.get("F.LAPTOP-7") == "002" and rows.get("F.DB-02") == "002", str(rows))

        resync("db-01", "009")
        rows, agents = owners()
        check(
            "an id no other agent carries: the sync renumbers every vulnerability with it",
            agents.get("db-01") == "009" and rows.get("CVE-DB-01") == "009" and rows.get("F.DB-01") == "001",
            str((rows, agents)),
        )
        delete("db-01")
        rows, agents = owners()
        check(
            "...and the deletion takes every row with it",
            "db-01" not in agents and "CVE-DB-01" not in rows and "F.DB-01" not in rows,
            str(rows),
        )

        # A row whose agent is gone (as a manual delete leaves one) doesn't stop the downgrade.
        bulk("agent_vulnerabilities", [{"cve_id": "ORPHAN", "agent_id": "404", "customer_code": "E2E_ACME"}])
        ids = table_ids()
        version = alembic("downgrade", PREVIOUS)
        check("the downgrade applies", version == PREVIOUS, version)
        after = keys()
        check(
            "both keys are back as 344a0d58f444 made them",
            {table: after.get(table, (None,))[0] for table in TABLES} == {table: KEYS[table][0] for table in TABLES}
            and all(after[table][1] == "CASCADE" for table in TABLES)
            and after["agent_vulnerabilities"][2] == "CASCADE"
            and after["agent_datastore"][2] in KEYS["agent_datastore"][1],
            str(after),
        )
        check("...in place (the table ids stay)", table_ids() == ids, f"{ids} -> {table_ids()}")
        check(
            "...keeping the row whose agent is gone",
            query("SELECT COUNT(*) FROM agent_vulnerabilities WHERE cve_id = 'ORPHAN'")[0][0] == 1,
        )
        alembic("upgrade", "head")
        check("the upgrade runs again", keys() == {}, str(keys()))
    finally:
        stop()


def main() -> int:
    try:
        for image, platform in SERVERS:
            run(image, platform)
    finally:
        stop()
    failed = [name for name, passed in results if not passed]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    for name in failed:
        print(f"  FAILED: {name}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
