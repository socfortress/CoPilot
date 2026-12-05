"""The stored agent match on alert assets (#1412): the ``Asset`` model and migration f1412a0b1c2d must
describe the same columns, indexes and foreign key, and the migration must undo what it does.

No database: ``upgrade()`` and ``downgrade()`` run against a recorder standing in for Alembic's ``op``.
Alembic's autogenerate reads the models, so a drift here would surface later as a surprise migration.
``tests/e2e/alert_priority_mysql_e2e.py`` runs the real thing on MySQL 8.0 and 8.4.
"""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from app.incidents.models import Asset

BACKEND = Path(__file__).resolve().parents[1]
MIGRATION = BACKEND / "alembic" / "versions" / "f1412a0b1c2d_add_asset_agent_match.py"
TABLE = "incident_management_asset"
COLUMNS = ("agent_row_id", "agent_match", "agent_matched_at")


class RecordingOp:
    def __init__(self, dialect="mysql", fail_on_foreign_key=False):
        self.dialect = dialect
        self.fail_on_foreign_key = fail_on_foreign_key
        self.steps = []
        self.columns = {}
        self.indexes = {}
        self.foreign_keys = {}

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name=self.dialect))

    def add_column(self, table, column):
        self.steps.append(("add_column", table, column.name))
        self.columns[(table, column.name)] = column

    def drop_column(self, table, name):
        self.steps.append(("drop_column", table, name))

    def create_index(self, name, table, columns, unique=False):
        self.steps.append(("create_index", name))
        self.indexes[name] = (table, tuple(columns), unique)

    def drop_index(self, name, table_name=None):
        self.steps.append(("drop_index", name, table_name))

    def create_foreign_key(self, name, source, referent, local_cols, remote_cols, ondelete=None):
        self.steps.append(("create_foreign_key", name))
        if self.fail_on_foreign_key:
            raise RuntimeError("the server refused the constraint")
        self.foreign_keys[name] = (source, referent, tuple(local_cols), tuple(remote_cols), ondelete)

    def drop_constraint(self, name, table, type_=None):
        self.steps.append(("drop_constraint", name, table, type_))

    def execute(self, statement):
        self.steps.append(("execute", str(statement)))


@pytest.fixture(scope="module")
def migration():
    spec = importlib.util.spec_from_file_location("migration_f1412a0b1c2d", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(migration, step, **kwargs):
    op = RecordingOp(**kwargs)
    migration.op = op
    getattr(migration, step)()
    return op


def kind(column_type) -> tuple:
    """A column type as the database sees it: its SQL family and, for strings, its length."""
    if isinstance(column_type, sa.types.TypeDecorator):  # SQLModel's AutoString
        column_type = column_type.impl
    for family in (sa.Integer, sa.DateTime, sa.String):
        if isinstance(column_type, family):
            return (family.__name__, getattr(column_type, "length", None) if family is sa.String else None)
    raise AssertionError(f"unexpected type {column_type!r}")


def test_the_migration_chains_off_the_head_it_was_written_on(migration):
    assert migration.revision == "f1412a0b1c2d"
    assert migration.down_revision == "e1410a0b1c2d"


def test_the_columns_match_the_model(migration):
    op = run(migration, "upgrade")
    model = Asset.__table__.columns
    assert [name for _, table, name in (s for s in op.steps if s[0] == "add_column")] == list(COLUMNS)
    assert {table for table, _ in op.columns} == {TABLE}
    for name in COLUMNS:
        column = op.columns[(TABLE, name)]
        assert kind(column.type) == kind(model[name].type), name
        assert column.nullable is True and model[name].nullable is True, name
        assert column.server_default is None and model[name].server_default is None, name
    assert kind(model["agent_match"].type) == ("String", 16)


def test_the_indexes_match_the_model(migration):
    op = run(migration, "upgrade")
    model = {
        index.name: (TABLE, tuple(column.name for column in index.columns), bool(index.unique))
        for index in Asset.__table__.indexes
        if {column.name for column in index.columns} & set(COLUMNS)
    }
    assert (
        op.indexes
        == model
        == {
            "ix_incident_management_asset_agent_row_id": (TABLE, ("agent_row_id",), False),
            "ix_incident_management_asset_agent_matched_at": (TABLE, ("agent_matched_at",), False),
        }
    )


def test_the_foreign_key_matches_the_model_and_sets_null(migration):
    op = run(migration, "upgrade")
    (name,) = op.foreign_keys
    source, referent, local, remote, ondelete = op.foreign_keys[name]
    (model,) = [fk for fk in Asset.__table__.foreign_keys if fk.parent.name == "agent_row_id"]
    assert (source, local) == (TABLE, ("agent_row_id",))
    assert f"{referent}.{remote[0]}" == model.target_fullname == "agents.id"
    assert ondelete == model.ondelete == "SET NULL"


def test_the_index_comes_before_the_foreign_key(migration):
    """MySQL would otherwise create an index of its own for the constraint, beside ours."""
    steps = [step[:2] for step in run(migration, "upgrade").steps]
    assert steps.index(("create_index", "ix_incident_management_asset_agent_row_id")) < steps.index(
        ("create_foreign_key", "fk_incident_management_asset_agent_row_id"),
    )


@pytest.mark.parametrize("dialect", ["mysql", "mariadb"])
def test_mysql_adds_the_foreign_key_with_checks_off_and_turns_them_back_on(migration, dialect):
    steps = run(migration, "upgrade", dialect=dialect).steps
    around = steps[-3:]
    assert around == [
        ("execute", "SET SESSION foreign_key_checks = 0"),
        ("create_foreign_key", "fk_incident_management_asset_agent_row_id"),
        ("execute", "SET SESSION foreign_key_checks = 1"),
    ]


def test_the_checks_are_turned_back_on_even_when_the_constraint_fails(migration):
    op = RecordingOp(fail_on_foreign_key=True)
    migration.op = op
    with pytest.raises(RuntimeError):
        migration.upgrade()
    assert op.steps[-1] == ("execute", "SET SESSION foreign_key_checks = 1")


def test_other_databases_never_touch_the_checks(migration):
    steps = run(migration, "upgrade", dialect="sqlite").steps
    assert not [step for step in steps if step[0] == "execute"]


def test_the_migration_writes_no_rows(migration):
    """Existing assets stay unmatched (NULL); the matching job fills them in."""
    statements = [step[1] for step in run(migration, "upgrade").steps if step[0] == "execute"]
    assert all(statement.startswith("SET SESSION foreign_key_checks") for statement in statements)


def test_the_downgrade_drops_the_foreign_key_first_then_everything_the_upgrade_made(migration):
    upgraded = run(migration, "upgrade")
    steps = run(migration, "downgrade").steps
    assert steps[0] == ("drop_constraint", "fk_incident_management_asset_agent_row_id", TABLE, "foreignkey")
    assert {step[1] for step in steps if step[0] == "drop_index"} == set(upgraded.indexes)
    assert all(step[2] == TABLE for step in steps if step[0] == "drop_index")
    assert [step[2] for step in steps if step[0] == "drop_column"] == list(reversed(COLUMNS))
    first_column = next(i for i, step in enumerate(steps) if step[0] == "drop_column")
    assert all(i < first_column for i, step in enumerate(steps) if step[0] == "drop_index")
