"""remind about an investigation's card before it expires (talon-analyst plan AP-5-6)

Revision ID: d106f2a9c4e1
Revises: d106c5a2e7b4
Create Date: 2026-12-03 15:00:00.000000

talon-analyst's AP-5-6: CoPilot notifies the SOC when an automatic investigation's card waits for a
decision (``talon_card_waiting``) and once more when nobody has decided it in the last quarter of its
lifetime (``talon_card_expiring``).

- ``talon_action_request.reminded_at`` (nullable): when CoPilot queued the card's "expiring"
  notification, or found it needs none (mirrored already in its last quarter). The guarded UPDATE
  that sets it is what makes the reminder once per card across replicas.

Nothing is backfilled: a card still pending when this runs gets its reminder in its last quarter.
The downgrade drops the column and nothing else.
"""
from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d106f2a9c4e1"
down_revision: Union[str, None] = "d106c5a2e7b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ACTIONS = "talon_action_request"


def upgrade() -> None:
    # Batch mode: an ALTER in place on MySQL, a copy of the table on SQLite.
    with op.batch_alter_table(ACTIONS) as batch:
        batch.add_column(sa.Column("reminded_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table(ACTIONS) as batch:
        batch.drop_column("reminded_at")
