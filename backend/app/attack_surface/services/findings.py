"""Keeping the stored findings in step with what the exposure rules say (#1468).

One row per rule, asset and port (``dedupe_key``), for ever: a finding that comes back is the same row,
opened again, with the date it was first seen. Every opening and every end is an event. A rule that
can't tell this time changes nothing.

Everything here runs in the caller's transaction.
"""

from datetime import datetime
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Mapping
from typing import NamedTuple
from typing import Optional

from sqlalchemy import insert
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.services import exposure

#: Rows changed by one statement.
BATCH = 500


class Seen(NamedTuple):
    """When a scan saw something, and when CoPilot stores it."""

    observed: datetime
    now: datetime


def dedupe_key(rule: str, asset_id: int, transport: str, port: int) -> str:
    return f"{rule}:{asset_id}:{transport}/{port}"


def _event(finding: AttackSurfaceFinding, kind: str, seen: Seen, scan_id: Optional[int], **more: Any) -> AttackSurfaceEvent:
    return AttackSurfaceEvent(
        customer_code=finding.customer_code,
        asset_id=finding.asset_id,
        service_id=finding.service_id,
        scan_id=scan_id,
        kind=kind,
        detail={"rule": finding.rule, "severity": finding.severity, **more},
        observed_at=seen.observed,
        recorded_at=seen.now,
    )


async def review_service(
    session: AsyncSession,
    service: AttackSurfaceService,
    stored: Mapping[str, AttackSurfaceFinding],
    scripts: Mapping[str, Dict[str, Any]],
    seen: Seen,
    *,
    scan_id: int,
    identified: bool,
    baseline: bool,
) -> None:
    """Bring an open service's findings in line with the rules. ``stored``: the service's findings by
    rule. ``identified``: this scan recognised the service, so what the rules say is newer than what is
    stored; a port that is only known to be open keeps the findings it has."""
    observed = seen.observed
    for rule, outcome in exposure.review(service, scripts, seen.now, identified):
        finding = stored.get(rule)
        if isinstance(outcome, exposure.Found):
            if finding is None:
                finding = AttackSurfaceFinding(
                    customer_code=service.customer_code,
                    asset_id=service.asset_id,
                    service_id=service.id,
                    rule=rule,
                    dedupe_key=dedupe_key(rule, service.asset_id, service.transport, service.port),
                    severity=outcome.severity,
                    evidence=outcome.evidence,
                    first_seen_at=observed,
                    opened_at=observed,
                    last_seen_at=observed,
                )
                opened = _event(finding, "finding_opened", seen, scan_id)
                opened.baseline = baseline
                session.add_all([finding, opened])
                continue
            if finding.status != "open":
                finding.status, finding.opened_at, finding.resolved_at = "open", observed, None
                finding.severity, finding.evidence = outcome.severity, outcome.evidence
                session.add(_event(finding, "finding_opened", seen, scan_id, returned=True))
            elif identified:
                finding.severity, finding.evidence = outcome.severity, outcome.evidence
            finding.last_seen_at = observed
        elif outcome == exposure.CLEAR and finding is not None and finding.status == "open":
            finding.status, finding.resolved_at = "resolved", observed
            session.add(_event(finding, "finding_resolved", seen, scan_id))


async def resolve_findings(
    session: AsyncSession,
    now: datetime,
    *where: Any,
    observed: Optional[datetime] = None,
    scan_id: Optional[int] = None,
    actor: Optional[str] = None,
) -> int:
    """End the open findings ``where`` names: what they are about is gone, or isn't the customer's.
    ``observed``: when a scan saw that, if one did."""
    wanted = (
        AttackSurfaceFinding.id,
        AttackSurfaceFinding.customer_code,
        AttackSurfaceFinding.asset_id,
        AttackSurfaceFinding.service_id,
        AttackSurfaceFinding.rule,
        AttackSurfaceFinding.severity,
    )
    found = (await session.execute(select(*wanted).where(AttackSurfaceFinding.status == "open", *where))).all()
    for batch in batches(found):
        ids = [finding.id for finding in batch]
        await session.execute(
            update(AttackSurfaceFinding).where(AttackSurfaceFinding.id.in_(ids)).values(status="resolved", resolved_at=observed or now),
        )
        await add_events(
            session,
            [
                {
                    "customer_code": finding.customer_code,
                    "asset_id": finding.asset_id,
                    "service_id": finding.service_id,
                    "scan_id": scan_id,
                    "kind": "finding_resolved",
                    "baseline": False,
                    "detail": {"rule": finding.rule, "severity": finding.severity},
                    "actor_username": actor,
                    "observed_at": observed or now,
                    "recorded_at": now,
                }
                for finding in batch
            ],
        )
    return len(found)


def batches(rows: Iterable[Any], size: int = BATCH) -> List[List[Any]]:
    rows = list(rows)
    return [rows[at : at + size] for at in range(0, len(rows), size)]


async def add_events(session: AsyncSession, events: List[Dict[str, Any]]) -> None:
    """Many events in one statement. The ORM would send one each: MySQL can't return the ids of several."""
    if events:
        await session.execute(insert(AttackSurfaceEvent.__table__), events)
