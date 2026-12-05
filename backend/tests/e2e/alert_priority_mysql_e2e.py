"""E2E for #1412 (an alert's priority from the criticality of its assets' agents) on real MySQL 8.0 and 8.4.
NOT collected by pytest: run by hand. It needs Docker, starts its own throwaway servers on
127.0.0.1:13319 and removes them after.

    cd backend && PYTHONPATH=$PWD ../.venv/bin/python tests/e2e/alert_priority_mysql_e2e.py

About 20 minutes (``mysql:8.0.46-debian`` has no arm64 build, so on Apple silicon it runs emulated).
``E2E_ALERTS`` sets how many alerts the bulk holds (default 100000); ``E2E_SERVERS=8.4`` runs one server.

What it proves, on ``mysql:8.0.46-debian`` (docker-compose.yml's image before MySQL 8.4) and on
``mysql:8.4.13`` at its defaults:
- migration f1412a0b1c2d on 100,000 alerts' assets written as CoPilot wrote them: the table isn't
  copied (its InnoDB table id stays), no row is written, the columns, indexes and foreign key match the
  model (Alembic's own comparison finds nothing to change), MySQL kept no index of its own for the key,
  which sets NULL and is enforced;
- the matching job on MySQL: the assets never matched, newest first (an agent id with its host name, a
  host name whatever its case, a Velociraptor client id, ambiguous, none, another customer's host never),
  then the answers the bulk was generated with; an agent moved to another customer stops counting
  at once and its open alerts' assets are unmatched at their next check (a closed alert's never); deleting
  an agent sets its assets' agent to NULL;
- the priority in SQL agrees with the one every response carries on every fixture alert and on a sample
  of the bulk, the customer codes MySQL's collation calls equal and Python doesn't included (another case
  counts; an accent or a trailing space doesn't);
- the list sorted and filtered by priority, and its total, through the real services: the order, each
  priority's count, a scoped and tag-restricted analyst's visibility; EXPLAIN of what they send (the
  per-alert lookup is an index lookup on the asset's alert and the agent's primary key; the job's queries
  read an index in order, no sort) and how long they take;
- the downgrade removes the key, the indexes and the columns; the upgrade runs again.
"""

import asyncio
import os
import random
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

PORT = 13319
os.environ.setdefault("MYSQL_URL", f"127.0.0.1:{PORT}")
os.environ.setdefault("MYSQL_USER", "copilot")
os.environ.setdefault("MYSQL_PASSWORD", "e2epass")
os.environ.setdefault("MYSQL_ROOT_PASSWORD", "e2eroot")
os.environ.setdefault("JWT_SECRET", "e2e-test-secret-not-the-default")
os.environ.pop("DEFAULT_ALERT_SEVERITY", None)  # the default severity, High
assert os.environ["MYSQL_URL"] == f"127.0.0.1:{PORT}", "refusing to run against anything but this script's own server"

import pymysql  # noqa: E402
from sqlalchemy import column as sa_column  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy import event  # noqa: E402
from sqlalchemy import insert  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy import table as sa_table  # noqa: E402
from sqlalchemy import types as sa_types  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

import app.auth.models.users  # noqa: E402,F401  (registers user, role and the access tables)
import app.db.universal_models  # noqa: E402,F401  (registers agents and customers)
from alembic import command  # noqa: E402
from alembic.autogenerate import compare_metadata  # noqa: E402
from alembic.config import Config  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402
from app.agents.asset_context.services.agent_match import rematch_assets  # noqa: E402
from app.db.db_session import SQLALCHEMY_DATABASE_URI  # noqa: E402
from app.incidents.models import Alert  # noqa: E402
from app.incidents.services.alert_priority import asset_facts  # noqa: E402
from app.incidents.services.alert_priority import decide  # noqa: E402
from app.incidents.services.alert_priority import priority_number_sql  # noqa: E402
from app.incidents.services.db_operations import (  # noqa: E402
    alert_visibility_filters_for_user,
)
from app.incidents.services.db_operations import (  # noqa: E402
    alerts_total_multiple_filters,
)
from app.incidents.services.db_operations import (  # noqa: E402
    list_alerts_multiple_filters,
)

BACKEND = Path(__file__).resolve().parents[2]
REVISION, PREVIOUS = "f1412a0b1c2d", "e1410a0b1c2d"
SERVERS = [
    ("mysql:8.0.46-debian", "linux/amd64"),
    ("mysql:8.4.13", None),
]
if os.environ.get("E2E_SERVERS"):
    SERVERS = [server for server in SERVERS if server[0].split(":")[1].startswith(os.environ["E2E_SERVERS"])]
CONTAINER, VOLUME = "copilot-e2e-alert-priority", "copilot-e2e-alert-priority"
ROOT = {"host": "127.0.0.1", "port": PORT, "user": "root", "password": os.environ["MYSQL_ROOT_PASSWORD"]}
APP = {"host": "127.0.0.1", "port": PORT, "user": "copilot", "password": os.environ["MYSQL_PASSWORD"], "database": "copilot"}
URL = SQLALCHEMY_DATABASE_URI.replace("+aiomysql", "+pymysql")
TABLE = "incident_management_asset"
COLUMNS = ("agent_row_id", "agent_match", "agent_matched_at")
OUR_INDEXES = {"ix_incident_management_asset_agent_row_id", "ix_incident_management_asset_agent_matched_at"}

N = int(os.environ.get("E2E_ALERTS", "100000"))
CUSTOMERS = ("E2E_A", "E2E_B", "E2E_C")
AGENTS_PER_CUSTOMER = 1000
LEVELS, LEVEL_WEIGHTS = ("Critical", "High", "Medium", "Low", None), (5, 15, 30, 15, 35)
SEVERITIES, SEVERITY_WEIGHTS = ("Critical", "High", "Medium", "Low", "Informational", None), (5, 20, 30, 25, 10, 10)
#: The newest bulk assets the job matches itself; the older ones are stored with the answers they were
#: generated with, as the job would store them.
JOB_MATCHED = 2000
T0 = datetime(2026, 11, 1, 8, 0, 0)

# id, customer, agent id, host name, criticality, Velociraptor client id
FIXTURE_AGENTS = [
    (1, "E2E_A", "001", "crit-host", "Critical", "C.1111111111111111"),
    (2, "E2E_A", "002", "high-host", "High", None),
    (3, "E2E_A", "003", "low-host", "Low", None),
    (4, "E2E_A", "004", "low-host-2", "Low", None),
    (5, "E2E_A", "005", "unset-host", None, None),
    (6, "E2E_A", "006", "dup-host", "Critical", None),
    (7, "E2E_A", "007", "Dup-Host", "High", None),
    (8, "E2E_A", "008", "moved-host", "Critical", None),
    (9, "E2E_A", "009", "gone-host", "Critical", None),
    (10, "E2E_B", "001", "shared-host", "Critical", None),
]
# key: customer, severity, status, assets as (host name, agent id, client id); the priority and each
# asset's (agent row, how) once the job has matched them.
FIXTURE_ALERTS = {
    "agent id": ("E2E_A", "High", "OPEN", [("crit-host", "001", None)], "P1", [(1, "agent_id")]),
    "host name": ("E2E_A", "High", "OPEN", [("CRIT-HOST", None, None)], "P1", [(1, "hostname")]),
    "client id": ("E2E_A", "High", "OPEN", [("renamed-box", None, "C.1111111111111111")], "P1", [(1, "velociraptor_id")]),
    "low": ("E2E_A", "High", "OPEN", [("low-host", None, None)], "P3", [(3, "hostname")]),
    "all low": ("E2E_A", "High", "OPEN", [("low-host", None, None), ("low-host-2", None, None)], "P3", [(3, "hostname"), (4, "hostname")]),
    "low and not set": (
        "E2E_A",
        "High",
        "OPEN",
        [("low-host", None, None), ("unset-host", None, None)],
        "P2",
        [(3, "hostname"), (5, "hostname")],
    ),
    "low and no agent": (
        "E2E_A",
        "High",
        "OPEN",
        [("low-host", None, None), ("ghost", None, None)],
        "P2",
        [(3, "hostname"), (None, "none")],
    ),
    "ambiguous": ("E2E_A", "High", "OPEN", [("dup-host", None, None)], "P2", [(None, "ambiguous")]),
    "another customer's host": ("E2E_A", "High", "OPEN", [("shared-host", "001", None)], "P2", [(None, "none")]),
    "moved": ("E2E_A", "High", "OPEN", [("moved-host", None, None)], "P1", [(8, "hostname")]),
    "moved, closed": ("E2E_A", "High", "CLOSED", [("moved-host", None, None)], "P1", [(8, "hostname")]),
    "gone": ("E2E_A", "High", "OPEN", [("gone-host", None, None)], "P1", [(9, "hostname")]),
    "code in another case": ("e2e_a", "High", "OPEN", [("crit-host", None, None)], "P1", [(1, "hostname")]),
    "code with an accent": ("E2E_Á", "High", "OPEN", [("crit-host", None, None)], "P2", None),
    "code with a trailing space": ("E2E_A ", "High", "OPEN", [("crit-host", None, None)], "P2", None),
    "no asset": ("E2E_A", "Medium", "OPEN", [], "P3", []),
    "informational, low": ("E2E_A", "Informational", "OPEN", [("low-host", None, None)], "P5", [(3, "hostname")]),
    "critical, critical": ("E2E_A", "Critical", "OPEN", [("crit-host", None, None)], "P1", [(1, "hostname")]),
    "no severity": ("E2E_A", None, "OPEN", [("crit-host", None, None)], "P1", [(1, "hostname")]),
    "B's critical host": ("E2E_B", "Low", "OPEN", [("shared-host", None, None)], "P3", [(10, "hostname")]),
}

results = []


def check(name, passed, detail=""):
    results.append((name, passed))
    print(f"  {'PASS' if passed else 'FAIL'}  {name}" + (f"  [{detail}]" if detail != "" else ""))


def note(text):
    print(f"        {text}")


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
    """None if ``sql`` runs as the app's user, else the MySQL error number."""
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


def bulk(table, rows, batch=5000):
    """Insert ``rows`` (dicts with the same keys), filling every NOT NULL column without a server default
    that they leave out as the model declares it. Columns added after ``PREVIOUS`` must not be named."""
    if not rows:
        return
    model = SQLModel.metadata.tables[table]
    given = list(rows[0])
    later = set(COLUMNS) if table == TABLE else set()
    required = [
        column
        for column in model.columns
        if not column.nullable
        and column.server_default is None
        and not column.primary_key
        and column.name not in given
        and column.name not in later
    ]
    fixed = {column.name: fill(column) for column in required}
    # A bare table of just these columns: the model's own would also write the columns it gives a
    # default to, the ones this revision adds among them. SQLAlchemy quotes the names and binds the values.
    target = sa_table(table, *(sa_column(name) for name in [*fixed, *given]))
    engine = create_engine(URL)
    try:
        with engine.begin() as conn:
            for index in range(0, len(rows), batch):
                conn.execute(insert(target), [{**fixed, **row} for row in rows[index : index + batch]])
    finally:
        engine.dispose()


def aio(work):
    """``work(session, engine)`` on a fresh engine with the app's driver (aiomysql); its result."""

    async def inner():
        engine = create_async_engine(SQLALCHEMY_DATABASE_URI)
        try:
            async with AsyncSession(engine, expire_on_commit=False) as session:
                return await work(session, engine)
        finally:
            await engine.dispose()

    return asyncio.run(inner())


def captured(engine):
    """The statements ``engine`` sends from now on, with their parameters."""
    statements = []
    event.listen(
        engine.sync_engine,
        "before_cursor_execute",
        lambda conn, cursor, statement, parameters, context, many: statements.append((statement, parameters)),
    )
    return statements


def explain(statement, parameters):
    return query("EXPLAIN FORMAT=TREE " + statement, parameters)[0][0]


def model_differences():
    """Alembic's comparison of the ``Asset`` model with the database, for the three new columns, their
    indexes and the foreign key."""

    def ours(obj, name, type_, reflected, compare_to):
        table = (
            name
            if type_ == "table"
            else getattr(getattr(obj, "table", None), "name", None) or getattr(getattr(obj, "parent", None), "name", None)
        )
        if table != TABLE:
            return False
        if type_ == "table":
            return True
        if type_ == "column":
            return name in COLUMNS
        if type_ == "index":
            return name in OUR_INDEXES
        if type_ == "foreign_key_constraint":
            return [column.name for column in obj.columns] == ["agent_row_id"]
        return False

    engine = create_engine(URL)
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(conn, opts={"include_object": ours, "compare_type": True, "compare_server_default": True})
            return compare_metadata(context, SQLModel.metadata)
    finally:
        engine.dispose()


def table_id():
    return query("SELECT TABLE_ID FROM information_schema.INNODB_TABLES WHERE NAME = %s", (f"copilot/{TABLE}",), who=ROOT)[0][0]


def present():
    columns = {
        row[0]
        for row in query(
            "SELECT column_name FROM information_schema.columns WHERE table_schema='copilot' AND table_name=%s AND column_name IN %s",
            (TABLE, COLUMNS),
        )
    }
    indexes = {
        row[0]
        for row in query(
            "SELECT DISTINCT index_name FROM information_schema.statistics WHERE table_schema='copilot' AND table_name=%s",
            (TABLE,),
        )
    }
    keys = query(
        "SELECT constraint_name, referenced_table_name, delete_rule FROM information_schema.referential_constraints "
        "WHERE constraint_schema='copilot' AND table_name=%s AND referenced_table_name='agents'",
        (TABLE,),
    )
    return columns, indexes & OUR_INDEXES, list(keys)


def index_on(column):
    """The indexes of the asset table whose first column is ``column``."""
    return {
        row[0]
        for row in query(
            "SELECT index_name FROM information_schema.statistics WHERE table_schema='copilot' AND table_name=%s AND column_name=%s AND seq_in_index=1",
            (TABLE, column),
        )
    }


# --- the data ---------------------------------------------------------------------------------------


def generate():
    """The bulk (alerts 1..N with their assets, three customers' agents) and the fixture (the newest
    alerts and assets). Returns what the checks need to know about them."""
    rng = random.Random(1412)
    agents = [
        {
            "id": row_id,
            "customer_code": customer,
            "agent_id": agent_id,
            "hostname": host,
            "criticality": level,
            "critical_asset": level == "Critical",
            "velociraptor_id": client,
        }
        for row_id, customer, agent_id, host, level, client in FIXTURE_AGENTS
    ]
    hosts = {}  # (customer, host) -> (agent row, agent id)
    row_id = 1000
    for customer in CUSTOMERS:
        for n in range(AGENTS_PER_CUSTOMER):
            row_id += 1
            level = rng.choices(LEVELS, LEVEL_WEIGHTS)[0]
            host = f"{customer.lower()}-h{n:04d}"
            hosts[(customer, host)] = (row_id, f"{n:04d}")
            agents.append(
                {
                    "id": row_id,
                    "customer_code": customer,
                    "agent_id": f"{n:04d}",
                    "hostname": host,
                    "criticality": level,
                    "critical_asset": level == "Critical",
                    "velociraptor_id": None,
                },
            )

    alerts, assets, tags, expected_agent = [], [], [], {}
    asset_id = 0
    for alert_id in range(1, N + 1):
        customer = CUSTOMERS[rng.randrange(3)]
        alerts.append(
            {
                "id": alert_id,
                "alert_name": f"Bulk alert {alert_id}",
                "alert_description": "e2e",
                "status": rng.choices(("OPEN", "IN_PROGRESS", "CLOSED"), (40, 20, 40))[0],
                "alert_creation_time": T0 + timedelta(seconds=alert_id),
                "customer_code": customer,
                "source": "wazuh",
                "severity": rng.choices(SEVERITIES, SEVERITY_WEIGHTS)[0],
            },
        )
        if customer == "E2E_A" and alert_id % 10 == 0:
            tags.append({"alert_id": alert_id, "tag_id": 1})
        if alert_id % 7 == 0:
            tags.append({"alert_id": alert_id, "tag_id": 2})
        for _ in range(rng.choices((0, 1, 2), (5, 80, 15))[0]):
            asset_id += 1
            if rng.random() < 0.9:
                host = f"{customer.lower()}-h{rng.randrange(AGENTS_PER_CUSTOMER):04d}"
                agent_row, agent_id = hosts[(customer, host)]
                expected_agent[asset_id] = agent_row
                carried = agent_id if rng.random() < 0.5 else None
            else:
                host, carried = f"unknown-{asset_id}", None
                expected_agent[asset_id] = None
            assets.append(_asset(asset_id, alert_id, host, customer, carried, None))
    bulk_assets = asset_id

    fixture = {}
    alert_id = N
    for key, (customer, severity, status, entries, priority, matches) in FIXTURE_ALERTS.items():
        alert_id += 1
        alerts.append(
            {
                "id": alert_id,
                "alert_name": key,
                "alert_description": "e2e",
                "status": status,
                "alert_creation_time": T0 + timedelta(seconds=alert_id),
                "customer_code": customer,
                "source": "wazuh",
                "severity": severity,
            },
        )
        ids = []
        for host, carried, client in entries:
            asset_id += 1
            ids.append(asset_id)
            assets.append(_asset(asset_id, alert_id, host, customer, carried, client))
        fixture[key] = (alert_id, ids)
    return agents, alerts, assets, tags, expected_agent, bulk_assets, fixture


def _asset(asset_id, alert_id, host, customer, agent_id, client):
    return {
        "id": asset_id,
        "alert_linked": alert_id,
        "asset_name": host,
        "alert_context_id": 1,
        "agent_id": agent_id,
        "velociraptor_id": client,
        "customer_code": customer,
        "index_name": "wazuh-alerts-4.x",
        "index_id": f"doc-{asset_id}",
    }


def seed(agents, alerts, assets, tags):
    for code in (*CUSTOMERS,):
        bulk("customers", [{"customer_code": code, "customer_name": code}])
    bulk("agents", agents)
    bulk("incident_management_alertcontext", [{"id": 1, "source": "wazuh"}])
    bulk("incident_management_alert", alerts)
    bulk(TABLE, assets)
    bulk("incident_management_alerttag", [{"id": 1, "tag": "vip"}, {"id": 2, "tag": "noise"}])
    bulk("incident_management_alert_to_tag", tags)
    # A scoped analyst who may see only E2E_A's alerts tagged vip.
    seeded = {row[0] for row in query("SELECT id FROM role")}  # the migrations seed some
    bulk(
        "role",
        [
            role
            for role in ({"id": 1, "name": "admin", "description": "e2e"}, {"id": 2, "name": "analyst", "description": "e2e"})
            if role["id"] not in seeded
        ],
    )
    bulk("user", [{"id": 50, "username": "e2e-analyst", "password": "x" * 60, "email": "analyst@example.invalid", "role_id": 2}])
    bulk("user_customer_access", [{"user_id": 50, "customer_code": "E2E_A"}])
    bulk("user_tag_access", [{"user_id": 50, "tag_id": 1}])
    bulk("incident_management_tag_access_settings", [{"id": 1, "enabled": True, "untagged_alert_behavior": "admin_only"}])


def store_known_matches(assets, expected_agent, up_to_asset, batch=5000):
    """Store the bulk's matches up to ``up_to_asset`` as the job would. Each bulk host name is unique within
    its customer, so the generator knows every answer: they go into a staging table, then onto the assets
    in one update joined on primary keys. (A join on the host names can't use an index: ``agents.hostname``
    is case- and accent-sensitive since migration 76f5e57eb47a and the asset's name isn't, and comparing
    them as bytes took longer than the whole run on the emulated 8.0.)"""
    rows = [
        {
            "asset_id": asset["id"],
            "agent_row_id": expected_agent[asset["id"]],
            "agent_match": "none" if expected_agent[asset["id"]] is None else ("agent_id" if asset["agent_id"] else "hostname"),
        }
        for asset in assets
        if asset["id"] <= up_to_asset
    ]
    staging = "e2e_known_match"
    query(f"CREATE TABLE {staging} (asset_id INT PRIMARY KEY, agent_row_id INT NULL, agent_match VARCHAR(16) NOT NULL)")
    try:
        target = sa_table(staging, sa_column("asset_id"), sa_column("agent_row_id"), sa_column("agent_match"))
        engine = create_engine(URL)
        try:
            with engine.begin() as conn:
                for index in range(0, len(rows), batch):
                    conn.execute(insert(target), rows[index : index + batch])
        finally:
            engine.dispose()
        query(
            f"""UPDATE {TABLE} AS s JOIN {staging} AS m ON m.asset_id = s.id
            SET s.agent_row_id = m.agent_row_id, s.agent_match = m.agent_match, s.agent_matched_at = UTC_TIMESTAMP()""",
        )
    finally:
        query(f"DROP TABLE {staging}")


def stored(asset_ids):
    rows = query(f"SELECT id, agent_row_id, agent_match, agent_matched_at FROM {TABLE} WHERE id IN %s", (tuple(asset_ids),))
    return {row[0]: row[1:] for row in rows}


# --- the priority, both ways ------------------------------------------------------------------------


async def both_ways(session, alert_ids):
    """Each alert's priority as SQL sorts and filters by it, and as its responses carry it (Python)."""
    rows = (
        await session.execute(
            select(Alert.id, Alert.severity, Alert.customer_code, priority_number_sql(Alert)).where(Alert.id.in_(alert_ids)),
        )
    ).all()
    facts = await asset_facts({row[0]: row[2] for row in rows}, session)
    return {row[0]: (f"P{row[3]}", decide(row[1], facts[row[0]]).priority) for row in rows}


async def all_numbers(session):
    started = time.perf_counter()
    rows = (await session.execute(select(Alert.id, Alert.customer_code, priority_number_sql(Alert)))).all()
    return {row[0]: (row[2], row[1]) for row in rows}, time.perf_counter() - started


async def timed(call, repeat=3):
    """The call's result and its best time over ``repeat`` runs (the first warms the buffer pool)."""
    best, result = None, None
    for _ in range(repeat):
        started = time.perf_counter()
        result = await call()
        elapsed = time.perf_counter() - started
        best = elapsed if best is None else min(best, elapsed)
    return result, best


def subquery_part(plan):
    """The lines of a FORMAT=TREE plan below its dependent subquery (the per-alert priority lookup)."""
    lines = plan.splitlines()
    for index, line in enumerate(lines):
        if "dependent" in line and "subquery" in line.lower():
            depth = len(line) - len(line.lstrip())
            body = []
            for following in lines[index + 1 :]:
                if len(following) - len(following.lstrip()) <= depth:
                    break
                body.append(following)
            return "\n".join(body)
    return ""


# --- one server -------------------------------------------------------------------------------------


def run(image, platform):
    print(f"\n{image}  ({N} bulk alerts)")
    emulated = platform is not None
    start(image, platform)
    try:
        version = alembic("upgrade", PREVIOUS)
        check("the chain applies up to the revision before", version == PREVIOUS, version)

        agents, alerts, assets, tags, expected_agent, bulk_assets, fixture = generate()
        started = time.perf_counter()
        seed(agents, alerts, assets, tags)
        note(f"seeded {len(alerts)} alerts, {len(assets)} assets, {len(agents)} agents in {time.perf_counter() - started:.1f}s")

        before = table_id()
        started = time.perf_counter()
        version = alembic("upgrade", REVISION)
        took = time.perf_counter() - started
        check("this revision applies", version == REVISION, f"{took:.1f}s")
        check("the table isn't copied: its InnoDB table id stays", table_id() == before, (before, table_id()))
        written = query(
            f"SELECT COUNT(*) FROM {TABLE} WHERE agent_row_id IS NOT NULL OR agent_match IS NOT NULL OR agent_matched_at IS NOT NULL",
        )[0][0]
        check("no row is written: every asset waits for the job", written == 0, written)
        differences = model_differences()
        check("the columns, indexes and foreign key match the model", differences == [], repr(differences)[:400])
        columns, indexes, keys = present()
        check(
            "the three columns and both indexes are there",
            (columns, indexes) == (set(COLUMNS), OUR_INDEXES),
            (sorted(columns), sorted(indexes)),
        )
        check("one key to agents, which sets NULL", [key[1:] for key in keys] == [("agents", "SET NULL")], keys)
        check(
            "MySQL kept no index of its own for the key",
            index_on("agent_row_id") == {"ix_incident_management_asset_agent_row_id"},
            index_on("agent_row_id"),
        )
        unknown = refused(
            f"INSERT INTO {TABLE} (alert_linked, asset_name, alert_context_id, customer_code, index_name, index_id, agent_row_id) "
            "VALUES (1, 'x', 1, 'E2E_A', 'i', 'd', 99999999)",
        )
        check("the key is enforced: an agent that doesn't exist is refused", unknown == 1452, unknown)
        if image.startswith("mysql:8.4"):
            restricted = query("SELECT @@GLOBAL.restrict_fk_on_non_standard_key", who=ROOT)[0][0]
            check("8.4 ran at its default (foreign keys to a non-standard key restricted)", restricted == 1, restricted)

        # Before the job: no asset counts, so every alert has its severity's priority, both ways.
        fixture_ids = [alert_id for alert_id, _ in fixture.values()]
        ways = aio(lambda s, e: both_ways(s, fixture_ids))
        unmatched = {key: ways[alert_id] for key, (alert_id, _) in fixture.items()}
        starting = {"Critical": "P1", "High": "P2", "Medium": "P3", "Low": "P4", "Informational": "P5", None: "P2"}
        check(
            "before the job every alert has its severity's priority, in SQL as in Python",
            all(sql == python == starting[FIXTURE_ALERTS[key][1]] for key, (sql, python) in unmatched.items()),
            {key: value for key, value in unmatched.items() if not value[0] == value[1] == starting[FIXTURE_ALERTS[key][1]]},
        )

        # --- the job --------------------------------------------------------------------------------
        store_known_matches(assets, expected_agent, bulk_assets - JOB_MATCHED)

        async def job(session, engine):
            statements = captured(engine)
            started = time.perf_counter()
            first = await rematch_assets(session)
            took = time.perf_counter() - started
            second = await rematch_assets(session)
            return first, took, second, statements

        first, took, second, statements = aio(job)
        fixture_assets = [asset for _, ids in fixture.values() for asset in ids]
        check(
            "the job's first run takes the assets never matched, newest first, a batch at a time",
            (first.checked, first.failed, second.checked) == (2000, 0, len(fixture_assets) + JOB_MATCHED - 2000),
            f"{first}, then {second}; the first in {took:.2f}s",
        )
        left = query(f"SELECT COUNT(*) FROM {TABLE} WHERE agent_matched_at IS NULL")[0][0]
        check("... then none is left", left == 0, left)
        found = stored(fixture_assets)
        wrong = {}
        for key, (alert_id, ids) in fixture.items():
            want = FIXTURE_ALERTS[key][5]
            got = [found[asset][:2] for asset in ids]
            if want is not None and got != want:
                wrong[key] = (got, want)
        check("each fixture asset is matched among its alert's customer's agents only", not wrong, wrong)
        note(
            f"an accent: {[found[a][:2] for a in fixture['code with an accent'][1]]}; a trailing space: {[found[a][:2] for a in fixture['code with a trailing space'][1]]} (stored; neither counts)",
        )
        job_assets = list(range(bulk_assets - JOB_MATCHED + 1, bulk_assets + 1))
        found = stored(job_assets)
        check(
            "the job gives the bulk's assets the answers they were generated with",
            all(found[asset][0] == expected_agent[asset] for asset in job_assets),
            sum(found[asset][0] != expected_agent[asset] for asset in job_assets),
        )
        never = next(statement for statement in statements if "agent_matched_at IS NULL" in statement[0])
        stale = next(statement for statement in statements if "agent_matched_at <" in statement[0])
        never_plan, stale_plan = explain(*never), explain(*stale)
        check(
            "the job's never-matched query reads the index in order, no sort",
            "ix_incident_management_asset_agent_matched_at" in never_plan and "Sort" not in never_plan,
            never_plan.replace("\n", " | ")[:300],
        )
        check(
            "... and so does its recheck of open alerts",
            "ix_incident_management_asset_agent_matched_at" in stale_plan and "Sort" not in stale_plan,
            stale_plan.replace("\n", " | ")[:300],
        )

        ways = aio(lambda s, e: both_ways(s, fixture_ids))
        got = {key: ways[alert_id] for key, (alert_id, _) in fixture.items()}
        check(
            "the priority in SQL agrees with every response's, and with what each fixture alert should be",
            all(sql == python == FIXTURE_ALERTS[key][4] for key, (sql, python) in got.items()),
            {key: (value, FIXTURE_ALERTS[key][4]) for key, value in got.items() if not value[0] == value[1] == FIXTURE_ALERTS[key][4]},
        )

        # An agent moved to another customer stops counting at once; its open alerts' assets are
        # unmatched at their next check, a closed alert's never.
        query("UPDATE agents SET customer_code='E2E_B' WHERE id=8")
        ways = aio(lambda s, e: both_ways(s, [fixture["moved"][0], fixture["moved, closed"][0]]))
        check(
            "an agent moved to another customer stops counting at once",
            list(ways.values()) == [("P2", "P2"), ("P2", "P2")],
            ways,
        )
        old = "2001-01-01 00:00:00"
        query(f"UPDATE {TABLE} SET agent_matched_at=%s WHERE id IN %s", (old, tuple(fixture_assets)))
        recheck = aio(lambda s, e: rematch_assets(s, new_batch=0))
        moved, closed = fixture["moved"][1][0], fixture["moved, closed"][1][0]
        found = stored([moved, closed])
        check(
            "the next check unmatches the open alert's asset and leaves the closed one's",
            found[moved][:2] == (None, "none") and found[closed][:2] == (8, "hostname") and str(found[closed][2]) == old,
            (found, recheck),
        )
        query("DELETE FROM agents WHERE id=9")
        gone = fixture["gone"][1][0]
        found = stored([gone])
        ways = aio(lambda s, e: both_ways(s, [fixture["gone"][0]]))
        check(
            "deleting an agent sets its assets' agent to NULL (the key's SET NULL), and the priority follows",
            found[gone][0] is None and list(ways.values()) == [("P2", "P2")],
            (found, ways),
        )

        # --- the bulk: the priority both ways, the list, its count, EXPLAIN and times -----------------
        numbers, all_took = aio(lambda s, e: all_numbers(s))
        note(f"every alert's priority in SQL ({len(numbers)} alerts) in {all_took:.2f}s")
        sample = random.Random(7).sample(range(1, N + 1), min(2000, N))
        ways = aio(lambda s, e: both_ways(s, sample))
        disagree = {alert_id: value for alert_id, value in ways.items() if value[0] != value[1]}
        check(f"the priority in SQL agrees with every response's on {len(sample)} bulk alerts", not disagree, list(disagree.items())[:5])

        by_priority = Counter(number for number, _ in numbers.values())
        note(f"bulk priorities: {dict(sorted(by_priority.items()))}")
        expected_order = sorted(numbers, key=lambda alert_id: (numbers[alert_id][0], -alert_id))

        async def lists(session, engine):
            statements = captured(engine)
            out = {}
            out["by id"] = await timed(lambda: list_alerts_multiple_filters(session, page=1, page_size=25, visibility=[]))
            out["by priority"] = await timed(
                lambda: list_alerts_multiple_filters(session, page=1, page_size=25, visibility=[], sort_by="priority"),
            )
            out["by priority, page 3"] = await timed(
                lambda: list_alerts_multiple_filters(session, page=3, page_size=25, visibility=[], sort_by="priority"),
            )
            out["P1"] = await timed(lambda: list_alerts_multiple_filters(session, page=1, page_size=25, visibility=[], priority=[1]))
            out["A's P1-P2 by priority"] = await timed(
                lambda: list_alerts_multiple_filters(
                    session,
                    page=1,
                    page_size=25,
                    visibility=[],
                    priority=[1, 2],
                    customer_codes=["E2E_A"],
                    sort_by="priority",
                ),
            )
            out["total"] = await timed(lambda: alerts_total_multiple_filters(session, visibility=[]))
            out["total P1-P2"] = await timed(lambda: alerts_total_multiple_filters(session, visibility=[], priority=[1, 2]))
            for number in range(1, 6):
                out[f"total P{number}"] = (await alerts_total_multiple_filters(session, visibility=[], priority=[number]), None)
            analyst = SimpleNamespace(id=50, role_id=2, username="e2e-analyst")
            visibility = await alert_visibility_filters_for_user(analyst, session)
            out["analyst by priority"] = await timed(
                lambda: list_alerts_multiple_filters(session, page=1, page_size=25, visibility=visibility, sort_by="priority"),
            )
            out["analyst total P1-P2"] = await timed(lambda: alerts_total_multiple_filters(session, visibility=visibility, priority=[1, 2]))
            return out, statements

        out, statements = aio(lists)
        ids = lambda name: [alert.id for alert in out[name][0]]  # noqa: E731
        check(
            "sorted by priority: P1 first, newest first within each (page 1)",
            ids("by priority") == expected_order[:25],
            ids("by priority")[:5],
        )
        check("... and page 3", ids("by priority, page 3") == expected_order[50:75])
        check(
            "... each listed alert's own priority in that order",
            [alert.priority for alert in out["by priority"][0]] == [f"P{numbers[i][0]}" for i in expected_order[:25]],
        )
        p1 = sorted((alert_id for alert_id, (number, _) in numbers.items() if number == 1), reverse=True)
        check("filtered to P1, newest first", ids("P1") == p1[:25], ids("P1")[:5])
        # The customer filter as MySQL reads it (its collation folds case and accents): the priority is what's checked here.
        a = {row[0] for row in query("SELECT id FROM incident_management_alert WHERE customer_code IN ('E2E_A')")}
        a_p12 = [alert_id for alert_id in expected_order if numbers[alert_id][0] in (1, 2) and alert_id in a]
        check("filtered to E2E_A's P1 and P2, sorted by priority", ids("A's P1-P2 by priority") == a_p12[:25])
        check(
            "each priority's total is its count, and they add up to the total",
            all(out[f"total P{n}"][0] == by_priority.get(n, 0) for n in range(1, 6))
            and sum(out[f"total P{n}"][0] for n in range(1, 6)) == out["total"][0],
            {n: (out[f"total P{n}"][0], by_priority.get(n, 0)) for n in range(1, 6)},
        )
        check("the P1-P2 total", out["total P1-P2"][0] == by_priority.get(1, 0) + by_priority.get(2, 0), out["total P1-P2"][0])
        vip = {row[0] for row in query("SELECT alert_id FROM incident_management_alert_to_tag WHERE tag_id=1")}
        visible = [alert_id for alert_id in expected_order if alert_id in vip and alert_id in a]
        check(
            "a scoped, tag-restricted analyst's list and total hold only what they may see",
            ids("analyst by priority") == visible[:25] and out["analyst total P1-P2"][0] == sum(numbers[i][0] in (1, 2) for i in visible),
            (ids("analyst by priority")[:3], visible[:3], out["analyst total P1-P2"][0]),
        )

        for name in (
            "by id",
            "by priority",
            "P1",
            "A's P1-P2 by priority",
            "total",
            "total P1-P2",
            "analyst by priority",
            "analyst total P1-P2",
        ):
            note(f"{name}: {out[name][1]:.3f}s")
        page = next(statement for statement in statements if "alert_priority" in statement[0] and "ORDER BY alert_priority" in statement[0])
        count = next(
            statement for statement in statements if statement[0].lstrip().upper().startswith("SELECT COUNT(*)") and "CASE" in statement[0]
        )
        page_plan, count_plan = explain(*page), explain(*count)
        alert_index = index_on("alert_linked")
        lookup = subquery_part(page_plan)
        check(
            "the per-alert lookup is an index lookup on the asset's alert and the agent's primary key",
            any(f"using {name}" in lookup for name in alert_index) and "using PRIMARY" in lookup and f"Table scan on {TABLE}" not in lookup,
            lookup.replace("\n", " | ")[:400],
        )
        check(
            "... in the count too",
            any(f"using {name}" in subquery_part(count_plan) for name in alert_index) and "using PRIMARY" in subquery_part(count_plan),
        )
        print("        page sorted by priority:\n          " + page_plan.replace("\n", "\n          "))
        print("        count of P1-P2:\n          " + count_plan.replace("\n", "\n          "))
        limit = 30.0 if emulated else 5.0
        slowest = max(
            out[name][1]
            for name in ("by priority", "P1", "A's P1-P2 by priority", "total P1-P2", "analyst by priority", "analyst total P1-P2")
        )
        check(f"every priority query on {N} alerts takes under {limit:.0f}s", slowest < limit, f"{slowest:.2f}s")

        # --- the downgrade --------------------------------------------------------------------------
        version = alembic("downgrade", PREVIOUS)
        check("the downgrade applies", version == PREVIOUS, version)
        check("the key, the indexes and the columns are gone", present() == (set(), set(), []), present())
        version = alembic("upgrade", REVISION)
        check("the upgrade runs again", version == REVISION and present()[0] == set(COLUMNS), version)
        check("... still matching the model", model_differences() == [])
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
