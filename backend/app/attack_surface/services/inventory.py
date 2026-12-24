"""Reading the scans and what they found (#1468).

**A list covers several customers**, and always names them: ``visible_codes`` turns what the caller asked for
into the customers it may see, and every query starts from those. One object is read with its customer, so
another customer's id is the same 404 as one that doesn't exist.

A list never reads the scripts' output, which can be 64 KB a port.

**An agent is shown only while it is the customer's, and its port open.** The matches of one that has gone to
another customer, and of a port that closed, stay stored until the job has run again.
"""

import ipaddress
from collections import defaultdict
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Sequence
from typing import Tuple
from typing import Type
from typing import TypeVar

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import and_
from sqlalchemy import case
from sqlalchemy import func
from sqlalchemy import not_
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.orm import defer

from app.agents.asset_context.utils.criticality import CRITICALITY_LEVELS
from app.agents.asset_context.utils.criticality import NOT_SET
from app.attack_surface.models.attack_surface import AttackSurfaceAgentDecision
from app.attack_surface.models.attack_surface import AttackSurfaceAgentMatch
from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.models.attack_surface import AttackSurfaceSettings
from app.attack_surface.schema.inventory import AgentDecisionOut
from app.attack_surface.schema.inventory import AgentMatch
from app.attack_surface.schema.inventory import AgentRef
from app.attack_surface.schema.inventory import AssetDetail
from app.attack_surface.schema.inventory import AssetOut
from app.attack_surface.schema.inventory import AssetQuery
from app.attack_surface.schema.inventory import AssetRef
from app.attack_surface.schema.inventory import CustomerOverview
from app.attack_surface.schema.inventory import EventOut
from app.attack_surface.schema.inventory import EventQuery
from app.attack_surface.schema.inventory import FindingOut
from app.attack_surface.schema.inventory import FindingQuery
from app.attack_surface.schema.inventory import Notice
from app.attack_surface.schema.inventory import RuleCount
from app.attack_surface.schema.inventory import RunnerOut
from app.attack_surface.schema.inventory import RunnerResponse
from app.attack_surface.schema.inventory import RunOut
from app.attack_surface.schema.inventory import RunQuery
from app.attack_surface.schema.inventory import ScanDetail
from app.attack_surface.schema.inventory import ScanOut
from app.attack_surface.schema.inventory import ServiceDetail
from app.attack_surface.schema.inventory import ServiceOut
from app.attack_surface.schema.inventory import ServiceQuery
from app.attack_surface.services.changes import GONE
from app.attack_surface.services.changes import OPEN
from app.attack_surface.services.exposure import RULES
from app.attack_surface.services.exposure import SEVERITIES
from app.attack_surface.services.notices import notices
from app.attack_surface.services.runner_client import HEALTH_WARNINGS
from app.attack_surface.services.runner_client import REASONS
from app.attack_surface.services.runner_client import RunnerClient
from app.attack_surface.services.runner_client import RunnerError
from app.attack_surface.services.scans import ERRORS
from app.attack_surface.services.scope import CANDIDATE
from app.attack_surface.services.scope import DISMISSED
from app.attack_surface.services.scope import IN_SCOPE
from app.attack_surface.services.scope import IP
from app.attack_surface.services.scope import NAME
from app.attack_surface.services.scope import RESOLVED
from app.attack_surface.services.scope import Scope
from app.attack_surface.services.scope import load_scopes
from app.attack_surface.services.settings import _switch_row
from app.attack_surface.services.settings import blocked_by
from app.attack_surface.utils import runs
from app.attack_surface.utils.agent_matching import MATCHED
from app.attack_surface.utils.agent_matching import SUGGESTED
from app.attack_surface.utils.windows import next_window
from app.auth.models.users import User
from app.db.universal_models import Agents
from app.db.universal_models import Customers
from app.middleware.customer_access import scoped_customer_codes

#: How far back the overview counts changes.
CHANGES_DAYS = 7
#: The most events and findings an asset's own page starts with.
MAX_FINDINGS = 200

SCAN_NOT_FOUND = "Scan not found"
ASSET_NOT_FOUND = "Asset not found"
SERVICE_NOT_FOUND = "Service not found"
UNKNOWN_RULE = "there is no such exposure rule"
READY = "copilot-easm can take scans"

_SEVERITY = case({severity: rank for rank, severity in enumerate(SEVERITIES)}, value=AttackSurfaceFinding.severity, else_=len(SEVERITIES))
_LEVEL = case({level: rank for rank, level in enumerate(CRITICALITY_LEVELS, 1)}, value=AttackSurfaceAsset.criticality, else_=0)
_REF = (AttackSurfaceAsset.kind, AttackSurfaceAsset.value, AttackSurfaceAsset.scope, AttackSurfaceAsset.criticality)
_AGENT = (Agents.agent_id, Agents.hostname, Agents.os, Agents.criticality, Agents.wazuh_last_seen)

Out = TypeVar("Out", bound=BaseModel)


async def visible_codes(session: AsyncSession, user: User, requested: List[str]) -> List[str]:
    """The customers a list covers: of those asked for, or of all of them, the ones the caller may see."""
    codes = await scoped_customer_codes(user, requested or None, session)
    query = select(Customers.customer_code).order_by(Customers.customer_code)
    if codes is not None:
        query = query.where(Customers.customer_code.in_(codes))
    return list((await session.execute(query)).scalars())


def _out(model: Type[Out], row: Any, **more: Any) -> Out:
    """A response model from a stored row's columns, and what isn't one of them."""
    columns = {name: getattr(row, name) for name in model.model_fields if name not in more and hasattr(type(row), name)}
    return model(**columns, **more)


def _ref(asset_id: int, row: Any) -> AssetRef:
    return AssetRef(id=asset_id, kind=row.kind, value=row.value, scope=row.scope, criticality=row.criticality)


def _no_findings() -> Dict[str, int]:
    return dict.fromkeys(SEVERITIES, 0)


async def _one(session: AsyncSession, model: Any, code: str, row_id: int, missing: str) -> Any:
    found = (await session.execute(select(model).where(model.id == row_id, model.customer_code == code))).scalar_one_or_none()
    if found is None:
        raise HTTPException(status_code=404, detail=missing)
    return found


async def _count(session: AsyncSession, query: Any) -> int:
    return (await session.execute(query.with_only_columns(func.count()).order_by(None))).scalar_one()


# --- the runner and its scans -----------------------------------------------------------------------


async def read_runner() -> RunnerResponse:
    """What copilot-easm says of itself. That it can't be asked is an answer too."""
    async with RunnerClient.from_env() as runner:
        try:
            health = await runner.health()
        except RunnerError as e:
            return RunnerResponse(message=e.message, problem=e.message, runner=None)
    problem = None if health.schema_supported else REASONS["wrong_schema"]
    told = {name: getattr(health, name) for name in RunnerOut.model_fields if name != "warnings"}
    warnings = [Notice(code=code, text=HEALTH_WARNINGS.get(code)) for code in health.warnings]
    return RunnerResponse(message=problem or READY, problem=problem, runner=RunnerOut(**told, warnings=warnings))


def scan_out(job: AttackSurfaceScan, model: Type[ScanOut] = ScanOut, **more: Any) -> Any:
    summary = job.summary or {}
    return _out(
        model,
        job,
        stage=job.request["plan"]["stage"],
        stopping=job.status in runs.ACTIVE and job.error_code is not None,
        error=ERRORS.get(job.error_code),
        ended_at=job.status_changed_at if job.status in runs.FINAL else None,
        warnings=notices(summary),
        changes=summary.get("changes") or {},
        **more,
    )


def scan_detail(job: AttackSurfaceScan) -> ScanDetail:
    sent = {name: value for name, value in job.request.items() if name != "plan"}
    return scan_out(job, ScanDetail, request=sent, summary=job.summary or {})


async def read_scan(session: AsyncSession, code: str, scan_id: int) -> ScanDetail:
    return scan_detail(await _one(session, AttackSurfaceScan, code, scan_id, SCAN_NOT_FOUND))


async def list_runs(session: AsyncSession, codes: List[str], query: RunQuery) -> Tuple[List[RunOut], bool]:
    """A page of runs, and whether there are more."""
    if not codes:
        return [], False
    scan, first = AttackSurfaceScan, func.min(AttackSurfaceScan.id)
    page = select(scan.run_id).where(scan.customer_code.in_(codes)).group_by(scan.run_id).order_by(first.desc()).limit(query.limit + 1)
    if query.before is not None:
        page = page.having(first < query.before)
    wanted = list((await session.execute(page)).scalars())
    found: Dict[str, List[AttackSurfaceScan]] = {run_id: [] for run_id in wanted[: query.limit]}
    jobs = select(scan).where(scan.run_id.in_(list(found)), scan.customer_code.in_(codes)).order_by(scan.id)
    for job in (await session.execute(jobs)).scalars():
        found[job.run_id].append(job)
    return [_run(jobs) for jobs in found.values()], len(wanted) > query.limit


def _run(jobs: List[AttackSurfaceScan]) -> RunOut:
    outcome = runs.outcome(jobs)
    ended = None if outcome == runs.UNDER_WAY else max(job.status_changed_at for job in jobs)
    return _out(RunOut, jobs[0], ended_at=ended, outcome=outcome, jobs=[scan_out(job) for job in jobs])


# --- the customers ----------------------------------------------------------------------------------


async def read_overview(session: AsyncSession, codes: List[str], now: datetime) -> List[CustomerOverview]:
    """Every one of these customers in a line, those never set up too."""
    if not codes:
        return []
    asset, service, finding, event = AttackSurfaceAsset, AttackSurfaceService, AttackSurfaceFinding, AttackSurfaceEvent

    async def counted(query: Any) -> Dict[Any, int]:
        """What the query groups by, its first column aside, for each customer: ``{(code, ...): count}``."""
        return {tuple(row)[:-1]: row[-1] for row in (await session.execute(query)).all()}

    names = dict(
        (await session.execute(select(Customers.customer_code, Customers.customer_name).where(Customers.customer_code.in_(codes)))).all(),
    )
    rows = (await session.execute(select(AttackSurfaceSettings).where(AttackSurfaceSettings.customer_code.in_(codes)))).scalars()
    settings, switch = {row.customer_code: row for row in rows}, await _switch_row(session)
    set_up = list(settings)
    there = asset.customer_code.in_(set_up), asset.gone_at.is_(None)
    assets = await counted(
        select(asset.customer_code, asset.scope, asset.kind, func.count())
        .where(*there)
        .group_by(asset.customer_code, asset.scope, asset.kind),
    )
    ports = await counted(
        select(service.customer_code, func.count())
        .join(asset, asset.id == service.asset_id)
        .where(service.customer_code.in_(set_up), service.state == OPEN, asset.scope == IN_SCOPE)
        .group_by(service.customer_code),
    )
    # Of each port, "matched" when there is one: it comes before "suggested".
    known = select(service.customer_code, func.min(AttackSurfaceAgentMatch.state).label("state")).join(asset, asset.id == service.asset_id)
    known = known.join(AttackSurfaceAgentMatch, AttackSurfaceAgentMatch.service_id == service.id).join(Agents, _still_theirs())
    known = known.where(service.customer_code.in_(set_up), service.state == OPEN, asset.scope == IN_SCOPE)
    ports_known = known.group_by(service.customer_code, service.id).subquery()
    by_state = await counted(
        select(ports_known.c.customer_code, ports_known.c.state, func.count()).group_by(ports_known.c.customer_code, ports_known.c.state),
    )
    exposed = await counted(
        known.with_only_columns(service.customer_code, func.count(AttackSurfaceAgentMatch.agent_row_id.distinct()))
        .where(AttackSurfaceAgentMatch.state == MATCHED)
        .group_by(service.customer_code),
    )
    findings = await counted(
        select(finding.customer_code, finding.severity, func.count())
        .where(finding.customer_code.in_(set_up), finding.status == "open")
        .group_by(finding.customer_code, finding.severity),
    )
    news = await counted(
        select(event.customer_code, func.count())
        .where(event.customer_code.in_(set_up), event.recorded_at >= now - timedelta(days=CHANGES_DAYS), event.baseline.is_(False))
        .group_by(event.customer_code),
    )
    last, active = await _last_scans(session, set_up), await _scanned_now(session, set_up)

    def line(code: str) -> CustomerOverview:
        blocks = blocked_by(settings.get(code), switch)
        kept = assets.get((code, IN_SCOPE, IP), 0), assets.get((code, IN_SCOPE, NAME), 0)
        return CustomerOverview(
            customer_code=code,
            customer_name=names.get(code),
            set_up=code in settings,
            blocked_by=blocks,
            scanning=code in active,
            last_scan=scan_out(last[code]) if code in last else None,
            next_window_at=None if blocks else _next_window(settings[code], now),
            timezone=settings[code].windows["timezone"] if code in settings else None,
            addresses=kept[0],
            names=kept[1],
            open_ports=ports.get((code,), 0),
            ports_matched=by_state.get((code, MATCHED), 0),
            ports_suggested=by_state.get((code, SUGGESTED), 0),
            exposed_agents=exposed.get((code,), 0),
            open_findings={severity: findings.get((code, severity), 0) for severity in SEVERITIES},
            candidates=sum(assets.get((code, CANDIDATE, kind), 0) for kind in (IP, NAME)),
            changes=news.get((code,), 0),
        )

    return [line(code) for code in codes]


def _next_window(settings: AttackSurfaceSettings, now: datetime) -> Optional[datetime]:
    coming = [next_window(settings.windows, kind, now) for kind in runs.window_kinds(settings)]
    return min((window.start for window in coming if window), default=None)


async def _last_scans(session: AsyncSession, codes: List[str]) -> Dict[str, AttackSurfaceScan]:
    """Each customer's last port scan that ended, re-checks aside. One look into the index for each: a customer
    has thousands of jobs."""
    scan, customer = AttackSurfaceScan, AttackSurfaceSettings.customer_code
    newest = (
        select(scan.id)
        .where(
            scan.customer_code == customer,
            scan.kind == runs.KINDS[runs.SCAN],
            scan.trigger_type != runs.RECHECK,
            scan.status.in_(runs.FINAL),
        )
        .order_by(scan.queued_at.desc(), scan.id.desc())
        .limit(1)
        .correlate(AttackSurfaceSettings)
        .scalar_subquery()
    )
    ids = [found for found in (await session.execute(select(newest).where(customer.in_(codes)))).scalars() if found]
    rows = (await session.execute(select(scan).where(scan.id.in_(ids)))).scalars() if ids else ()
    return {row.customer_code: row for row in rows}


async def _scanned_now(session: AsyncSession, codes: List[str]) -> set:
    scan = AttackSurfaceScan
    active = select(scan.customer_code).where(scan.status.in_(runs.ACTIVE), scan.customer_code.in_(codes))
    return set((await session.execute(active)).scalars())


# --- assets -----------------------------------------------------------------------------------------


def _assets(codes: List[str], query: AssetQuery) -> List[Any]:
    asset = AttackSurfaceAsset
    where = [
        asset.customer_code.in_(codes),
        asset.scope.in_(query.scope),
        asset.gone_at.is_not(None) if query.gone else asset.gone_at.is_(None),
    ]
    if query.kind:
        where.append(asset.kind == query.kind)
    if query.criticality:
        levels = [level for level in query.criticality if level != NOT_SET]
        where.append(or_(asset.criticality.in_(levels), asset.criticality.is_(None) if NOT_SET in query.criticality else False))
    if query.triage:
        where.append(asset.triage_status.in_(query.triage))
    if query.assignee:
        where.append(asset.triage_assignee == query.assignee)
    if query.q:
        where.append(asset.value.contains(query.q.lower(), autoescape=True))
    return where


async def list_assets(session: AsyncSession, codes: List[str], query: AssetQuery, now: datetime) -> Tuple[List[AssetOut], int]:
    if not codes:
        return [], 0
    asset, finding = AttackSurfaceAsset, AttackSurfaceFinding
    page = select(asset).where(*_assets(codes, query))
    order: List[Any] = [asset.first_seen_at.desc()]
    if query.sort == "value":
        order = [asset.value]
    elif query.sort == "criticality":
        order = [_LEVEL.desc(), *order]
    elif query.sort == "exposure":
        worst = (
            select(finding.asset_id, func.min(_SEVERITY).label("rank"))
            .where(finding.customer_code.in_(codes), finding.status == "open")
            .group_by(finding.asset_id)
            .subquery()
        )
        page = page.outerjoin(worst, worst.c.asset_id == asset.id)
        order = [func.coalesce(worst.c.rank, len(SEVERITIES)), _LEVEL.desc(), *order]
    rows = list((await session.execute(page.order_by(*order, asset.id.desc()).offset(query.offset).limit(query.limit))).scalars())
    total = await _count(session, select(asset).where(*_assets(codes, query)))
    more = await _beside(session, rows, now)
    return [_out(AssetOut, row, **more[row.id]) for row in rows], total


async def _beside(session: AsyncSession, assets: Sequence[AttackSurfaceAsset], now: datetime) -> Dict[int, Dict[str, Any]]:
    """What a list shows of each asset that its row doesn't hold."""
    service, finding, ids = AttackSurfaceService, AttackSurfaceFinding, [asset.id for asset in assets]
    if not ids:
        return {}
    ports = select(service.asset_id, func.count()).where(service.asset_id.in_(ids), service.state == OPEN).group_by(service.asset_id)
    open_ports = dict((await session.execute(ports)).all())
    worst = select(finding.asset_id, finding.severity, func.count()).where(finding.asset_id.in_(ids), finding.status == "open")
    findings: Dict[int, Dict[str, int]] = defaultdict(_no_findings)
    for asset_id, severity, count in (await session.execute(worst.group_by(finding.asset_id, finding.severity))).all():
        findings[asset_id][severity] = count
    scopes = await load_scopes(session, {asset.customer_code for asset in assets}, now)
    return {
        asset.id: {
            "open_ports": open_ports.get(asset.id, 0),
            "open_findings": findings[asset.id],
            "excluded": _is_excluded(scopes[asset.customer_code], asset),
        }
        for asset in assets
    }


def _is_excluded(scope: Scope, asset: AttackSurfaceAsset) -> bool:
    """Whether nothing may be sent to an asset nobody dismissed. An address outside the declared ranges is
    scanned only because a name leads there, and every such name can be excluded or dismissed."""
    if asset.scope == DISMISSED:
        return False
    if asset.kind == NAME:
        return not scope.allows_name(asset.value)
    if not scope.allows_address(ipaddress.ip_address(asset.value)):
        return True
    names = (asset.network or {}).get("names")
    return asset.scope_reason == RESOLVED.reason and bool(names) and not scope.leading(names)


async def read_asset(session: AsyncSession, code: str, asset_id: int, now: datetime) -> AssetDetail:
    """An asset with its ports, its findings and what it leads to."""
    asset = await _one(session, AttackSurfaceAsset, code, asset_id, ASSET_NOT_FOUND)
    service, finding, scan = AttackSurfaceService, AttackSurfaceFinding, AttackSurfaceScan
    ports = select(service).where(service.asset_id == asset.id).options(defer(service.scripts))
    services = list((await session.execute(ports.order_by(service.state.desc(), service.port, service.transport))).scalars())
    found = select(finding).where(finding.asset_id == asset.id).order_by(finding.status, _SEVERITY, finding.opened_at.desc())
    findings = (await session.execute(found.limit(MAX_FINDINGS))).scalars()
    rechecks = select(scan).where(scan.customer_code == code, scan.recheck_asset_id == asset.id)
    last = (await session.execute(rechecks.order_by(scan.queued_at.desc(), scan.id.desc()).limit(1))).scalar_one_or_none()
    own, by_id = _ref(asset.id, asset), {row.id: row for row in services}
    beside, behind = await _beside(session, [asset], now), await _behind(session, list(by_id))
    return _out(
        AssetDetail,
        asset,
        **beside[asset.id],
        services=[_out(ServiceOut, row, asset=own, **behind[row.id]) for row in services],
        findings=[_finding(row, own, by_id.get(row.service_id), behind[row.service_id]["agents"]) for row in findings],
        agent_decisions=await _agent_decisions(session, asset),
        related=await _related(session, asset),
        last_recheck=scan_out(last) if last else None,
    )


async def _related(session: AsyncSession, asset: AttackSurfaceAsset) -> List[AssetRef]:
    network = asset.network or {}
    kind, values = (NAME, network.get("names")) if asset.kind == IP else (IP, [*network.get("a", ()), *network.get("aaaa", ())])
    if not values:
        return []
    query = select(AttackSurfaceAsset.id, *_REF).where(
        AttackSurfaceAsset.customer_code == asset.customer_code,
        AttackSurfaceAsset.kind == kind,
        AttackSurfaceAsset.value.in_(values),
    )
    return [_ref(row.id, row) for row in (await session.execute(query.order_by(AttackSurfaceAsset.value))).all()]


# --- the agents behind the ports --------------------------------------------------------------------


def _still_theirs(row: Any = AttackSurfaceAgentMatch) -> Any:
    """What joins a match, or what a person said, to its agent."""
    return and_(Agents.id == row.agent_row_id, Agents.customer_code == row.customer_code)


def _agent(row: Any) -> AgentRef:
    return AgentRef(agent_id=row.agent_id, hostname=row.hostname, os=row.os, criticality=row.criticality, last_seen=row.wazuh_last_seen)


async def _behind(session: AsyncSession, service_ids: Sequence[int]) -> Dict[Optional[int], Dict[str, Any]]:
    """What a list shows of each port that its row doesn't hold: its agents, those that count first, and its open
    findings."""
    service, match, finding = AttackSurfaceService, AttackSurfaceAgentMatch, AttackSurfaceFinding
    wanted = sorted(set(service_ids))
    behind: Dict[Optional[int], Dict[str, Any]] = defaultdict(lambda: {"agents": [], "open_findings": _no_findings()})
    if not wanted:
        return behind
    columns = (match.service_id, match.state, match.method, match.evidence, match.matched_at, match.confirmed_at)
    agents = select(*columns, *_AGENT).join(Agents, _still_theirs()).join(service, service.id == match.service_id)
    agents = agents.where(match.service_id.in_(wanted), service.state == OPEN)
    for row in (await session.execute(agents.order_by(match.state, Agents.hostname, Agents.id))).all():
        said = {name: getattr(row, name) for name in ("state", "method", "matched_at", "confirmed_at")}
        behind[row.service_id]["agents"].append(AgentMatch(agent=_agent(row), evidence=row.evidence or {}, **said))
    counted = select(finding.service_id, finding.severity, func.count()).where(finding.service_id.in_(wanted), finding.status == "open")
    for service_id, severity, count in (await session.execute(counted.group_by(finding.service_id, finding.severity))).all():
        behind[service_id]["open_findings"][severity] = count
    return behind


def _has_agent(service_id: Any, *where: Any) -> Any:
    """Whether a port, by its ``service_id`` in the query around, has an agent like that."""
    match, port = AttackSurfaceAgentMatch, aliased(AttackSurfaceService)
    found = select(match.id).join(Agents, _still_theirs()).join(port, port.id == match.service_id)
    return found.where(match.service_id == service_id, port.state == OPEN, *where).correlate(service_id.class_).exists()


def _has_agent_called(service_id: Any, part: str) -> Any:
    """Whether a port has an agent with that in its name, in any case: MySQL tells ``WEB-01`` from ``web-01`` there."""
    return _has_agent(service_id, func.lower(Agents.hostname).contains(part.lower(), autoescape=True))


def _by_agent(service_id: Any) -> Dict[str, Any]:
    """The values of ``ServiceQuery.agent``: every port is one of them."""
    matched, any_agent = _has_agent(service_id, AttackSurfaceAgentMatch.state == MATCHED), _has_agent(service_id)
    return {"matched": matched, "suggested": and_(any_agent, not_(matched)), "none": not_(any_agent)}


async def _agent_decisions(session: AsyncSession, asset: AttackSurfaceAsset) -> List[AgentDecisionOut]:
    decision = AttackSurfaceAgentDecision
    columns = (decision.transport, decision.port, decision.is_match, decision.decided_by_username, decision.decided_at)
    query = select(*columns, *_AGENT).join(Agents, _still_theirs(decision)).where(decision.asset_id == asset.id)
    order = (decision.port, decision.transport, decision.is_match.desc(), Agents.hostname, Agents.id)
    return [
        AgentDecisionOut(
            agent=_agent(row),
            transport=row.transport or None,
            port=row.port if row.transport else None,
            is_match=row.is_match,
            decided_by_username=row.decided_by_username,
            decided_at=row.decided_at,
        )
        for row in (await session.execute(query.order_by(*order))).all()
    ]


# --- services ---------------------------------------------------------------------------------------


async def list_services(session: AsyncSession, codes: List[str], query: ServiceQuery) -> Tuple[List[ServiceOut], int]:
    if not codes:
        return [], 0
    asset, service = AttackSurfaceAsset, AttackSurfaceService
    where = [service.customer_code.in_(codes), service.state == query.state, asset.scope == IN_SCOPE]
    if query.asset_id is not None:
        where.append(service.asset_id == query.asset_id)
    if query.transport:
        where.append(service.transport == query.transport)
    if query.port:
        where.append(service.port.in_(query.port))
    if query.certificate:
        where.append(service.tls_cert_sha256 == query.certificate)
    if query.agent:
        states = _by_agent(service.id)
        where.append(or_(*(states[state] for state in query.agent)))
    if query.agent_id is not None or query.hostname is not None:
        named = [column == value for column, value in ((Agents.agent_id, query.agent_id), (Agents.hostname, query.hostname)) if value]
        where.append(_has_agent(service.id, *named))
    if query.q:
        columns = (service.name, service.product, service.version, asset.value)
        where.append(or_(*(column.contains(query.q, autoescape=True) for column in columns), _has_agent_called(service.id, query.q)))
    order = {
        "port": (service.port, asset.value, service.id),
        "newest": ((service.gone_at if query.state == GONE else service.first_seen_at).desc(), service.id.desc()),
        # Those without one last.
        "certificate": (service.tls_not_after.is_(None), service.tls_not_after, service.id),
    }[query.sort]
    joined = select(service, *_REF).join(asset, asset.id == service.asset_id).where(*where)
    page = joined.options(defer(service.scripts)).order_by(*order).offset(query.offset).limit(query.limit)
    rows = (await session.execute(page)).all()
    behind = await _behind(session, [row[0].id for row in rows])
    found = [_out(ServiceOut, row[0], asset=_ref(row[0].asset_id, row), **behind[row[0].id]) for row in rows]
    return found, await _count(session, joined)


async def read_service(session: AsyncSession, code: str, service_id: int) -> ServiceDetail:
    service = await _one(session, AttackSurfaceService, code, service_id, SERVICE_NOT_FOUND)
    asset = await _one(session, AttackSurfaceAsset, code, service.asset_id, SERVICE_NOT_FOUND)
    return _out(ServiceDetail, service, asset=_ref(asset.id, asset), **(await _behind(session, [service.id]))[service.id])


# --- findings ---------------------------------------------------------------------------------------


def _title(rule: str) -> str:
    return RULES[rule].title if rule in RULES else rule


def _finding(row: AttackSurfaceFinding, asset: AssetRef, service: Any, agents: List[AgentMatch]) -> FindingOut:
    remediation = RULES[row.rule].remediation if row.rule in RULES else ""
    where = {"transport": service.transport, "port": service.port} if service is not None else {"transport": None, "port": None}
    return _out(FindingOut, row, asset=asset, title=_title(row.rule), remediation=remediation, agents=agents, **where)


async def list_findings(
    session: AsyncSession,
    codes: List[str],
    query: FindingQuery,
) -> Tuple[List[FindingOut], int, Dict[str, int], List[RuleCount]]:
    """A page, how many there are, and how many of each severity and rule there are to pick from."""
    if not RULES.keys() >= set(query.rule):
        raise HTTPException(status_code=422, detail=UNKNOWN_RULE)
    if not codes:
        return [], 0, _no_findings(), []
    asset, service, finding = AttackSurfaceAsset, AttackSurfaceService, AttackSurfaceFinding
    where = [finding.customer_code.in_(codes), finding.status == query.status]
    if query.asset_id is not None:
        where.append(finding.asset_id == query.asset_id)
    if query.q:
        named_so = _has_agent_called(finding.service_id, query.q)
        where.append(or_(asset.value.contains(query.q.lower(), autoescape=True), named_so))
    picked = list(where)
    if query.severity:
        picked.append(finding.severity.in_(query.severity))
    if query.rule:
        picked.append(finding.rule.in_(query.rule))
    joined = select(finding, *_REF, service.transport, service.port).join(asset, asset.id == finding.asset_id)
    joined = joined.outerjoin(service, service.id == finding.service_id)
    newest = finding.opened_at if query.status == "open" else finding.resolved_at
    page = joined.where(*picked).order_by(_SEVERITY, _LEVEL.desc(), newest.desc(), finding.id.desc())
    rows = (await session.execute(page.offset(query.offset).limit(query.limit))).all()
    behind = await _behind(session, [row[0].service_id for row in rows if row[0].service_id])
    found = [_finding(row[0], _ref(row[0].asset_id, row), row, behind[row[0].service_id]["agents"]) for row in rows]
    counted = select(finding.severity, finding.rule, func.count()).join(asset, asset.id == finding.asset_id).where(*where)
    severities, by_rule = _no_findings(), defaultdict(int)
    for severity, rule, count in (await session.execute(counted.group_by(finding.severity, finding.rule))).all():
        severities[severity] += count
        by_rule[rule] += count
    listed = [RuleCount(rule=rule, title=_title(rule), count=count) for rule, count in by_rule.items()]
    total = await _count(session, joined.where(*picked))
    return found, total, severities, sorted(listed, key=lambda entry: (-entry.count, entry.title))


# --- the journal ------------------------------------------------------------------------------------


async def list_events(session: AsyncSession, codes: List[str], query: EventQuery) -> Tuple[List[EventOut], bool]:
    """A page of the change journal, and whether there is more."""
    if not codes:
        return [], False
    asset, event, service = AttackSurfaceAsset, AttackSurfaceEvent, AttackSurfaceService
    where = [event.customer_code.in_(codes)]
    if query.asset_id is not None:
        where.append(event.asset_id == query.asset_id)
    if query.kind:
        where.append(event.kind.in_(query.kind))
    if not query.baseline:
        where.append(event.baseline.is_(False))
    if query.before is not None:
        last = (
            await session.execute(select(event.recorded_at).where(event.id == query.before, event.customer_code.in_(codes)))
        ).scalar_one_or_none()
        if last is None:
            return [], False
        where.append(or_(event.recorded_at < last, and_(event.recorded_at == last, event.id < query.before)))
    page = select(event, *_REF, service.transport, service.port).join(asset, asset.id == event.asset_id)
    page = page.outerjoin(service, service.id == event.service_id).where(*where)
    rows = (await session.execute(page.order_by(event.recorded_at.desc(), event.id.desc()).limit(query.limit + 1))).all()

    def shown(row: Any) -> EventOut:
        rule = (row[0].detail or {}).get("rule")
        title = _title(rule) if rule else None
        return _out(EventOut, row[0], asset=_ref(row[0].asset_id, row), title=title, transport=row.transport, port=row.port)

    return [shown(row) for row in rows[: query.limit]], len(rows) > query.limit
