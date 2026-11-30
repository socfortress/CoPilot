"""add the agreement gate for Talon automation levels 2-4 (talon-analyst plan AP-2b, SPEC D104)

Revision ID: b104a2e9c7d1
Revises: d7a4c2e91b3f
Create Date: 2026-11-29 22:00:00.000000

talon-analyst's SPEC D104: automation levels 2-4 run on ``auto`` only once the customer's own people
have agreed with that level's actions often enough, or an admin overrides with a recorded
acknowledgement, and CoPilot demotes a level back to ``propose`` by itself.

- ``talon_automation_policy``: ``level_N_target_mode`` for levels 2-4 (the admin's choice; the
  existing ``level_N_mode`` stays the effective mode CoPilot enforces and talon-analyst reads) and
  ``gate`` (JSON: per level, the override and the last demotion).
- ``talon_automation_start``: the requesting run's ``model`` and a person's judgment
  (``judgment``, ``judgment_reason``, ``judged_by_user_id``, ``judged_by_username``, ``judged_at``).
- ``talon_connector_settings``: ``automation_model`` and ``automation_model_since``, the evidence epoch.

**Backfill.** Every row's targets become its current modes. A level 2-4 stored as ``auto`` (possible
since AP-2, though CoPilot can't start those levels yet) has neither evidence nor an override, so it
now runs as ``propose`` with its target kept at ``auto``, and the row's ``version`` grows by one so
talon-analyst records the change. An admin promotes it, with evidence or with the override.

The downgrade writes each target back into its mode (the admin's choice, as before D104) and drops
the columns.
"""
from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b104a2e9c7d1"
down_revision: Union[str, None] = "d7a4c2e91b3f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SETTINGS = "talon_connector_settings"
POLICY = "talon_automation_policy"
STARTS = "talon_automation_start"
GATED_LEVELS = (2, 3, 4)
SETTINGS_COLUMNS = ("automation_model", "automation_model_since")
POLICY_COLUMNS = tuple(f"level_{level}_target_mode" for level in GATED_LEVELS) + ("gate",)
STARTS_COLUMNS = ("model", "judgment", "judgment_reason", "judged_by_user_id", "judged_by_username", "judged_at")


def _policy_table() -> sa.Table:
    columns = [sa.column("version", sa.Integer)]
    for level in GATED_LEVELS:
        columns += [sa.column(f"level_{level}_mode", sa.String), sa.column(f"level_{level}_target_mode", sa.String)]
    return sa.table(POLICY, *columns)


def upgrade() -> None:
    op.add_column(SETTINGS, sa.Column("automation_model", sa.String(length=80), nullable=True))
    op.add_column(SETTINGS, sa.Column("automation_model_since", sa.DateTime(), nullable=True))
    for level in GATED_LEVELS:
        op.add_column(POLICY, sa.Column(f"level_{level}_target_mode", sa.String(length=16), nullable=False, server_default="off"))
    op.add_column(POLICY, sa.Column("gate", sa.JSON(), nullable=True))
    op.add_column(STARTS, sa.Column("model", sa.String(length=80), nullable=True))
    op.add_column(STARTS, sa.Column("judgment", sa.String(length=16), nullable=True))
    op.add_column(STARTS, sa.Column("judgment_reason", sa.String(length=32), nullable=True))
    op.add_column(STARTS, sa.Column("judged_by_user_id", sa.Integer(), nullable=True))
    op.add_column(STARTS, sa.Column("judged_by_username", sa.String(length=256), nullable=True))
    op.add_column(STARTS, sa.Column("judged_at", sa.DateTime(), nullable=True))

    policy = _policy_table()
    # The admin's choice is what each row says today.
    op.execute(policy.update().values({f"level_{level}_target_mode": policy.c[f"level_{level}_mode"] for level in GATED_LEVELS}))
    # D104: a level 2-4 on auto with no evidence and no override runs as propose; its version grows once.
    stored_auto = sa.or_(*(policy.c[f"level_{level}_mode"] == "auto" for level in GATED_LEVELS))
    op.execute(policy.update().where(stored_auto).values(version=policy.c.version + 1))
    for level in GATED_LEVELS:
        mode = policy.c[f"level_{level}_mode"]
        op.execute(policy.update().where(mode == "auto").values({f"level_{level}_mode": "propose"}))


def downgrade() -> None:
    policy = _policy_table()
    op.execute(policy.update().values({f"level_{level}_mode": policy.c[f"level_{level}_target_mode"] for level in GATED_LEVELS}))
    for column in reversed(STARTS_COLUMNS):
        op.drop_column(STARTS, column)
    for column in reversed(POLICY_COLUMNS):
        op.drop_column(POLICY, column)
    for column in reversed(SETTINGS_COLUMNS):
        op.drop_column(SETTINGS, column)
