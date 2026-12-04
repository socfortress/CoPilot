"""E2E for migration e1410a0b1c2d (an agent's asset context, #1410) on real MySQL 8.0 and 8.4.
NOT collected by pytest: run by hand. It needs Docker, starts its own throwaway servers on
127.0.0.1:13318 and removes them after.

    cd backend && PYTHONPATH=$PWD ../.venv/bin/python tests/e2e/agent_asset_context_migration_e2e.py

A few minutes (``mysql:8.0.46-debian`` has no arm64 build, so on Apple silicon it runs emulated).

What it proves, on ``mysql:8.0.46-debian`` (docker-compose.yml's image before MySQL 8.4) and on
``mysql:8.4.13`` started without ``--restrict-fk-on-non-standard-key=OFF`` (an external 8.4 left at
its default, where an ALTER TABLE on ``agents`` is ERROR 1553 for a plain connection):
- the chain applies up to the revision before; agents written as CoPilot wrote them are backfilled:
  ``critical_asset`` true becomes Critical, false stays Not set (NULL);
- the tables, the column and the indexes match the SQLModel models (Alembic's own comparison finds
  nothing to change), MySQL kept no index of its own beside them for a foreign key, and every key
  cascades;
- the widest values fit (utf8mb4 included), JSON round-trips, and a tag is stored once per agent
  whatever its case;
- deleting an agent deletes its context and tags; deleting a customer deletes what was written for
  it (on an agent the sync has since moved away), and nothing of another customer's;
- the downgrade sets ``critical_asset`` from the criticality (a hand edit that set them apart is
  settled by the criticality), drops the tables, the index and the column; the upgrade runs again.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

PORT = 13318
os.environ.setdefault("MYSQL_URL", f"127.0.0.1:{PORT}")
os.environ.setdefault("MYSQL_USER", "copilot")
os.environ.setdefault("MYSQL_PASSWORD", "e2epass")
os.environ.setdefault("MYSQL_ROOT_PASSWORD", "e2eroot")
os.environ.setdefault("JWT_SECRET", "e2e-test-secret-not-the-default")
assert os.environ["MYSQL_URL"] == f"127.0.0.1:{PORT}", "refusing to run against anything but this script's own server"

import pymysql  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy import types as sa_types  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

import app.db.universal_models  # noqa: E402,F401  (registers agents, customers and the new tables)
from alembic import command  # noqa: E402
from alembic.autogenerate import compare_metadata  # noqa: E402
from alembic.config import Config  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402
from app.db.db_session import SQLALCHEMY_DATABASE_URI  # noqa: E402

BACKEND = Path(__file__).resolve().parents[2]
REVISION, PREVIOUS = "e1410a0b1c2d", "d107e4b1a9c3"
SERVERS = (
    ("mysql:8.0.46-debian", "linux/amd64"),
    ("mysql:8.4.13", None),
)
CONTAINER, VOLUME = "copilot-e2e-asset-context", "copilot-e2e-asset-context"
ROOT = {"host": "127.0.0.1", "port": PORT, "user": "root", "password": os.environ["MYSQL_ROOT_PASSWORD"]}
APP = {"host": "127.0.0.1", "port": PORT, "user": "copilot", "password": os.environ["MYSQL_PASSWORD"], "database": "copilot"}
URL = SQLALCHEMY_DATABASE_URI.replace("+aiomysql", "+pymysql")
TABLES = ("agent_asset_context", "agent_asset_tag")
INDEXES = {
    "agent_asset_context": {"PRIMARY", "ix_agent_asset_context_customer_code"},
    "agent_asset_tag": {"PRIMARY", "uq_agent_asset_tag", "ix_agent_asset_tag_customer_key_value"},
}

results = []


def check(name, passed, detail=""):
    results.append((name, passed))
    print(f"  {'PASS' if passed else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))


def docker(*args, check_rc=True):
    return subprocess.run(["docker", *args], check=check_rc, capture_output=True)


def start(image, platform):
    docker("rm", "-f", CONTAINER, check_rc=False)
    docker("volume", "rm", VOLUME, check_rc=False)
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


def refused(sql, args=None):
    """None if ``sql`` runs as the app's user on a fresh connection, else the MySQL error number."""
    try:
        query(sql, args)
        return None
    except pymysql.MySQLError as e:
        return e.args[0]


def alembic(action, target):
    cfg = Config()
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    cfg.set_main_option("sqlalchemy.url", URL)
    getattr(command, action)(cfg, target)
    return query("SELECT version_num FROM alembic_version")[0][0]


def insert(table, overrides):
    """Insert a row, filling every NOT NULL column without a server default that ``overrides`` leaves out
    (as the model declares them: the comparison below proves the new tables match their models)."""
    model = SQLModel.metadata.tables[table]
    required = [
        column
        for column in model.columns
        if not column.nullable and column.server_default is None and not column.primary_key and column.name not in overrides
    ]
    names = [column.name for column in required] + list(overrides)
    values = [fill(column) for column in required] + list(overrides.values())
    columns = ", ".join(f"`{name}`" for name in names)
    with pymysql.connect(**APP, connect_timeout=10, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(f"INSERT INTO `{model.name}` ({columns}) VALUES ({', '.join(['%s'] * len(values))})", values)
        return cur.lastrowid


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


def agent(customer, agent_id, critical):
    return insert("agents", {"customer_code": customer, "agent_id": agent_id, "hostname": f"host-{agent_id}", "critical_asset": critical})


def criticality(*row_ids):
    rows = dict(query(f"SELECT id, criticality FROM agents WHERE id IN ({', '.join(['%s'] * len(row_ids))})", row_ids))
    return [rows[row_id] for row_id in row_ids]


def flags(*row_ids):
    rows = dict(query(f"SELECT id, critical_asset FROM agents WHERE id IN ({', '.join(['%s'] * len(row_ids))})", row_ids))
    return [rows[row_id] for row_id in row_ids]


def present():
    tables = {
        row[0]
        for row in query(
            "SELECT table_name FROM information_schema.tables WHERE table_schema='copilot' AND table_name LIKE 'agent_asset_%%'",
        )
    }
    column = query(
        "SELECT COUNT(*) FROM information_schema.columns WHERE table_schema='copilot' AND table_name='agents' AND column_name='criticality'",
    )[0][0]
    index = query(
        "SELECT COUNT(*) FROM information_schema.statistics WHERE table_schema='copilot' AND table_name='agents' AND index_name='ix_agents_criticality'",
    )[0][0]
    return tables, bool(column), bool(index)


def indexes(table):
    return {
        row[0]
        for row in query(
            "SELECT DISTINCT index_name FROM information_schema.statistics WHERE table_schema='copilot' AND table_name=%s",
            (table,),
        )
    }


def model_differences():
    """Alembic's comparison of the models with the database, for the new tables and agents.criticality."""

    def ours(obj, name, type_, reflected, compare_to):
        table = name if type_ == "table" else getattr(getattr(obj, "table", None), "name", None)
        if table in TABLES:
            return True
        if table != "agents":
            return False
        if type_ == "table":
            return True
        return (type_ == "column" and name == "criticality") or (type_ == "index" and name == "ix_agents_criticality")

    engine = create_engine(URL)
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(conn, opts={"include_object": ours, "compare_type": True, "compare_server_default": True})
            return compare_metadata(context, SQLModel.metadata)
    finally:
        engine.dispose()


def count(table, **where):
    clause = " AND ".join(f"{column} = %s" for column in where)
    return query(f"SELECT COUNT(*) FROM {table} WHERE {clause}", list(where.values()))[0][0]


def context(row_id, customer, **fields):
    values = {"agent_row_id": row_id, "customer_code": customer, "services": "[]", "version": 1, **fields}
    insert("agent_asset_context", values)


def tag(row_id, customer, key, value=""):
    return insert("agent_asset_tag", {"agent_row_id": row_id, "customer_code": customer, "tag_key": key, "tag_value": value})


def run(image, platform):
    print(f"\n{image}")
    start(image, platform)
    try:
        if image.startswith("mysql:8.4"):
            restricted = query("SELECT @@GLOBAL.restrict_fk_on_non_standard_key", who=ROOT)[0][0]
            check("8.4 runs at its default: foreign keys to a non-standard key restricted", restricted == 1, restricted)

        version = alembic("upgrade", PREVIOUS)
        check("the chain applies up to the revision before", version == PREVIOUS, version)
        for code in ("E2E_A", "E2E_B"):
            insert("customers", {"customer_code": code, "customer_name": code})
        critical, plain, moved = agent("E2E_A", "001", 1), agent("E2E_A", "002", 0), agent("E2E_B", "001", 1)

        version = alembic("upgrade", REVISION)
        check("this revision applies", version == REVISION, version)
        check(
            "critical_asset true is backfilled as Critical, false stays Not set",
            criticality(critical, plain, moved) == ["Critical", None, "Critical"],
        )
        differences = model_differences()
        check("the tables, the column and the indexes match the models", differences == [], repr(differences)[:400])
        for table, expected in INDEXES.items():
            found = indexes(table)
            check(f"{table} carries its own indexes only (none MySQL made for a key)", found == expected, sorted(found))
        rules = sorted(
            query(
                "SELECT CONCAT(table_name, '->', referenced_table_name), delete_rule FROM information_schema.referential_constraints "
                "WHERE constraint_schema='copilot' AND table_name LIKE 'agent_asset_%%'",
            ),
        )
        expected_rules = [(f"{table}->{target}", "CASCADE") for table in TABLES for target in ("agents", "customers")]
        check("every key cascades, from the agent and from the customer", rules == sorted(expected_rules), rules)
        if image.startswith("mysql:8.4"):
            probe = refused("ALTER TABLE agents ADD COLUMN e2e_probe INT NULL")
            if probe is None:
                query("ALTER TABLE agents DROP COLUMN e2e_probe")
            check("... where a plain connection's ALTER on agents is refused (Alembic's session switch carried it)", probe == 1553, probe)

        notes = ("Tier 0 🔥 — привет\n" * 250)[:4000]
        context(
            plain,
            "E2E_A",
            role="é" * 64,
            services='["AD DS", "Сервер 服务器"]',
            owner="o" * 128,
            business_unit="ü" * 128,
            notes=notes,
        )
        stored = query(
            "SELECT CHAR_LENGTH(role), CHAR_LENGTH(owner), business_unit = %s, notes = %s, JSON_EXTRACT(services, '$[1]') FROM agent_asset_context WHERE agent_row_id=%s",
            ("ü" * 128, notes, plain),
        )[0]
        check("the widest values and utf8mb4 text fit", tuple(stored[:4]) == (64, 128, 1, 1), stored[:4])
        check("JSON round-trips", stored[4] == '"Сервер 服务器"', stored[4])
        tag(plain, "E2E_A", "env", "prod")
        tag(plain, "E2E_A", "PCI")
        tag(critical, "E2E_A", "env", "prod")  # another agent may hold the same tag
        check(
            "a tag is stored once per agent, whatever its case",
            refused(
                "INSERT INTO agent_asset_tag (agent_row_id, customer_code, tag_key, tag_value, created_at) VALUES (%s, 'E2E_A', 'ENV', 'PROD', NOW())",
                (plain,),
            )
            == 1062,
        )
        check(
            "a second context for an agent is refused",
            refused(
                "INSERT INTO agent_asset_context (agent_row_id, customer_code, services, version, created_at, updated_at) VALUES (%s, 'E2E_A', '[]', 1, NOW(), NOW())",
                (plain,),
            )
            == 1062,
        )

        query("DELETE FROM agents WHERE id=%s", (critical,))
        check("deleting an agent deletes its tags", count("agent_asset_tag", agent_row_id=critical) == 0)
        check("... and nobody else's", count("agent_asset_tag", agent_row_id=plain) == 2)

        context(moved, "E2E_B", role="Database")
        tag(moved, "E2E_B", "PCI")
        query("UPDATE agents SET customer_code='E2E_A' WHERE id=%s", (moved,))  # the sync moved it
        query("DELETE FROM customers WHERE customer_code='E2E_B'")
        check(
            "deleting a customer deletes what was written for it",
            (count("agent_asset_context", customer_code="E2E_B"), count("agent_asset_tag", customer_code="E2E_B")) == (0, 0),
        )
        check(
            "... and nothing of another customer's",
            (count("agent_asset_context", customer_code="E2E_A"), count("agent_asset_tag", customer_code="E2E_A")) == (1, 2),
        )

        # A hand edit that set the two apart: the downgrade settles them by the criticality.
        query("UPDATE agents SET criticality='Critical', critical_asset=0 WHERE id=%s", (plain,))
        query("UPDATE agents SET criticality='High', critical_asset=1 WHERE id=%s", (moved,))
        version = alembic("downgrade", PREVIOUS)
        check("the downgrade applies", version == PREVIOUS, version)
        check("critical_asset is set from the criticality", flags(plain, moved) == [1, 0], flags(plain, moved))
        check("the tables, the column and its index are gone", present() == (set(), False, False), present())

        version = alembic("upgrade", REVISION)
        check("the upgrade runs again", version == REVISION and present() == (set(TABLES), True, True), version)
        check("... backfilling from critical_asset", criticality(plain, moved) == ["Critical", None])
        check("... still matching the models", model_differences() == [])
    finally:
        stop()


def main() -> int:
    for image, platform in SERVERS:
        run(image, platform)
    failed = [name for name, passed in results if not passed]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
