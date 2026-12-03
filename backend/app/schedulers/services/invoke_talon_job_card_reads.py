"""The catch-up for an automatic investigation's cards (talon-analyst plan AP-5, SPEC D85 e, D106).

CoPilot reads a job's cards when talon-analyst marks the job completed or failed (``PATCH
/api/ai_analyst/jobs/{id}``, detached from that request). Every 2 minutes, while "Talon v2" and the
automation switch are both on (otherwise the tick does nothing), this job tries again the reads that
had no usable answer (1 minute after the first failure, doubling, at most every 30 minutes), takes
over a read a stopped CoPilot left half done, reads the ended jobs of the last 24 hours that nobody
read (a restart between the job's end and its read), and gives up on a read still failing once the
job's cards would have expired. Each job's read row makes it one read, so replicas are safe without a
lock of their own. Each tick ends with the cards' reminders (talon-analyst AP-5-6): one
``talon_card_expiring`` notification per card nobody has decided in the last quarter of its lifetime.
The work is ``app.connectors.talon.services.talon_job_cards.run_catch_up``.

``scheduled_job_metadata.last_success`` is stamped by the scheduler's listener, not here.
"""
from loguru import logger

from app.connectors.talon.services.talon_job_cards import run_catch_up

JOB_ID = "invoke_talon_job_card_reads"


async def invoke_talon_job_card_reads() -> None:
    """One tick. Never raises into APScheduler: a failure is logged and the next tick tries again."""
    try:
        counts = await run_catch_up()
    except Exception as e:  # noqa: BLE001 - the next tick tries again
        logger.error(f"Talon job card reads: the tick failed: {type(e).__name__}")
        return
    if any(counts.get(k) for k in ("done", "failed", "abandoned", "reminded")):
        logger.info(f"Talon job card reads: {counts}")
