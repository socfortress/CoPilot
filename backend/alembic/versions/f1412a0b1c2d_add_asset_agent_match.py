"""store each alert asset's agent, for the alert's priority (#1412)

Revision ID: f1412a0b1c2d
Revises: e1410a0b1c2d
Create Date: 2026-12-05 12:00:00.000000

An alert's priority (P1 to P5) comes from its severity and the criticality of the agents its assets
are. Phase 1 (#1410) matched an asset to its agent when the alert page asked; sorting and filtering
by priority need the match in SQL, so it is stored on the asset:

- ``agent_row_id``: the agent's row (``agents.id``), a foreign key with ON DELETE SET NULL (deleting
  an agent must not take alerts' assets with it); indexed.
- ``agent_match``: how it was found (``agent_id``, ``hostname``, ``velociraptor_id``) or why there is
  none (``none``, ``ambiguous``).
- ``agent_matched_at``: when; NULL means not matched yet. Indexed: the matching job takes the assets
  never matched, newest first, and those of alerts still open, longest unchecked first.

No row is written here. Existing assets stay NULL, and the ``invoke_alert_asset_matching`` job
matches them in batches (an alert whose assets aren't matched yet keeps the priority its severity
gives). New assets are matched when they are created.

The columns are added at the end of the table (MySQL 8.0.12+ adds them instantly). The foreign key is
added with ``foreign_key_checks`` off on MySQL: with it on, MySQL copies the whole table to check a
column that holds nothing but NULL; off, it adds the constraint in place.

The downgrade drops the foreign key first (MySQL refuses to drop an index one relies on), then the
indexes and the columns. Nothing else reads them.
"""

from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f1412a0b1c2d"
down_revision: Union[str, None] = "e1410a0b1c2d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "incident_management_asset"
FOREIGN_KEY = "fk_incident_management_asset_agent_row_id"


def _is_mysql() -> bool:
    return op.get_bind().dialect.name in ("mysql", "mariadb")


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("agent_row_id", sa.Integer(), nullable=True))
    op.add_column(TABLE, sa.Column("agent_match", sa.String(length=16), nullable=True))
    op.add_column(TABLE, sa.Column("agent_matched_at", sa.DateTime(), nullable=True))
    op.create_index("ix_incident_management_asset_agent_row_id", TABLE, ["agent_row_id"])
    op.create_index("ix_incident_management_asset_agent_matched_at", TABLE, ["agent_matched_at"])
    mysql = _is_mysql()
    if mysql:
        op.execute("SET SESSION foreign_key_checks = 0")
    try:
        op.create_foreign_key(FOREIGN_KEY, TABLE, "agents", ["agent_row_id"], ["id"], ondelete="SET NULL")
    finally:
        if mysql:
            op.execute("SET SESSION foreign_key_checks = 1")


def downgrade() -> None:
    op.drop_constraint(FOREIGN_KEY, TABLE, type_="foreignkey")
    op.drop_index("ix_incident_management_asset_agent_matched_at", table_name=TABLE)
    op.drop_index("ix_incident_management_asset_agent_row_id", table_name=TABLE)
    op.drop_column(TABLE, "agent_matched_at")
    op.drop_column(TABLE, "agent_match")
    op.drop_column(TABLE, "agent_row_id")
