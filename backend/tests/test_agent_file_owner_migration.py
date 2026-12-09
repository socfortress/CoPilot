"""Migration 539e6a04250b: whose each file collected before it is, and the columns that say so.

The two data steps run on in-memory SQLite; ``upgrade()`` and ``downgrade()`` run against a recorder
standing in for Alembic's ``op``, which must describe what the model does: Alembic's autogenerate reads the
models, so a drift here would surface later as a surprise migration. No MySQL:
``tests/e2e/agent_files_owner_mysql_e2e.py`` runs the real thing on 8.0 and 8.4.

Run with: cd backend && python -m pytest tests/test_agent_file_owner_migration.py
"""

import importlib.util
from datetime import datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlmodel import Session
from sqlmodel import SQLModel

from app.db.universal_models import AgentDataStore
from app.db.universal_models import Agents

MIGRATION = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "539e6a04250b_add_collected_file_owner.py"
TABLE = "agent_datastore"
COLUMNS = ["agent_row_id", "customer_code"]
INDEX = "ix_agent_datastore_agent_row_id"
KEY = "fk_agent_datastore_agent_row_id"


@pytest.fixture
def migration():
    spec = importlib.util.spec_from_file_location("migration_539e6a04250b", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ── the existing files ──────────────────────────────────────────────────────────────────────────

#: (agent id, customer, Velociraptor client); the row ids follow. 001 is two customers' id, 006 two rows
#: of one customer's machine.
AGENTS = [
    ("001", "acme", "C.1"),
    ("001", "globex", "C.2"),
    ("002", "acme", "C.3"),
    ("003", None, "C.4"),
    ("005", "globex", "C.5"),
    ("006", "acme", "C.6"),
    ("006", "ACME", "C.6"),
]


def run_on_sqlite(step, files):
    """``step`` on a database with AGENTS and ``files``. A file is (agent id, client, the id it is stored
    under) and its owner, if any. Answers each file's agent id, agent row and customer afterwards."""
    engine = sa.create_engine("sqlite://")
    SQLModel.metadata.create_all(engine, tables=[model.__table__ for model in (Agents, AgentDataStore)])
    with Session(engine) as session:
        for number, (agent_id, customer, client) in enumerate(AGENTS, start=1):
            session.add(
                Agents(
                    id=number,
                    agent_id=agent_id,
                    ip_address="192.0.2.1",
                    os="Windows",
                    hostname=f"host-{number}",
                    label="default",
                    wazuh_last_seen=datetime(2026, 11, 1),
                    wazuh_agent_version="4.14.1",
                    velociraptor_id=client,
                    customer_code=customer,
                ),
            )
        for number, (agent_id, client, stored_under, *owner) in enumerate(files, start=1):
            row, customer = owner or (None, None)
            session.add(
                AgentDataStore(
                    id=number,
                    agent_row_id=row,
                    customer_code=customer,
                    agent_id=agent_id,
                    velociraptor_id=client,
                    artifact_name="Generic.Client.Info",
                    flow_id=f"F.{number}",
                    object_key=f"{stored_under}/F.{number}/f.zip",
                    file_name="f.zip",
                    file_size=1,
                    file_hash="h",
                ),
            )
        session.commit()
    with engine.begin() as connection:
        step(connection)
        table = AgentDataStore.__table__.c
        return [
            tuple(row) for row in connection.execute(sa.select(table.agent_id, table.agent_row_id, table.customer_code).order_by(table.id))
        ]


@pytest.mark.parametrize(
    ("agent_id", "client", "stored_under", "owner"),
    [
        ("002", "C.3", "002", (3, "acme")),
        ("002", "C.9", "002", (3, "acme")),  # from the agent's client before
        ("002", "C.1", "002", (3, "acme")),  # a client another of the customer's agents has now
        ("001", "C.1", "001", (1, "acme")),
        ("001", "C.2", "001", (2, "globex")),
        ("006", "C.6", "006", (6, "acme")),
        ("003", "C.4", "003", (4, None)),  # the agent has no customer
        ("001", "C.9", "001", (None, None)),  # neither 001's client
        ("999", "C.9", "999", (None, None)),  # the agent is gone
        # The client is on an agent of another customer, or of none, or the other way round.
        ("002", "C.5", "002", (None, None)),
        ("002", "C.4", "002", (None, None)),
        ("003", "C.3", "003", (None, None)),
        # Registered again since: the file may be from another customer's machine.
        ("005", "C.5", "004", (None, None)),
        ("005", "C.5", "0050", (None, None)),
        ("001", "C.1", "004", (None, None)),
    ],
)
def test_a_file_gets_the_agent_and_customer_it_is_known_to_be_from(migration, agent_id, client, stored_under, owner):
    assert run_on_sqlite(migration.set_owners, [(agent_id, client, stored_under)]) == [(agent_id, *owner)]


def test_every_file_is_given_its_own_agent(migration, monkeypatch):
    monkeypatch.setattr(migration, "BATCH", 2)
    files = [("002", "C.3", "002")] * 5 + [("001", "C.2", "001"), ("005", "C.5", "004")]
    owners = [("002", 3, "acme")] * 5 + [("001", 2, "globex"), ("005", None, None)]
    assert run_on_sqlite(migration.set_owners, files) == owners


def test_the_downgrade_gives_a_file_the_id_its_agent_has_now(migration):
    """By which the code before finds it, and moved it at every registration."""
    files = [
        ("001", "C.3", "001", 3, "ACME"),  # agent 002 now
        ("001", "C.9", "001", 5, "acme"),  # another customer's machine has the agent now
        ("001", "C.4", "001", 4, None),
        ("001", "C.9", "001"),
    ]
    after = [("002", 3, "ACME"), ("001", 5, "acme"), ("003", 4, None), ("001", None, None)]
    assert run_on_sqlite(migration.follow_agents, files) == after


# ── the columns ─────────────────────────────────────────────────────────────────────────────────


class RecordingOp:
    """What ``upgrade()`` and ``downgrade()`` do, on a table that has ``existing`` of it already."""

    def __init__(self, migration, monkeypatch, existing=(), mysql=True, refuse_key=False):
        self.steps, self.made, self.refuse_key = [], {}, refuse_key
        monkeypatch.setattr(migration, "op", self)
        monkeypatch.setattr(migration, "_is_mysql", lambda: mysql)
        monkeypatch.setattr(migration, "_columns", lambda: {"id", "agent_id", *existing})
        monkeypatch.setattr(migration, "_has_index", lambda: INDEX in existing)
        monkeypatch.setattr(migration, "_foreign_keys", lambda: [KEY] if KEY in existing else [])
        monkeypatch.setattr(migration, "set_owners", lambda bind: self.steps.append("set owners"))
        monkeypatch.setattr(migration, "follow_agents", lambda bind: self.steps.append("follow agents"))

    def get_bind(self):
        return None

    def add_column(self, table, column):
        self.steps.append(f"add {column.name}")
        self.made[column.name] = (table, column)

    def create_index(self, name, table, columns):
        self.steps.append(f"add {name}")
        self.made[name] = (table, columns)

    def create_foreign_key(self, name, source, referent, local_cols, remote_cols, ondelete=None):
        self.steps.append(f"add {name}")
        if self.refuse_key:
            raise RuntimeError("the server refused the key")
        self.made[name] = (source, local_cols, f"{referent}.{remote_cols[0]}", ondelete)

    def execute(self, statement):
        self.steps.append(statement)

    def drop_constraint(self, name, table, type_):
        self.steps.append(f"drop {name}")

    def drop_index(self, name, table_name):
        self.steps.append(f"drop {name}")

    def drop_column(self, table, name):
        self.steps.append(f"drop {name}")


CHECKS_OFF, CHECKS_ON = "SET SESSION foreign_key_checks = 0", "SET SESSION foreign_key_checks = 1"
#: The index before the key: MySQL would make one of its own for it. The key while its column is empty.
UPGRADE = [*(f"add {name}" for name in COLUMNS), f"add {INDEX}", CHECKS_OFF, f"add {KEY}", CHECKS_ON, "set owners"]


def test_the_migration_matches_the_model(migration, monkeypatch):
    op = RecordingOp(migration, monkeypatch)
    migration.upgrade()
    assert (migration.revision, migration.down_revision) == ("539e6a04250b", "a1414a0b1c2d")
    assert op.steps == UPGRADE

    model = AgentDataStore.__table__
    for name in COLUMNS:
        table, column = op.made[name]
        assert table == TABLE and column.nullable and model.c[name].nullable
        assert getattr(column.type, "length", None) == getattr(model.c[name].type, "length", None)
    assert isinstance(op.made["agent_row_id"][1].type, sa.Integer) and isinstance(model.c.agent_row_id.type, sa.Integer)
    assert model.c.customer_code.type.length == 50 and not model.c.customer_code.foreign_keys
    (index,) = [index for index in model.indexes if "agent_row_id" in index.columns]
    assert (index.name, op.made[INDEX]) == (INDEX, (TABLE, ["agent_row_id"]))
    (key,) = model.c.agent_row_id.foreign_keys
    assert (
        op.made[KEY] == (TABLE, ["agent_row_id"], key.target_fullname, key.ondelete) == (TABLE, ["agent_row_id"], "agents.id", "SET NULL")
    )


def test_other_databases_never_touch_the_checks(migration, monkeypatch):
    op = RecordingOp(migration, monkeypatch, mysql=False)
    migration.upgrade()
    assert op.steps == [step for step in UPGRADE if step not in (CHECKS_OFF, CHECKS_ON)]


def test_the_checks_come_back_on_when_the_key_is_refused(migration, monkeypatch):
    op = RecordingOp(migration, monkeypatch, refuse_key=True)
    with pytest.raises(RuntimeError):
        migration.upgrade()
    assert op.steps[-1] == CHECKS_ON


@pytest.mark.parametrize("done", range(5))
def test_an_interrupted_upgrade_goes_on_where_it_stopped(migration, monkeypatch, done):
    """MySQL commits each ALTER on its own."""
    op = RecordingOp(migration, monkeypatch, existing=[*COLUMNS, INDEX, KEY][:done])
    migration.upgrade()
    left = UPGRADE[done:] if done < 4 else ["set owners"]
    assert op.steps == left


def test_the_downgrade_undoes_it(migration, monkeypatch):
    op = RecordingOp(migration, monkeypatch, existing=[*COLUMNS, INDEX, KEY])
    migration.downgrade()
    assert op.steps == ["follow agents", f"drop {KEY}", f"drop {INDEX}", "drop customer_code", "drop agent_row_id"]


def test_an_interrupted_downgrade_goes_on_where_it_stopped(migration, monkeypatch):
    op = RecordingOp(migration, monkeypatch, existing=["agent_row_id"])
    migration.downgrade()
    assert op.steps == ["drop agent_row_id"]
