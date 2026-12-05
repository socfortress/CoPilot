"""Matching alert assets to agents, for the alerts' priority (#1412).

Every 10 minutes: up to ``agent_match.NEW_BATCH`` assets never matched (those created before the match
was stored when an asset is created), newest first, so an upgraded deployment's recent alerts get
their priority first; then up to ``agent_match.OPEN_BATCH`` assets of alerts not closed, longest
unchecked first, matched again so an agent moved to another customer, renamed, deleted or enrolled
since counts as it is now. The work is ``app.agents.asset_context.services.agent_match.rematch_assets``.
It writes the same answer however often it runs, so replicas are safe.

``scheduled_job_metadata.last_success`` is stamped by the scheduler's listener, not here.
"""

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.services.agent_match import rematch_assets
from app.db.db_session import async_engine

JOB_ID = "invoke_alert_asset_matching"


async def invoke_alert_asset_matching() -> None:
    """One run. Never raises into APScheduler: a failure is logged and the next run tries again."""
    try:
        async with AsyncSession(async_engine) as session:
            result = await rematch_assets(session)
    except Exception as e:  # noqa: BLE001 - the next run tries again
        logger.error(f"Alert asset matching: the run failed: {type(e).__name__}: {e}")
        return
    if result.checked or result.failed:
        logger.info(
            f"Alert asset matching: {result.checked} asset(s) checked, {result.changed} changed, {result.failed} left for the next run",
        )
