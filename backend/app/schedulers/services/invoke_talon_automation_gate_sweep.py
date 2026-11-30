"""The agreement gate's sweep for Talon automation levels 2-4 (talon-analyst plan AP-2b, SPEC D104).

Every 15 minutes, while the "Talon v2" setting is on (off: the tick does nothing), it reviews every
customer with a gated level on, or aiming at, ``auto``: a level whose evidence has aged out of the
window, or whose marks reached the limit, is demoted to ``propose``; a level that has earned ``auto``
without a judgment saying so (a new window, a new model's evidence) notifies once. Judgments do the
same at once; the sweep catches what time changes. Each customer in a transaction of its own under its
policy row's lock, every change idempotent, so replicas are safe without a lock of their own. The work
is ``app.connectors.talon.services.talon_automation_gate.sweep``.

``scheduled_job_metadata.last_success`` is stamped by the scheduler's listener, not here.
"""
from loguru import logger

from app.connectors.talon.services.talon_automation_gate import sweep

JOB_ID = "invoke_talon_automation_gate_sweep"


async def invoke_talon_automation_gate_sweep() -> None:
    """One tick. Never raises into APScheduler: a failure is logged and the next tick tries again."""
    try:
        counts = await sweep()
    except Exception as e:  # noqa: BLE001 - the next tick tries again
        logger.error(f"Talon automation sweep: the tick failed: {type(e).__name__}")
        return
    if any(counts.get(k) for k in ("demoted", "earned", "failed")):
        logger.info(f"Talon automation sweep: {counts}")
