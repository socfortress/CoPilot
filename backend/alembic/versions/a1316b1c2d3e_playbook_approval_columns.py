"""response playbook: persist the launched-from alert + the approval decision (#1316 phase 5)

Revision ID: a1316b1c2d3e
Revises: a1316a0b1c2d
Create Date: 2026-11-12

A change (response) node is not executed during the run — it is recorded ``awaiting_approval`` and
run later by an approver in a separate request, which reads the alert from the run row and records
who decided on the node.
"""
from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

revision: str = "a1316b1c2d3e"
down_revision: Union[str, Sequence[str], None] = "a1316a0b1c2d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("response_playbook_run", sa.Column("alert_id", sa.Integer(), nullable=True))
    op.add_column("response_playbook_node_run", sa.Column("decided_by", sa.String(length=255), nullable=True))
    op.add_column("response_playbook_node_run", sa.Column("decided_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("response_playbook_node_run", "decided_at")
    op.drop_column("response_playbook_node_run", "decided_by")
    op.drop_column("response_playbook_run", "alert_id")
