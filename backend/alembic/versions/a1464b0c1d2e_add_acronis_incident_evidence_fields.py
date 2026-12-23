"""add the incident evidence fields to an acronis alert source that exists (#1464)

Revision ID: a1464b0c1d2e
Revises: b1468a0c1d2e
Create Date: 2026-12-23 12:00:00.000000

v0.2.08 shipped the Acronis integration with 18 alert fields and no IoC field. An incident's event now also carries
what its detections say (``acronis_trigger_*`` and the lists) and the alert's IoC (``acronis_ioc``), which CoPilot reads
only once the ``acronis`` alert source names them. ``ensure_acronis_alert_source`` runs at a customer's first Deploy and
when a monitoring alert is created, so a deployment that already did both would never get them.

- Rows are added only where the ``acronis`` source exists (it has a row in ``incident_management_fieldname``). A
  deployment without Acronis gets none: its first Deploy registers the whole source.
- Only the fields that are new since v0.2.08, and only the missing ones. A field from v0.2.08 that an admin removed
  stays removed, and since a revision runs once, so does a new one removed after the upgrade.
- The fields are listed here, not imported: a later change to the source must not change what this revision did.

The downgrade leaves the rows. The code before this revision skips a field an event lacks, and an admin may have added
the same rows by hand.
"""
from typing import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1464b0c1d2e"
down_revision: Union[str, None] = "b1468a0c1d2e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SOURCE = "acronis"
NEW_ALERT_FIELDS = (
    "acronis_trigger_threat_name",
    "acronis_trigger_description",
    "acronis_trigger_confidence",
    "acronis_trigger_verdict",
    "acronis_trigger_engine",
    "acronis_trigger_is_blocked",
    "acronis_trigger_dest_url",
    "acronis_trigger_mitre_id",
    "acronis_trigger_process_name",
    "acronis_trigger_process_path",
    "acronis_trigger_process_command_line",
    "acronis_trigger_process_account",
    "acronis_trigger_process_pid",
    "acronis_trigger_process_is_elevated",
    "acronis_trigger_process_sha256",
    "acronis_trigger_process_md5",
    "acronis_trigger_process_start_time",
    "acronis_trigger_process_signer",
    "acronis_trigger_process_signature_valid",
    "acronis_trigger_parent_process_name",
    "acronis_trigger_parent_process_path",
    "acronis_trigger_parent_process_command_line",
    "acronis_trigger_parent_process_account",
    "acronis_trigger_parent_process_pid",
    "acronis_trigger_parent_process_sha256",
    "acronis_trigger_parent_process_md5",
    "acronis_trigger_file_name",
    "acronis_trigger_file_path",
    "acronis_trigger_file_sha256",
    "acronis_trigger_file_sha1",
    "acronis_trigger_file_md5",
    "acronis_sha256s",
    "acronis_md5s",
    "acronis_file_names",
    "acronis_process_names",
    "acronis_mitre_ids",
    "acronis_ioc",
)
NEW_IOC_FIELD = "acronis_ioc"


def _table(name: str) -> sa.TableClause:
    return sa.table(name, sa.column("source", sa.String), sa.column("field_name", sa.String))


FIELDS = _table("incident_management_fieldname")
IOC_FIELDS = _table("incident_management_iocfieldname")


def _add_missing(table: sa.TableClause, names: Sequence[str]) -> None:
    bind = op.get_bind()
    present = set(bind.execute(sa.select(table.c.field_name).where(table.c.source == SOURCE)).scalars())
    rows = [{"source": SOURCE, "field_name": name} for name in names if name not in present]
    if rows:
        bind.execute(sa.insert(table), rows)


def upgrade() -> None:
    registered = sa.select(FIELDS.c.source).where(FIELDS.c.source == SOURCE).limit(1)
    if op.get_bind().execute(registered).first() is None:
        return
    _add_missing(FIELDS, NEW_ALERT_FIELDS)
    _add_missing(IOC_FIELDS, (NEW_IOC_FIELD,))


def downgrade() -> None:
    """Leaves the rows: the code before this revision works with them (see the module's docstring)."""
