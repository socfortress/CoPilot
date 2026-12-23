"""The `acronis` alert source: what CoPilot reads off an Acronis event when an alert is raised.

Alerts from the module's events take their source from `integration` (they carry no
`syslog_type`), and CoPilot refuses a source without rows in the incident field-name tables.
Each add_* is a no-op when its row exists, so registering again is harmless.

An incident's event also carries what its detections say: the trigger detection's evidence
(`acronis_trigger_*`), the incident's hashes, files, processes and MITRE ids, and the one indicator
that stands for it (`acronis_ioc`), which is the alert's IoC. A field an event lacks is skipped.

A source registered by v0.2.08, before those fields, got them from migration a1464b0c1d2e. A field
added here later needs a migration of its own to reach a source that already exists.
"""
from loguru import logger

from app.db.db_session import get_db_session
from app.incidents.services.db_operations import add_alert_title_name
from app.incidents.services.db_operations import add_asset_name
from app.incidents.services.db_operations import add_field_name
from app.incidents.services.db_operations import add_ioc_name
from app.incidents.services.db_operations import add_timefield_name

SOURCE = "acronis"
ALERT_FIELDS = (
    "acronis_event_type",
    "acronis_change",
    "acronis_severity",
    "acronis_verdict",
    "acronis_state",
    "acronis_mitigation_state",
    "acronis_incident_categories",
    "acronis_threat_names",
    "acronis_detections_count",
    "acronis_incident_short_id",
    "acronis_incident_link",
    "acronis_host_address",
    "acronis_event_time",
    "acronis_alert_type",
    "acronis_alert_category",
    "acronis_alert_severity",
    "acronis_alert_details_title",
    "message",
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
# The endpoint; never GELF's `source`, which is the module's container.
ASSET_FIELD = "acronis_host_name"
TIMEFIELD = "timestamp"
TITLE_FIELD = "message"
# One value per incident event, so CoPilot can type it: a blocked URL's domain, IP or URL, else a SHA-256,
# never the hash of a legitimate program that ran.
# Never a list such as `acronis_sha256s`, which CoPilot can't type.
IOC_FIELD = "acronis_ioc"


async def ensure_acronis_alert_source() -> None:
    async with get_db_session() as session:
        for name in ALERT_FIELDS:
            await add_field_name(SOURCE, name, session)
        await add_asset_name(SOURCE, ASSET_FIELD, session)
        await add_timefield_name(SOURCE, TIMEFIELD, session)
        await add_alert_title_name(SOURCE, TITLE_FIELD, session)
        await add_ioc_name(SOURCE, IOC_FIELD, session)
        await session.commit()
    logger.info("Acronis alert source 'acronis' registered in the incident field-mapping tables")
