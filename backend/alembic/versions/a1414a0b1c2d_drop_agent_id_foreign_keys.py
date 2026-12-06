"""drop the foreign keys from agent_vulnerabilities and agent_datastore to agents.agent_id (#1414)

Revision ID: a1414a0b1c2d
Revises: f1412a0b1c2d
Create Date: 2026-12-05 16:00:00.000000

``agents.agent_id`` is the Wazuh agent id. It is unique per Wazuh manager only, so two rows may carry
the same one: two customers' agents, or a stale row beside a new one after a manager was replaced
(its ids start again at 001, and the sync matches rows by host name and never removes one). The
column is non-unique on purpose, and InnoDB applies a foreign key's actions to every child row with
the value, whichever parent row they were meant for:

- deleting one agent's row deleted every customer's ``agent_vulnerabilities`` rows with its id
  (ON DELETE CASCADE);
- ``agent_datastore``'s ON DELETE RESTRICT refused to delete any row with the id while a data store
  row had it;
- the sync giving one agent a new id moved every customer's child rows to that id (ON UPDATE CASCADE).

CoPilot now keeps these rows itself (``app/agents/services/agent_rows.py``): deleting an agent takes
only its own child rows, and the sync moves only its own. The indexes on ``agent_id`` stay.

Dropping a foreign key is in place on MySQL: no table is copied. The keys are found by inspection,
as 344a0d58f444 found the ones before it.

The downgrade puts both keys back as 344a0d58f444 made them (ON UPDATE CASCADE; ON DELETE CASCADE for
the vulnerabilities, RESTRICT for the data store), with ``foreign_key_checks`` off for those statements
on MySQL: with it on, MySQL copies each table to check the key, and refuses the downgrade over a row
whose agent is gone; off, it adds the key in place and keeps such a row.
"""

from typing import List
from typing import Sequence
from typing import Union

from sqlalchemy import inspect

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1414a0b1c2d"
down_revision: Union[str, None] = "f1412a0b1c2d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

REFERRED = "agents"
COLUMN = "agent_id"

#: (table, constraint name, ON DELETE) as 344a0d58f444 made them; both were ON UPDATE CASCADE.
KEYS = [
    ("agent_vulnerabilities", "fk_agent_vulnerabilities_agent_id", "CASCADE"),
    ("agent_datastore", "fk_agent_datastore_agent_id", None),
]


def _is_mysql() -> bool:
    return op.get_bind().dialect.name in ("mysql", "mariadb")


def _agent_id_keys(table: str) -> List[str]:
    """The names of the foreign keys on ``table`` pointing at ``agents.agent_id``."""
    return [
        key["name"]
        for key in inspect(op.get_bind()).get_foreign_keys(table)
        if key.get("referred_table") == REFERRED and key.get("constrained_columns") == [COLUMN] and key.get("name")
    ]


def upgrade() -> None:
    for table, _, _ in KEYS:
        for name in _agent_id_keys(table):
            op.drop_constraint(name, table, type_="foreignkey")


def downgrade() -> None:
    if not _is_mysql():
        # SQLite never enforced them, and can't add a constraint to a table in place.
        return
    op.execute("SET SESSION foreign_key_checks = 0")
    try:
        for table, name, ondelete in KEYS:
            if _agent_id_keys(table):
                continue
            op.create_foreign_key(name, table, REFERRED, [COLUMN], [COLUMN], onupdate="CASCADE", ondelete=ondelete)
    finally:
        op.execute("SET SESSION foreign_key_checks = 1")
