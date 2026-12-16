"""The `acronis` alert source: what CoPilot reads off an Acronis event when an alert is raised.

Alerts from the module's events take their source from `integration` (they carry no
`syslog_type`), and CoPilot refuses a source without rows in the incident field-name tables.
Each add_* is a no-op when its row exists, so registering again is harmless.
"""
from loguru import logger

from app.db.db_session import get_db_session
from app.incidents.services.db_operations import add_alert_title_name
from app.incidents.services.db_operations import add_asset_name
from app.incidents.services.db_operations import add_field_name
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
)
# The endpoint; never GELF's `source`, which is the module's container.
ASSET_FIELD = "acronis_host_name"
TIMEFIELD = "timestamp"
TITLE_FIELD = "message"


async def ensure_acronis_alert_source() -> None:
    async with get_db_session() as session:
        for name in ALERT_FIELDS:
            await add_field_name(SOURCE, name, session)
        await add_asset_name(SOURCE, ASSET_FIELD, session)
        await add_timefield_name(SOURCE, TIMEFIELD, session)
        await add_alert_title_name(SOURCE, TITLE_FIELD, session)
        await session.commit()
    logger.info("Acronis alert source 'acronis' registered in the incident field-mapping tables")
