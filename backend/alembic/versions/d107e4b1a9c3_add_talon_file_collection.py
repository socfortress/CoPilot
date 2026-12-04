"""automation level 2's single files (talon-analyst plan AP-6f-2, SPEC D107)

Revision ID: d107e4b1a9c3
Revises: d106f2a9c4e1
Create Date: 2026-12-03 22:00:00.000000

talon-analyst's AP-6f: an automatic investigation may collect one file that the alert itself named,
on the alert's own host, into CoPilot's MinIO, when the customer's policy allows files.

- ``talon_connector_settings.file_collection_approved`` (not null, false) and
  ``file_definition_hash`` (JSON): an admin's deployment-wide approval of
  ``Generic.Collectors.File`` and the SHA-256 of its definition when approved. Nothing is approved
  until an admin approves it.
- ``talon_automation_policy.file_mode`` (not null, ``off``): the customer's mode for files, under
  level 2's (the stricter of the two applies). Every existing policy starts with files off.
- ``talon_automation_start.file_path`` (the canonical path a file start or dry run asked for),
  ``file_sha256`` (the collected file's), ``file_state`` (where the collection is: ``pending``,
  ``finishing``, ``collected``, ``not_found``, ``too_large``, ``mismatch``, ``failed``, ``deleted``)
  and ``file_checked_at`` (when CoPilot last moved it on), all nullable, and an index on
  ``file_state`` for the finisher and retention (``talon_file_collections``). ``file_bytes`` exists
  since AP-2.

The downgrade drops the index and the seven columns and nothing else. Collected zips stay in MinIO until deleted
by hand (they are ``agent_datastore`` rows like any other collection).
"""
from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d107e4b1a9c3"
down_revision: Union[str, None] = "d106f2a9c4e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SETTINGS = "talon_connector_settings"
POLICY = "talon_automation_policy"
STARTS = "talon_automation_start"
#: The columns this migration adds, by table (the tests compare them with the models).
COLUMNS = {
    SETTINGS: ("file_collection_approved", "file_definition_hash"),
    POLICY: ("file_mode",),
    STARTS: ("file_path", "file_sha256", "file_state", "file_checked_at"),
}
INDEX = "ix_talon_automation_start_file_state"


def upgrade() -> None:
    # Batch mode: an ALTER in place on MySQL, a copy of the table on SQLite.
    with op.batch_alter_table(SETTINGS) as batch:
        batch.add_column(sa.Column("file_collection_approved", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("file_definition_hash", sa.JSON(), nullable=True))
    with op.batch_alter_table(POLICY) as batch:
        batch.add_column(sa.Column("file_mode", sa.String(length=16), nullable=False, server_default="off"))
    with op.batch_alter_table(STARTS) as batch:
        batch.add_column(sa.Column("file_path", sa.Text(), nullable=True))
        batch.add_column(sa.Column("file_sha256", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("file_state", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("file_checked_at", sa.DateTime(), nullable=True))
    op.create_index(INDEX, STARTS, ["file_state"])


def downgrade() -> None:
    op.drop_index(INDEX, table_name=STARTS)
    with op.batch_alter_table(STARTS) as batch:
        for column in reversed(COLUMNS[STARTS]):
            batch.drop_column(column)
    with op.batch_alter_table(POLICY) as batch:
        batch.drop_column("file_mode")
    with op.batch_alter_table(SETTINGS) as batch:
        for column in reversed(COLUMNS[SETTINGS]):
            batch.drop_column(column)
