"""add attack surface agent matching

Revision ID: c1468a0d1e2f
Revises: a1464b0c1d2e
Create Date: 2026-12-23 12:00:00.000000

External attack surface scanning (#1468): which of the customer's own Wazuh agents answers on each open
port. Two new tables and one new column.

- ``attack_surface_agent_match``: one row per port and agent, what CoPilot worked out. Unique on
  (service_id, agent_row_id). It goes with its port and with its agent.
- ``attack_surface_agent_decision``: what people said about it, which the matching never touches. Unique
  on (asset_id, transport, port, agent_row_id), where an empty transport and port 0 stand for every port.
  It goes with its asset and with its agent.
- ``attack_surface_service.host_name_source``: where the port's ``host_name`` was read, so that a
  computer's own name and a line in a mail server's greeting can be told apart. NULL for the names stored
  before this; the next scan that identifies the port fills it.

Nothing is backfilled: the first matches appear when the job has run, and those by name after the next
scans. MySQL 8 adds the column without rewriting the table. No other existing table changes.

MySQL keeps every step of an upgrade that is stopped half way, so each looks whether it was taken already.

The downgrade drops both tables and the column, and with them what people decided. It also takes the
automatic tag ``internet-exposed`` off the agents, since an earlier CoPilot can't say what it goes by.
"""

from typing import Sequence
from typing import Set
from typing import Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c1468a0d1e2f"
down_revision: Union[str, None] = "a1464b0c1d2e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SERVICE = "attack_surface_service"
MATCH = "attack_surface_agent_match"
DECISION = "attack_surface_agent_decision"
COLUMN = "host_name_source"
INDEXES = (
    ("ix_attack_surface_agent_match_agent_state", MATCH, ["agent_row_id", "state"]),
    ("ix_attack_surface_agent_match_customer_state", MATCH, ["customer_code", "state"]),
    ("ix_attack_surface_agent_decision_agent", DECISION, ["agent_row_id"]),
)
TAGS = sa.table("agent_automatic_tag", sa.column("tag_key", sa.String))


def _tables() -> Set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columns(table: str) -> Set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def _indexes(table: str) -> Set[str]:
    return {index["name"] for index in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    if COLUMN not in _columns(SERVICE):
        op.add_column(SERVICE, sa.Column(COLUMN, sa.String(length=32), nullable=True))

    if MATCH not in _tables():
        op.create_table(
            MATCH,
            sa.Column("id", sa.BigInteger(), nullable=False, autoincrement=True),
            sa.Column("customer_code", sa.String(length=50), nullable=False),
            sa.Column("service_id", sa.BigInteger(), nullable=False),
            sa.Column("agent_row_id", sa.Integer(), nullable=False),
            sa.Column("state", sa.String(length=16), nullable=False),
            sa.Column("method", sa.String(length=32), nullable=False),
            sa.Column("evidence", sa.JSON(), nullable=True),
            sa.Column("matched_at", sa.DateTime(), nullable=False),
            sa.Column("confirmed_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["service_id"], ["attack_surface_service.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["agent_row_id"], ["agents.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("service_id", "agent_row_id", name="uq_attack_surface_agent_match_service_agent"),
        )

    if DECISION not in _tables():
        op.create_table(
            DECISION,
            sa.Column("id", sa.BigInteger(), nullable=False, autoincrement=True),
            sa.Column("customer_code", sa.String(length=50), nullable=False),
            sa.Column("asset_id", sa.BigInteger(), nullable=False),
            sa.Column("transport", sa.String(length=16), nullable=False, server_default=""),
            sa.Column("port", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("agent_row_id", sa.Integer(), nullable=False),
            sa.Column("is_match", sa.Boolean(), nullable=False),
            sa.Column("decided_by_username", sa.String(length=256), nullable=True),
            sa.Column("decided_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["asset_id"], ["attack_surface_asset.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["agent_row_id"], ["agents.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("asset_id", "transport", "port", "agent_row_id", name="uq_attack_surface_agent_decision_port_agent"),
        )

    for name, table, columns in INDEXES:
        if name not in _indexes(table):
            op.create_index(name, table, columns)


def downgrade() -> None:
    op.execute(sa.delete(TAGS).where(TAGS.c.tag_key == "internet-exposed"))
    for table in (DECISION, MATCH):
        if table in _tables():
            op.drop_table(table)
    if COLUMN in _columns(SERVICE):
        op.drop_column(SERVICE, COLUMN)
