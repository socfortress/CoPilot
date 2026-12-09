"""The automatic tag tables (#1434): the models and migration b1434a0c1d2e must describe the same schema,
and the migration must only add tables and undo what it does.

No database (``test_agent_asset_context_models`` has the recorder).
``tests/e2e/automatic_tags_mysql_e2e.py`` runs the real thing on MySQL 8.0 and 8.4.
"""

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.agents.asset_context.utils import software
from app.db.universal_models import AgentAutomaticTag
from app.db.universal_models import AgentInventoryCheck
from tests.test_agent_asset_context_models import RecordingOp
from tests.test_agent_asset_context_models import keys_and_indexes
from tests.test_agent_asset_context_models import kind

MIGRATION = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "b1434a0c1d2e_add_automatic_asset_tags.py"
MODELS = {model.__tablename__: model.__table__ for model in (AgentAutomaticTag, AgentInventoryCheck)}


def run(step) -> RecordingOp:
    spec = importlib.util.spec_from_file_location("migration_b1434a0c1d2e", MIGRATION)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert (migration.revision, migration.down_revision) == ("b1434a0c1d2e", "539e6a04250b")
    migration.op = RecordingOp()
    getattr(migration, step)()
    return migration.op


@pytest.mark.parametrize("table", list(MODELS))
def test_the_tables_match_the_models(table):
    upgraded = run("upgrade")
    migrated = [element for element in upgraded.tables[table] if isinstance(element, sa.Column)]
    described = [(column.name, kind(column.type), column.nullable, column.server_default) for column in migrated]
    assert described == [(column.name, kind(column.type), column.nullable, None) for column in MODELS[table].columns]
    migrated_keys, model_keys = keys_and_indexes(upgraded, MODELS[table])
    assert migrated_keys == model_keys


def test_only_new_tables_and_the_downgrade_drops_them():
    assert {step[0] for step in run("upgrade").steps} == {"create_table", "create_index"}
    assert run("downgrade").steps == [("drop_table", "agent_inventory_check"), ("drop_table", "agent_automatic_tag")]


def test_everything_the_job_stores_fits_its_column():
    tags = [entry.tag for entry in software.SOFTWARE] + [software.PUBLIC_IP]
    assert max(len(key) for key, _ in tags) <= AgentAutomaticTag.__table__.c.tag_key.type.length
    assert max(len(value) for _, value in tags) <= AgentAutomaticTag.__table__.c.tag_value.type.length
    states = (software.FULL, software.NO_SERVICES, software.NO_INVENTORY, software.AMBIGUOUS)
    assert max(len(state) for state in states) <= AgentInventoryCheck.__table__.c.status.type.length
