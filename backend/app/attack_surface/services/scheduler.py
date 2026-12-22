"""What happens every minute (#1468), in this order: stop what may not go on, take up what a dead backend left,
follow the running jobs, start the runs that are due, hand queued jobs over, keep the scan-window facts
right, and once an hour delete what is old.

Stopping comes first, and a step that fails is logged and doesn't keep the others from running: whatever
else goes wrong, the kill switch works. Every change to a job is a guarded one (``scans.py``), so several
backends can do this at the same time.
"""

from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Awaitable
from typing import Callable
from typing import Dict
from typing import List
from typing import Optional
from uuid import uuid4

from loguru import logger
from sqlalchemy import and_
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.models.attack_surface import AttackSurfaceSettings
from app.attack_surface.services import retention
from app.attack_surface.services import scans
from app.attack_surface.services.common import naive_now
from app.attack_surface.services.planning import no_longer_allowed
from app.attack_surface.services.runner_client import RunnerClient
from app.attack_surface.services.runner_client import runner_configured
from app.attack_surface.services.scan_window import keep_facts
from app.attack_surface.services.settings import _switch_row
from app.attack_surface.services.settings import blocked_by
from app.attack_surface.utils import runs
from app.attack_surface.utils.windows import open_window

#: Handing a job over takes seconds, and storing results says that it's still at it every minute.
DISPATCH_LIMIT = timedelta(minutes=10)
INGEST_LIMIT = timedelta(minutes=15)
#: A run isn't started with less than this left of its window.
ENOUGH = timedelta(minutes=30)


async def run_tick(session_factory: Optional[Callable[[], AsyncSession]] = None, now: Optional[datetime] = None) -> Dict[str, int]:
    """One pass. How much each step did."""
    now = now or naive_now()
    async with (session_factory or scans.new_session)() as session, RunnerClient.from_env() as runner:
        steps = {
            "stopped": lambda: stop_jobs(session, runner, now),
            "recovered": lambda: recover(session, now),
            "followed": lambda: follow(session, runner, now),
            "queued": lambda: queue_due(session, now),
            "started": lambda: scans.dispatch_queued(session, runner, now),
            "facts": lambda: keep_facts(session, runner, now),
            "deleted": lambda: retention.apply_hourly(session, now),
        }
        return {name: await _step(session, name, step) for name, step in steps.items()}


async def _step(session: AsyncSession, name: str, step: Callable[[], Awaitable[int]]) -> int:
    try:
        await scans.afresh(session)
        return await step()
    except Exception as e:  # noqa: BLE001 - the next minute tries this step again
        # The class only: a database error's text holds the statement's values.
        logger.error(f"Attack surface: the scheduler's step '{name}' failed ({type(e).__name__})")
        await session.rollback()
        return 0


async def _each(session: AsyncSession, jobs: List[AttackSurfaceScan], work: Callable[[AttackSurfaceScan], Awaitable[bool]]) -> int:
    """Do ``work`` for every job, whatever happens to the others. For how many it did something."""
    done = 0
    for job in jobs:
        try:
            done += await work(job)
        except Exception as e:  # noqa: BLE001 - this one is tried again in a minute
            logger.error(f"Attack surface: job {job.id} couldn't be looked after ({type(e).__name__})")
            await session.rollback()
        session.expunge_all()
    return done


async def _jobs(session: AsyncSession, *where: Any) -> List[AttackSurfaceScan]:
    found = list((await session.execute(select(AttackSurfaceScan).where(*where).order_by(AttackSurfaceScan.id))).scalars())
    await scans.afresh(session)
    return found


async def _settings_of(session: AsyncSession, jobs: List[AttackSurfaceScan]) -> Dict[str, AttackSurfaceSettings]:
    query = select(AttackSurfaceSettings).where(AttackSurfaceSettings.customer_code.in_({job.customer_code for job in jobs}))
    return {row.customer_code: row for row in (await session.execute(query)).scalars()} if jobs else {}


# --- jobs under way -------------------------------------------------------------------------------------


async def stop_jobs(session: AsyncSession, runner: RunnerClient, now: datetime) -> int:
    """Stop the jobs a person cancelled, those of customers that aren't scanned any more, and the running
    ones that were sent something that may not be sent anything now."""
    jobs = await _jobs(session, AttackSurfaceScan.status.in_((runs.QUEUED, runs.STARTING, runs.RUNNING)))
    settings, switch = await _settings_of(session, jobs), await _switch_row(session)
    await scans.afresh(session)

    async def look(job: AttackSurfaceScan) -> bool:
        code = job.error_code
        if code is None and blocked_by(settings.get(job.customer_code), switch):
            code = scans.SWITCHED_OFF
        if code is None and job.status == runs.RUNNING and await no_longer_allowed(session, job, now):
            code = scans.SCOPE_CHANGED
        return code is not None and await scans.stop(session, runner, job, code, now)

    return await _each(session, jobs, look)


async def recover(session: AsyncSession, now: datetime) -> int:
    """End or take up again the jobs that a backend left when it stopped, and end the queued ones whose time
    has passed."""
    stuck = or_(
        AttackSurfaceScan.status == runs.QUEUED,
        and_(AttackSurfaceScan.status == runs.STARTING, AttackSurfaceScan.status_changed_at < now - DISPATCH_LIMIT),
        and_(AttackSurfaceScan.status == runs.INGESTING, AttackSurfaceScan.status_changed_at < now - INGEST_LIMIT),
    )
    jobs = await _jobs(session, stuck)
    settings = await _settings_of(session, jobs)
    await scans.afresh(session)

    async def take_up(job: AttackSurfaceScan) -> bool:
        if job.status == runs.QUEUED:
            its = settings.get(job.customer_code)
            late = its is not None and scans.overdue(job, its, now)
            return late and await scans.end(session, job, (runs.QUEUED,), runs.CANCELLED, now, job.error_code or scans.OUT_OF_TIME)
        if job.status == runs.STARTING:
            status = runs.CANCELLED if job.error_code else runs.FAILED
            return await scans.end(session, job, (runs.STARTING,), status, now, job.error_code or scans.DISPATCH_LOST)
        # The runner still holds the results, and says so when it's asked next. As long as nobody gave a
        # sign of life meanwhile.
        silent = AttackSurfaceScan.status_changed_at == job.status_changed_at
        return await scans.move(session, job.id, (runs.INGESTING,), silent, status=runs.RUNNING, status_changed_at=now)

    return await _each(session, jobs, take_up)


async def follow(session: AsyncSession, runner: RunnerClient, now: datetime) -> int:
    """Ask about the running jobs, and have the results of those that ended stored."""
    jobs = await _jobs(session, AttackSurfaceScan.status == runs.RUNNING, AttackSurfaceScan.error_code.is_(None))

    async def ask(job: AttackSurfaceScan) -> bool:
        return await scans.poll(session, runner, job.id, now) in ("ingesting", "failed")

    return await _each(session, jobs, ask)


# --- new runs -------------------------------------------------------------------------------------------


async def queue_due(session: AsyncSession, now: datetime) -> int:
    """Start the runs that are due, the customer that has waited longest first."""
    if not runner_configured():
        return 0
    switch = await _switch_row(session)
    enabled = (await session.execute(select(AttackSurfaceSettings).where(AttackSurfaceSettings.enabled.is_(True)))).scalars()
    customers = {row.customer_code: row for row in enabled if not blocked_by(row, switch) and _window_is_open(row, now)}
    if not customers:
        return 0
    recent = await scans.recent_runs(session, list(customers), now)
    # Most have had a run that went through before tonight, among the recent ones.
    older = await scans.ever_scanned(session, [code for code in customers if not runs.sampled(recent[code], now - timedelta(days=4))], now)

    def last_done(code: str) -> datetime:
        return max((run.changed_at for run in recent[code] if run.outcome == runs.DONE), default=datetime.min)

    queued = 0
    for code in sorted(customers, key=lambda code: (last_done(code), code)):
        due = runs.due(customers[code], recent[code], now, ever_scanned=code in older)
        for profile in (profile for profile, window in due if window.end - now >= ENOUGH):
            try:
                await scans.queue_run(session, code, profile, runs.SCHEDULE, now, run_id=uuid4().hex)
                queued += 1
            except scans.CannotStart:
                pass  # nothing to scan yet, or another backend was faster
            except Exception as e:  # noqa: BLE001 - the other customers' runs still start
                logger.error(f"Attack surface: a {profile} run couldn't be queued ({type(e).__name__})")
                await session.rollback()
    return queued


def _window_is_open(settings: AttackSurfaceSettings, now: datetime) -> bool:
    return any(open_window(settings.windows, kind, now) for kind in runs.window_kinds(settings))
