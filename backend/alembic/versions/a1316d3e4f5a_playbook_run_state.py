"""response playbook: durable run state — approval expiry from queue time, run mode/source, host locks (#1316 R11)

Revision ID: a1316d3e4f5a
Revises: a1316c2d3e4f
Create Date: 2026-11-17

Later safety items need per-node and per-run state that doesn't exist yet. This migration is additive:
- ``response_playbook_node_run`` gains ``awaiting_since`` (the approval TTL is now measured from when the
  node began awaiting, not the run's launch), plus ``resolved_inputs`` / ``input_sources`` /
  ``target_snapshot`` / ``attempt`` (groundwork for retries, provenance and undo).
- ``response_playbook_run`` gains ``mode`` / ``simulated`` (so a simulated containment never reads as a real
  one), ``heartbeat_at``, ``playbook_id`` / ``playbook_name`` (which saved playbook a run came from) and
  ``evidence_sha256`` / ``undo_of`` (groundwork).
- a new ``response_playbook_host_lock`` table (groundwork for per-host serialisation).
- a unique ``(run_uuid, node_id)`` index on node_run, and — on MySQL only — DATETIME(6) precision on the
  playbook tables' datetime columns so node timings keep sub-second precision.

Every added column is nullable or carries a server_default, so existing runs stay readable.
"""
from typing import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "a1316d3e4f5a"
down_revision: Union[str, Sequence[str], None] = "a1316c2d3e4f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

#: (table, column, nullable) for the DATETIME(6) widening — MySQL only. SQLite keeps plain DateTime.
_DT6_COLUMNS = (
    ("response_playbook_run", "created_at", False),
    ("response_playbook_run", "completed_at", True),
    ("response_playbook_node_run", "started_at", True),
    ("response_playbook_node_run", "finished_at", True),
    ("response_playbook_node_run", "decided_at", True),
    ("response_playbook", "created_at", False),
    ("response_playbook", "updated_at", False),
)


def upgrade() -> None:
    bind = op.get_bind()
    is_mysql = bind.dialect.name == "mysql"

    def dt() -> sa.types.TypeEngine:
        # New datetime columns are created at full precision directly, so they never need a later alter.
        return mysql.DATETIME(fsp=6) if is_mysql else sa.DateTime()

    # The unique (run_uuid, node_id) index below fails on existing duplicates: check first, so an abort
    # changes nothing (no DDL has run yet).
    dupes = bind.execute(
        sa.text(
            "SELECT run_uuid, node_id FROM response_playbook_node_run "
            "GROUP BY run_uuid, node_id HAVING COUNT(*) > 1",
        ),
    ).fetchall()
    if dupes:
        runs = sorted({row[0] for row in dupes})
        raise RuntimeError(
            f"Cannot add the unique (run_uuid, node_id) index: duplicate node rows exist for run(s): {runs}. "
            f"Deduplicate them and re-run.",
        )

    op.add_column("response_playbook_node_run", sa.Column("awaiting_since", dt(), nullable=True))
    op.add_column("response_playbook_node_run", sa.Column("resolved_inputs", sa.JSON(), nullable=True))
    op.add_column("response_playbook_node_run", sa.Column("input_sources", sa.JSON(), nullable=True))
    op.add_column("response_playbook_node_run", sa.Column("target_snapshot", sa.JSON(), nullable=True))
    op.add_column("response_playbook_node_run", sa.Column("attempt", sa.Integer(), nullable=False, server_default=sa.text("0")))

    op.add_column("response_playbook_run", sa.Column("mode", sa.String(length=10), nullable=False, server_default=sa.text("'live'")))
    op.add_column("response_playbook_run", sa.Column("simulated", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("response_playbook_run", sa.Column("heartbeat_at", dt(), nullable=True))
    op.add_column("response_playbook_run", sa.Column("playbook_id", sa.String(length=80), nullable=True))
    op.add_column("response_playbook_run", sa.Column("playbook_name", sa.String(length=255), nullable=True))
    op.add_column("response_playbook_run", sa.Column("evidence_sha256", sa.String(length=64), nullable=True))
    op.add_column("response_playbook_run", sa.Column("undo_of", sa.String(length=64), nullable=True))
    op.create_index("ix_response_playbook_run_playbook_id", "response_playbook_run", ["playbook_id"], unique=False)

    op.create_table(
        "response_playbook_host_lock",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("customer_code", sa.String(length=50), nullable=False),
        sa.Column("hostname_key", sa.String(length=255), nullable=False),
        sa.Column("run_uuid", sa.String(length=64), nullable=False),
        sa.Column("node_id", sa.String(length=64), nullable=False),
        sa.Column("acquired_by", sa.String(length=255), nullable=False),
        sa.Column("acquired_at", dt(), nullable=False),
        sa.Column("expires_at", dt(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("customer_code", "hostname_key", name="uq_response_playbook_host_lock_customer_hostname"),
    )

    op.create_index(
        "ix_response_playbook_node_run_run_uuid_node_id",
        "response_playbook_node_run",
        ["run_uuid", "node_id"],
        unique=True,
    )

    if is_mysql:
        for table, column, nullable in _DT6_COLUMNS:
            op.alter_column(
                table,
                column,
                type_=mysql.DATETIME(fsp=6),
                existing_type=sa.DateTime(),
                existing_nullable=nullable,
            )


def downgrade() -> None:
    bind = op.get_bind()
    is_mysql = bind.dialect.name == "mysql"

    if is_mysql:
        for table, column, nullable in _DT6_COLUMNS:
            op.alter_column(
                table,
                column,
                type_=sa.DateTime(),
                existing_type=mysql.DATETIME(fsp=6),
                existing_nullable=nullable,
            )

    op.drop_index("ix_response_playbook_node_run_run_uuid_node_id", table_name="response_playbook_node_run")
    op.drop_table("response_playbook_host_lock")
    op.drop_index("ix_response_playbook_run_playbook_id", table_name="response_playbook_run")

    op.drop_column("response_playbook_run", "undo_of")
    op.drop_column("response_playbook_run", "evidence_sha256")
    op.drop_column("response_playbook_run", "playbook_name")
    op.drop_column("response_playbook_run", "playbook_id")
    op.drop_column("response_playbook_run", "heartbeat_at")
    op.drop_column("response_playbook_run", "simulated")
    op.drop_column("response_playbook_run", "mode")

    op.drop_column("response_playbook_node_run", "attempt")
    op.drop_column("response_playbook_node_run", "target_snapshot")
    op.drop_column("response_playbook_node_run", "input_sources")
    op.drop_column("response_playbook_node_run", "resolved_inputs")
    op.drop_column("response_playbook_node_run", "awaiting_since")
