"""create disabledrule where it is missing (#1462)

Revision ID: d1462a0b1c2d
Revises: e1444a0b1c2d
Create Date: 2026-12-14 12:00:00.000000

``disabledrule`` (``app/connectors/wazuh_manager/models/rules.py``: ``DisabledRule``) holds the Wazuh rules that
``POST /wazuh_manager/rule/disable`` lowered to level 1, each with the level ``/rule/enable`` puts back. Until #195
(April 2024) startup created every model's table with ``SQLModel.metadata.create_all``. Since then only these
migrations build the database, and ``alembic/env.py`` never imported this model, so no revision created its table: on
every database the migrations built, the three routes that read it answered 500.

- The table is created as ``create_all`` made it: the model's columns, types and nullability, and the non-unique
  ``ix_disabledrule_rule_id``. Only where it is missing: a table made another way (``create_all``, or by hand) is left
  as it is, rows included.
- ``alembic/env.py`` now imports the model, so autogenerate compares it from here on. Left out, autogenerate would
  propose dropping the table this revision creates.

The downgrade leaves the table in place, rows included. The code before this revision reads and writes the same table
(its routes failed only for want of it), and the rows hold the levels ``/rule/enable`` restores: dropping them would
leave every rule disabled through CoPilot at level 1, with no record of the level it had. Alembic records only the
revision, so the revision before runs beside the table, and upgrading again finds it and creates nothing.
"""
from typing import Sequence
from typing import Union

import sqlalchemy as sa
import sqlmodel

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d1462a0b1c2d"
down_revision: Union[str, None] = "e1444a0b1c2d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "disabledrule"
INDEX = "ix_disabledrule_rule_id"


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table(TABLE):
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("rule_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("previous_level", sqlmodel.sql.sqltypes.AutoString(length=256), nullable=False),
        sa.Column("new_level", sqlmodel.sql.sqltypes.AutoString(length=256), nullable=False),
        sa.Column("reason_for_disabling", sqlmodel.sql.sqltypes.AutoString(length=256), nullable=False),
        sa.Column("length_of_time", sqlmodel.sql.sqltypes.AutoString(length=256), nullable=False),
        sa.Column("date_disabled", sa.DateTime(), nullable=False),
        sa.Column("disabled_by", sqlmodel.sql.sqltypes.AutoString(length=256), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(INDEX, TABLE, ["rule_id"], unique=False)


def downgrade() -> None:
    """Leaves ``disabledrule`` and its rows: the code before this revision uses them too (see the module's docstring)."""
