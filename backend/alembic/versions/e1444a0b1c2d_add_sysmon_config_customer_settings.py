"""add sysmon_config_customer_settings: a customer's own install folder (#1444)

Revision ID: e1444a0b1c2d
Revises: a1316d3e4f5a
Create Date: 2026-12-12 09:00:00.000000

The folder __INSTALLDIRNAME__ stands for in a customer's paths (app/active_response/services/sysmon_install_dir.py): the
customer's own, else this CoPilot's (SYSMON_INSTALL_DIR_NAME), else its code.

- New table ``sysmon_config_customer_settings``: one row per customer an admin set an install folder for.
  ``customer_code`` is a hard FK to ``customers.customer_code`` with ON DELETE CASCADE (customer deletion only deletes
  the customer row, so a plain FK would make the customer undeletable), and unique. ``install_dir_name`` NULL: none.
- The noise statistics kept the same fact as a redaction hint, ``sysmon_stats_customer_settings.install_dir_name``
  (since d7a4c2e91b3f). Its values are copied into the new table, so a folder an admin set there now also fills in
  "Add new Configuration", and the column is dropped: one value for both.

Nothing else changes, and no stored Sysmon config: the folder only fills in new configurations from the default.
The drop asks MySQL for an in-place rebuild of the small stats table (one row per customer an admin changed), never
INSTANT: MySQL withdrew 8.0.29 for INSTANT column changes that corrupted tables.

The downgrade puts the column back with the folders copied into it (a customer without a stats row gets one that shares,
as no row did), then drops the table.
"""
from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e1444a0b1c2d"
down_revision: Union[str, None] = "a1316d3e4f5a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "sysmon_config_customer_settings"
STATS = "sysmon_stats_customer_settings"


def _alter_stats(clause: str) -> None:
    """One column change on the stats table: in place on MySQL and MariaDB (never INSTANT), plain elsewhere."""
    if op.get_bind().dialect.name == "mysql":
        op.execute(f"ALTER TABLE {STATS} {clause}, ALGORITHM=INPLACE")
    elif clause.startswith("DROP COLUMN"):
        op.drop_column(STATS, "install_dir_name")
    else:
        op.add_column(STATS, sa.Column("install_dir_name", sa.String(length=64), nullable=True))


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), nullable=False, autoincrement=True),
        sa.Column("customer_code", sa.String(length=50), nullable=False),
        sa.Column("install_dir_name", sa.String(length=64), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["customer_code"], ["customers.customer_code"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(f"ix_{TABLE}_customer_code", TABLE, ["customer_code"], unique=True)
    # The noise statistics' hint is the same fact: move it here
    op.execute(
        f"INSERT INTO {TABLE} (customer_code, install_dir_name, updated_at, updated_by) "
        f"SELECT customer_code, install_dir_name, updated_at, updated_by FROM {STATS} "
        "WHERE install_dir_name IS NOT NULL AND install_dir_name <> ''",
    )
    _alter_stats("DROP COLUMN install_dir_name")


def downgrade() -> None:
    _alter_stats("ADD COLUMN install_dir_name VARCHAR(64) NULL")
    op.execute(
        f"UPDATE {STATS} SET install_dir_name = "
        f"(SELECT c.install_dir_name FROM {TABLE} c WHERE c.customer_code = {STATS}.customer_code)",
    )
    # No stats row meant "sharing on": a row that shares keeps that, and holds the folder
    op.execute(
        f"INSERT INTO {STATS} (customer_code, sharing_enabled, install_dir_name, updated_at, updated_by) "
        f"SELECT c.customer_code, 1, c.install_dir_name, c.updated_at, c.updated_by FROM {TABLE} c "
        f"WHERE c.install_dir_name IS NOT NULL AND NOT EXISTS (SELECT 1 FROM {STATS} s WHERE s.customer_code = c.customer_code)",
    )
    # Dropping the table drops its index; MySQL refuses to drop the index alone while the foreign key on customer_code
    # relies on it.
    op.drop_table(TABLE)
