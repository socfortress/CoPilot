"""Telling the SOC what a run found new (#1468): once the run is over, at most one notification of its new
services and one of its new exposures, through the outbox, to internal routes only.

**News is what the journal doesn't mark as a first look's find** (``baseline``): a port that answers and didn't
the last time somebody looked, one that came back included, and a finding that opened. A customer's first scans
send nothing, and neither does the first look at a range added later.

**When the run is over**, not when each of its jobs is. ``scans.end`` queues them in the transaction that ends
the last job, so each thing is told once, whichever backend ends it. A run that was cancelled or failed half-way
still tells what its earlier jobs stored. What was dismissed, closed or resolved meanwhile isn't told.

**Nothing a scanned host wrote about itself goes out.** Its products, versions, page titles and certificates are
for CoPilot's own pages, which show them as untrusted text. An asset is an address or a plain name, a service's
name is one of Nmap's own words, and an exposure's title and advice are CoPilot's.
"""

import re
from typing import Any
from typing import Dict
from typing import List
from typing import NamedTuple
from typing import Optional

from loguru import logger
from sqlalchemy import Select
from sqlalchemy import and_
from sqlalchemy import case
from sqlalchemy import distinct
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.services.changes import OPEN
from app.attack_surface.services.changes import said_at
from app.attack_surface.services.exposure import RULES
from app.attack_surface.services.exposure import SEVERITIES
from app.attack_surface.services.exposure import UNRECOGNISED
from app.attack_surface.services.scope import IN_SCOPE
from app.db.lock_wait import is_lock_conflict
from app.notifications.schema.events import NotificationEvent
from app.notifications.services import outbox
from app.notifications.services.emit import emit
from app.notifications.services.event_builders import MAX_LISTED_NEWS
from app.notifications.services.event_builders import attack_surface_exposures_event
from app.notifications.services.event_builders import attack_surface_services_event

#: What a service's name looks like, Nmap's or a web probe's.
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./+-]{0,63}")
_MOST_SEVERE = case({severity: rank for rank, severity in enumerate(SEVERITIES)}, value=AttackSurfaceFinding.severity)
_PLACE = (
    AttackSurfaceAsset.value.label("asset"),
    AttackSurfaceAsset.kind.label("asset_kind"),
    AttackSurfaceAsset.id.label("asset_id"),
    AttackSurfaceService.id.label("service_id"),
    AttackSurfaceService.port,
    AttackSurfaceService.transport,
)
_IN_ORDER = (AttackSurfaceAsset.id, AttackSurfaceService.port, AttackSurfaceService.transport)


class News(NamedTuple):
    event: NotificationEvent
    #: Whether the outbox took it. If not, it is sent once the run's end is committed.
    queued: bool


async def queue(session: AsyncSession, job: AttackSurfaceScan) -> List[News]:
    """What the run that ends with ``job`` found new, as notifications in the caller's transaction. ``deliver``
    them once it is committed. A run ends whether or not its news can be read; what has lost the transaction is
    raised."""
    told = []
    for read in (_new_services, _new_exposures):
        try:
            event = await read(session, job)
        except Exception as e:  # noqa: BLE001 - see above
            if isinstance(e, DBAPIError) and (e.connection_invalidated or is_lock_conflict(e)):
                raise
            # The class only: a database error's text can hold what a scanned host wrote.
            logger.error(f"Attack surface: what run {job.run_id} found new couldn't be told ({type(e).__name__})")
            continue
        if event is not None:
            told.append(News(event, await outbox.enqueue(event, session)))
    return told


def deliver(told: List[News]) -> None:
    for event, queued in told:
        (outbox.kick if queued else emit)(event)


def _found(job: AttackSurfaceScan, kind: str) -> Select:
    """The run's news of this kind, about what is still there. The caller adds the columns."""
    scan, event, asset, service = AttackSurfaceScan, AttackSurfaceEvent, AttackSurfaceAsset, AttackSurfaceService
    joined = select().select_from(event).join(scan, scan.id == event.scan_id)
    joined = joined.join(asset, asset.id == event.asset_id).join(service, service.id == event.service_id)
    return joined.where(
        scan.run_id == job.run_id,
        event.customer_code == job.customer_code,
        event.kind == kind,
        event.baseline.is_(False),
        asset.scope == IN_SCOPE,
        service.state == OPEN,
    )


async def _new_services(session: AsyncSession, job: AttackSurfaceScan) -> Optional[NotificationEvent]:
    event, service, found = AttackSurfaceEvent, AttackSurfaceService, _found(job, "service_found")
    counted = found.add_columns(func.count(), func.count(distinct(service.asset_id)))
    count, asset_count = (await session.execute(counted)).one()
    if not count:
        return None
    columns = (*_PLACE, service.name, service.method, event.detail, event.observed_at)
    rows = (await session.execute(found.add_columns(*columns).order_by(*_IN_ORDER).limit(MAX_LISTED_NEWS))).all()
    listed = [{**_place(row), "name": _name(row), **_when(row)} for row in rows]
    return attack_surface_services_event(_scan(job), listed, count=count, asset_count=asset_count)


async def _new_exposures(session: AsyncSession, job: AttackSurfaceScan) -> Optional[NotificationEvent]:
    event, finding = AttackSurfaceEvent, AttackSurfaceFinding
    its = and_(finding.service_id == event.service_id, finding.rule == event.detail["rule"].as_string())
    found = _found(job, "finding_opened").join(finding, its).where(finding.status == "open")
    counted = found.add_columns(finding.severity, func.count()).group_by(finding.severity)
    severities = {severity.capitalize(): count for severity, count in (await session.execute(counted)).all()}
    if not severities:
        return None
    asset_count = (await session.execute(found.add_columns(func.count(distinct(finding.asset_id))))).scalar_one()
    columns = (*_PLACE, finding.rule, finding.severity, finding.evidence, event.detail, event.observed_at)
    page = found.add_columns(*columns).order_by(_MOST_SEVERE, finding.rule, *_IN_ORDER).limit(MAX_LISTED_NEWS)
    listed = [
        {
            **_place(row),
            "rule": row.rule,
            "title": RULES[row.rule].title,
            "severity": row.severity.capitalize(),
            "remediation": RULES[row.rule].remediation,
            "identified": (row.evidence or {}).get("identified", True),
            **_when(row),
        }
        for row in (await session.execute(page)).all()
    ]
    return attack_surface_exposures_event(_scan(job), listed, severities=severities, asset_count=asset_count)


def _scan(job: AttackSurfaceScan) -> Dict[str, Any]:
    return {
        "customer_code": job.customer_code,
        "run_id": job.run_id,
        "scan_id": job.id,
        "profile": job.profile,
        "started": job.trigger_type,
        "started_by": job.requested_by_username,
    }


def _place(row: Any) -> Dict[str, Any]:
    return {column.key: getattr(row, column.key) for column in _PLACE}


def _when(row: Any) -> Dict[str, Any]:
    return {"returned": bool((row.detail or {}).get("returned")), "seen_at": said_at(row.observed_at)}


def _name(row: Any) -> Optional[str]:
    """What answers, unless only the port's number says so."""
    told = row.method != "table" and row.name not in UNRECOGNISED
    return row.name if told and _WORD.fullmatch(row.name) else None
