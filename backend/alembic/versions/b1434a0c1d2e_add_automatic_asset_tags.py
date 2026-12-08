"""add automatic asset tags: the software found on an agent in Wazuh's inventory (#1434)

Revision ID: b1434a0c1d2e
Revises: 539e6a04250b
Create Date: 2026-12-08 12:00:00.000000

Two new tables, both empty until the job's first run. No existing table or row changes.

- ``agent_automatic_tag``: the tags CoPilot puts on agents, beside the ones people add
  (``agent_asset_tag``), with what each is based on. Cascades from the agent and from the customer it was
  found for.
- ``agent_inventory_check``: when each agent was last checked, and how far Wazuh's inventory allowed it.
  Cascades from the agent.

The downgrade drops both. The job would find the tags again.
"""

from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b1434a0c1d2e"
down_revision: Union[str, None] = "539e6a04250b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "agent_automatic_tag",
        sa.Column("id", sa.Integer(), nullable=False, autoincrement=True),
        sa.Column("agent_row_id", sa.Integer(), nullable=False),
        sa.Column("customer_code", sa.String(length=50), nullable=False),
        sa.Column("tag_key", sa.String(length=64), nullable=False),
        sa.Column("tag_value", sa.String(length=128), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("listens_on_network", sa.Boolean(), nullable=False),
        sa.Column("found_at", sa.DateTime(), nullable=False),
        sa.Column("missing_days", sa.Integer(), nullable=False),
        sa.Column("missing_on", sa.Date(), nullable=True),
        sa.ForeignKeyConstraint(["agent_row_id"], ["agents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["customer_code"], ["customers.customer_code"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("agent_row_id", "tag_key", "tag_value", name="uq_agent_automatic_tag"),
    )
    op.create_index("ix_agent_automatic_tag_customer_key_value", "agent_automatic_tag", ["customer_code", "tag_key", "tag_value"])

    op.create_table(
        "agent_inventory_check",
        sa.Column("agent_row_id", sa.Integer(), nullable=False, autoincrement=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("checked_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["agent_row_id"], ["agents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("agent_row_id"),
    )


def downgrade() -> None:
    op.drop_table("agent_inventory_check")
    op.drop_table("agent_automatic_tag")
