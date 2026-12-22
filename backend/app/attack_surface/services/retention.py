"""Deleting what is old (#1468), once an hour.

- Raw results go after 30 days. The tables hold what was read from them.
- Scans, events, resolved findings, ports that are gone and assets that are gone go 400 days after they
  ended, happened, were resolved or went, and so do candidates no scan has come across for as long.
- **An asset someone dismissed stays**: it's what keeps CoPilot from scanning it.

A batch is one transaction, and an hour's work is cut off after a while: the next hour goes on with it.
Assets take their ports, findings and events along (ON DELETE CASCADE).
"""

from datetime import datetime
from datetime import timedelta
from time import monotonic
from typing import Any
from typing import List
from typing import Optional
from typing import Tuple

from sqlalchemy import delete
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.models.attack_surface import AttackSurfaceSettings
from app.attack_surface.services import results
from app.attack_surface.services.scope import CANDIDATE
from app.attack_surface.services.scope import IN_SCOPE
from app.attack_surface.utils import runs

INTERVAL = timedelta(hours=1)
RAW_RESULTS = timedelta(days=30)
KEPT = timedelta(days=400)
BATCH = 500
#: The longest one hour's work takes, in seconds.
SECONDS = 30

_last: Optional[datetime] = None


async def apply_hourly(session: AsyncSession, now: datetime) -> int:
    """``apply``, unless this process did within the hour."""
    global _last
    if _last is not None and now - _last < INTERVAL:
        return 0
    _last = now
    return await apply(session, now)


async def apply(session: AsyncSession, now: datetime) -> int:
    """Delete what is old. How many rows, and raw results."""
    until, before = monotonic() + SECONDS, now - KEPT
    codes = list((await session.execute(select(AttackSurfaceSettings.customer_code))).scalars())
    await session.commit()
    deleted = 0
    for code in codes:
        deleted += await _raw_results(session, code, now - RAW_RESULTS, until)
        for model, where in _old(before):
            deleted += await _delete(session, until, model, model.customer_code == code, *where)
    return deleted


def _old(before: datetime) -> List[Tuple[Any, Tuple[Any, ...]]]:
    """What goes, in an order that leaves little to the cascades."""
    event, finding, service, asset, scan = (
        AttackSurfaceEvent,
        AttackSurfaceFinding,
        AttackSurfaceService,
        AttackSurfaceAsset,
        AttackSurfaceScan,
    )
    return [
        (event, (event.recorded_at < before,)),
        (finding, (finding.status == "resolved", finding.resolved_at < before)),
        (service, (service.state == "gone", service.gone_at < before)),
        (asset, (asset.scope.in_((IN_SCOPE, CANDIDATE)), asset.gone_at < before)),
        (asset, (asset.scope == CANDIDATE, asset.last_seen_at < before)),
        # One whose raw result couldn't be deleted yet is what knows where it is.
        (scan, (scan.queued_at < before, scan.status.in_(runs.FINAL), scan.result_object_key.is_(None))),
    ]


async def _delete(session: AsyncSession, until: float, model: Any, *where: Any) -> int:
    deleted = 0
    while monotonic() < until:
        # Without an order, which would have MySQL walk the whole table by its key.
        ids = list((await session.execute(select(model.id).where(*where).limit(BATCH))).scalars())
        if ids:
            # The conditions again: an asset may have come back meanwhile.
            await session.execute(delete(model).where(model.id.in_(ids), *where).execution_options(synchronize_session=False))
        await session.commit()
        deleted += len(ids)
        if len(ids) < BATCH:
            break
    return deleted


async def _raw_results(session: AsyncSession, code: str, before: datetime, until: float) -> int:
    scan, deleted = AttackSurfaceScan, 0
    query = select(scan.result_bucket, scan.result_object_key).where(
        scan.customer_code == code,
        scan.queued_at < before,
        scan.result_object_key.is_not(None),
    )
    while monotonic() < until:
        objects = [tuple(row) for row in (await session.execute(query.limit(BATCH))).all()]
        await session.commit()
        gone = await results.delete(objects) if objects else []
        if gone:
            nowhere = {name: None for name in ("result_bucket", "result_object_key", "result_file_size", "result_file_hash")}
            forget = update(scan).where(scan.customer_code == code, scan.result_object_key.in_(gone)).values(**nowhere)
            await session.execute(forget.execution_options(synchronize_session=False))
            await session.commit()
        deleted += len(gone)
        if len(gone) < BATCH:
            break  # the last ones, or some that couldn't be deleted now
    return deleted
