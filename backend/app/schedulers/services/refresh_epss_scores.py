"""The EPSS scores CoPilot keeps, every hour and once at startup (#1424).

FIRST publishes one set of scores a day, around 13:30 UTC. While CoPilot has today's, a run asks for
nothing; otherwise it asks whether the day is out, and reads all of it once it is (about 2 minutes,
in the background). The work is ``app.threat_intel.services.epss_scores.refresh``. Replicas that run
it at once store the same file. ``EPSS_ENABLED=false`` makes a run do nothing.

``scheduled_job_metadata.last_success`` is stamped by the scheduler's listener, not here.
"""

from loguru import logger

from app.threat_intel.services import epss_scores


async def refresh_epss_scores() -> None:
    """One run. Never raises into APScheduler: the scores CoPilot has stay, and the next run tries again."""
    try:
        day = await epss_scores.refresh()
    except epss_scores.EpssPullError as e:
        logger.warning(
            f"EPSS scores: {e}. CoPilot keeps the ones it has and tries again in an hour. "
            f"Without access to api.first.org, set {epss_scores.ENABLED_ENV}=false.",
        )
    except Exception as e:  # noqa: BLE001 - the next run tries again
        logger.error(f"EPSS scores: the refresh failed: {type(e).__name__}: {e}")
    else:
        if day:
            logger.info(f"EPSS scores of {day} are in use")
