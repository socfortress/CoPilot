"""mirror talon-analyst's investigation cards (talon-analyst plan AP-5, SPEC D85 e, D106)

Revision ID: d106c5a2e7b4
Revises: d105a6e3c2b8
Create Date: 2026-12-02 12:00:00.000000

talon-analyst's AP-5: an automatic investigation calling a collection at a level that is effectively
``propose`` records a **card**, an action proposal bound to its job instead of a chat thread, which a
D47 approver decides on the alert. CoPilot reads a job's cards when the job ends.

- ``talon_action_request``: ``thread_id`` becomes nullable (a card has none); ``job_id`` (indexed),
  ``alert_id`` (indexed), ``level`` and ``model`` (a card's, as talon-analyst sent them, checked against
  CoPilot's own records), and ``deny_reason`` (required to deny a card, whose decision is the agreement
  gate's evidence, SPEC D104).
- ``talon_job_card_read``: one row per ended job whose cards CoPilot read (or is reading, or will try
  again), so each job is read once.

Nothing is backfilled. The downgrade deletes the cards (they can't exist without ``job_id``) and the
reads, then restores ``thread_id``'s NOT NULL.
"""
from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d106c5a2e7b4"
down_revision: Union[str, None] = "d105a6e3c2b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ACTIONS = "talon_action_request"
READS = "talon_job_card_read"
#: The columns this revision adds to ``talon_action_request``, all nullable.
COLUMNS = {
    "job_id": lambda: sa.String(length=64),
    "alert_id": sa.Integer,
    "level": sa.Integer,
    "model": lambda: sa.String(length=80),
    "deny_reason": lambda: sa.String(length=32),
}
INDEXED = ("job_id", "alert_id")


def upgrade() -> None:
    # Batch mode: ALTERs in place on MySQL, a copy of the table on SQLite (which can't alter a column).
    with op.batch_alter_table(ACTIONS) as batch:
        batch.alter_column("thread_id", existing_type=sa.String(length=36), nullable=True)
        for name, kind in COLUMNS.items():
            batch.add_column(sa.Column(name, kind(), nullable=True))
    for column in INDEXED:
        op.create_index(f"ix_{ACTIONS}_{column}", ACTIONS, [column], unique=False)
    op.create_table(
        READS,
        sa.Column("job_id", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.String(length=255), nullable=True),
        sa.Column("cards", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("refused", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("read_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("job_id"),
    )
    op.create_index(f"ix_{READS}_state", READS, ["state"], unique=False)
    op.create_index(f"ix_{READS}_next_attempt_at", READS, ["next_attempt_at"], unique=False)


def downgrade() -> None:
    op.drop_index(f"ix_{READS}_next_attempt_at", table_name=READS)
    op.drop_index(f"ix_{READS}_state", table_name=READS)
    op.drop_table(READS)
    # A card has no thread: it can't outlive its job_id.
    op.execute(sa.text(f"DELETE FROM {ACTIONS} WHERE job_id IS NOT NULL"))
    for column in reversed(INDEXED):
        op.drop_index(f"ix_{ACTIONS}_{column}", table_name=ACTIONS)
    with op.batch_alter_table(ACTIONS) as batch:
        for name in reversed(list(COLUMNS)):
            batch.drop_column(name)
        batch.alter_column("thread_id", existing_type=sa.String(length=36), nullable=False)
