"""What is never scanned for a customer, and why (#1468).

A ``range`` excludes its addresses. A ``name`` excludes itself and every name under it. Exclusions win
over seeds. One past its expiry no longer applies and stays listed as expired, so whoever looks can see
that it is being scanned again. An exclusion isn't edited: remove it and add another, which keeps the
audit log a plain list of what was excluded when, and by whom.
"""

from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from fastapi import HTTPException
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceExclusion
from app.attack_surface.schema.attack_surface import ExclusionCreate
from app.attack_surface.schema.attack_surface import ExclusionOut
from app.attack_surface.services.common import audit_event
from app.attack_surface.services.common import flush_or_conflict
from app.attack_surface.services.common import lock_one
from app.attack_surface.services.common import naive_now
from app.audit.models.audit import AuditAction
from app.audit.services.audit import add_audit_events
from app.auth.models.users import User
from app.time_utils import as_utc
from app.time_utils import now_utc
from app.time_utils import to_naive_utc

MAX_EXCLUSIONS = 500

DUPLICATE = "this is already excluded: remove that exclusion to change its reason or expiry"
EXPIRED = "an exclusion of this has expired and no longer applies: remove it first, then add this one"
CHANGED = "this customer's exclusions changed meanwhile: look at the list and try again"
TOO_MANY = f"this customer has {MAX_EXCLUSIONS} exclusions, the most it can have: remove some first"


def _expired(row: AttackSurfaceExclusion) -> bool:
    expires_at = as_utc(row.expires_at)
    return expires_at is not None and expires_at <= now_utc()


def _out(row: AttackSurfaceExclusion) -> ExclusionOut:
    return ExclusionOut(
        **row.model_dump(include={"id", "kind", "target", "reason", "created_by_username"}),
        expires_at=as_utc(row.expires_at),
        expired=_expired(row),
        created_at=as_utc(row.created_at),
    )


def _audited(row: AttackSurfaceExclusion) -> Dict[str, Any]:
    expires_at = as_utc(row.expires_at)
    return {"kind": row.kind, "target": row.target, "reason": row.reason, "expires_at": expires_at.isoformat() if expires_at else None}


async def _rows(session: AsyncSession, code: str) -> List[AttackSurfaceExclusion]:
    query = select(AttackSurfaceExclusion).where(AttackSurfaceExclusion.customer_code == code)
    return list((await session.execute(query.order_by(AttackSurfaceExclusion.kind, AttackSurfaceExclusion.target))).scalars().all())


async def list_exclusions(session: AsyncSession, code: str) -> List[ExclusionOut]:
    return [_out(row) for row in await _rows(session, code)]


async def create_exclusion(
    session: AsyncSession,
    code: str,
    body: ExclusionCreate,
    user: User,
    request: Optional[Request] = None,
) -> ExclusionOut:
    existing = {(row.kind, row.target): row for row in await _rows(session, code)}
    same = existing.get((body.kind, body.target))
    if same is not None:
        raise HTTPException(status_code=409, detail=EXPIRED if _expired(same) else DUPLICATE)
    if len(existing) >= MAX_EXCLUSIONS:
        raise HTTPException(status_code=409, detail=TOO_MANY)
    row = AttackSurfaceExclusion(
        customer_code=code,
        kind=body.kind,
        target=body.target,
        reason=body.reason,
        expires_at=to_naive_utc(body.expires_at),
        created_by_username=user.username,
        created_at=naive_now(),
    )
    session.add(row)
    await flush_or_conflict(session, CHANGED)
    about = (user, request, code, "attack_surface_exclusion", row.id)
    await add_audit_events(session, [audit_event(AuditAction.ATTACK_SURFACE_EXCLUSION_CREATE, *about, new=_audited(row))])
    await session.commit()
    return _out(row)


async def delete_exclusion(session: AsyncSession, code: str, exclusion_id: int, user: User, request: Optional[Request] = None) -> None:
    """By id and customer: another customer's is the same 404 as one that doesn't exist, or that another
    request has just removed."""
    own = (AttackSurfaceExclusion.id == exclusion_id, AttackSurfaceExclusion.customer_code == code)
    row = await lock_one(session, AttackSurfaceExclusion, *own)
    if row is None:
        raise HTTPException(status_code=404, detail="Exclusion not found")
    await session.delete(row)
    about = (user, request, code, "attack_surface_exclusion", exclusion_id)
    await add_audit_events(session, [audit_event(AuditAction.ATTACK_SURFACE_EXCLUSION_DELETE, *about, old=_audited(row))])
    await session.commit()
