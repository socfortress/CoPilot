"""add attack surface scan and inventory tables

Revision ID: b1468a0c1d2e
Revises: a1468a0b1c2d
Create Date: 2026-12-21 12:00:00.000000

External attack surface scanning (#1468), its scans and what they find: five new tables.

- ``attack_surface_scan``: one row per job given to the runner. ``run_id`` ties one night's jobs
  together; ``request`` is what the runner was sent and ``summary`` what it answered.
- ``attack_surface_asset``: one row per address or name. Unique on (customer_code, kind, value).
- ``attack_surface_service``: one row per port of an asset. Unique on (asset_id, transport, port).
- ``attack_surface_event``: the change journal. It outlives its scan (``scan_id``: ON DELETE SET NULL).
- ``attack_surface_finding``: exposures. Unique on (customer_code, dedupe_key), so one that comes back
  is the same row, opened again.

``customer_code`` is a hard FK to ``customers.customer_code`` with ON DELETE CASCADE on scans and
assets, as in the setup tables; services, events and findings cascade from their asset and carry the
code as a copy, for scoping. Ids are BIGINT where a row is written per host and night. JSON columns
have no server default: MySQL gives them no literal one.

New tables only: no existing table changes and nothing is backfilled, so existing deployments see no
difference. The downgrade drops the five tables, and with them every customer's scans and inventory;
the setup stays.
"""

from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b1468a0c1d2e"
down_revision: Union[str, None] = "a1468a0b1c2d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "attack_surface_scan",
        sa.Column("id", sa.Integer(), nullable=False, autoincrement=True),
        sa.Column("customer_code", sa.String(length=50), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("profile", sa.String(length=16), nullable=False),
        sa.Column("trigger_type", sa.String(length=16), nullable=False),
        sa.Column("requested_by_username", sa.String(length=256), nullable=True),
        # No FK: the asset may be deleted before its scans are.
        sa.Column("recheck_asset_id", sa.BigInteger(), nullable=True),
        sa.Column("request", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("status_changed_at", sa.DateTime(), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("runner_job_id", sa.String(length=32), nullable=True),
        sa.Column("progress", sa.JSON(), nullable=True),
        sa.Column("queued_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("nmap_version", sa.String(length=32), nullable=True),
        sa.Column("runner_version", sa.String(length=32), nullable=True),
        sa.Column("summary", sa.JSON(), nullable=True),
        sa.Column("result_bucket", sa.String(length=63), nullable=True),
        sa.Column("result_object_key", sa.String(length=512), nullable=True),
        sa.Column("result_file_size", sa.BigInteger(), nullable=True),
        sa.Column("result_file_hash", sa.String(length=64), nullable=True),
        sa.ForeignKeyConstraint(["customer_code"], ["customers.customer_code"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    # Also the index the customer_code foreign key uses, as the asset's unique key is.
    op.create_index("ix_attack_surface_scan_customer_queued", "attack_surface_scan", ["customer_code", "queued_at"])
    op.create_index("ix_attack_surface_scan_status", "attack_surface_scan", ["status"])
    op.create_index("ix_attack_surface_scan_run", "attack_surface_scan", ["run_id"])

    op.create_table(
        "attack_surface_asset",
        sa.Column("id", sa.BigInteger(), nullable=False, autoincrement=True),
        sa.Column("customer_code", sa.String(length=50), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("value", sa.String(length=255), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("scope_reason", sa.String(length=32), nullable=False),
        sa.Column("dismissed_reason", sa.String(length=500), nullable=True),
        sa.Column("dismissed_by_username", sa.String(length=256), nullable=True),
        sa.Column("dismissed_at", sa.DateTime(), nullable=True),
        sa.Column("confidence", sa.SmallInteger(), nullable=False),
        sa.Column("discovery", sa.JSON(), nullable=False),
        sa.Column("edge", sa.String(length=16), nullable=True),
        sa.Column("edge_provider", sa.String(length=64), nullable=True),
        sa.Column("network", sa.JSON(), nullable=True),
        sa.Column("criticality", sa.String(length=16), nullable=True),
        sa.Column("criticality_by_username", sa.String(length=256), nullable=True),
        sa.Column("criticality_at", sa.DateTime(), nullable=True),
        sa.Column("triage_status", sa.String(length=16), nullable=False, server_default="untriaged"),
        sa.Column("triage_assignee", sa.String(length=256), nullable=True),
        sa.Column("triage_note", sa.String(length=500), nullable=True),
        sa.Column("triage_by_username", sa.String(length=256), nullable=True),
        sa.Column("triage_at", sa.DateTime(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("first_seen_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("last_checked_at", sa.DateTime(), nullable=True),
        sa.Column("last_check_result", sa.String(length=16), nullable=True),
        sa.Column("port_states", sa.JSON(), nullable=True),
        sa.Column("all_ports_checked_at", sa.DateTime(), nullable=True),
        sa.Column("misses", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("gone_at", sa.DateTime(), nullable=True),
        # No FK, here and on the service: which scan stored the row last, whether or not it is still kept.
        sa.Column("last_scan_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["customer_code"], ["customers.customer_code"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("customer_code", "kind", "value", name="uq_attack_surface_asset_customer_kind_value"),
    )
    op.create_index("ix_attack_surface_asset_customer_scope", "attack_surface_asset", ["customer_code", "scope", "gone_at"])

    op.create_table(
        "attack_surface_service",
        sa.Column("id", sa.BigInteger(), nullable=False, autoincrement=True),
        sa.Column("asset_id", sa.BigInteger(), nullable=False),
        sa.Column("customer_code", sa.String(length=50), nullable=False),
        sa.Column("transport", sa.String(length=16), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=True),
        sa.Column("product", sa.String(length=256), nullable=True),
        sa.Column("version", sa.String(length=256), nullable=True),
        sa.Column("extra_info", sa.String(length=512), nullable=True),
        sa.Column("os_type", sa.String(length=64), nullable=True),
        sa.Column("device_type", sa.String(length=64), nullable=True),
        sa.Column("host_name", sa.String(length=253), nullable=True),
        sa.Column("tunnel", sa.String(length=16), nullable=True),
        sa.Column("method", sa.String(length=16), nullable=True),
        sa.Column("conf", sa.SmallInteger(), nullable=True),
        sa.Column("cpes", sa.JSON(), nullable=True),
        sa.Column("identified_at", sa.DateTime(), nullable=True),
        sa.Column("tls_cert_sha256", sa.String(length=64), nullable=True),
        sa.Column("tls_not_after", sa.DateTime(), nullable=True),
        sa.Column("tls", sa.JSON(), nullable=True),
        sa.Column("http", sa.JSON(), nullable=True),
        sa.Column("ssh_hostkeys", sa.JSON(), nullable=True),
        sa.Column("scripts", sa.JSON(), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("checked_from", sa.String(length=45), nullable=True),
        sa.Column("misses", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("gone_at", sa.DateTime(), nullable=True),
        sa.Column("last_scan_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["asset_id"], ["attack_surface_asset.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("asset_id", "transport", "port", name="uq_attack_surface_service_asset_port"),
    )
    op.create_index("ix_attack_surface_service_customer_state_port", "attack_surface_service", ["customer_code", "state", "port"])
    op.create_index("ix_attack_surface_service_customer_cert", "attack_surface_service", ["customer_code", "tls_cert_sha256"])

    op.create_table(
        "attack_surface_event",
        sa.Column("id", sa.BigInteger(), nullable=False, autoincrement=True),
        sa.Column("customer_code", sa.String(length=50), nullable=False),
        sa.Column("asset_id", sa.BigInteger(), nullable=False),
        sa.Column("service_id", sa.BigInteger(), nullable=True),
        sa.Column("scan_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("baseline", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.Column("actor_username", sa.String(length=256), nullable=True),
        sa.Column("observed_at", sa.DateTime(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["asset_id"], ["attack_surface_asset.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["service_id"], ["attack_surface_service.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["scan_id"], ["attack_surface_scan.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_attack_surface_event_customer_recorded", "attack_surface_event", ["customer_code", "recorded_at"])
    op.create_index("ix_attack_surface_event_asset_recorded", "attack_surface_event", ["asset_id", "recorded_at"])
    op.create_index("ix_attack_surface_event_service", "attack_surface_event", ["service_id"])
    op.create_index("ix_attack_surface_event_scan", "attack_surface_event", ["scan_id"])

    op.create_table(
        "attack_surface_finding",
        sa.Column("id", sa.BigInteger(), nullable=False, autoincrement=True),
        sa.Column("customer_code", sa.String(length=50), nullable=False),
        sa.Column("asset_id", sa.BigInteger(), nullable=False),
        sa.Column("service_id", sa.BigInteger(), nullable=True),
        sa.Column("rule", sa.String(length=64), nullable=False),
        sa.Column("dedupe_key", sa.String(length=255), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
        sa.Column("evidence", sa.JSON(), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(), nullable=False),
        sa.Column("opened_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["asset_id"], ["attack_surface_asset.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["service_id"], ["attack_surface_service.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("customer_code", "dedupe_key", name="uq_attack_surface_finding_customer_key"),
    )
    op.create_index(
        "ix_attack_surface_finding_customer_status_severity",
        "attack_surface_finding",
        ["customer_code", "status", "severity"],
    )
    op.create_index("ix_attack_surface_finding_asset", "attack_surface_finding", ["asset_id"])
    op.create_index("ix_attack_surface_finding_service", "attack_surface_finding", ["service_id"])


def downgrade() -> None:
    op.drop_table("attack_surface_finding")
    op.drop_table("attack_surface_event")
    op.drop_table("attack_surface_service")
    op.drop_table("attack_surface_asset")
    op.drop_table("attack_surface_scan")
