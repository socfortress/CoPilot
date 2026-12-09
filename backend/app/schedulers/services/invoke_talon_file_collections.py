"""The scheduled finisher and retention of level 2's single files (talon-analyst plan AP-6f, SPEC D107).

A file collection Talon's service account started is finished by a background task right after the
start (``talon_file_collections.finish_later``). Every 2 minutes this job takes up what that task
didn't finish: a start a restart left ``pending`` or ``finishing``, or a flow still running when the
task stopped waiting (a client that was offline); each claim is a guarded update, so replicas are safe
without a lock of their own. Each tick then deletes what file starts older than 30 days left: the
MinIO zip, its ``agent_datastore`` row and the Velociraptor flow (D107 c).

It runs whatever the "Talon v2" and automation switches say, and starts nothing. With either off, or
the customer's files off, it cancels and deletes a file collection still under way instead of finishing
it (talon-analyst plan AP-10). With nothing to do it costs two small queries.
The work is ``app.connectors.talon.services.talon_file_collections.run_due``.

``scheduled_job_metadata.last_success`` is stamped by the scheduler's listener, not here.
"""
from loguru import logger

from app.connectors.talon.services.talon_file_collections import run_due

JOB_ID = "invoke_talon_file_collections"


async def invoke_talon_file_collections() -> None:
    """One tick. Never raises into APScheduler: a failure is logged and the next tick tries again."""
    try:
        counts = await run_due()
    except Exception as e:  # noqa: BLE001 - the next tick tries again
        logger.error(f"Talon file collections: the tick failed: {type(e).__name__}")
        return
    if any(counts.values()):
        logger.info(f"Talon file collections: {counts}")
