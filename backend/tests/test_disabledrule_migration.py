"""``disabledrule`` and migration d1462a0b1c2d (#1462).

No migration created the table, so on every database the migrations built, the Wazuh rule disable, enable and list
routes answered 500. The migration creates it as ``SQLModel.metadata.create_all`` did, only where it is missing, and
its downgrade keeps it: the code before it uses the same table.

No MySQL here. The migration's DDL is compared with the model's for MySQL's dialect, and the migration runs for real
on SQLite (one revision is enough; the whole chain needs MySQL). ``tests/e2e/disabledrule_migration_e2e.py`` runs the
chain and CoPilot's startup on MySQL 8.0 and 8.4.
"""

import importlib.util
import re
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.dialects import mysql
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable
from sqlmodel import Session
from sqlmodel import select

from alembic.migration import MigrationContext
from alembic.operations import Operations
from app.connectors.wazuh_manager.models.rules import DisabledRule

BACKEND = Path(__file__).resolve().parents[1]
MIGRATION = BACKEND / "alembic" / "versions" / "d1462a0b1c2d_create_disabledrule_where_missing.py"
TABLE = "disabledrule"


def load_migration():
    spec = importlib.util.spec_from_file_location("migration_d1462a0b1c2d", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RecordingOp:
    """Stands in for Alembic's ``op`` on a database without the table: records what the migration would create."""

    def __init__(self, bind):
        self.bind = bind
        self.tables = {}
        self.indexes = {}

    def get_bind(self):
        return self.bind

    def create_table(self, name, *elements):
        self.tables[name] = elements

    def create_index(self, name, table, columns, unique=False):
        self.indexes[name] = (table, tuple(columns), unique)


def engine():
    return sa.create_engine("sqlite://", poolclass=StaticPool)


def migrate(bind_engine, step):
    """Runs the migration's ``upgrade`` or ``downgrade`` through Alembic's real operations."""
    module = load_migration()
    with bind_engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(module, step)()


def table_names(bind_engine):
    return set(sa.inspect(bind_engine).get_table_names())


def mysql_ddl(table):
    return " ".join(str(CreateTable(table).compile(dialect=mysql.dialect())).split())


def disabled(rule_id):
    return DisabledRule(
        rule_id=rule_id,
        previous_level="5",
        new_level="1",
        reason_for_disabling="noisy",
        length_of_time="1d",
        disabled_by="admin",
    )


def test_the_migration_creates_the_table_the_model_describes():
    module = load_migration()
    empty = engine()
    recorder = RecordingOp(empty.connect())
    module.op = recorder
    module.upgrade()

    created = sa.Table(TABLE, sa.MetaData(), *recorder.tables[TABLE])
    assert mysql_ddl(created) == mysql_ddl(DisabledRule.__table__)
    assert recorder.indexes == {
        index.name: (TABLE, tuple(column.name for column in index.columns), index.unique) for index in DisabledRule.__table__.indexes
    }
    assert recorder.indexes == {"ix_disabledrule_rule_id": (TABLE, ("rule_id",), False)}


def test_it_creates_the_table_the_routes_read_and_a_second_start_changes_nothing():
    db = engine()
    migrate(db, "upgrade")
    assert TABLE in table_names(db)
    assert [index["name"] for index in sa.inspect(db).get_indexes(TABLE)] == ["ix_disabledrule_rule_id"]

    # What the disable route writes, and what the list, disable and enable routes read back.
    with Session(db) as session:
        session.add(disabled("100620"))
        session.commit()
        assert [row.rule_id for row in session.exec(select(DisabledRule).where(DisabledRule.rule_id == "100620"))] == ["100620"]

    migrate(db, "upgrade")
    with Session(db) as session:
        assert [row.rule_id for row in session.exec(select(DisabledRule))] == ["100620"]


def test_a_table_made_another_way_is_left_as_it_is():
    db = engine()
    with db.begin() as conn:
        conn.execute(sa.text(f"CREATE TABLE {TABLE} (id INTEGER PRIMARY KEY, rule_id VARCHAR(255) NOT NULL, note TEXT)"))
        conn.execute(sa.text(f"INSERT INTO {TABLE} (id, rule_id, note) VALUES (7, '100002', 'made by hand')"))

    migrate(db, "upgrade")

    columns = [column["name"] for column in sa.inspect(db).get_columns(TABLE)]
    assert columns == ["id", "rule_id", "note"]
    assert sa.inspect(db).get_indexes(TABLE) == []
    with db.connect() as conn:
        assert conn.execute(sa.text(f"SELECT id, rule_id, note FROM {TABLE}")).all() == [(7, "100002", "made by hand")]


def test_the_downgrade_keeps_the_table_and_its_rows_and_upgrading_again_creates_nothing():
    db = engine()
    migrate(db, "upgrade")
    with Session(db) as session:
        session.add(disabled("108000"))
        session.commit()

    migrate(db, "downgrade")
    assert TABLE in table_names(db)
    with Session(db) as session:
        assert [row.rule_id for row in session.exec(select(DisabledRule))] == ["108000"]

    migrate(db, "upgrade")
    with Session(db) as session:
        assert [row.rule_id for row in session.exec(select(DisabledRule))] == ["108000"]


def test_autogenerate_sees_the_model():
    """Alembic's registry is ``alembic/env.py``. Without the import, autogenerate would propose dropping the table."""
    env = (BACKEND / "alembic" / "env.py").read_text()
    assert re.search(r"^from app\.connectors\.wazuh_manager\.models\.rules import DisabledRule$", env, re.MULTILINE)
