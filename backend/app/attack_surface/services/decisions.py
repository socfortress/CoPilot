"""What people decide about an asset (#1468): its triage, its criticality, dismissing it and taking that back.

**One transaction each**, under the asset's lock and for the version its caller read, so that nobody undoes
another's decision unseen. The entry in the change journal and the audit row go with it. Saving what is
already there writes nothing.

**A dismissed asset is never sent anything again**, and neither a scan nor a seed brings it back
(``scope.py``). Restoring one asks the seeds whose it is.
"""

from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any
from typing import AsyncIterator
from typing import Dict
from typing import Optional
from uuid import uuid4

from fastapi import HTTPException
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.schema.inventory import CriticalityUpdate
from app.attack_surface.schema.inventory import Decision
from app.attack_surface.schema.inventory import Dismissal
from app.attack_surface.schema.inventory import TriageUpdate
from app.attack_surface.services.common import audit_event
from app.attack_surface.services.common import naive_now
from app.attack_surface.services.findings import add_events
from app.attack_surface.services.findings import resolve_findings
from app.attack_surface.services.inventory import ASSET_NOT_FOUND
from app.attack_surface.services.scans import CannotStart
from app.attack_surface.services.scans import afresh
from app.attack_surface.services.scans import queue_run
from app.attack_surface.services.scope import DISMISSED
from app.attack_surface.services.scope import load_scope
from app.attack_surface.services.scope import verdict_of
from app.attack_surface.utils import runs
from app.audit.models.audit import AuditAction
from app.audit.services.audit import add_audit_events
from app.auth.models.users import SOC_ROLES
from app.auth.models.users import User
from app.db.lock_wait import is_lock_conflict
from app.middleware.customer_access import customer_access_handler

STALE = "someone changed this asset after you opened it: open it again to see the latest version"
BUSY = "this asset is being updated right now: try again"
ALREADY_DISMISSED = "this asset is already dismissed"
NOT_DISMISSED = "this asset isn't dismissed"
BAD_ASSIGNEE = "the assignee must be an admin, analyst or responder who can see this customer"


@asynccontextmanager
async def _deciding(session: AsyncSession, code: str, asset_id: int, version: int) -> AsyncIterator[AttackSurfaceAsset]:
    """The asset as its caller read it, locked, for one transaction. The lock comes first: under REPEATABLE
    READ, what is read after it would otherwise be as old as the request."""
    await afresh(session)
    own = select(AttackSurfaceAsset).where(AttackSurfaceAsset.id == asset_id, AttackSurfaceAsset.customer_code == code)
    try:
        asset = (await session.execute(own.with_for_update())).scalar_one_or_none()
        if asset is None:
            raise HTTPException(status_code=404, detail=ASSET_NOT_FOUND)
        if asset.version != version:
            raise HTTPException(status_code=409, detail=STALE)
        yield asset
        await session.commit()
    except Exception as e:
        await session.rollback()
        if isinstance(e, DBAPIError) and is_lock_conflict(e):
            raise HTTPException(status_code=409, detail=BUSY) from None
        raise


class _Decision:
    """Who decides, when and from where, and how it is recorded."""

    def __init__(self, session: AsyncSession, user: User, request: Optional[Request]) -> None:
        self.session = session
        self.user = user
        self.request = request
        self.now: datetime = naive_now()

    async def record(
        self,
        asset: AttackSurfaceAsset,
        action: AuditAction,
        kind: str,
        detail: Dict[str, Any],
        old: Dict[str, Any],
        new: Dict[str, Any],
    ) -> None:
        asset.version += 1
        event = {
            "customer_code": asset.customer_code,
            "asset_id": asset.id,
            "service_id": None,
            "scan_id": None,
            "kind": kind,
            "baseline": False,
            "detail": detail,
            "actor_username": self.user.username,
            "observed_at": self.now,
            "recorded_at": self.now,
        }
        await add_events(self.session, [event])
        about = (self.user, self.request, asset.customer_code, "attack_surface_asset", asset.id)
        named = {"value": asset.value}
        await add_audit_events(self.session, [audit_event(action, *about, old={**named, **old}, new={**named, **new})])


# --- triage and criticality -------------------------------------------------------------------------


async def _assignee(session: AsyncSession, code: str, wanted: Optional[str], assigned: Optional[str]) -> Optional[str]:
    """A username as it is stored. Who is assigned already may stay, whatever became of them."""
    name = (wanted or "").strip()
    if not name or name == assigned:
        return name or None
    user = (await session.execute(select(User).where(User.username == name))).scalars().first()
    if user is None or user.role_id not in SOC_ROLES or user.disabled_at is not None:
        raise HTTPException(status_code=422, detail=BAD_ASSIGNEE)
    if not await customer_access_handler.check_customer_access(user, code, session):
        raise HTTPException(status_code=422, detail=BAD_ASSIGNEE)
    return user.username


async def set_triage(
    session: AsyncSession,
    code: str,
    asset_id: int,
    body: TriageUpdate,
    user: User,
    request: Optional[Request] = None,
) -> None:
    decision = _Decision(session, user, request)
    async with _deciding(session, code, asset_id, body.expected_version) as asset:
        old = {"status": asset.triage_status, "assignee": asset.triage_assignee, "note": asset.triage_note}
        assignee = await _assignee(session, code, body.assignee, asset.triage_assignee)
        new = {"status": body.status, "assignee": assignee, "note": body.note}
        if new == old:
            return
        asset.triage_status, asset.triage_assignee, asset.triage_note = body.status, assignee, body.note
        asset.triage_by_username, asset.triage_at = user.username, decision.now
        detail: Dict[str, Any] = {
            side: {name: said[name] for name in ("status", "assignee")} for side, said in (("before", old), ("after", new))
        }
        if body.note != old["note"]:
            detail["note"] = body.note
        await decision.record(asset, AuditAction.ATTACK_SURFACE_ASSET_TRIAGE, "triage_changed", detail, old, new)


async def set_criticality(
    session: AsyncSession,
    code: str,
    asset_id: int,
    body: CriticalityUpdate,
    user: User,
    request: Optional[Request] = None,
) -> None:
    decision = _Decision(session, user, request)
    async with _deciding(session, code, asset_id, body.expected_version) as asset:
        if asset.criticality == body.criticality:
            return
        old, new = {"criticality": asset.criticality}, {"criticality": body.criticality}
        asset.criticality, asset.criticality_by_username, asset.criticality_at = body.criticality, user.username, decision.now
        detail = {"before": old["criticality"], "after": new["criticality"]}
        await decision.record(asset, AuditAction.ATTACK_SURFACE_ASSET_CRITICALITY, "criticality_changed", detail, old, new)


# --- what isn't the customer's ----------------------------------------------------------------------


async def dismiss(session: AsyncSession, code: str, asset_id: int, body: Dismissal, user: User, request: Optional[Request] = None) -> None:
    """Never look at an asset again. A scan of it that is running is stopped within a minute."""
    decision = _Decision(session, user, request)
    async with _deciding(session, code, asset_id, body.expected_version) as asset:
        if asset.scope == DISMISSED:
            raise HTTPException(status_code=409, detail=ALREADY_DISMISSED)
        old = {"scope": asset.scope, "reason": asset.scope_reason}
        # Why it was in scope, or a candidate, stays: a restore needs it.
        new = {**old, "scope": DISMISSED}
        asset.scope = DISMISSED
        asset.dismissed_reason, asset.dismissed_by_username, asset.dismissed_at = body.reason, user.username, decision.now
        detail = {"before": old, "after": new, "note": body.reason}
        await decision.record(asset, AuditAction.ATTACK_SURFACE_ASSET_DISMISS, "scope_changed", detail, old, {**new, "note": body.reason})
        await resolve_findings(session, decision.now, AttackSurfaceFinding.asset_id == asset.id, actor=user.username)


async def restore(session: AsyncSession, code: str, asset_id: int, body: Decision, user: User, request: Optional[Request] = None) -> None:
    """Take a dismissal back. What was wrong with it is found again by its next scan."""
    decision = _Decision(session, user, request)
    async with _deciding(session, code, asset_id, body.expected_version) as asset:
        if asset.scope != DISMISSED:
            raise HTTPException(status_code=409, detail=NOT_DISMISSED)
        verdict = verdict_of(await load_scope(session, code, decision.now), asset)
        old, note = {"scope": asset.scope, "reason": asset.scope_reason}, asset.dismissed_reason
        new = {"scope": verdict.scope, "reason": verdict.reason}
        asset.scope, asset.scope_reason, asset.confidence = verdict
        asset.dismissed_reason = asset.dismissed_by_username = asset.dismissed_at = None
        detail = {"before": old, "after": new}
        await decision.record(asset, AuditAction.ATTACK_SURFACE_ASSET_RESTORE, "scope_changed", detail, {**old, "note": note}, new)


# --- scans ------------------------------------------------------------------------------------------


async def start_scan(session: AsyncSession, code: str, profile: str, user: User, request: Optional[Request] = None) -> AttackSurfaceScan:
    """Queue a run now, whatever the windows say."""
    try:
        return await queue_run(session, code, profile, runs.MANUAL, naive_now(), run_id=uuid4().hex, user=user, request=request)
    except CannotStart as e:
        raise HTTPException(status_code=409, detail=str(e)) from None


async def recheck(session: AsyncSession, code: str, asset_id: int, user: User, request: Optional[Request] = None) -> AttackSurfaceScan:
    """Queue a look at one asset, ahead of everything else: whether a fix worked."""
    own = select(AttackSurfaceAsset).where(AttackSurfaceAsset.id == asset_id, AttackSurfaceAsset.customer_code == code)
    asset = (await session.execute(own)).scalar_one_or_none()
    if asset is None:
        raise HTTPException(status_code=404, detail=ASSET_NOT_FOUND)
    about = {"run_id": uuid4().hex, "user": user, "request": request, "asset": asset}
    try:
        return await queue_run(session, code, runs.DAILY, runs.RECHECK, naive_now(), **about)
    except CannotStart as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
