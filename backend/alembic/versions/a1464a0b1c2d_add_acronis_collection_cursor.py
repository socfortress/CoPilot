"""add acronis_collection_cursor (#1464)

Revision ID: a1464a0b1c2d
Revises: d1462a0b1c2d
Create Date: 2026-12-15 12:00:00.000000

Where each customer's next Acronis collection starts (``app/integrations/acronis/models/collection.py``):
``read_until`` is when the customer's last successful collection began, ``deployed_at`` when the customer was last
deployed. The job reads each customer from its own cursor, so neither the length of a run nor the other customers
leave a gap, and a customer without a ``read_until`` (just deployed, or whose first collection failed) reads the
last day; once a day no longer reaches back to its ``read_until``, or its ``deployed_at``, the run says so.

No foreign key: a row left by a deleted customer is harmless, and Deploy replaces the customer's row. The downgrade
drops the table: the next collection of every customer then reads from the job's last success, as before.
"""
from typing import Sequence
from typing import Union

import sqlalchemy as sa
import sqlmodel

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1464a0b1c2d"
down_revision: Union[str, None] = "d1462a0b1c2d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "acronis_collection_cursor"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("customer_code", sqlmodel.sql.sqltypes.AutoString(length=50), nullable=False),
        sa.Column("read_until", sa.DateTime(), nullable=True),
        sa.Column("deployed_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("customer_code"),
    )


def downgrade() -> None:
    op.drop_table(TABLE)
