"""The SOCFortress Wazuh rules release check, every hour (#1447).

Fetches the signed release (with the stored one's ETag, so an unchanged release is a 304), verifies it and stores it when
it is newer (app/wazuh_rule_packs/services/sync.py). Nothing on the Wazuh manager changes. WAZUH_RULE_PACKS_SYNC=off
makes the tick fetch nothing.

``scheduled_job_metadata.last_success`` is stamped by the scheduler's listener, not here.
"""
from loguru import logger

from app.wazuh_rule_packs.services.sync import run_sync


async def sync_wazuh_rule_packs() -> None:
    """One tick. Never raises into APScheduler: the next tick tries again."""
    try:
        await run_sync(trigger="scheduled")
    except Exception as e:  # noqa: BLE001 - run_sync never raises; this is the backstop
        logger.error(f"Wazuh rule packs: the scheduled check failed: {type(e).__name__}")


async def sync_wazuh_rule_packs_at_startup() -> None:
    """The first check, right after startup, so a new CoPilot shows the packs without waiting an hour."""
    try:
        await run_sync(trigger="startup")
    except Exception as e:  # noqa: BLE001
        logger.error(f"Wazuh rule packs: the startup check failed: {type(e).__name__}")
