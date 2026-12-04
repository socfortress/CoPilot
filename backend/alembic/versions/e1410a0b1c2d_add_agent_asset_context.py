"""add asset context for agents: criticality levels, role, services, owner, tags and notes (#1410)

Revision ID: e1410a0b1c2d
Revises: d107e4b1a9c3
Create Date: 2026-12-04 12:00:00.000000

- ``agents.criticality``: Low, Medium, High or Critical, or null for an agent nobody has assessed
  (Not set). Backfilled from ``critical_asset``: true becomes Critical, and false stays Not set,
  since false never said whether anyone had looked. ``critical_asset`` stays, always equal to
  ``criticality = 'Critical'``: talon-analyst reads it, and older clients still set it.
- ``agent_asset_context``: one row per agent (role, hosted services, owner, business unit, notes,
  version), keyed by the agent's row id.
- ``agent_asset_tag``: labels and key=value pairs, unique per agent, indexed by customer for filtering.

Both tables cascade from the agent and from the customer their rows were written for. Nothing reads
an empty table differently, and a null criticality is what every agent but a critical one had.

The downgrade sets ``critical_asset`` from the criticality once more (the service keeps them equal,
so this changes nothing unless a row was edited by hand), then drops both tables and the column. Only
the Critical flag survives it.
"""

from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e1410a0b1c2d"
down_revision: Union[str, None] = "d107e4b1a9c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CRITICAL = "Critical"


def _agents() -> sa.Table:
    return sa.table("agents", sa.column("criticality", sa.String), sa.column("critical_asset", sa.Boolean))


def upgrade() -> None:
    op.add_column("agents", sa.Column("criticality", sa.String(length=16), nullable=True))
    op.create_index("ix_agents_criticality", "agents", ["criticality"])
    agents = _agents()
    op.execute(agents.update().where(agents.c.critical_asset == sa.true()).values(criticality=CRITICAL))

    op.create_table(
        "agent_asset_context",
        sa.Column("agent_row_id", sa.Integer(), nullable=False, autoincrement=False),
        sa.Column("customer_code", sa.String(length=50), nullable=False),
        sa.Column("role", sa.String(length=64), nullable=True),
        sa.Column("services", sa.JSON(), nullable=False),
        sa.Column("owner", sa.String(length=128), nullable=True),
        sa.Column("business_unit", sa.String(length=128), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by_user_id", sa.Integer(), nullable=True),
        sa.Column("updated_by_username", sa.String(length=256), nullable=True),
        sa.ForeignKeyConstraint(["agent_row_id"], ["agents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["customer_code"], ["customers.customer_code"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("agent_row_id"),
    )
    # MySQL drops the index it made for the customer's foreign key once this one can serve it.
    op.create_index("ix_agent_asset_context_customer_code", "agent_asset_context", ["customer_code"])

    op.create_table(
        "agent_asset_tag",
        sa.Column("id", sa.Integer(), nullable=False, autoincrement=True),
        sa.Column("agent_row_id", sa.Integer(), nullable=False),
        sa.Column("customer_code", sa.String(length=50), nullable=False),
        sa.Column("tag_key", sa.String(length=64), nullable=False),
        sa.Column("tag_value", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("created_by_username", sa.String(length=256), nullable=True),
        sa.ForeignKeyConstraint(["agent_row_id"], ["agents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["customer_code"], ["customers.customer_code"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("agent_row_id", "tag_key", "tag_value", name="uq_agent_asset_tag"),
    )
    op.create_index("ix_agent_asset_tag_customer_key_value", "agent_asset_tag", ["customer_code", "tag_key", "tag_value"])


def downgrade() -> None:
    agents = _agents()
    op.execute(agents.update().values(critical_asset=sa.case((agents.c.criticality == CRITICAL, sa.true()), else_=sa.false())))
    # The tables only: MySQL refuses to drop an index a foreign key relies on.
    op.drop_table("agent_asset_tag")
    op.drop_table("agent_asset_context")
    op.drop_index("ix_agents_criticality", table_name="agents")
    op.drop_column("agents", "criticality")
