"""The criticality rule tables (#1434): the models and migration c1434b0d2e3f must describe the same schema,
and the migration must only add tables, with the rules that come with CoPilot switched off.

No database (``test_agent_asset_context_models`` has the recorder).
``tests/e2e/criticality_rules_mysql_e2e.py`` runs the real thing on MySQL 8.0 and 8.4.
"""

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.agents.asset_context.schema.criticality_rules import RULE_NAME_MAX
from app.agents.asset_context.schema.criticality_rules import RuleBody
from app.agents.asset_context.utils import software
from app.agents.asset_context.utils.criticality_rules import EXCEPT
from app.db.universal_models import AgentRuleLevel
from app.db.universal_models import Agents
from app.db.universal_models import CriticalityRule
from tests.test_agent_asset_context_models import RecordingOp
from tests.test_agent_asset_context_models import keys_and_indexes
from tests.test_agent_asset_context_models import kind

MIGRATION = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "c1434b0d2e3f_add_criticality_rules.py"
MODELS = {model.__tablename__: model.__table__ for model in (CriticalityRule, AgentRuleLevel)}


def run(step) -> RecordingOp:
    spec = importlib.util.spec_from_file_location("migration_c1434b0d2e3f", MIGRATION)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert (migration.revision, migration.down_revision) == ("c1434b0d2e3f", "b1434a0c1d2e")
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
    assert {step[0] for step in run("upgrade").steps} == {"create_table", "create_index", "bulk_insert"}
    assert run("downgrade").steps == [("drop_table", "agent_rule_level"), ("drop_table", "criticality_rule")]


def test_four_rules_come_with_copilot_switched_off():
    rows = run("upgrade").rows
    assert list(rows) == ["criticality_rule"]
    described = [
        (row["name"], row["level"], [tag["key"] for tag in row["tags"]], row["servers_only"], row["listening_only"], row["enabled"])
        for row in rows["criticality_rule"]
    ]
    assert described == [
        ("Domain controllers", "Critical", ["domain-controller"], False, False, False),
        ("Internet-facing servers", "Critical", ["public-ip", "internet-exposed"], True, False, False),
        ("Database servers", "Critical", ["database"], True, True, False),
        ("Web and application servers", "High", ["web-server", "app-server"], True, False, False),
    ]
    # Behind NAT or a load balancer, nothing on the host shows internet-exposed: external scans give it (#1468).
    automatic = {key for key, _value in [*(entry.tag for entry in software.SOFTWARE), software.PUBLIC_IP, software.EXPOSED]}
    assert {tag["key"] for row in rows["criticality_rule"] for tag in row["tags"]} <= automatic
    for row in rows["criticality_rule"]:
        saved = {name: row[name] for name in RuleBody.model_fields}
        assert RuleBody.model_validate(saved).model_dump(exclude={"tags"}) == {name: saved[name] for name in saved if name != "tags"}
        assert set(MODELS["criticality_rule"].columns.keys()) - set(row) == {"id", "updated_by_username"}


def test_everything_a_rule_stores_fits_its_column():
    columns = MODELS["criticality_rule"].c
    assert columns.name.type.length == RULE_NAME_MAX and columns.customer_scope.type.length >= len(EXCEPT)
    assert columns.level.type.length == MODELS["agent_rule_level"].c.level.type.length == Agents.__table__.c.criticality.type.length
