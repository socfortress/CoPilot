"""Automatic tags from Wazuh's inventory (#1434), every 30 minutes and once at startup.

The work is ``app.agents.asset_context.services.automatic_tags.refresh``. It writes the same answer however
often it runs, so replicas are safe.

``scheduled_job_metadata.last_success`` is stamped by the scheduler's listener, not here.
"""

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.services.automatic_tags import refresh
from app.db.db_session import async_engine


async def refresh_automatic_tags() -> None:
    """One run. Never raises into APScheduler: the tags stay as they are, and the next run tries again.
    After some hours without a run, the Agents page says the agents weren't checked."""
    try:
        async with AsyncSession(async_engine) as session:
            done = await refresh(session)
    except Exception as e:  # noqa: BLE001 - the next run tries again
        logger.error(f"Automatic tags: the run stopped: {type(e).__name__}: {e}")
        return
    logger.info(
        f"Automatic tags: {done.agents} agent(s), {done.incomplete} not fully checked, {done.failed} left for the next run; "
        f"{done.added} tag(s) added, {done.removed} removed",
    )
