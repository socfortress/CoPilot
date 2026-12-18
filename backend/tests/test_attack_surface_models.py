"""The attack surface setup tables (#1468): the models and migration a1468a0b1c2d must describe the same
tables.

No database: the migration's ``upgrade()`` runs against a recorder standing in for Alembic's ``op``,
and what it would create is compared with the SQLModel tables. Alembic's autogenerate reads the models,
so a drift here would surface later as a surprise migration.
``tests/e2e/attack_surface_setup_mysql_e2e.py`` runs the real thing on MySQL.
"""
import importlib.util
from datetime import datetime
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.attack_surface.models.attack_surface import AttackSurfaceExclusion
from app.attack_surface.models.attack_surface import AttackSurfaceGlobal
from app.attack_surface.models.attack_surface import AttackSurfaceSeed
from app.attack_surface.models.attack_surface import AttackSurfaceSettings

BACKEND = Path(__file__).resolve().parents[1]
MIGRATION = BACKEND / "alembic" / "versions" / "a1468a0b1c2d_add_attack_surface_setup_tables.py"
CLASSES = (AttackSurfaceSettings, AttackSurfaceSeed, AttackSurfaceExclusion, AttackSurfaceGlobal)
MODELS = {model.__tablename__: model.__table__ for model in CLASSES}


class RecordingOp:
    def __init__(self):
        self.tables = {}
        self.rows = {}
        self.dropped = []

    def create_table(self, name, *elements):
        self.tables[name] = elements
        return name

    def bulk_insert(self, table, rows):
        self.rows[table] = rows

    def drop_table(self, name):
        self.dropped.append(name)


@pytest.fixture(scope="module")
def migration():
    spec = importlib.util.spec_from_file_location("migration_a1468a0b1c2d", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def recorded(migration):
    op = RecordingOp()
    migration.op = op
    migration.upgrade()
    migration.downgrade()
    return op


def kind(column_type) -> tuple:
    """A column type as the database sees it: its SQL family and, for strings, its length."""
    if isinstance(column_type, sa.types.TypeDecorator):  # SQLModel's AutoString
        column_type = column_type.impl
    for family in (sa.SmallInteger, sa.Integer, sa.Boolean, sa.DateTime, sa.JSON, sa.String):
        if isinstance(column_type, family):
            return (family.__name__, getattr(column_type, "length", None) if family is sa.String else None)
    raise AssertionError(f"unexpected type {column_type!r}")


def default(column) -> str | None:
    return None if column.server_default is None else str(column.server_default.arg)


def test_the_migration_chains_off_the_head_it_was_written_on(migration):
    assert migration.revision == "a1468a0b1c2d"
    assert migration.down_revision == "a1464a0b1c2d"


def test_it_creates_the_four_tables_and_drops_them(recorded):
    assert list(recorded.tables) == list(MODELS)
    assert recorded.dropped == list(reversed(list(recorded.tables)))


def test_it_inserts_the_kill_switch_row_with_scanning_allowed(recorded):
    assert list(recorded.rows) == ["attack_surface_global"]
    [row] = recorded.rows["attack_surface_global"]
    assert (row["id"], row["scanning_enabled"]) == (1, True)
    moment = row["updated_at"]
    assert isinstance(moment, datetime) and moment.tzinfo is None and moment.microsecond == 0


@pytest.mark.parametrize("table", list(MODELS))
def test_columns_match_the_model(recorded, table):
    migrated = {element.name: element for element in recorded.tables[table] if isinstance(element, sa.Column)}
    model = {column.name: column for column in MODELS[table].columns}
    assert list(migrated) == list(model), "the same columns, in the same order"
    for name, column in model.items():
        assert kind(migrated[name].type) == kind(column.type), name
        assert migrated[name].nullable == column.nullable, name
        assert default(migrated[name]) == default(column), name
    primary_key = [element for element in recorded.tables[table] if isinstance(element, sa.PrimaryKeyConstraint)]
    assert [list(constraint._pending_colargs) for constraint in primary_key] == [[column.name for column in MODELS[table].primary_key]]


@pytest.mark.parametrize("table", list(MODELS))
def test_keys_match_the_model(recorded, table):
    elements = recorded.tables[table]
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
    # The unique keys start with customer_code, so each also serves the foreign key: no index of its own.
    assert not MODELS[table].indexes


def test_a_customers_setup_goes_with_the_customer():
    for table in ("attack_surface_settings", "attack_surface_seed", "attack_surface_exclusion"):
        assert {(fk.target_fullname, fk.ondelete) for fk in MODELS[table].foreign_keys} == {("customers.customer_code", "CASCADE")}
    assert not MODELS["attack_surface_global"].foreign_keys


def test_no_setup_is_scanning_switched_off():
    settings = MODELS["attack_surface_settings"].columns
    assert default(settings["enabled"]) == "0"
    assert AttackSurfaceSettings.model_fields["enabled"].default is False
    assert settings["acknowledged_text_version"].nullable


def test_alembic_sees_the_models():
    # A model in a new file is invisible to autogenerate unless env.py imports it.
    source = (BACKEND / "alembic" / "env.py").read_text()
    for model in CLASSES:
        assert f"from app.attack_surface.models.attack_surface import {model.__name__}" in source


def test_no_column_is_named_after_a_mysql_reserved_word():
    reserved = {"check", "trigger", "references", "key", "keys", "index", "order", "group", "range", "condition", "usage", "database"}
    for table in MODELS.values():
        assert not reserved & {column.name for column in table.columns}, table.name
