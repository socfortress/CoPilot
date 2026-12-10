"""The correlation engine (#1316), every hour.

Correlates each customer's last week of CoPilot Searches alerts into incidents, hunts around the
ones worth it and stores the run in MinIO; the work is ``app.correlation.services.runner.run_engine``.
Off unless ``CORRELATION_ENGINE_ENABLED`` is set: then the tick does nothing at all. One replica at
a time (a MySQL named lock).

``scheduled_job_metadata.last_success`` is stamped by the scheduler's listener, not here.
"""

from loguru import logger

from app.correlation.services.runner import run_engine


async def invoke_correlation_engine() -> None:
    """One run. Never raises into APScheduler: what failed is logged, and the next run tries again."""
    try:
        run = await run_engine()
    except Exception as e:  # noqa: BLE001 - the next run tries again
        logger.error(f"Correlation engine: the run failed: {type(e).__name__}: {e}")
        return
    if run.outcome != "done":
        if run.outcome == "locked":
            logger.info("Correlation engine: another CoPilot replica is running it; nothing was done here")
        return
    failed = [c.customer_code for c in run.customers if c.error]
    logger.info(
        f"Correlation engine: {len(run.customers)} customer(s), {sum(c.incidents for c in run.customers)} incident(s), "
        f"{sum(c.hunted for c in run.customers)} hunted, {sum(c.reused for c in run.customers)} reused, "
        f"{sum(c.deferred for c in run.customers)} deferred, {sum(c.pruned for c in run.customers)} old run(s) deleted"
        + (f"; failed: {failed}" if failed else ""),
    )
