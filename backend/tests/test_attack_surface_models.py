"""The attack surface tables (#1468): the models and their three migrations must describe the same tables.
a1468a0b1c2d creates the setup, b1468a0c1d2e the scans and the inventory, and c1468a0d1e2f says which agent
answers on a port.

No database: each migration's ``upgrade()`` runs against a recorder standing in for Alembic's ``op``,
and what it would create is compared with the SQLModel tables. Alembic's autogenerate reads the models,
so a drift here would surface later as a surprise migration. The real thing runs on MySQL in
``tests/e2e/attack_surface_{setup,inventory,agents}_mysql_e2e.py``.
"""
import contextlib
import importlib.util
from datetime import datetime
from pathlib import Path

import pytest
import sqlalchemy as sa

from alembic.migration import MigrationContext
from alembic.operations import Operations
from app.attack_surface.models.attack_surface import AttackSurfaceAgentDecision
from app.attack_surface.models.attack_surface import AttackSurfaceAgentMatch
from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.models.attack_surface import AttackSurfaceExclusion
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceGlobal
from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.models.attack_surface import AttackSurfaceSeed
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.models.attack_surface import AttackSurfaceSettings

BACKEND = Path(__file__).resolve().parents[1]
VERSIONS = BACKEND / "alembic" / "versions"

#: revision -> (its file, the revision it was written on, the tables it creates, in order).
MIGRATIONS = {
    "a1468a0b1c2d": (
        "a1468a0b1c2d_add_attack_surface_setup_tables.py",
        "a1464a0b1c2d",
        (AttackSurfaceSettings, AttackSurfaceSeed, AttackSurfaceExclusion, AttackSurfaceGlobal),
    ),
    "b1468a0c1d2e": (
        "b1468a0c1d2e_add_attack_surface_inventory_tables.py",
        "a1468a0b1c2d",
        (AttackSurfaceScan, AttackSurfaceAsset, AttackSurfaceService, AttackSurfaceEvent, AttackSurfaceFinding),
    ),
    "c1468a0d1e2f": (
        "c1468a0d1e2f_add_attack_surface_agent_matching.py",
        "a1464b0c1d2e",
        (AttackSurfaceAgentMatch, AttackSurfaceAgentDecision),
    ),
}
#: Columns a later migration adds, which come last in the table. (Autogenerate doesn't look at their order.)
ADDED = {"attack_surface_service": ["host_name_source"]}
CLASSES = [model for _, _, models in MIGRATIONS.values() for model in models]
MODELS = {model.__tablename__: model.__table__ for model in CLASSES}
SETUP = [model.__tablename__ for model in MIGRATIONS["a1468a0b1c2d"][2]]
INVENTORY = [model.__tablename__ for model in MIGRATIONS["b1468a0c1d2e"][2]]
MATCHING = [model.__tablename__ for model in MIGRATIONS["c1468a0d1e2f"][2]]


class RecordingOp:
    def __init__(self):
        self.tables = {}
        self.indexes = {}
        self.rows = {}
        self.added = {}
        self.dropped = []

    def create_table(self, name, *elements):
        self.tables[name] = elements
        self.indexes[name] = set()
        return name

    def create_index(self, name, table, columns):
        self.indexes[table].add((name, tuple(columns)))

    def bulk_insert(self, table, rows):
        self.rows[table] = rows

    def add_column(self, table, column):
        self.added.setdefault(table, []).append(column)

    def drop_table(self, name):
        self.dropped.append(name)

    def drop_column(self, table, column):
        self.dropped.append(f"{table}.{column}")

    def execute(self, _statement):
        pass

    # What a migration finds when it looks: what it made so far.

    def table_names(self):
        return set(self.tables)

    def column_names(self, table):
        return {column.name for column in self.added.get(table, [])}

    def index_names(self, table):
        return {name for name, _ in self.indexes[table]}


@pytest.fixture(scope="module")
def migrations():
    loaded = {}
    for revision, (file, _, _) in MIGRATIONS.items():
        spec = importlib.util.spec_from_file_location(f"migration_{revision}", VERSIONS / file)
        loaded[revision] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(loaded[revision])
    return loaded


@pytest.fixture(scope="module")
def recorded(migrations):
    """revision -> what its upgrade creates and its downgrade drops."""
    ops = {}
    for revision, module in migrations.items():
        module.op = ops[revision] = op = RecordingOp()
        module._tables, module._columns, module._indexes = op.table_names, op.column_names, op.index_names
        module.upgrade()
        module.downgrade()
    return ops


@pytest.fixture(scope="module")
def created(recorded):
    """table -> the elements its migrations make it of."""
    tables = {table: list(elements) for op in recorded.values() for table, elements in op.tables.items()}
    for op in recorded.values():
        for table, columns in op.added.items():
            tables[table] += columns
    return tables


def kind(column_type) -> tuple:
    """A column type as the database sees it: its SQL family and, for strings, its length."""
    if isinstance(column_type, sa.types.TypeDecorator):  # SQLModel's AutoString
        column_type = column_type.impl
    # A BigInteger is an Integer too, so it comes first.
    for family in (sa.SmallInteger, sa.BigInteger, sa.Integer, sa.Boolean, sa.DateTime, sa.JSON, sa.String):
        if isinstance(column_type, family):
            return (family.__name__, getattr(column_type, "length", None) if family is sa.String else None)
    raise AssertionError(f"unexpected type {column_type!r}")


def default(column) -> str | None:
    return None if column.server_default is None else str(column.server_default.arg)


@pytest.mark.parametrize("revision", list(MIGRATIONS))
def test_each_migration_chains_off_the_head_it_was_written_on(migrations, revision):
    assert migrations[revision].revision == revision
    assert migrations[revision].down_revision == MIGRATIONS[revision][1]


@pytest.mark.parametrize("revision", list(MIGRATIONS))
def test_each_creates_its_tables_and_drops_them(recorded, revision):
    op = recorded[revision]
    assert list(op.tables) == [model.__tablename__ for model in MIGRATIONS[revision][2]]
    added = [f"{table}.{column.name}" for table, columns in op.added.items() for column in columns]
    assert op.dropped == [*reversed(list(op.tables)), *added]


class Stopped(Exception):
    pass


class StoppedOp:
    """Alembic's ``op`` on a real connection, which stops after so many steps."""

    STEPS = ("add_column", "create_table", "create_index", "execute", "drop_table", "drop_column")

    def __init__(self, connection, limit):
        self.op, self.limit, self.taken = Operations(MigrationContext.configure(connection)), limit, 0

    def __getattr__(self, name):
        real = getattr(self.op, name)
        if name not in self.STEPS:
            return real

        def step(*args, **kwargs):
            if self.taken == self.limit:
                raise Stopped
            self.taken += 1
            return real(*args, **kwargs)

        return step


def test_a_matching_migration_that_was_stopped_goes_on_the_next_time(migrations):
    """MySQL keeps the steps it took, and CoPilot wouldn't start again. SQLite stands in: only the steps matter."""
    module = importlib.util.module_from_spec(migrations["c1468a0d1e2f"].__spec__)
    module.__spec__.loader.exec_module(module)
    connection = sa.create_engine("sqlite://", poolclass=sa.pool.StaticPool).connect()
    for table in ("attack_surface_service", "attack_surface_asset", "agents"):
        connection.execute(sa.text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)"))
    connection.execute(sa.text("CREATE TABLE agent_automatic_tag (tag_key VARCHAR(64))"))
    connection.execute(sa.text("INSERT INTO agent_automatic_tag VALUES ('internet-exposed'), ('database')"))

    def run(direction, limit=None):
        """How many steps it took."""
        module.op = StoppedOp(connection, limit)
        with contextlib.suppress(Stopped):
            getattr(module, direction)()
        return module.op.taken

    def tables():
        look = sa.inspect(connection)
        return {name: (sorted(c["name"] for c in look.get_columns(name)), len(look.get_indexes(name))) for name in look.get_table_names()}

    before = tables()
    assert run("upgrade") == 6
    after = tables()
    assert {name for name in after if after[name] != before.get(name)} == {"attack_surface_service", *MATCHING}
    assert run("upgrade") == 0
    assert run("downgrade") == 4
    assert tables() == before
    # An earlier CoPilot can't say what the other tag goes by.
    assert connection.execute(sa.text("SELECT tag_key FROM agent_automatic_tag")).scalars().all() == ["database"]
    for limit in range(6):
        assert run("upgrade", limit) == limit
        run("upgrade")
        assert tables() == after
        run("downgrade", limit)
        run("downgrade")
        assert tables() == before
    connection.close()


def test_only_the_matching_adds_columns(recorded):
    added = {table: [column.name for column in columns] for op in recorded.values() for table, columns in op.added.items()}
    assert added == ADDED
    # MySQL 8 adds a nullable column at the end in place, without reading the table.
    assert all(column.nullable for op in recorded.values() for columns in op.added.values() for column in columns)


def test_the_kill_switch_row_is_inserted_with_scanning_allowed(recorded):
    assert list(recorded["a1468a0b1c2d"].rows) == ["attack_surface_global"]
    [row] = recorded["a1468a0b1c2d"].rows["attack_surface_global"]
    assert (row["id"], row["scanning_enabled"]) == (1, True)
    moment = row["updated_at"]
    assert isinstance(moment, datetime) and moment.tzinfo is None and moment.microsecond == 0
    assert not recorded["b1468a0c1d2e"].rows


@pytest.mark.parametrize("table", list(MODELS))
def test_columns_match_the_model(created, table):
    migrated = {element.name: element for element in created[table] if isinstance(element, sa.Column)}
    model = {column.name: column for column in MODELS[table].columns}
    added = ADDED.get(table, [])
    assert list(migrated) == [*(name for name in model if name not in added), *added], "the same columns, in the same order"
    for name, column in model.items():
        assert kind(migrated[name].type) == kind(column.type), name
        assert migrated[name].nullable == column.nullable, name
        assert default(migrated[name]) == default(column), name
    primary_key = [element for element in created[table] if isinstance(element, sa.PrimaryKeyConstraint)]
    assert [list(constraint._pending_colargs) for constraint in primary_key] == [[column.name for column in MODELS[table].primary_key]]


@pytest.mark.parametrize("table", list(MODELS))
def test_keys_match_the_model(recorded, created, table):
    elements = created[table]
    migrated_fks = {
        (tuple(element.column_keys), next(iter(element.elements)).target_fullname, element.ondelete)
        for element in elements
        if isinstance(element, sa.ForeignKeyConstraint)
    }
    assert migrated_fks == {((fk.parent.name,), fk.target_fullname, fk.ondelete) for fk in MODELS[table].foreign_keys}

    migrated_uniques = {(element.name, tuple(element._pending_colargs)) for element in elements if isinstance(element, sa.UniqueConstraint)}
    assert migrated_uniques == {
        (constraint.name, tuple(column.name for column in constraint.columns))
        for constraint in MODELS[table].constraints
        if isinstance(constraint, sa.UniqueConstraint)
    }
    [migrated_indexes] = [op.indexes[table] for op in recorded.values() if table in op.tables]
    assert migrated_indexes == {(index.name, tuple(column.name for column in index.columns)) for index in MODELS[table].indexes}


@pytest.mark.parametrize("table", list(MODELS))
def test_every_foreign_key_has_an_index_of_its_own(table):
    """MySQL would add one by itself, which Alembic would then find missing from the model."""
    leading = {next(iter(index.columns)).name for index in MODELS[table].indexes}
    leading |= {next(iter(c.columns)).name for c in MODELS[table].constraints if isinstance(c, sa.UniqueConstraint)}
    assert {fk.parent.name for fk in MODELS[table].foreign_keys} <= leading


def test_a_customers_rows_go_with_the_customer():
    for table in (
        "attack_surface_settings",
        "attack_surface_seed",
        "attack_surface_exclusion",
        "attack_surface_scan",
        "attack_surface_asset",
    ):
        assert {(fk.target_fullname, fk.ondelete) for fk in MODELS[table].foreign_keys} == {("customers.customer_code", "CASCADE")}
    assert not MODELS["attack_surface_global"].foreign_keys
    # The rest go with their asset, and an event outlives the scan that recorded it.
    for table in ("attack_surface_service", "attack_surface_event", "attack_surface_finding"):
        parents = {fk.target_fullname: fk.ondelete for fk in MODELS[table].foreign_keys}
        assert parents.pop("attack_surface_asset.id") == "CASCADE"
        assert parents.pop("attack_surface_scan.id", "SET NULL") == "SET NULL"
        assert set(parents.values()) <= {"CASCADE"}
        assert not MODELS[table].columns["asset_id"].nullable


def test_a_match_goes_with_its_port_and_with_its_agent():
    parents = {table: {(fk.target_fullname, fk.ondelete) for fk in MODELS[table].foreign_keys} for table in MATCHING}
    agent = ("agents.id", "CASCADE")
    assert parents == {
        "attack_surface_agent_match": {("attack_surface_service.id", "CASCADE"), agent},
        # What someone said of every port outlives any one of them.
        "attack_surface_agent_decision": {("attack_surface_asset.id", "CASCADE"), agent},
    }
    assert not any(MODELS[table].columns["agent_row_id"].nullable for table in MATCHING)


def test_every_port_is_not_null():
    """A unique key lets any number of NULLs through, and one agent would be said of every port twice."""
    columns = MODELS["attack_surface_agent_decision"].columns
    assert [(columns[name].nullable, default(columns[name])) for name in ("transport", "port")] == [(False, ""), (False, "0")]


def test_no_setup_is_scanning_switched_off():
    settings = MODELS["attack_surface_settings"].columns
    assert default(settings["enabled"]) == "0"
    assert AttackSurfaceSettings.model_fields["enabled"].default is False
    assert settings["acknowledged_text_version"].nullable


def test_alembic_sees_the_models():
    # A model in a new file is invisible to autogenerate unless env.py imports it.
    source = (BACKEND / "alembic" / "env.py").read_text()
    for model in CLASSES:
        assert f"from app.attack_surface.models.attack_surface import {model.__name__}\n" in source


def test_no_column_is_named_after_a_mysql_reserved_word():
    reserved = {"check", "trigger", "references", "key", "keys", "index", "order", "group", "range", "condition", "usage", "database"}
    for table in MODELS.values():
        assert not reserved & {column.name for column in table.columns}, table.name


def test_the_tables_are_the_approved_ones():
    """A column more or less is a change to what was approved for #1468, never a side effect."""
    assert {table: len(MODELS[table].columns) for table in INVENTORY + MATCHING} == {
        "attack_surface_scan": 24,
        "attack_surface_asset": 32,
        "attack_surface_service": 31,
        "attack_surface_event": 11,
        "attack_surface_finding": 13,
        "attack_surface_agent_match": 9,
        "attack_surface_agent_decision": 9,
    }
    assert not any(MODELS[table].indexes for table in SETUP)
