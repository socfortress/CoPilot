"""add criticality rules: a level for every agent with one of a rule's tags (#1434)

Revision ID: c1434b0d2e3f
Revises: b1434a0c1d2e
Create Date: 2026-12-08 18:00:00.000000

Two new tables. No existing table or row changes, so every criticality stays as it is:

- ``criticality_rule``: the rules, with the four that come with CoPilot. They are switched off, and
  inserted here only, so one an admin deletes doesn't come back.
- ``agent_rule_level``: the agents whose level a rule gave. Empty: a level without a row was set by hand,
  and the rules leave it alone. Cascades from the agent.

The downgrade drops both. The levels rules gave stay on the agents.
"""

from datetime import datetime
from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c1434b0d2e3f"
down_revision: Union[str, None] = "b1434a0c1d2e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# name, level, tags, servers only, only what listens on the network
STARTER_RULES = (
    ("Domain controllers", "Critical", ("domain-controller",), False, False),
    ("Internet-facing servers", "Critical", ("public-ip", "internet-exposed"), True, False),
    ("Database servers", "Critical", ("database",), True, True),
    ("Web and application servers", "High", ("web-server", "app-server"), True, False),
)


def upgrade() -> None:
    op.create_table(
        "criticality_rule",
        sa.Column("id", sa.Integer(), nullable=False, autoincrement=True),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("level", sa.String(length=16), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("servers_only", sa.Boolean(), nullable=False),
        sa.Column("listening_only", sa.Boolean(), nullable=False),
        sa.Column("customer_scope", sa.String(length=8), nullable=False),
        sa.Column("customer_codes", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by_username", sa.String(length=256), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_criticality_rule_name"),
    )
    op.create_table(
        "agent_rule_level",
        sa.Column("agent_row_id", sa.Integer(), nullable=False, autoincrement=False),
        sa.Column("rule_id", sa.Integer(), nullable=False),
        sa.Column("level", sa.String(length=16), nullable=False),
        sa.Column("set_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["agent_row_id"], ["agents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["rule_id"], ["criticality_rule.id"]),
        sa.PrimaryKeyConstraint("agent_row_id"),
    )
    op.create_index("ix_agent_rule_level_rule_id", "agent_rule_level", ["rule_id"])

    rules = sa.table(
        "criticality_rule",
        sa.column("name", sa.String()),
        sa.column("level", sa.String()),
        sa.column("tags", sa.JSON()),
        sa.column("servers_only", sa.Boolean()),
        sa.column("listening_only", sa.Boolean()),
        sa.column("customer_scope", sa.String()),
        sa.column("customer_codes", sa.JSON()),
        sa.column("enabled", sa.Boolean()),
        sa.column("version", sa.Integer()),
        sa.column("updated_at", sa.DateTime()),
    )
    op.bulk_insert(
        rules,
        [
            {
                "name": name,
                "level": level,
                "tags": [{"key": key, "value": ""} for key in tags],
                "servers_only": servers_only,
                "listening_only": listening_only,
                "customer_scope": "all",
                "customer_codes": [],
                "enabled": False,
                "version": 1,
                "updated_at": datetime.utcnow().replace(microsecond=0),
            }
            for name, level, tags, servers_only, listening_only in STARTER_RULES
        ],
    )


def downgrade() -> None:
    op.drop_table("agent_rule_level")
    op.drop_table("criticality_rule")
