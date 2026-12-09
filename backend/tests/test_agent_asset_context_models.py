"""The asset context tables (#1410): the models and migration e1410a0b1c2d must describe the same
schema, and the migration must undo what it does.

No database: the migration's ``upgrade()`` and ``downgrade()`` run against a recorder standing in for
Alembic's ``op``, and what they would do is compared with the SQLModel tables. Alembic's autogenerate
reads the models, so a drift here would surface later as a surprise migration.
``tests/e2e/agent_asset_context_migration_e2e.py`` runs the real thing on MySQL 8.0 and 8.4.
"""

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.db.universal_models import AgentAssetContext
from app.db.universal_models import AgentAssetTag
from app.db.universal_models import Agents

BACKEND = Path(__file__).resolve().parents[1]
MIGRATION = BACKEND / "alembic" / "versions" / "e1410a0b1c2d_add_agent_asset_context.py"
MODELS = {model.__tablename__: model.__table__ for model in (AgentAssetContext, AgentAssetTag)}


class RecordingOp:
    def __init__(self):
        self.steps = []
        self.tables = {}
        self.indexes = {}
        self.columns = {}
        self.statements = []
        self.rows = {}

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

    def create_table(self, name, *elements):
        self.steps.append(("create_table", name))
        self.tables[name] = elements

    def drop_table(self, name):
        self.steps.append(("drop_table", name))

    def execute(self, statement):
        self.steps.append(("execute",))
        self.statements.append(statement)

    def bulk_insert(self, table, rows):
        self.steps.append(("bulk_insert", table.name))
        self.rows[table.name] = rows


@pytest.fixture(scope="module")
def migration():
    spec = importlib.util.spec_from_file_location("migration_e1410a0b1c2d", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def upgraded(migration):
    op = RecordingOp()
    migration.op = op
    migration.upgrade()
    return op


@pytest.fixture(scope="module")
def downgraded(migration):
    op = RecordingOp()
    migration.op = op
    migration.downgrade()
    return op


def kind(column_type) -> tuple:
    """A column type as the database sees it: its SQL family and, for strings, its length."""
    if isinstance(column_type, sa.types.TypeDecorator):  # SQLModel's AutoString
        column_type = column_type.impl
    for family in (sa.Integer, sa.Boolean, sa.DateTime, sa.Date, sa.JSON, sa.Text, sa.String):
        if isinstance(column_type, family):
            return (family.__name__, getattr(column_type, "length", None) if family is sa.String else None)
    raise AssertionError(f"unexpected type {column_type!r}")


def keys_and_indexes(upgraded, table) -> tuple:
    """A table's keys and indexes: the migration's, then the model's."""
    elements = upgraded.tables[table.name]
    foreign_keys = {
        (tuple(element.column_keys), next(iter(element.elements)).target_fullname, element.ondelete)
        for element in elements
        if isinstance(element, sa.ForeignKeyConstraint)
    }
    unique = {(element.name, tuple(element._pending_colargs)) for element in elements if isinstance(element, sa.UniqueConstraint)}
    primary = [list(element._pending_colargs) for element in elements if isinstance(element, sa.PrimaryKeyConstraint)]
    indexes = {name: (columns, unique) for name, (owner, columns, unique) in upgraded.indexes.items() if owner == table.name}
    model = (
        {((fk.parent.name,), fk.target_fullname, fk.ondelete) for fk in table.foreign_keys},
        {
            (constraint.name, tuple(column.name for column in constraint.columns))
            for constraint in table.constraints
            if isinstance(constraint, sa.UniqueConstraint)
        },
        [[column.name for column in table.primary_key]],
        {index.name: (tuple(column.name for column in index.columns), bool(index.unique)) for index in table.indexes},
    )
    return (foreign_keys, unique, primary, indexes), model


def sql(statement) -> str:
    return " ".join(str(statement.compile(compile_kwargs={"literal_binds": True})).split())


def test_the_migration_chains_off_the_head_it_was_written_on(migration):
    assert migration.revision == "e1410a0b1c2d"
    assert migration.down_revision == "d107e4b1a9c3"


def test_the_criticality_column_matches_the_model(upgraded):
    column = upgraded.columns[("agents", "criticality")]
    model = Agents.__table__.columns["criticality"]
    assert kind(column.type) == kind(model.type) == ("String", 16)
    assert column.nullable is True and model.nullable is True and column.server_default is None
    assert upgraded.indexes["ix_agents_criticality"] == ("agents", ("criticality",), False)
    assert {index.name for index in Agents.__table__.indexes if [c.name for c in index.columns] == ["criticality"]} == {
        "ix_agents_criticality",
    }


def test_only_critical_agents_are_backfilled(upgraded):
    (statement,) = upgraded.statements
    assert sql(statement) == "UPDATE agents SET criticality='Critical' WHERE agents.critical_asset = true"


@pytest.mark.parametrize("table", list(MODELS))
def test_columns_match_the_model(upgraded, table):
    migrated = {element.name: element for element in upgraded.tables[table] if isinstance(element, sa.Column)}
    model = {column.name: column for column in MODELS[table].columns}
    assert list(migrated) == list(model), "the same columns, in the same order"
    for name, column in model.items():
        assert kind(migrated[name].type) == kind(column.type), name
        assert migrated[name].nullable == column.nullable, name
        assert migrated[name].server_default is None and column.server_default is None, name


@pytest.mark.parametrize("table", list(MODELS))
def test_keys_and_indexes_match_the_model(upgraded, table):
    migrated, model = keys_and_indexes(upgraded, MODELS[table])
    assert migrated == model


def test_every_row_goes_with_its_agent_and_its_customer():
    for table in MODELS.values():
        assert {(fk.target_fullname, fk.ondelete) for fk in table.foreign_keys} == {
            ("agents.id", "CASCADE"),
            ("customers.customer_code", "CASCADE"),
        }


def test_the_downgrade_undoes_the_upgrade(upgraded, downgraded):
    (statement,) = downgraded.statements
    assert sql(statement) == "UPDATE agents SET critical_asset=CASE WHEN (agents.criticality = 'Critical') THEN true ELSE false END"
    assert downgraded.steps == [
        ("execute",),
        ("drop_table", "agent_asset_tag"),
        ("drop_table", "agent_asset_context"),
        ("drop_index", "ix_agents_criticality", "agents"),
        ("drop_column", "agents", "criticality"),
    ]
    created = {step[1] for step in upgraded.steps if step[0] == "create_table"}
    assert created == {step[1] for step in downgraded.steps if step[0] == "drop_table"} == set(MODELS)
