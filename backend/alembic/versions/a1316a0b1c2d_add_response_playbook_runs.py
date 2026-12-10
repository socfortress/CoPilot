"""add response playbook run + node_run tables (Response Builder async flow engine, #1316)

Revision ID: a1316a0b1c2d
Revises: c1434b0d2e3f
Create Date: 2026-11-12

Durable state for a response-playbook run: one ``response_playbook_run`` per launch (status, the
graph/entities snapshot) and one ``response_playbook_node_run`` per node (live status + result),
so the builder can launch, poll and later replay a run.

Re-chained 2026-11-23 when origin/main was merged into branch 1316: this migration originally sat on
``e1310a0b1c2d``, the same parent as main's ``f1312a0b1c2d``, which forked the history into two heads.
It now follows main's head ``c1434b0d2e3f`` so the chain is linear (… → c1434b0d2e3f → a1316a → b → c → d).
"""
from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

revision: str = "a1316a0b1c2d"
down_revision: Union[str, Sequence[str], None] = "c1434b0d2e3f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "response_playbook_run",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("run_uuid", sa.String(length=64), nullable=False),
        sa.Column("customer_code", sa.String(length=50), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("dry_run", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("node_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ok_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("graph_snapshot", sa.JSON(), nullable=False),
        sa.Column("entities_snapshot", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_response_playbook_run_run_uuid", "response_playbook_run", ["run_uuid"], unique=True)

    op.create_table(
        "response_playbook_node_run",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("run_uuid", sa.String(length=64), nullable=False),
        sa.Column("node_id", sa.String(length=64), nullable=False),
        sa.Column("node_type", sa.String(length=100), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_response_playbook_node_run_run_uuid", "response_playbook_node_run", ["run_uuid"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_response_playbook_node_run_run_uuid", table_name="response_playbook_node_run")
    op.drop_table("response_playbook_node_run")
    op.drop_index("ix_response_playbook_run_run_uuid", table_name="response_playbook_run")
    op.drop_table("response_playbook_run")
