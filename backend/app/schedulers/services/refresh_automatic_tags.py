"""Automatic tags from Wazuh's inventory, and the criticality rules that go by them (#1434), every 30 minutes
and once at startup.

The work is ``automatic_tags.refresh`` and ``criticality_rules.apply_rules``. Both write the same answer however
often they run, so replicas are safe.

``scheduled_job_metadata.last_success`` is stamped by the scheduler's listener, not here.
"""

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.services.automatic_tags import refresh
from app.agents.asset_context.services.criticality_rules import apply_rules
from app.db.db_session import async_engine


async def refresh_automatic_tags() -> None:
    """One run. Never raises into APScheduler: what is left stays as it was, and the next run tries again. When
    the inventory can't be read, the rules aren't applied either. After some hours without a run, the Agents
    page says the agents weren't checked."""
    try:
        async with AsyncSession(async_engine) as session:
            done = await refresh(session)
            logger.info(
                f"Automatic tags: {done.agents} agent(s), {done.incomplete} not fully checked, {done.failed} left for the next run; "
                f"{done.added} tag(s) added, {done.removed} removed",
            )
            applied = await apply_rules(session)
            if applied.changed or applied.failed:
                logger.info(f"Criticality rules: {applied.changed} agent(s) changed level, {applied.failed} left for the next run")
    except Exception as e:  # noqa: BLE001 - the next run tries again
        logger.error(f"Automatic tags and criticality rules: the run stopped: {type(e).__name__}: {e}")
