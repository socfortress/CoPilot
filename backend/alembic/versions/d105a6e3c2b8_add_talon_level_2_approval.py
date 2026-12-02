"""approve Talon automation level 2's artifacts for the deployment (talon-analyst plan AP-6a, SPEC D105)

Revision ID: d105a6e3c2b8
Revises: b104a2e9c7d1
Create Date: 2026-12-02 03:00:00.000000

talon-analyst's SPEC D105: automation level 2 starts with artifact collections, by name only. An
admin approves level 2's artifacts once per deployment, with their definition pins, beside level 1's
(EA-4b), and each customer's automation policy lists a subset (``level_2_artifacts``, since AP-2).

- ``talon_connector_settings``: ``level_2_allowed_artifacts`` (JSON list, null means none approved)
  and ``level_2_definition_hashes`` (JSON, ``{artifact: {definition: sha256}}``), kept apart from level
  1's ``collect_allowed_artifacts`` and ``collect_definition_hashes``.

Nothing is backfilled: no level-2 artifact is approved until an admin approves one.
"""
from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d105a6e3c2b8"
down_revision: Union[str, None] = "b104a2e9c7d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SETTINGS = "talon_connector_settings"
COLUMNS = ("level_2_allowed_artifacts", "level_2_definition_hashes")


def upgrade() -> None:
    for column in COLUMNS:
        op.add_column(SETTINGS, sa.Column(column, sa.JSON(), nullable=True))


def downgrade() -> None:
    for column in reversed(COLUMNS):
        op.drop_column(SETTINGS, column)
