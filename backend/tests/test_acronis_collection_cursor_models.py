"""The Acronis collection cursor: the `AcronisCollectionCursor` model and migration a1464a0b1c2d must
describe the same table, the migration must undo what it does, and Alembic must know the model.

Runs the migration itself on an in-memory SQLite through Alembic's `Operations`. The lab's MySQL 8.4
runs it at startup.
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa

from alembic.migration import MigrationContext
from alembic.operations import Operations
from app.integrations.acronis.models.collection import AcronisCollectionCursor

BACKEND = Path(__file__).resolve().parents[1]
MIGRATION = BACKEND / "alembic" / "versions" / "a1464a0b1c2d_add_acronis_collection_cursor.py"
TABLE = "acronis_collection_cursor"


def _migration():
    spec = importlib.util.spec_from_file_location("acronis_cursor_migration", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(engine, step):
    migration = _migration()
    with engine.begin() as conn:
        migration.op = Operations(MigrationContext.configure(conn))
        getattr(migration, step)()


def _columns(engine):
    return {c["name"]: c for c in sa.inspect(engine).get_columns(TABLE)}


def test_the_migration_comes_after_the_current_head_and_follows_the_naming():
    migration = _migration()
    assert migration.revision == "a1464a0b1c2d"
    assert migration.down_revision == "d1462a0b1c2d"


def test_the_migration_creates_the_models_table():
    engine = sa.create_engine("sqlite://")
    _run(engine, "upgrade")

    columns = _columns(engine)
    model = AcronisCollectionCursor.__table__.columns
    assert set(columns) == {c.name for c in model} == {"customer_code", "read_until", "deployed_at"}
    for name, column in columns.items():
        assert column["nullable"] == model[name].nullable, name
    assert sa.inspect(engine).get_pk_constraint(TABLE)["constrained_columns"] == ["customer_code"]
    assert isinstance(columns["read_until"]["type"], sa.DateTime)
    assert isinstance(columns["deployed_at"]["type"], sa.DateTime)
    assert columns["read_until"]["nullable"] and columns["deployed_at"]["nullable"]  # a Deploy leaves no read yet
    assert columns["customer_code"]["type"].length == model["customer_code"].type.length == 50


def test_the_downgrade_drops_the_table():
    engine = sa.create_engine("sqlite://")
    _run(engine, "upgrade")
    _run(engine, "downgrade")

    assert TABLE not in sa.inspect(engine).get_table_names()


def test_alembic_loads_the_model():
    # Autogenerate compares the models env.py imports: left out, it would propose dropping the table.
    env = (BACKEND / "alembic" / "env.py").read_text()
    assert "from app.integrations.acronis.models.collection import AcronisCollectionCursor" in env
