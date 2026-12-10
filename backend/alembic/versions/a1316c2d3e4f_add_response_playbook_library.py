"""add response_playbook library table (saved playbooks, #1316 phase 6)

Revision ID: a1316c2d3e4f
Revises: a1316b1c2d3e
Create Date: 2026-11-12
"""
from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

revision: str = "a1316c2d3e4f"
down_revision: Union[str, Sequence[str], None] = "a1316b1c2d3e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "response_playbook",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("graph", sa.JSON(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("customer_code", sa.String(length=50), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_response_playbook_name", "response_playbook", ["name"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_response_playbook_name", table_name="response_playbook")
    op.drop_table("response_playbook")
