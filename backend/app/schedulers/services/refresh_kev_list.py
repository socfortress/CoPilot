"""CISA's list of known exploited vulnerabilities, every hour and once at startup (#1468).

CISA adds to it about once a day, at any hour. The run at startup reads all of it (2 MB). A later one asks whether it has changed,
and reads it only then. The work is ``app.threat_intel.services.kev_list.refresh``. Replicas that run it at once store the same
file. ``KEV_ENABLED=false`` makes a run do nothing.

``scheduled_job_metadata.last_success`` is stamped by the scheduler's listener, not here.
"""

from loguru import logger

from app.threat_intel.services import kev_list


async def refresh_kev_list() -> None:
    """One run. Never raises into APScheduler: the list CoPilot has stays, and the next run tries again."""
    try:
        newest = await kev_list.refresh()
    except kev_list.KevPullError as e:
        logger.warning(
            f"CISA's list of known exploited vulnerabilities: {e}. CoPilot keeps the one it has and tries again in an hour. "
            f"Without access to www.cisa.gov, set {kev_list.ENABLED_ENV}=false.",
        )
    except Exception as e:  # noqa: BLE001 - the next run tries again
        logger.error(f"CISA's list of known exploited vulnerabilities: the refresh failed: {type(e).__name__}: {e}")
    else:
        if newest:
            logger.info(f"CISA's list of known exploited vulnerabilities of {newest.released:%Y-%m-%d} is in use: {len(newest.entries)}")
