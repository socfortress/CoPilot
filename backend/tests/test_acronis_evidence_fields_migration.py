"""Migration a1464b0c1d2e: an ``acronis`` alert source from v0.2.08 gains the incident evidence fields, once (#1464).

The migration runs for real on SQLite; no MySQL here.
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.pool import StaticPool

from alembic.migration import MigrationContext
from alembic.operations import Operations
from app.incidents.models import FieldName
from app.incidents.models import IoCFieldName
from app.integrations.acronis.services import alert_source

MIGRATION = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "a1464b0c1d2e_add_acronis_incident_evidence_fields.py"


def load_migration():
    spec = importlib.util.spec_from_file_location("migration_a1464b0c1d2e", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODULE = load_migration()
#: What v0.2.08 registered. Written out, as in the migration: later fields come with migrations of their own.
OLD_FIELDS = (
    "acronis_event_type",
    "acronis_change",
    "acronis_severity",
    "acronis_verdict",
    "acronis_state",
    "acronis_mitigation_state",
    "acronis_incident_categories",
    "acronis_threat_names",
    "acronis_detections_count",
    "acronis_incident_short_id",
    "acronis_incident_link",
    "acronis_host_address",
    "acronis_event_time",
    "acronis_alert_type",
    "acronis_alert_category",
    "acronis_alert_severity",
    "acronis_alert_details_title",
    "message",
)


def database(fields=(), iocs=()):
    engine = sa.create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        for model, rows in ((FieldName, fields), (IoCFieldName, iocs)):
            model.__table__.create(conn)
            for source, name in rows:
                conn.execute(sa.insert(model.__table__).values(source=source, field_name=name))
    return engine


def migrate(engine, step="upgrade"):
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(MODULE, step)()


def rows(engine, model):
    table = model.__table__
    with engine.connect() as conn:
        return sorted(tuple(row) for row in conn.execute(sa.select(table.c.source, table.c.field_name)))


def acronis(names):
    return [("acronis", name) for name in names]


def test_a_source_from_v0_2_08_gains_the_evidence_fields_and_the_ioc():
    engine = database(acronis(OLD_FIELDS))
    migrate(engine)

    assert rows(engine, FieldName) == sorted(acronis([*OLD_FIELDS, *MODULE.NEW_ALERT_FIELDS]))
    assert rows(engine, IoCFieldName) == [("acronis", "acronis_ioc")]
    # Every field the migration adds is one CoPilot still reads.
    assert {*OLD_FIELDS, *MODULE.NEW_ALERT_FIELDS} <= set(alert_source.ALERT_FIELDS)


def test_without_the_acronis_source_nothing_is_added():
    others = [("wazuh", "rule_description"), ("office365", "acronis_ioc")]
    engine = database(others)
    migrate(engine)

    assert rows(engine, FieldName) == sorted(others)
    assert rows(engine, IoCFieldName) == []


def test_fields_added_by_hand_are_not_repeated_and_a_removed_old_one_stays_removed():
    kept = [name for name in OLD_FIELDS if name != "acronis_verdict"]
    engine = database(acronis([*kept, "acronis_trigger_process_name"]), acronis(["acronis_ioc"]))
    migrate(engine)

    names = [name for _, name in rows(engine, FieldName)]
    assert names.count("acronis_trigger_process_name") == 1
    assert "acronis_verdict" not in names
    assert rows(engine, IoCFieldName) == [("acronis", "acronis_ioc")]


def test_the_downgrade_keeps_the_rows():
    engine = database(acronis(OLD_FIELDS))
    migrate(engine)
    before = rows(engine, FieldName), rows(engine, IoCFieldName)
    migrate(engine, "downgrade")

    assert (rows(engine, FieldName), rows(engine, IoCFieldName)) == before
