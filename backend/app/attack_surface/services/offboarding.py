"""When a customer leaves (#1468): it is deleted, or decommissioned.

**A deletion** takes every row about a customer's external scanning along (ON DELETE CASCADE), and with them the only
record of what is outside the database: the jobs copilot-easm is still working on, which would go on probing a former
customer for hours with nothing in CoPilot left to stop them, and the raw results in MinIO. ``elsewhere`` reads both in
the deletion's own transaction, and ``clear`` removes them once that is committed.

**A decommissioned customer** keeps its row in ``customers``, so it would be scanned every night. Its scanning is
switched off, and the approval cleared with it: should it come back, someone has to confirm a new one. The scheduler
stops what is running within a minute.
"""

from typing import List
from typing import NamedTuple
from typing import Tuple

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.models.attack_surface import AttackSurfaceSettings
from app.attack_surface.services import results
from app.attack_surface.services import scans
from app.attack_surface.services.common import lock_one
from app.attack_surface.services.runner_client import RunnerClient
from app.attack_surface.services.settings import switch_off
from app.attack_surface.utils import runs


class Elsewhere(NamedTuple):
    """What a customer has outside the database."""

    runner_jobs: List[str]
    #: ``(bucket, key)``
    raw_results: List[Tuple[str, str]]


async def elsewhere(session: AsyncSession, code: str) -> Elsewhere:
    """What the deletion of this customer would leave behind. Its settings and its scans stay locked until the
    transaction ends: nothing is queued, handed over or stored in the meantime, and a hand-over that then finds its
    scan gone stops the job itself.

    In this order, and before anything else of the customer's is locked, because everything that writes about its scans
    begins with one of the two. The deletion and an ingest would otherwise wait for each other."""
    if await lock_one(session, AttackSurfaceSettings, AttackSurfaceSettings.customer_code == code) is None:
        return Elsewhere([], [])  # it was never scanned
    scan = AttackSurfaceScan
    columns = select(scan.status, scan.runner_job_id, scan.result_bucket, scan.result_object_key)
    rows = (await session.execute(columns.where(scan.customer_code == code).with_for_update())).all()
    return Elsewhere(
        [row.runner_job_id for row in rows if row.runner_job_id and row.status in (runs.RUNNING, runs.INGESTING)],
        [(row.result_bucket, row.result_object_key) for row in rows if row.result_object_key],
    )


def clear(left: Elsewhere) -> None:
    """Remove what a deleted customer left, beside the request. Best effort: what can't be removed is logged."""
    if left.runner_jobs or left.raw_results:
        scans.spawn(_clear(left))


async def _clear(left: Elsewhere) -> None:
    try:
        async with RunnerClient.from_env() as runner:
            for runner_job_id in left.runner_jobs:
                await scans.drop(runner, runner_job_id)
        if left.raw_results:
            await results.delete(left.raw_results)
    except Exception as e:  # noqa: BLE001 - nobody waits for this
        logger.error(f"Attack surface: a deleted customer's scan results couldn't be removed ({type(e).__name__})")


async def on_customer_decommissioned(code: str) -> None:
    """Switch a decommissioned customer's scanning off. Best effort: it never fails the decommissioning."""
    try:
        async with scans.new_session() as session:
            await switch_off(session, code, "Customer decommissioned")
    except Exception as e:  # noqa: BLE001
        logger.error(f"Attack surface: scanning couldn't be switched off for a decommissioned customer ({type(e).__name__})")
