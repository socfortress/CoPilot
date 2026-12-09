"""say which agent and customer each collected file is from

Revision ID: 539e6a04250b
Revises: a1414a0b1c2d
Create Date: 2026-12-06 09:00:00.000000

``agent_datastore`` named a file's agent by its Wazuh agent id alone, which changes when the agent is
registered again and is unique per Wazuh manager only. Two columns say whose the file is instead:

- ``agent_row_id``: the agent's row (``agents.id``), a foreign key with ON DELETE SET NULL; indexed.
- ``customer_code``: the customer it was collected for. Not a foreign key: deleting a customer must not
  delete its files or be refused over them.

``agent_id`` keeps the Wazuh id the file was collected under, which its ``object_key`` starts with.

Existing files are given the agent with their Wazuh id (where several have it, the one with the file's
Velociraptor client) and its customer, when the file is stored under that id too. Those are the files
that could already be downloaded from the agent's page, so nobody but an admin can read more than before.
The other files keep NULL in both columns, and only admins see them: the agent was registered again since
they were collected, and nothing says whether it is still the same customer's machine. The same goes for
a file whose Velociraptor client is another customer's agent's now.

The table holds one row per collection, so this is quick. The foreign key is added while its column is
still empty, with ``foreign_key_checks`` off on MySQL: in place, no table is copied. Each step looks at
what is there first, so an upgrade that was interrupted can run again.

The downgrade gives each file its agent's present Wazuh id, by which the code before this revision finds
it (a file of another customer than the agent's keeps the id it has), then drops the key, the index and
the columns.
"""

from collections import defaultdict
from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "539e6a04250b"
down_revision: Union[str, None] = "a1414a0b1c2d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "agent_datastore"
INDEX = "ix_agent_datastore_agent_row_id"
FOREIGN_KEY = "fk_agent_datastore_agent_row_id"
BATCH = 500

FILES = sa.table(
    TABLE,
    sa.column("id", sa.Integer),
    sa.column("agent_row_id", sa.Integer),
    sa.column("customer_code", sa.String),
    sa.column("agent_id", sa.String),
    sa.column("velociraptor_id", sa.String),
    sa.column("object_key", sa.String),
)
AGENTS = sa.table(
    "agents",
    sa.column("id", sa.Integer),
    sa.column("agent_id", sa.String),
    sa.column("customer_code", sa.String),
    sa.column("velociraptor_id", sa.String),
)


def _is_mysql() -> bool:
    return op.get_bind().dialect.name in ("mysql", "mariadb")


def _columns() -> set:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(TABLE)}


def _has_index() -> bool:
    return INDEX in {index["name"] for index in sa.inspect(op.get_bind()).get_indexes(TABLE)}


def _foreign_keys() -> list:
    """The names of the foreign keys on ``agent_row_id``."""
    keys = sa.inspect(op.get_bind()).get_foreign_keys(TABLE)
    return [key["name"] for key in keys if key.get("constrained_columns") == ["agent_row_id"] and key.get("name")]


def _customer(row) -> str:
    """A row's customer, compared as MySQL's collation does; '' for none."""
    return (row.customer_code or "").casefold()


def owner(file, with_id, with_client):
    """The agent the file is from, or None when nothing says: one of ``with_id``, the agents with its Wazuh
    id, unless ``with_client``, the agents with its Velociraptor client, say it is another customer's."""
    if not file.object_key.startswith(f"{file.agent_id}/"):
        return None
    if len(with_id) > 1:
        with_id = [agent for agent in with_id if agent in with_client]
    customers = {_customer(agent) for agent in with_id}
    if len(customers) != 1 or (with_client and not customers & {_customer(agent) for agent in with_client}):
        return None
    return with_id[0]


def set_owners(bind) -> None:
    """Give the existing files their agent and customer."""
    with_id, with_client = defaultdict(list), defaultdict(list)
    for agent in bind.execute(sa.select(AGENTS).order_by(AGENTS.c.id)).all():
        with_id[agent.agent_id].append(agent)
        with_client[agent.velociraptor_id].append(agent)
    owned = defaultdict(list)
    for file in bind.execute(sa.select(FILES)).all():
        agent = owner(file, with_id[file.agent_id], with_client[file.velociraptor_id])
        if agent is not None:
            owned[(agent.id, agent.customer_code)].append(file.id)
    for (agent_row_id, customer_code), ids in owned.items():
        for start in range(0, len(ids), BATCH):
            batch = FILES.c.id.in_(ids[start : start + BATCH])
            bind.execute(sa.update(FILES).where(batch).values(agent_row_id=agent_row_id, customer_code=customer_code))


def follow_agents(bind) -> None:
    """Give each file the Wazuh id its agent has now, unless it is another customer's."""
    agents = {agent.id: agent for agent in bind.execute(sa.select(AGENTS)).all()}
    for file in bind.execute(sa.select(FILES).where(FILES.c.agent_row_id.is_not(None))).all():
        agent = agents.get(file.agent_row_id)
        if agent is None or (file.customer_code and _customer(file) != _customer(agent)):
            continue
        if file.agent_id != agent.agent_id:
            bind.execute(sa.update(FILES).where(FILES.c.id == file.id).values(agent_id=agent.agent_id))


def upgrade() -> None:
    columns = _columns()
    if "agent_row_id" not in columns:
        op.add_column(TABLE, sa.Column("agent_row_id", sa.Integer(), nullable=True))
    if "customer_code" not in columns:
        op.add_column(TABLE, sa.Column("customer_code", sa.String(length=50), nullable=True))
    if not _has_index():
        op.create_index(INDEX, TABLE, ["agent_row_id"])
    if not _foreign_keys():
        mysql = _is_mysql()
        if mysql:
            op.execute("SET SESSION foreign_key_checks = 0")
        try:
            op.create_foreign_key(FOREIGN_KEY, TABLE, "agents", ["agent_row_id"], ["id"], ondelete="SET NULL")
        finally:
            if mysql:
                op.execute("SET SESSION foreign_key_checks = 1")
    set_owners(op.get_bind())


def downgrade() -> None:
    columns = _columns()
    if {"agent_row_id", "customer_code"} <= columns:
        follow_agents(op.get_bind())
    for name in _foreign_keys():
        op.drop_constraint(name, TABLE, type_="foreignkey")
    if _has_index():
        op.drop_index(INDEX, table_name=TABLE)
    for name in ("customer_code", "agent_row_id"):
        if name in columns:
            op.drop_column(TABLE, name)
