"""The jobs of a run (#1468): queueing them, handing them to copilot-easm, following them, ending them and
stopping them. When a run is due is ``services/scheduler.py``'s, what a job asks for ``planning.py``'s,
and what becomes of its result ``ingest.py``'s.

A job goes ``queued`` -> ``starting`` -> ``running`` -> ``ingesting`` -> ``completed`` or ``partial``, or
ends ``failed`` or ``cancelled``. Every step is a guarded ``UPDATE ... WHERE status = <the step before>``,
so with several backends exactly one takes it.

- **The jobs of a run follow one another.** The one that ends queues the next in the same transaction, and
  passes over what has nothing to do. A discovery that failed doesn't end the run: the scan goes on with
  the declared ranges. A cancelled job ends it.
- **What is sent is decided at the handover** (``dispatch``), and kept in ``request`` before it is sent.
- **Who goes first**: a re-check, then what someone started, then the schedule; within each, the run that
  began first, so a run is finished before the next one takes its place. While a job's results are being
  stored its place is kept for the job after it. Weekly runs never take every place.
- **Stopping.** A job with an ``error_code`` that hasn't ended is being stopped. A running one stays
  ``running`` until copilot-easm has confirmed, and is asked about every minute until then.
- **Results are stored beside everything else** (``ingest_job``), so that a long ingest never holds back
  the kill switch. ``status_changed_at`` is its sign of life.

Known gap: copilot-easm can't list its jobs. One whose start it never got to answer (the network failed in
that moment) is unknown to CoPilot, runs to its own time limit, and is started again.
"""

import asyncio
from datetime import datetime
from datetime import timedelta
from functools import partial
from typing import Any
from typing import Coroutine
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple

from fastapi import HTTPException
from fastapi import Request
from loguru import logger
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.models.attack_surface import AttackSurfaceSettings
from app.attack_surface.services import news
from app.attack_surface.services import results
from app.attack_surface.services.changes import Abandoned
from app.attack_surface.services.common import audit_event
from app.attack_surface.services.common import naive_now
from app.attack_surface.services.ingest import store_result
from app.attack_surface.services.planning import MIN_SECONDS
from app.attack_surface.services.planning import OutOfTime
from app.attack_surface.services.planning import Planner
from app.attack_surface.services.runner_client import JOB_ERRORS
from app.attack_surface.services.runner_client import RunnerClient
from app.attack_surface.services.runner_client import RunnerError
from app.attack_surface.services.runner_client import RunnerHealth
from app.attack_surface.services.runner_client import runner_configured
from app.attack_surface.services.scope import IP
from app.attack_surface.services.settings import _settings_row
from app.attack_surface.services.settings import _switch_row
from app.attack_surface.services.settings import blocked_by
from app.attack_surface.utils import runs
from app.attack_surface.utils.runs import Run
from app.attack_surface.utils.windows import WEEKLY
from app.attack_surface.utils.windows import open_window
from app.audit.models.audit import AuditAction
from app.audit.services.audit import add_audit_events
from app.auth.models.users import User
from app.db.db_session import AsyncSessionLocal
from app.db.lock_wait import is_lock_conflict

#: Replaced in the unit tests.
new_session = AsyncSessionLocal

#: How long someone's scan waits for its turn, and how long a re-check may take once it started.
WAIT = timedelta(days=1)
RECHECK_TIME = timedelta(hours=1)
#: A runner that can't be asked for this long past a job's time limit has lost it.
SILENCE = timedelta(days=1)
#: How far back a run counts towards what is due: past the longest window, and past the last weekend.
RECENT = timedelta(days=10)
#: What one job may send a second when the runner doesn't say.
DEFAULT_RATE = 150
#: A list in ``request`` that is longer than this is only counted once the job has ended.
KEPT_ENTRIES = 100

NOT_FOUND = "Scan not found"
ENDED = "this scan has already ended"
STORING = "this scan is over: its results are being stored"
UNDER_WAY = "a scan like this one is already queued or running for this customer"
CHECKING = "this asset is already being checked"
NO_RUNNER = "no scan host is set up: copilot-easm needs EASM_RUNNER_URL and EASM_RUNNER_TOKEN in CoPilot's .env"
NOTHING_TO_SCAN = "there is nothing to scan: declare a domain, a name or a range first"
NOTHING_TO_CHECK = (
    "this can't be checked: it isn't in scope, it's excluded, or it belongs to a content delivery network or another platform"
)
#: Why a customer isn't scanned, for who asked for a scan.
BLOCKED = {
    "customer_off": "external scanning is switched off for this customer",
    "not_acknowledged": "nobody has confirmed that this customer approved external scanning",
    "deployment_off": "external scanning is switched off for every customer",
}

DISPATCH_LOST = "dispatch_lost"
RESULTS_LOST = "results_lost"
RESULTS_UNREADABLE = "results_unreadable"
RUNNER_UNREACHABLE = "runner_unreachable"
RUNNER_FAILED = "runner_failed"
REFUSED = "refused"
INGEST_FAILED = "ingest_failed"
PLAN_FAILED = "plan_failed"
OUT_OF_TIME = "out_of_time"
SWITCHED_OFF = "switched_off"
SCOPE_CHANGED = "scope_changed"
#: Why a job ended early, in words: the runner's reasons and CoPilot's own.
ERRORS = {
    **JOB_ERRORS,
    DISPATCH_LOST: "CoPilot stopped while it was handing this job to copilot-easm.",
    RESULTS_LOST: "copilot-easm doesn't hold this job any more: it was restarted, or its results waited too long.",
    RESULTS_UNREADABLE: "copilot-easm's results couldn't be read.",
    RUNNER_UNREACHABLE: "copilot-easm couldn't be reached for a day after this job should have ended.",
    RUNNER_FAILED: "copilot-easm's answer couldn't be read.",
    REFUSED: "copilot-easm refused this job. CoPilot's log names the field.",
    INGEST_FAILED: "CoPilot couldn't store the results. Its log names the kind of error.",
    PLAN_FAILED: "CoPilot couldn't work out what to scan. Its log names the kind of error.",
    OUT_OF_TIME: "There was too little time left to start it.",
    SWITCHED_OFF: "External scanning was switched off.",
    SCOPE_CHANGED: "What may be scanned changed: a seed was removed, or something was excluded or dismissed.",
}

_PRIORITY = {runs.RECHECK: 0, runs.MANUAL: 1, runs.SCHEDULE: 2}
#: Answers after which a job waits for the next try.
_TRY_AGAIN = ("busy", "full", "unreachable", "timeout")
#: Whether a stage has something to do depends on neither of these.
_ANY_RATE, _ANY_TIME = 1, timedelta(days=1)


class CannotStart(Exception):
    """Why a run doesn't start, in words for whoever asked for it."""


# --- one job --------------------------------------------------------------------------------------------


async def afresh(session: AsyncSession) -> None:
    """End the transaction and forget every row, so that what follows reads the database as it is now."""
    await session.commit()
    session.expunge_all()


async def read_job(session: AsyncSession, job_id: int, *where: Any) -> Optional[AttackSurfaceScan]:
    query = select(AttackSurfaceScan).where(AttackSurfaceScan.id == job_id, *where)
    return (await session.execute(query.execution_options(populate_existing=True))).scalar_one_or_none()


async def _change(session: AsyncSession, job_id: int, expected: Iterable[str], *where: Any, **values: Any) -> bool:
    """Change a job that is still in one of the ``expected`` statuses, in the caller's transaction."""
    changed = update(AttackSurfaceScan).where(AttackSurfaceScan.id == job_id, AttackSurfaceScan.status.in_(tuple(expected)), *where)
    return (await session.execute(changed.values(**values).execution_options(synchronize_session=False))).rowcount == 1


async def move(session: AsyncSession, job_id: int, expected: Iterable[str], *where: Any, **values: Any) -> bool:
    """``_change``, committed. Whether this call did it."""
    moved = await _change(session, job_id, expected, *where, **values)
    await session.commit()
    return moved


def _kept(request: Dict[str, Any]) -> Dict[str, Any]:
    """What stays of a request once its job has ended: of a long list, how many it held."""
    return {key: len(value) if isinstance(value, list) and len(value) > KEPT_ENTRIES else value for key, value in request.items()}


async def _first_job(
    session: AsyncSession,
    settings: AttackSurfaceSettings,
    stages: Iterable[str],
    now: datetime,
    plan: Optional[Dict[str, Any]] = None,
    **run: Any,
) -> Optional[AttackSurfaceScan]:
    """The job of the first of ``stages`` that has something to do, not stored yet, or None."""
    left = list(stages)
    while left:
        stage = left.pop(0)
        job = AttackSurfaceScan(
            kind=runs.KINDS[stage],
            request={"plan": {**(plan or {}), "stage": stage, "then": list(left)}},
            status=runs.QUEUED,
            status_changed_at=now,
            queued_at=now,
            **run,
        )
        if await Planner(session, settings, job, now, rate=_ANY_RATE, deadline=now + _ANY_TIME).plan() is not None:
            return job
    return None


async def _next_job(session: AsyncSession, job: AttackSurfaceScan, now: datetime) -> Optional[AttackSurfaceScan]:
    """What comes after ``job`` in its run."""
    plan = job.request["plan"]
    settings = await _settings_row(session, job.customer_code)
    if not plan["then"] or settings is None:
        return None
    run = {
        name: getattr(job, name)
        for name in ("customer_code", "run_id", "profile", "trigger_type", "requested_by_username", "recheck_asset_id")
    }
    kept = {"deadline": plan["deadline"]} if "deadline" in plan else {}
    return await _first_job(session, settings, plan["then"], now, kept, **run)


async def end(
    session: AsyncSession,
    job: AttackSurfaceScan,
    expected: Iterable[str],
    status: str,
    now: datetime,
    error_code: Optional[str] = None,
    **values: Any,
) -> bool:
    """End a job and queue what comes after it, in one transaction: the run's next job, or once the run is over,
    the news of what it found (``news.py``). Whether this call ended it."""
    ended = {"status": status, "error_code": error_code, "status_changed_at": now, "progress": None, "request": _kept(job.request)}
    if not await _change(session, job.id, expected, **ended, **values):
        await session.rollback()
        return False
    following = None
    if status != runs.CANCELLED:
        try:
            following = await _next_job(session, job, now)
        except DBAPIError:
            raise
        except Exception as e:  # noqa: BLE001 - the run ends here rather than this job never
            logger.error(f"Attack surface: planning what follows job {job.id} failed ({type(e).__name__})")
    told = []
    if following is not None:
        session.add(following)
    else:
        told = await news.queue(session, job)
    await session.commit()
    news.deliver(told)
    return True


# --- queueing a run -------------------------------------------------------------------------------------


async def recent_runs(session: AsyncSession, codes: List[str], now: datetime) -> Dict[str, List[Run]]:
    """These customers' runs of the last days, in the order they were queued."""
    columns = ("customer_code", "run_id", "kind", "profile", "trigger_type", "status", "error_code", "queued_at", "status_changed_at")
    query = select(
        *(getattr(AttackSurfaceScan, name) for name in columns),
        AttackSurfaceScan.request[("plan", "more")].label("more"),
    ).where(AttackSurfaceScan.customer_code.in_(codes), AttackSurfaceScan.queued_at >= now - RECENT)
    found: Dict[str, List[Any]] = {code: [] for code in codes}
    for row in (await session.execute(query.order_by(AttackSurfaceScan.id))).all():
        found[row.customer_code].append(row)
    return {code: runs.runs_of(rows) for code, rows in found.items()}


async def ever_scanned(session: AsyncSession, codes: List[str], now: datetime) -> Set[str]:
    """Those of these customers that had a run go through before the ones ``recent_runs`` lists."""
    before = select(AttackSurfaceScan.id).where(
        AttackSurfaceScan.customer_code == AttackSurfaceSettings.customer_code,
        AttackSurfaceScan.queued_at < now - RECENT,
        AttackSurfaceScan.kind.in_((runs.KINDS[runs.SCAN], runs.KINDS[runs.PROBE])),
        AttackSurfaceScan.trigger_type != runs.RECHECK,
        AttackSurfaceScan.status.in_(runs.WITH_RESULT),
    )
    query = select(AttackSurfaceSettings.customer_code).where(AttackSurfaceSettings.customer_code.in_(codes), before.exists())
    return set((await session.execute(query)).scalars()) if codes else set()


async def _locked_settings(session: AsyncSession, code: str) -> Optional[AttackSurfaceSettings]:
    """A customer's settings, locked, as the first thing a transaction reads: under REPEATABLE READ, what is read
    after the lock would otherwise be as old as the transaction. By its id, like every lock on this row: one that goes
    through the customer's code and one that goes by the id can wait for each other."""
    await afresh(session)
    own = select(AttackSurfaceSettings.id).where(AttackSurfaceSettings.customer_code == code)
    settings_id = (await session.execute(own)).scalar_one_or_none()
    await session.commit()
    if settings_id is None:
        return None
    locked = select(AttackSurfaceSettings).where(AttackSurfaceSettings.id == settings_id).with_for_update()
    return (await session.execute(locked)).scalar_one_or_none()


async def queue_run(
    session: AsyncSession,
    code: str,
    profile: str,
    trigger: str,
    now: datetime,
    *,
    run_id: str,
    user: Optional[User] = None,
    request: Optional[Request] = None,
    asset: Optional[AttackSurfaceAsset] = None,
) -> AttackSurfaceScan:
    """Queue the first job of a run, or say why not (``CannotStart``). One run of a profile at a time, and
    one re-check of an asset. ``asset``: what a re-check is of.

    Under the customer's settings row, so that two requests can't both queue one."""
    if not runner_configured():
        raise CannotStart(NO_RUNNER)
    settings = await _locked_settings(session, code)
    try:
        blocks = blocked_by(settings, await _switch_row(session))
        if blocks:
            raise CannotStart(BLOCKED[blocks[0]])
        if asset is None:
            recent, older = (await recent_runs(session, [code], now))[code], code in await ever_scanned(session, [code], now)
            if trigger == runs.MANUAL and not (older or runs.sampled(recent)):
                profile = runs.SAMPLE
            if trigger == runs.SCHEDULE and profile not in dict(runs.due(settings, recent, now, ever_scanned=older)):
                raise CannotStart(UNDER_WAY)
        same = (
            (AttackSurfaceScan.recheck_asset_id == asset.id,)
            if asset is not None
            else (AttackSurfaceScan.profile == profile, AttackSurfaceScan.trigger_type != runs.RECHECK)
        )
        active = select(AttackSurfaceScan.id).where(
            AttackSurfaceScan.customer_code == code,
            AttackSurfaceScan.status.in_(runs.ACTIVE),
            *same,
        )
        if (await session.execute(active.limit(1))).first() is not None:
            raise CannotStart(UNDER_WAY if asset is None else CHECKING)
        job = await _first_job(
            session,
            settings,
            _stages(profile, asset),
            now,
            customer_code=code,
            run_id=run_id,
            profile=profile,
            trigger_type=trigger,
            requested_by_username=user.username if user else None,
            recheck_asset_id=asset.id if asset else None,
        )
        if job is None:
            raise CannotStart(NOTHING_TO_SCAN if asset is None else NOTHING_TO_CHECK)
    except CannotStart:
        await session.rollback()
        raise
    session.add(job)
    await session.flush()
    if user is not None:
        await add_audit_events(session, [_started(job, user, request, asset)])
    await session.commit()
    return job


def _stages(profile: str, asset: Optional[AttackSurfaceAsset]) -> Tuple[str, ...]:
    if asset is None:
        return runs.stages(profile)
    return (runs.DISCOVER, runs.SCAN if asset.kind == IP else runs.PROBE)


def _started(job: AttackSurfaceScan, user: User, request: Optional[Request], asset: Optional[AttackSurfaceAsset]) -> Dict[str, Any]:
    if asset is not None:
        about = (job.customer_code, "attack_surface_asset", asset.id)
        return audit_event(AuditAction.ATTACK_SURFACE_ASSET_RECHECK, user, request, *about, new={"value": asset.value, "scan_id": job.id})
    about = (job.customer_code, "attack_surface_scan", job.id)
    return audit_event(AuditAction.ATTACK_SURFACE_SCAN_START, user, request, *about, new={"profile": job.profile, "run_id": job.run_id})


# --- handing over ---------------------------------------------------------------------------------------


def _deadline(job: AttackSurfaceScan, settings: AttackSurfaceSettings, now: datetime) -> datetime:
    """When the job's run has to be over. Raises ``OutOfTime`` when that has passed, or it never began."""
    noted = job.request["plan"].get("deadline")
    if noted:
        return datetime.fromisoformat(noted)
    if job.trigger_type == runs.SCHEDULE:
        for kind in runs.window_kinds(settings, job.profile):
            window = open_window(settings.windows, kind, now)
            if window and window.start <= job.queued_at:
                return window.end
        raise OutOfTime
    if now - job.queued_at > WAIT:
        raise OutOfTime
    hours = settings.windows[runs.window_kind(job.profile)]["hours"]
    return now + (RECHECK_TIME if job.trigger_type == runs.RECHECK else timedelta(hours=hours))


def overdue(job: AttackSurfaceScan, settings: AttackSurfaceSettings, now: datetime) -> bool:
    """Whether there is no time left to start a queued job."""
    try:
        return _deadline(job, settings, now) - now < timedelta(seconds=MIN_SECONDS)
    except OutOfTime:
        return True


async def dispatch(session: AsyncSession, runner: RunnerClient, health: RunnerHealth, job_id: int, now: datetime) -> str:
    """Hand a queued job to copilot-easm: ``started``, ``ended`` (nothing left to do, or no time), ``failed``,
    ``waiting`` (it couldn't take it now) or ``skipped`` (another backend has it, or it is being stopped)."""
    if not await move(session, job_id, (runs.QUEUED,), AttackSurfaceScan.error_code.is_(None), status=runs.STARTING, status_changed_at=now):
        return "skipped"
    session.expunge_all()
    job = await read_job(session, job_id)
    settings = await _settings_row(session, job.customer_code) if job else None
    switch = await _switch_row(session)
    session.expunge_all()
    if settings is None:
        return "skipped"  # the customer was deleted, and its jobs with it

    async def give_up(status: str, code: str) -> str:
        await end(session, job, (runs.STARTING,), status, now, code)
        return "ended" if status == runs.CANCELLED else "failed"

    if blocked_by(settings, switch):
        return await give_up(runs.CANCELLED, SWITCHED_OFF)
    try:
        deadline = _deadline(job, settings, now)
        planned = await Planner(session, settings, job, now, rate=health.process_rate or DEFAULT_RATE, deadline=deadline).plan()
    except OutOfTime:
        return await give_up(runs.CANCELLED, OUT_OF_TIME)
    except DBAPIError:
        raise
    except Exception as e:  # noqa: BLE001 - a job that can't be planned fails, and doesn't loop
        logger.error(f"Attack surface: planning job {job_id} failed ({type(e).__name__})")
        return await give_up(runs.FAILED, PLAN_FAILED)
    if planned is None:
        return await give_up(runs.CANCELLED, SCOPE_CHANGED)
    waiting, plan = {"plan": job.request["plan"]}, {**job.request["plan"], **planned.notes}
    if job.trigger_type != runs.SCHEDULE:
        plan["deadline"] = deadline.isoformat()
    job.request = {"plan": plan, **planned.body}
    versions = {"runner_version": health.runner_version, "nmap_version": health.nmap_version if job.kind == runs.KINDS[runs.SCAN] else None}
    if not await move(session, job_id, (runs.STARTING,), request=job.request, **versions):
        return "skipped"
    try:
        sent = await runner.start_job(planned.body)
    except RunnerError as e:
        if e.reason in _TRY_AGAIN:
            await move(session, job_id, (runs.STARTING,), status=runs.QUEUED, status_changed_at=now, request=waiting)
            return "waiting"
        logger.error(f"Attack surface: copilot-easm refused job {job_id}: {e.reason} {e.code or ''} {e.fields[:10]}")
        return await give_up(runs.FAILED, REFUSED if e.reason == "refused" else RUNNER_FAILED)
    began = {"runner_job_id": sent.job_id, "started_at": sent.started_at or sent.created_at or now, "status_changed_at": now}
    if not await move(session, job_id, (runs.STARTING,), status=runs.RUNNING, **began):
        await drop(runner, sent.job_id)
        return "skipped"
    return "started"


async def dispatch_queued(session: AsyncSession, runner: RunnerClient, now: datetime) -> int:
    """Hand over as many queued jobs as copilot-easm has room for. How many it took."""
    await afresh(session)
    columns = ("id", "run_id", "trigger_type", "profile", "status")
    query = select(
        *(getattr(AttackSurfaceScan, name) for name in columns),
        AttackSurfaceScan.request[("plan", "then")].label("then"),
    ).where(AttackSurfaceScan.status.in_(runs.ACTIVE), AttackSurfaceScan.error_code.is_(None))
    active = (await session.execute(query)).all()
    queued = [job for job in active if job.status == runs.QUEUED]
    if not queued:
        return 0
    first = select(AttackSurfaceScan.run_id, func.min(AttackSurfaceScan.id)).where(
        AttackSurfaceScan.run_id.in_({job.run_id for job in queued}),
    )
    began = {run_id: job_id for run_id, job_id in (await session.execute(first.group_by(AttackSurfaceScan.run_id))).all()}
    await session.commit()
    try:
        health = await runner.health()
    except RunnerError as e:
        logger.warning(f"Attack surface: {len(queued)} job(s) wait, and copilot-easm can't take them: {e.message}")
        return 0
    if not health.schema_supported:
        logger.error("Attack surface: copilot-easm writes results in a version this CoPilot can't read, so no scan starts")
        return 0

    def weekly(job: Any) -> bool:
        return runs.window_kind(job.profile) == WEEKLY

    most = health.max_concurrent or 1
    room = most - health.running - sum(job.status == runs.INGESTING and bool(job.then) for job in active)
    weekly_room = max(most - 1, 1) - sum(weekly(job) for job in active if job.status in (runs.STARTING, runs.RUNNING))
    started = 0
    for job in sorted(queued, key=lambda job: (_PRIORITY[job.trigger_type], began[job.run_id], job.id)):
        if room <= 0:
            break
        if weekly(job) and weekly_room <= 0:
            continue
        outcome = await dispatch(session, runner, health, job.id, now)
        if outcome == "waiting":
            break
        if outcome == "started":
            started, room, weekly_room = started + 1, room - 1, weekly_room - weekly(job)
    return started


# --- following ------------------------------------------------------------------------------------------


async def drop(runner: RunnerClient, runner_job_id: str) -> bool:
    """Stop a job at the runner if it runs, and delete what it left. Best effort."""
    try:
        await runner.delete_job(runner_job_id)
        return True
    except RunnerError as e:
        logger.warning(f"Attack surface: copilot-easm's job {runner_job_id} couldn't be deleted: {e.reason}")
        return False


def _lost(job: AttackSurfaceScan, now: datetime) -> bool:
    """Whether a runner that can't be asked about this job isn't waited for any more."""
    return now - job.status_changed_at > timedelta(seconds=job.request["options"]["timeout_seconds"]) + SILENCE


async def poll(session: AsyncSession, runner: RunnerClient, job_id: int, now: datetime) -> str:
    """Follow a running job: ``running``, ``ingesting``, ``failed`` or ``skipped``."""
    await afresh(session)
    job = await read_job(session, job_id, AttackSurfaceScan.status == runs.RUNNING, AttackSurfaceScan.error_code.is_(None))
    await session.commit()
    if job is None:
        return "skipped"

    async def failed(code: str, **times: Any) -> str:
        return "failed" if await end(session, job, (runs.RUNNING,), runs.FAILED, now, code, **times) else "skipped"

    try:
        seen = await runner.job(job.runner_job_id)
    except RunnerError as e:
        if e.reason == "not_found":
            return await failed(RESULTS_LOST)
        return await failed(RUNNER_UNREACHABLE) if _lost(job, now) else "running"
    if not seen.finished:
        if seen.progress != (job.progress or {}):
            await move(session, job_id, (runs.RUNNING,), progress=seen.progress)
        return "running"
    if not seen.has_result:
        code = seen.error_code if seen.status == "failed" and seen.error_code in JOB_ERRORS else RESULTS_LOST
        outcome = await failed(code, finished_at=seen.finished_at)
        await drop(runner, job.runner_job_id)
        return outcome
    if not await move(session, job_id, (runs.RUNNING,), status=runs.INGESTING, status_changed_at=now, progress=None):
        return "skipped"
    spawn(ingest_job(job_id))
    return "ingesting"


_beside: Set[asyncio.Task] = set()


def spawn(work: Coroutine[Any, Any, Any]) -> None:
    """Run it beside what called it. (The unit tests replace this.)"""
    task = asyncio.create_task(work)
    _beside.add(task)  # or it could be collected while it runs
    task.add_done_callback(_beside.discard)


async def _alive(session: AsyncSession, job_id: int) -> bool:
    return await move(session, job_id, (runs.INGESTING,), status_changed_at=naive_now())


async def ingest_job(job_id: int) -> None:
    """Store a finished job's result, end the job and hand over the next. Never raises."""
    try:
        async with new_session() as session, RunnerClient.from_env() as runner:
            await _ingest(session, runner, job_id)
            await dispatch_queued(session, runner, naive_now())
    except Exception as e:  # noqa: BLE001 - the scheduler takes it up again (``scheduler.recover``)
        # The class only: a database error's text holds the statement's values, which a scanned host wrote.
        logger.error(f"Attack surface: storing the results of job {job_id} stopped ({type(e).__name__})")


async def _ingest(session: AsyncSession, runner: RunnerClient, job_id: int) -> None:
    job = await read_job(session, job_id, AttackSurfaceScan.status == runs.INGESTING)
    await afresh(session)
    if job is None:
        return
    kept: Dict[str, Any] = {}
    try:
        async with runner.result(job.runner_job_id) as result:
            stored = await store_result(session, job, result, partial(_alive, session, job_id))
        status, code = result.status, stored.pop("error_code")
        kept = {**stored, **await results.keep(runner, job)}
    except Abandoned:
        await session.rollback()
        return
    except RunnerError as e:
        await session.rollback()
        if e.reason in ("unreachable", "timeout"):
            # It still holds the results: the next minute tries again.
            await move(session, job_id, (runs.INGESTING,), status=runs.RUNNING, status_changed_at=naive_now())
            return
        status, code = runs.FAILED, RESULTS_LOST if e.reason == "not_found" else RESULTS_UNREADABLE
        kept = await results.keep(runner, job) if code == RESULTS_UNREADABLE else {}
    except Exception as e:  # noqa: BLE001 - a result that can't be stored fails its job, and doesn't loop
        await session.rollback()
        if isinstance(e, DBAPIError) and (e.connection_invalidated or is_lock_conflict(e)):
            raise  # that passes: the job stays as it is, and is taken up again
        logger.error(f"Attack surface: job {job_id}'s results couldn't be stored ({type(e).__name__})")
        status, code = runs.FAILED, INGEST_FAILED
        kept = await results.keep(runner, job)
    session.expunge_all()
    if await end(session, job, (runs.INGESTING,), status, naive_now(), code, **kept):
        await drop(runner, job.runner_job_id)
        return
    gone = await read_job(session, job_id) is None
    await afresh(session)
    if gone and "result_object_key" in kept:
        # Its customer was deleted while its raw result was being copied.
        await results.delete([(kept["result_bucket"], kept["result_object_key"])])


# --- stopping -------------------------------------------------------------------------------------------


async def stop(session: AsyncSession, runner: RunnerClient, job: AttackSurfaceScan, code: str, now: datetime) -> bool:
    """Stop a job, for one of CoPilot's reasons or a person's. False while copilot-easm hasn't confirmed."""
    if job.status == runs.QUEUED:
        return await end(session, job, (runs.QUEUED,), runs.CANCELLED, now, code)
    # Noted before the runner is asked: should it not answer, the next minute asks again.
    await move(session, job.id, (runs.STARTING, runs.RUNNING), AttackSurfaceScan.error_code.is_(None), error_code=code)
    if job.status != runs.RUNNING or not (await drop(runner, job.runner_job_id) or _lost(job, now)):
        return False
    return await end(session, job, (runs.RUNNING,), runs.CANCELLED, now, code)


async def cancel(session: AsyncSession, code: str, job_id: int, user: User, request: Optional[Request] = None) -> AttackSurfaceScan:
    """Stop a scan for a person. It may still be ``running`` when this returns, with its ``error_code`` set."""
    now, own = naive_now(), AttackSurfaceScan.customer_code == code
    job = await read_job(session, job_id, own)
    if job is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    if job.status in runs.FINAL or job.status == runs.INGESTING:
        raise HTTPException(status_code=409, detail=STORING if job.status == runs.INGESTING else ENDED)
    if job.error_code is None:
        waiting = (runs.QUEUED, runs.STARTING, runs.RUNNING)
        if not await _change(session, job_id, waiting, AttackSurfaceScan.error_code.is_(None), error_code=runs.BY_A_PERSON):
            await session.rollback()
            raise HTTPException(status_code=409, detail=ENDED)
        about = (user, request, code, "attack_surface_scan", job_id)
        await add_audit_events(session, [audit_event(AuditAction.ATTACK_SURFACE_SCAN_CANCEL, *about, old={"status": job.status})])
    await afresh(session)
    # Read again: it may have been handed over meanwhile.
    job = await read_job(session, job_id, own)
    await afresh(session)
    if job is not None and job.status in (runs.QUEUED, runs.RUNNING):
        async with RunnerClient.from_env() as runner:
            await stop(session, runner, job, job.error_code, now)
    return await read_job(session, job_id, own)
