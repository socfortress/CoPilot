"""External attack surface scanning's job (#1468), every minute: ``app.attack_surface.services.scheduler.run_tick``.

``scheduled_job_metadata.last_success`` is stamped by the scheduler's listener, not here.
"""
from loguru import logger

from app.attack_surface.services.scheduler import run_tick

JOB_ID = "invoke_attack_surface"


async def invoke_attack_surface() -> None:
    """One tick. Never raises into APScheduler: a failure is logged and the next tick tries again."""
    try:
        counts = await run_tick()
    except Exception as e:  # noqa: BLE001 - the next tick tries again
        # The class only: a database error's text holds the statement's values, which a scanned host wrote.
        logger.error(f"Attack surface: the tick failed ({type(e).__name__})")
        return
    if any(counts.values()):
        logger.info(f"Attack surface: {counts}")
