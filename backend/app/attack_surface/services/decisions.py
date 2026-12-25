"""What people decide about an asset (#1468): its triage, its criticality, which agents answer on its ports,
dismissing it and taking that back.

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
from typing import Iterable
from typing import List
from typing import Optional
from uuid import uuid4

from fastapi import HTTPException
from fastapi import Request
from sqlalchemy import delete
from sqlalchemy import insert
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.services.asset_context import same_customer
from app.attack_surface.models.attack_surface import AttackSurfaceAgentDecision
from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.schema.inventory import AgentsUpdate
from app.attack_surface.schema.inventory import CriticalityUpdate
from app.attack_surface.schema.inventory import Decision
from app.attack_surface.schema.inventory import Dismissal
from app.attack_surface.schema.inventory import TriageUpdate
from app.attack_surface.services.agent_matching import LOCK_WAIT_SECONDS
from app.attack_surface.services.agent_matching import Matching
from app.attack_surface.services.agent_matching import Moved
from app.attack_surface.services.agent_matching import follow
from app.attack_surface.services.agent_matching import lock_agents
from app.attack_surface.services.agent_matching import lock_customer
from app.attack_surface.services.agent_matching import matching_for
from app.attack_surface.services.common import audit_event
from app.attack_surface.services.common import naive_now
from app.attack_surface.services.findings import add_events
from app.attack_surface.services.findings import resolve_findings
from app.attack_surface.services.inventory import ASSET_NOT_FOUND
from app.attack_surface.services.port_software import follow_software
from app.attack_surface.services.scans import CannotStart
from app.attack_surface.services.scans import afresh
from app.attack_surface.services.scans import queue_run
from app.attack_surface.services.scope import DISMISSED
from app.attack_surface.services.scope import load_scope
from app.attack_surface.services.scope import verdict_of
from app.attack_surface.utils import runs
from app.attack_surface.utils.agent_matching import Said
from app.audit.models.audit import AuditAction
from app.audit.services.audit import add_audit_events
from app.auth.models.users import SOC_ROLES
from app.auth.models.users import User
from app.db.lock_wait import is_lock_conflict
from app.db.lock_wait import lock_wait
from app.middleware.customer_access import customer_access_handler

STALE = "someone changed this asset after you opened it: open it again to see the latest version"
BUSY = "this asset is being updated right now: try again"
ALREADY_DISMISSED = "this asset is already dismissed"
NOT_DISMISSED = "this asset isn't dismissed"
BAD_ASSIGNEE = "the assignee must be an admin, analyst or responder who can see this customer"
UNKNOWN_AGENT = "this customer has no such agent"
SEVERAL_AGENTS = "this customer has several agents with that id and name, so CoPilot can't tell which one is meant"
UNKNOWN_PORT = "this asset has no such port"
AGENT_BUSY = "one of these agents is in use by a response action or another edit, so nothing was saved: try again in a few minutes"


@asynccontextmanager
async def _deciding(
    session: AsyncSession,
    code: str,
    asset_id: int,
    version: int,
    settings_id: Optional[int] = None,
) -> AsyncIterator[AttackSurfaceAsset]:
    """The asset as its caller read it, locked, for one transaction. The lock comes first: under REPEATABLE
    READ, what is read after it would otherwise be as old as the request. ``settings_id``: the customer's settings,
    which a transaction that locks agents too locks before the asset (``agent_matching.py``)."""
    await afresh(session)
    own = select(AttackSurfaceAsset).where(AttackSurfaceAsset.id == asset_id, AttackSurfaceAsset.customer_code == code)
    try:
        if settings_id is not None:
            await lock_customer(session, settings_id)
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
        service_id: Optional[int] = None,
    ) -> None:
        asset.version += 1
        event = {
            "customer_code": asset.customer_code,
            "asset_id": asset.id,
            "service_id": service_id,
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


# --- whose machine answers --------------------------------------------------------------------------


async def set_agents(
    session: AsyncSession,
    code: str,
    asset_id: int,
    body: AgentsUpdate,
    user: User,
    request: Optional[Request] = None,
) -> None:
    """Say which agents answer on one port of an asset, or on every port. It takes the place of whatever was said there
    before, and the port's agents are worked out again at once."""
    decision = _Decision(session, user, request)
    # Wazuh is asked now, while nothing is locked. Velociraptor too when nobody is named: what it said before made way
    # for the word that is taken back.
    nobody = not any(one.is_match for one in body.agents)
    matching = await matching_for(session, code, asset_id, decision.now, ask_clients=nobody)
    async with _deciding(session, code, asset_id, body.expected_version, matching.settings_id) as asset:
        port = (body.transport, body.port) if body.transport else None
        named = _named(matching, body)
        said = (await matching.said([asset.id]))[asset.id]
        # An agent that has gone to another customer is nobody's business here. What was said of it goes with the rest.
        before = {one.agent_row_id: one for one in said if one.port == port}
        known = {row_id: one for row_id, one in before.items() if row_id in matching.agents.by_id}
        if {row_id: one.is_match for row_id, one in known.items()} == named:
            return
        service_id = await _service_at(session, asset.id, port)
        if port is not None and service_id is None and named:
            raise HTTPException(status_code=422, detail=UNKNOWN_PORT)
        after = {
            row_id: known[row_id]
            if row_id in known and known[row_id].is_match == is_match
            else Said(row_id, port, is_match, user.username, decision.now)
            for row_id, is_match in named.items()
        }
        changes = await matching.changes([asset], {asset.id: [*(one for one in said if one.port != port), *after.values()]})
        try:
            async with lock_wait(session, LOCK_WAIT_SECONDS):
                await lock_agents(session, {**changes.written, **dict.fromkeys(after, code)})
                gone = [row_id for row_id, one in before.items() if after.get(row_id) is not one]
                await _store_said(session, asset, port, gone, [one for row_id, one in after.items() if before.get(row_id) is not one])
                changes.events.clear()  # the journal has the person's word instead
                await matching.write(changes)
        except (DBAPIError, Moved) as e:
            if isinstance(e, DBAPIError) and not is_lock_conflict(e):
                raise
            raise HTTPException(status_code=409, detail=AGENT_BUSY) from None
        where = {"transport": body.transport, "port": body.port} if port else {}
        shown = [_as_said(matching, one.values()) for one in (known, after)]
        detail = {**where, "before": [_shown(one) for one in shown[0]], "after": [_shown(one) for one in shown[1]]}
        old, new = ({**where, "agents": agents} for agents in shown)
        await decision.record(asset, AuditAction.ATTACK_SURFACE_ASSET_AGENTS, "agents_set", detail, old, new, service_id)
        names, agents = (asset.network or {}).get("names") or [], changes.agents
    await follow(matching, names, agents)
    await follow_software(session, agents)


def _named(matching: Matching, body: AgentsUpdate) -> Dict[int, bool]:
    """The agents a person named, by ``agents.id``, and whether they answer."""
    named = {}
    for said in body.agents:
        found = [
            row.id
            for row in matching.fleet.values()
            if (row.agent_id, row.hostname) == (said.agent_id, said.hostname) and same_customer(row.customer_code, matching.code)
        ]
        if not found:
            raise HTTPException(status_code=422, detail=UNKNOWN_AGENT)
        if len(found) > 1:
            raise HTTPException(status_code=409, detail=SEVERAL_AGENTS)
        named[found[0]] = said.is_match
    return named


def _as_said(matching: Matching, said: Iterable[Said]) -> List[Dict[str, Any]]:
    """What was said, as the audit log keeps it."""
    agents = [(matching.fleet[one.agent_row_id], one.is_match) for one in said]
    listed = [{"agent_id": agent.agent_id, "hostname": agent.hostname, "is_match": is_match} for agent, is_match in agents]
    return sorted(listed, key=lambda one: (not one["is_match"], one["hostname"], one["agent_id"]))


def _shown(said: Dict[str, Any]) -> Dict[str, Any]:
    return {"agent": said["hostname"], "is_match": said["is_match"]}


async def _service_at(session: AsyncSession, asset_id: int, port: Optional[Any]) -> Optional[int]:
    if port is None:
        return None
    service = AttackSurfaceService
    own = select(service.id).where(service.asset_id == asset_id, service.transport == port[0], service.port == port[1])
    return (await session.execute(own)).scalar_one_or_none()


async def _store_said(session: AsyncSession, asset: AttackSurfaceAsset, port: Optional[Any], gone: List[int], new: List[Said]) -> None:
    table = AttackSurfaceAgentDecision.__table__
    transport, number = port or ("", 0)
    if gone:
        where = (table.c.asset_id == asset.id, table.c.transport == transport, table.c.port == number)
        await session.execute(delete(table).where(*where, table.c.agent_row_id.in_(gone)))
    if new:
        its = {"customer_code": asset.customer_code, "asset_id": asset.id, "transport": transport, "port": number}
        rows = [
            {**its, "agent_row_id": one.agent_row_id, "is_match": one.is_match, "decided_by_username": one.by, "decided_at": one.at}
            for one in new
        ]
        await session.execute(insert(table), rows)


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
