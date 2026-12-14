"""Wazuh rules disabled through CoPilot go back to their level once their time is up (#1462), every 5 minutes.

The work is ``app.connectors.wazuh_manager.services.disabled_rules.reenable_expired_rules``: the rules whose
``length_of_time`` has run out back at the level they had, one restart for all of them (the cluster's, if any), then their
``disabledrule`` rows deleted. Nothing due costs one small query. One replica at a time (a MySQL named lock), so the
manager is never restarted twice for the same rules. Admin-only in the scheduler routes: it rewrites rule files on the
manager and restarts it.

``scheduled_job_metadata.last_success`` is stamped by the scheduler's listener, not here.
"""

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.wazuh_manager.services.disabled_rules import reenable_expired_rules
from app.db.db_session import async_engine
from app.db.named_lock import mysql_named_lock

JOB_ID = "reenable_expired_wazuh_rules"
LOCK_PREFIX = "copilot.wazuh_rule_reenable:"


async def reenable_expired_wazuh_rules() -> None:
    """One run. Never raises into APScheduler: a failure is logged and the next run tries again."""
    try:
        async with mysql_named_lock(LOCK_PREFIX, "Wazuh rule re-enable") as held:
            if not held:
                logger.debug("Wazuh rule re-enable: another CoPilot replica is running it; nothing was done here")
                return
            async with AsyncSession(async_engine) as session:
                run = await reenable_expired_rules(session)
    except Exception as e:  # noqa: BLE001 - the next run tries again
        logger.error(f"Wazuh rule re-enable: the run failed: {type(e).__name__}: {e}")
        return
    if run.due:
        logger.info(
            f"Wazuh rule re-enable: {len(run.due)} rule(s) due, back at their level: {run.reenabled or 'none'}"
            + (f"; built-in, so nothing to put back: {run.built_in}" if run.built_in else "")
            + (f"; tried again at the next run: {run.failed}" if run.failed else ""),
        )
