"""add attack surface agent software

Revision ID: d1468a0e1f2a
Revises: c1468a0d1e2f
Create Date: 2026-12-24 12:00:00.000000

External attack surface scanning (#1468): the software that answers on each open port of a matched agent, and the
vulnerabilities that Wazuh lists in it. Three new tables, and no existing table changes.

- ``attack_surface_agent_software``: one row per agent and piece of software that answers on any of its ports. Unique on
  (agent_row_id, identity). It goes with its agent and with its customer.
- ``attack_surface_match_software``: which of it answers for an agent on a port, and why that isn't known or not all of
  it is. Unique on (match_id, software_id). It goes with its match and with its software.
- ``attack_surface_agent_vulnerability``: one row per vulnerability of that software. Unique on (software_id, cve). It
  goes with its software.

What Wazuh writes is utf8mb4, whatever the database gives its tables: one that MySQL 5.7 made gives them latin1, which
lacks characters that descriptions of vulnerabilities have.

Nothing is backfilled: the job that matches the ports fills all three when it first runs, at startup, from what Wazuh
already has.

MySQL keeps every step of an upgrade that is stopped half way, so each looks whether it was taken already.

The downgrade drops the three tables. All of it can be read from Wazuh again.
"""

from typing import Sequence
from typing import Set
from typing import Union

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d1468a0e1f2a"
down_revision: Union[str, None] = "c1468a0d1e2f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SOFTWARE = "attack_surface_agent_software"
LINK = "attack_surface_match_software"
VULNERABILITY = "attack_surface_agent_vulnerability"
INDEXES = (
    ("ix_attack_surface_agent_software_customer_severity", SOFTWARE, ["customer_code", "severity"]),
    ("ix_attack_surface_match_software_software", LINK, ["software_id"]),
    ("ix_attack_surface_agent_vulnerability_cve", VULNERABILITY, ["cve"]),
)


def _any_text(length: int) -> sa.types.TypeEngine:
    return sa.String(length=length).with_variant(mysql.VARCHAR(length, charset="utf8mb4"), "mysql")


def _tables() -> Set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _indexes(table: str) -> Set[str]:
    return {index["name"] for index in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    if SOFTWARE not in _tables():
        op.create_table(
            SOFTWARE,
            sa.Column("id", sa.BigInteger(), nullable=False, autoincrement=True),
            sa.Column("customer_code", sa.String(length=50), nullable=False),
            sa.Column("agent_row_id", sa.Integer(), nullable=False),
            sa.Column("identity", sa.String(length=64), nullable=False),
            sa.Column("name", _any_text(255), nullable=False),
            sa.Column("version", _any_text(255), nullable=True),
            sa.Column("packages", sa.JSON(), nullable=True),
            sa.Column("problem", sa.String(length=32), nullable=True),
            sa.Column("severity", sa.String(length=16), nullable=True),
            sa.Column("epss", sa.Double(), nullable=True),
            sa.Column("digest", sa.String(length=64), nullable=False),
            sa.Column("checked_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["customer_code"], ["customers.customer_code"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["agent_row_id"], ["agents.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("agent_row_id", "identity", name="uq_attack_surface_agent_software_agent_identity"),
        )

    if LINK not in _tables():
        op.create_table(
            LINK,
            sa.Column("id", sa.BigInteger(), nullable=False, autoincrement=True),
            sa.Column("match_id", sa.BigInteger(), nullable=False),
            sa.Column("software_id", sa.BigInteger(), nullable=True),
            sa.Column("method", sa.String(length=32), nullable=True),
            sa.Column("problem", sa.String(length=32), nullable=True),
            sa.Column("evidence", sa.JSON(), nullable=True),
            sa.ForeignKeyConstraint(["match_id"], ["attack_surface_agent_match.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["software_id"], ["attack_surface_agent_software.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("match_id", "software_id", name="uq_attack_surface_match_software_match_software"),
        )

    if VULNERABILITY not in _tables():
        op.create_table(
            VULNERABILITY,
            sa.Column("id", sa.BigInteger(), nullable=False, autoincrement=True),
            sa.Column("software_id", sa.BigInteger(), nullable=False),
            sa.Column("cve", sa.String(length=64), nullable=False),
            sa.Column("severity", sa.String(length=16), nullable=False),
            sa.Column("cvss", sa.Double(), nullable=True),
            sa.Column("package_name", _any_text(255), nullable=False),
            sa.Column("package_version", _any_text(255), nullable=True),
            sa.Column("fixed_in", _any_text(255), nullable=True),
            sa.Column("description", _any_text(500), nullable=True),
            sa.Column("detected_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["software_id"], ["attack_surface_agent_software.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("software_id", "cve", name="uq_attack_surface_agent_vulnerability_software_cve"),
        )

    # MySQL made an index of its own for each foreign key without one, and drops it for the one made here.
    for name, table, columns in INDEXES:
        if name not in _indexes(table):
            op.create_index(name, table, columns)


def downgrade() -> None:
    for table in (VULNERABILITY, LINK, SOFTWARE):
        if table in _tables():
            op.drop_table(table)
