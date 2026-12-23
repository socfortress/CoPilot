"""add attack surface setup tables

Revision ID: a1468a0b1c2d
Revises: a1464a0b1c2d
Create Date: 2026-12-18 12:00:00.000000

External attack surface scanning (#1468), its setup: four new tables.

- ``attack_surface_settings``: one row per customer (unique on ``customer_code``): its switch, who
  acknowledged the end customer's approval and which text they were shown, the scan profiles and the
  windows. Off by default: a customer without a row is never scanned.
- ``attack_surface_seed``: the domains, names and ranges declared as a customer's. Unique on
  (customer_code, kind, value).
- ``attack_surface_exclusion``: what is never scanned, with its reason. Unique on
  (customer_code, kind, target).
- ``attack_surface_global``: the deployment's kill switch, one row (id 1), inserted here with scanning
  allowed. Nothing is scanned until an admin switches a customer on.

``customer_code`` is a hard FK to ``customers.customer_code`` with ON DELETE CASCADE in the first
three: customer deletion only deletes the customer row, so a plain FK would make a customer with a
setup undeletable. The key they point at is unique since 38c2e85a670a. Where duplicate customer codes
kept the old index, MySQL 8.4 needs ``restrict_fk_on_non_standard_key`` off, which Alembic's own
connections set (``app/db/mysql_compat.py``). JSON columns have no server default: MySQL gives them
no literal one.

New tables only: no existing table changes and nothing is backfilled, so existing deployments see no
difference. The downgrade drops the four tables, and with them every customer's scan setup.
"""

from datetime import datetime
from datetime import timezone
from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1468a0b1c2d"
down_revision: Union[str, None] = "a1464a0b1c2d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "attack_surface_settings",
        sa.Column("id", sa.Integer(), nullable=False, autoincrement=True),
        sa.Column("customer_code", sa.String(length=50), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("acknowledged_text_version", sa.SmallInteger(), nullable=True),
        sa.Column("acknowledged_by_user_id", sa.Integer(), nullable=True),
        sa.Column("acknowledged_by_username", sa.String(length=256), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(), nullable=True),
        sa.Column("daily_enabled", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("weekly_enabled", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("udp_enabled", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("ssl_enum_ciphers", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("extra_ports", sa.JSON(), nullable=False),
        sa.Column("max_rate", sa.Integer(), nullable=True),
        sa.Column("windows", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by_username", sa.String(length=256), nullable=True),
        sa.ForeignKeyConstraint(["customer_code"], ["customers.customer_code"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        # Also the index the customer_code foreign key uses, as in the two tables below.
        sa.UniqueConstraint("customer_code", name="uq_attack_surface_settings_customer"),
    )

    op.create_table(
        "attack_surface_seed",
        sa.Column("id", sa.Integer(), nullable=False, autoincrement=True),
        sa.Column("customer_code", sa.String(length=50), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("value", sa.String(length=255), nullable=False),
        sa.Column("family", sa.SmallInteger(), nullable=True),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("source_ref", sa.String(length=64), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("hints", sa.JSON(), nullable=True),
        sa.Column("hints_checked_at", sa.DateTime(), nullable=True),
        sa.Column("created_by_username", sa.String(length=256), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["customer_code"], ["customers.customer_code"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("customer_code", "kind", "value", name="uq_attack_surface_seed_customer_kind_value"),
    )

    op.create_table(
        "attack_surface_exclusion",
        sa.Column("id", sa.Integer(), nullable=False, autoincrement=True),
        sa.Column("customer_code", sa.String(length=50), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("target", sa.String(length=255), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("created_by_username", sa.String(length=256), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["customer_code"], ["customers.customer_code"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("customer_code", "kind", "target", name="uq_attack_surface_exclusion_customer_kind_target"),
    )

    switch = op.create_table(
        "attack_surface_global",
        sa.Column("id", sa.Integer(), nullable=False, autoincrement=False),
        sa.Column("scanning_enabled", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("updated_by_username", sa.String(length=256), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    op.bulk_insert(switch, [{"id": 1, "scanning_enabled": True, "updated_at": now}])


def downgrade() -> None:
    op.drop_table("attack_surface_global")
    op.drop_table("attack_surface_exclusion")
    op.drop_table("attack_surface_seed")
    op.drop_table("attack_surface_settings")
