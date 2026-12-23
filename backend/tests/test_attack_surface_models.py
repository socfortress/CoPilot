"""The attack surface tables (#1468): the models and their two migrations must describe the same tables.
a1468a0b1c2d creates the setup, b1468a0c1d2e the scans and the inventory.

No database: each migration's ``upgrade()`` runs against a recorder standing in for Alembic's ``op``,
and what it would create is compared with the SQLModel tables. Alembic's autogenerate reads the models,
so a drift here would surface later as a surprise migration. The real thing runs on MySQL in
``tests/e2e/attack_surface_setup_mysql_e2e.py`` and ``tests/e2e/attack_surface_inventory_mysql_e2e.py``.
"""
import importlib.util
from datetime import datetime
from pathlib import Path

import pytest
import sqlalchemy as sa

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
}
CLASSES = [model for _, _, models in MIGRATIONS.values() for model in models]
MODELS = {model.__tablename__: model.__table__ for model in CLASSES}
SETUP = [model.__tablename__ for model in MIGRATIONS["a1468a0b1c2d"][2]]
INVENTORY = [model.__tablename__ for model in MIGRATIONS["b1468a0c1d2e"][2]]


class RecordingOp:
    def __init__(self):
        self.tables = {}
        self.indexes = {}
        self.rows = {}
        self.dropped = []

    def create_table(self, name, *elements):
        self.tables[name] = elements
        self.indexes[name] = set()
        return name

    def create_index(self, name, table, columns):
        self.indexes[table].add((name, tuple(columns)))

    def bulk_insert(self, table, rows):
        self.rows[table] = rows

    def drop_table(self, name):
        self.dropped.append(name)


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
        module.op = ops[revision] = RecordingOp()
        module.upgrade()
        module.downgrade()
    return ops


@pytest.fixture(scope="module")
def created(recorded):
    """table -> the elements its migration creates it with."""
    return {table: elements for op in recorded.values() for table, elements in op.tables.items()}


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
    assert op.dropped == list(reversed(list(op.tables)))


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
    assert list(migrated) == list(model), "the same columns, in the same order"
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
    assert {table: len(MODELS[table].columns) for table in INVENTORY} == {
        "attack_surface_scan": 24,
        "attack_surface_asset": 32,
        "attack_surface_service": 30,
        "attack_surface_event": 11,
        "attack_surface_finding": 13,
    }
    assert not any(MODELS[table].indexes for table in SETUP)
