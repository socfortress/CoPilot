"""E2E for migration d1462a0b1c2d (``disabledrule`` where it is missing, #1462) on real MySQL 8.0.29, 8.0 and 8.4.
NOT collected by pytest: run by hand. It needs Docker, starts its own throwaway servers on 127.0.0.1:13321 and removes
them after.

    cd backend && PYTHONPATH=$PWD ../.venv/bin/python tests/e2e/disabledrule_migration_e2e.py

A few minutes (``mysql:8.0.46-debian`` has no arm64 build, so on Apple silicon it runs emulated).

What it proves, on ``mysql:8.0.29-oracle`` (what some labs still run), ``mysql:8.0.46-debian`` (docker-compose.yml's
image before MySQL 8.4) and ``mysql:8.4.13`` started without ``--restrict-fk-on-non-standard-key=OFF``:
- the bug: the chain up to the revision before builds no ``disabledrule``, so the routes' first query fails (1146);
- CoPilot's startup (``apply_migrations()``) on that database creates the table, and nothing else changes: every other
  table's columns are as they were;
- the table matches its model (Alembic's own comparison finds nothing to change), carries its own index only, and takes
  what the disable route writes and the list, disable and enable routes read and delete;
- a second start changes nothing;
- the downgrade keeps the table and its rows, and upgrading again creates nothing and keeps them;
- a table ``create_all`` made, or one made by hand with another shape, is left as it is, rows included;
- a fresh database gets the table from startup alone.
"""

import os
import subprocess
import sys
import time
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
from sqlmodel import Session  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402
from sqlmodel import select  # noqa: E402

from alembic import command  # noqa: E402
from alembic.autogenerate import compare_metadata  # noqa: E402
from alembic.config import Config  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402
from app.connectors.wazuh_manager.models.rules import DisabledRule  # noqa: E402
from app.db.db_session import SQLALCHEMY_DATABASE_URI  # noqa: E402
from app.db.db_setup import apply_migrations  # noqa: E402

BACKEND = Path(__file__).resolve().parents[2]
REVISION, PREVIOUS = "d1462a0b1c2d", "e1444a0b1c2d"
SERVERS = (
    ("mysql:8.0.29-oracle", None),
    ("mysql:8.0.46-debian", "linux/amd64"),
    ("mysql:8.4.13", None),
)
CONTAINER, VOLUME = "copilot-e2e-disabledrule", "copilot-e2e-disabledrule"
ROOT = {"host": "127.0.0.1", "port": PORT, "user": "root", "password": os.environ["MYSQL_ROOT_PASSWORD"]}
APP = {"host": "127.0.0.1", "port": PORT, "user": "copilot", "password": os.environ["MYSQL_PASSWORD"], "database": "copilot"}
URL = SQLALCHEMY_DATABASE_URI.replace("+aiomysql", "+pymysql")
TABLE = "disabledrule"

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
    return version()


def version():
    return query("SELECT version_num FROM alembic_version")[0][0]


def start_copilot():
    """What the backend runs at startup, against this server's database."""
    apply_migrations()
    return version()


def table_present():
    return query("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='copilot' AND table_name=%s", (TABLE,))[0][0]


def other_columns():
    """Every column of every other table, as MySQL describes it."""
    return query(
        "SELECT table_name, column_name, ordinal_position, column_type, is_nullable, column_default, extra "
        "FROM information_schema.columns WHERE table_schema='copilot' AND table_name NOT IN (%s, 'alembic_version') "
        "ORDER BY table_name, ordinal_position",
        (TABLE,),
    )


def columns():
    return [
        tuple(row)
        for row in query(
            "SELECT column_name, column_type, is_nullable, extra FROM information_schema.columns "
            "WHERE table_schema='copilot' AND table_name=%s ORDER BY ordinal_position",
            (TABLE,),
        )
    ]


def indexes():
    return sorted(
        tuple(row)
        for row in query(
            "SELECT DISTINCT index_name, column_name, non_unique FROM information_schema.statistics "
            "WHERE table_schema='copilot' AND table_name=%s",
            (TABLE,),
        )
    )


def model_differences():
    """Alembic's comparison of the model with the database, for this table only."""

    def ours(obj, name, type_, reflected, compare_to):
        table = name if type_ == "table" else getattr(getattr(obj, "table", None), "name", None)
        return table == TABLE

    engine = create_engine(URL)
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(conn, opts={"include_object": ours, "compare_type": True, "compare_server_default": True})
            return compare_metadata(context, SQLModel.metadata)
    finally:
        engine.dispose()


def rule_ids():
    return sorted(row[0] for row in query(f"SELECT rule_id FROM {TABLE}"))


def routes_statements():
    """What the disable route writes, and what the list, disable and enable routes read and delete, through the model."""
    engine = create_engine(URL)
    try:
        with Session(engine) as session:
            session.add(
                DisabledRule(
                    rule_id="100620",
                    previous_level="5",
                    new_level="1",
                    reason_for_disabling="noisy",
                    length_of_time="1d",
                    disabled_by="admin",
                ),
            )
            session.commit()
            found = session.exec(select(DisabledRule).where(DisabledRule.rule_id == "100620")).first()
            read_back = found is not None and found.previous_level == "5" and found.date_disabled is not None
            listed = [row.rule_id for row in session.exec(select(DisabledRule))]
            session.add(
                DisabledRule(
                    rule_id="108000",
                    previous_level="3",
                    new_level="1",
                    reason_for_disabling="tuning",
                    length_of_time="7d",
                    disabled_by="admin",
                ),
            )
            session.commit()
            session.delete(found)
            session.commit()
            return read_back, listed
    finally:
        engine.dispose()


def run(image, platform):
    print(f"\n{image}")
    start(image, platform)
    try:
        if image.startswith("mysql:8.4"):
            restricted = query("SELECT @@GLOBAL.restrict_fk_on_non_standard_key", who=ROOT)[0][0]
            check("8.4 runs at its default: foreign keys to a non-standard key restricted", restricted == 1, restricted)

        check("the chain applies up to the revision before", alembic("upgrade", PREVIOUS) == PREVIOUS)
        check("the bug: no disabledrule there", table_present() == 0)
        check("... so the routes' first query fails (1146)", refused(f"SELECT * FROM {TABLE}") == 1146, refused(f"SELECT * FROM {TABLE}"))
        before = other_columns()

        check("CoPilot's startup applies this revision", start_copilot() == REVISION, version())
        check("the table is there", table_present() == 1)
        check("nothing else changed: every other table's columns as they were", other_columns() == before)
        expected_columns = [
            ("id", "int", "NO", "auto_increment"),
            ("rule_id", "varchar(255)", "NO", ""),
            ("previous_level", "varchar(256)", "NO", ""),
            ("new_level", "varchar(256)", "NO", ""),
            ("reason_for_disabling", "varchar(256)", "NO", ""),
            ("length_of_time", "varchar(256)", "NO", ""),
            ("date_disabled", "datetime", "NO", ""),
            ("disabled_by", "varchar(256)", "NO", ""),
        ]
        check("its columns are the model's", columns() == expected_columns, columns())
        check(
            "its own index only: the primary key and a non-unique one on rule_id",
            indexes() == [("PRIMARY", "id", 0), ("ix_disabledrule_rule_id", "rule_id", 1)],
            indexes(),
        )
        differences = model_differences()
        check("Alembic's comparison finds nothing to change", differences == [], repr(differences)[:400])
        found, listed = routes_statements()
        check("the routes' statements work: written, found by rule id, listed", found and listed == ["100620"], listed)
        check("... and deleted", rule_ids() == ["108000"], rule_ids())

        check("a second start changes nothing", start_copilot() == REVISION and rule_ids() == ["108000"], rule_ids())

        check("the downgrade applies", alembic("downgrade", PREVIOUS) == PREVIOUS)
        check("... and keeps the table and its rows", table_present() == 1 and rule_ids() == ["108000"], rule_ids())
        check("upgrading again creates nothing and keeps them", start_copilot() == REVISION and rule_ids() == ["108000"], rule_ids())

        # A table create_all made (as before #195), with a row, one revision behind.
        alembic("downgrade", PREVIOUS)
        query(f"DROP TABLE {TABLE}")
        engine = create_engine(URL)
        try:
            DisabledRule.__table__.create(engine)
        finally:
            engine.dispose()
        query(
            f"INSERT INTO {TABLE} (rule_id, previous_level, new_level, reason_for_disabling, length_of_time, date_disabled, disabled_by) "
            "VALUES ('100002', '7', '1', 'old', '1d', '2024-03-01 10:00:00', 'admin')",
        )
        check(
            "a table create_all made is left as it is, its row kept",
            start_copilot() == REVISION and rule_ids() == ["100002"] and model_differences() == [],
            rule_ids(),
        )

        # A table made by hand, with another shape.
        alembic("downgrade", PREVIOUS)
        query(f"DROP TABLE {TABLE}")
        query(f"CREATE TABLE {TABLE} (id INT PRIMARY KEY, rule_id VARCHAR(255) NOT NULL, note TEXT)")
        query(f"INSERT INTO {TABLE} (id, rule_id, note) VALUES (7, '100002', 'made by hand')")
        upgraded = start_copilot()
        hand_made = [name for name, *_ in columns()]
        check(
            "a table made by hand is left as it is, its row kept",
            upgraded == REVISION and hand_made == ["id", "rule_id", "note"] and rule_ids() == ["100002"],
            hand_made,
        )

        # A fresh database: startup alone.
        query("DROP DATABASE copilot", who=ROOT)
        query("CREATE DATABASE copilot", who=ROOT)
        check("a fresh database: startup builds it to this revision", start_copilot() == REVISION, version())
        check("... with the table, matching its model", table_present() == 1 and model_differences() == [])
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
