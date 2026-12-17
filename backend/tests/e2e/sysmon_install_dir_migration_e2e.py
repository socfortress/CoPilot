"""E2E for migration e1444a0b1c2d (a customer's own Sysmon install folder, #1444) on real MySQL 8.0.29, 8.0 and 8.4.
NOT collected by pytest: run by hand. It needs Docker, starts its own throwaway servers on 127.0.0.1:13321 and removes
them after.

    cd backend && PYTHONPATH=$PWD ../.venv/bin/python tests/e2e/sysmon_install_dir_migration_e2e.py

A few minutes (``mysql:8.0.46-debian`` has no arm64 build, so on Apple silicon it runs emulated).

What it proves, on ``mysql:8.0.29-oracle`` (the release MySQL withdrew for INSTANT column changes corrupting tables, and
one some labs still run), ``mysql:8.0.46-debian`` (docker-compose.yml's image before MySQL 8.4) and ``mysql:8.4.13``
started without ``--restrict-fk-on-non-standard-key=OFF``:
- the chain applies up to the revision before, with noise statistics rows as CoPilot wrote them: an install folder, none,
  an empty one, and a customer without a row;
- the upgrade moves the folder into ``sysmon_config_customer_settings`` (who and when included), nothing else, and drops
  the stats column without an INSTANT row version (the table is rebuilt in place); the stats rows keep their other values;
- the table matches its model (Alembic's own comparison finds nothing to change, for it and for the stats table), carries
  its own indexes only, and its key cascades; one row per customer, an unknown customer refused, 64 characters fit and 65
  don't;
- deleting a customer deletes its row, and nobody else's;
- the downgrade puts the column back with the folders in it (a customer without a stats row gets one that shares), drops
  the table, and leaves no INSTANT row version either; the upgrade runs again.
"""

import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

PORT = 13321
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

import app.db.universal_models  # noqa: E402,F401  (registers customers and both Sysmon settings tables)
from alembic import command  # noqa: E402
from alembic.autogenerate import compare_metadata  # noqa: E402
from alembic.config import Config  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402
from app.db.db_session import SQLALCHEMY_DATABASE_URI  # noqa: E402

BACKEND = Path(__file__).resolve().parents[2]
REVISION, PREVIOUS = "e1444a0b1c2d", "a1316d3e4f5a"
SERVERS = (
    ("mysql:8.0.29-oracle", None),
    ("mysql:8.0.46-debian", "linux/amd64"),
    ("mysql:8.4.13", None),
)
CONTAINER, VOLUME = "copilot-e2e-sysmon-install-dir", "copilot-e2e-sysmon-install-dir"
ROOT = {"host": "127.0.0.1", "port": PORT, "user": "root", "password": os.environ["MYSQL_ROOT_PASSWORD"]}
APP = {"host": "127.0.0.1", "port": PORT, "user": "copilot", "password": os.environ["MYSQL_PASSWORD"], "database": "copilot"}
URL = SQLALCHEMY_DATABASE_URI.replace("+aiomysql", "+pymysql")
TABLE, STATS = "sysmon_config_customer_settings", "sysmon_stats_customer_settings"
WHEN = datetime(2026, 11, 1, 8, 0, 0)
# The migrations give these columns a server default the models leave to Python (d7a4c2e91b3f did for the stats table,
# this revision for its own updated_at, alike). Known and harmless: CoPilot always writes them. Any other difference fails.
SERVER_DEFAULTS_ONLY_IN_MIGRATIONS = {(TABLE, "updated_at"), (STATS, "sharing_enabled"), (STATS, "updated_at")}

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


def fill(column):
    """A value for a required column: the model's own default when it is a plain value, else one of its type."""
    if column.default is not None and column.default.is_scalar:
        return column.default.arg
    kind = getattr(column.type, "impl", column.type)  # a TypeDecorator (SQLModel's AutoString) wraps its storage type
    if isinstance(kind, sa_types.DateTime):
        return WHEN
    if isinstance(kind, (sa_types.Integer, sa_types.Numeric, sa_types.Boolean)):
        return 0
    if isinstance(kind, sa_types.JSON):
        return "[]"
    return "e2e"


def customer(code):
    """A customers row, every NOT NULL column without a server default filled as its model declares it."""
    overrides = {"customer_code": code, "customer_name": f"Customer {code}"}
    model = SQLModel.metadata.tables["customers"]
    required = [
        column
        for column in model.columns
        if not column.nullable and column.server_default is None and not column.primary_key and column.name not in overrides
    ]
    values = {**{column.name: fill(column) for column in required}, **overrides}
    names = ", ".join(f"`{name}`" for name in values)
    query(f"INSERT INTO customers ({names}) VALUES ({', '.join(['%s'] * len(values))})", list(values.values()))


def stats_row(code, sharing, install_dir, updated_by=None):
    """A noise statistics row as CoPilot wrote it before this revision (its own_domains hint included)."""
    query(
        f"INSERT INTO {STATS} (customer_code, sharing_enabled, install_dir_name, own_domains, updated_at, updated_by) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (code, sharing, install_dir, '["corp.example"]', WHEN, updated_by),
    )


def folder(code, name, updated_by=None):
    query(
        f"INSERT INTO {TABLE} (customer_code, install_dir_name, updated_at, updated_by) VALUES (%s, %s, NOW(), %s)",
        (code, name, updated_by),
    )


def folders():
    return sorted(query(f"SELECT customer_code, install_dir_name, updated_at, updated_by FROM {TABLE}"))


def stats_column():
    return query(
        "SELECT COUNT(*) FROM information_schema.columns WHERE table_schema='copilot' AND table_name=%s AND column_name='install_dir_name'",
        (STATS,),
    )[0][0]


def table_present():
    return query("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='copilot' AND table_name=%s", (TABLE,))[0][0]


def row_versions(table):
    """InnoDB's count of INSTANT column changes the table's rows still carry (MySQL 8.0.29 and later): a rebuild sets 0."""
    rows = query("SELECT total_row_versions FROM information_schema.innodb_tables WHERE name=%s", (f"copilot/{table}",), who=ROOT)
    return rows[0][0] if rows else None


def indexes(table):
    return {
        row[0]
        for row in query(
            "SELECT DISTINCT index_name FROM information_schema.statistics WHERE table_schema='copilot' AND table_name=%s",
            (table,),
        )
    }


def _known(difference):
    """A column's server default that only the migration sets (SERVER_DEFAULTS_ONLY_IN_MIGRATIONS)."""
    return isinstance(difference, list) and all(
        change[0] == "modify_default" and (change[2], change[3]) in SERVER_DEFAULTS_ONLY_IN_MIGRATIONS for change in difference
    )


def model_differences():
    """Alembic's comparison of the models with the database, for the two Sysmon settings tables, but the known defaults."""

    def ours(obj, name, type_, reflected, compare_to):
        table = name if type_ == "table" else getattr(getattr(obj, "table", None), "name", None)
        return table in (TABLE, STATS)

    engine = create_engine(URL)
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(conn, opts={"include_object": ours, "compare_type": True, "compare_server_default": True})
            return [difference for difference in compare_metadata(context, SQLModel.metadata) if not _known(difference)]
    finally:
        engine.dispose()


def run(image, platform):
    print(f"\n{image}")
    start(image, platform)
    try:
        if image.startswith("mysql:8.4"):
            restricted = query("SELECT @@GLOBAL.restrict_fk_on_non_standard_key", who=ROOT)[0][0]
            check("8.4 runs at its default: foreign keys to a non-standard key restricted", restricted == 1, restricted)

        version = alembic("upgrade", PREVIOUS)
        check("the chain applies up to the revision before", version == PREVIOUS, version)
        for code in ("E2E_A", "E2E_B", "E2E_C", "E2E_D", "E2E_E"):
            customer(code)
        stats_row("E2E_A", 0, "zeta-edr", updated_by=7)
        stats_row("E2E_B", 1, None)
        stats_row("E2E_C", 1, "")

        # The probe that tells an INSTANT drop from a rebuild, on this server. With a row in it: for a plain DROP COLUMN,
        # 8.4 rebuilds an empty table (8.0.29 doesn't).
        query("CREATE TABLE e2e_probe (id INT PRIMARY KEY, a INT, b INT)")
        query("INSERT INTO e2e_probe VALUES (1, 1, 1)")
        query("ALTER TABLE e2e_probe DROP COLUMN b")
        instant = row_versions("e2e_probe")
        query("DROP TABLE e2e_probe")
        check("the probe: a plain DROP COLUMN on a table with rows is INSTANT here, and counted", instant == 1, instant)

        version = alembic("upgrade", REVISION)
        check("this revision applies", version == REVISION, version)
        check(
            "the folder moved, with who and when; no row for none or an empty one",
            folders() == [("E2E_A", "zeta-edr", WHEN, 7)],
            folders(),
        )
        check("the stats column is gone", stats_column() == 0)
        check("... dropped by a rebuild, never INSTANT", row_versions(STATS) == 0, row_versions(STATS))
        kept = sorted(query(f"SELECT customer_code, sharing_enabled, own_domains, updated_at, updated_by FROM {STATS}"))
        check(
            "the stats rows keep their other values",
            [(code, sharing, updated_at, updated_by) for code, sharing, _, updated_at, updated_by in kept]
            == [("E2E_A", 0, WHEN, 7), ("E2E_B", 1, WHEN, None), ("E2E_C", 1, WHEN, None)]
            and all(domains == '["corp.example"]' for _, _, domains, _, _ in kept),
            kept,
        )
        differences = model_differences()
        check("both tables match their models", differences == [], repr(differences)[:400])
        found = indexes(TABLE)
        check(
            "the table carries its own indexes only (none MySQL made for the key)",
            found == {"PRIMARY", f"ix_{TABLE}_customer_code"},
            sorted(found),
        )
        rules = query(
            "SELECT referenced_table_name, delete_rule FROM information_schema.referential_constraints "
            "WHERE constraint_schema='copilot' AND table_name=%s",
            (TABLE,),
        )
        check("its key cascades from the customer", [tuple(r) for r in rules] == [("customers", "CASCADE")], rules)

        check("one row per customer", refused(f"INSERT INTO {TABLE} (customer_code, install_dir_name) VALUES ('E2E_A', 'again')") == 1062)
        check(
            "an unknown customer is refused",
            refused(f"INSERT INTO {TABLE} (customer_code, install_dir_name) VALUES ('NOBODY', 'x')") == 1452,
        )
        folder("E2E_D", "msp-edr", updated_by=9)
        folder("E2E_E", "e" * 64)
        check("64 characters fit", query(f"SELECT CHAR_LENGTH(install_dir_name) FROM {TABLE} WHERE customer_code='E2E_E'")[0][0] == 64)
        check(
            "65 don't",
            refused(f"UPDATE {TABLE} SET install_dir_name=%s WHERE customer_code='E2E_E'", ("e" * 65,)) == 1406,
        )
        query("DELETE FROM customers WHERE customer_code='E2E_E'")
        check(
            "deleting a customer deletes its row, and nobody else's",
            [row[0] for row in folders()] == ["E2E_A", "E2E_D"],
            [row[0] for row in folders()],
        )

        version = alembic("downgrade", PREVIOUS)
        check("the downgrade applies", version == PREVIOUS, version)
        back = sorted(query(f"SELECT customer_code, sharing_enabled, install_dir_name, updated_by FROM {STATS}"))
        check(
            "the column is back with the folders in it; a customer without a stats row gets one that shares",
            back == [("E2E_A", 0, "zeta-edr", 7), ("E2E_B", 1, None, None), ("E2E_C", 1, None, None), ("E2E_D", 1, "msp-edr", 9)],
            back,
        )
        check("... and no INSTANT row version", row_versions(STATS) == 0, row_versions(STATS))
        check("the table is gone", table_present() == 0)

        version = alembic("upgrade", REVISION)
        again = [(code, name) for code, name, _, _ in folders()]
        check("the upgrade runs again", version == REVISION and again == [("E2E_A", "zeta-edr"), ("E2E_D", "msp-edr")], again)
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
