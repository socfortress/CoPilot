"""What is behind the open ports (#1468), for the lists and pages of ``inventory.py``: their agents, the software that
answers for those, and what Wazuh lists as vulnerable in it.

**An agent is shown only while it is the customer's, and its port open.** What is stored of one that has gone to another
customer, and of a port that closed, stays until the job has run again.

**Only an agent that counts has software**, as in the job (``port_software.py``).

**That a port has no known vulnerability is said only when that is known** (``by_vulnerability``): all the software behind
it was found, and Wazuh lists something at least of each of its agents. The filter and the answers share that rule.
"""

import asyncio
import re
from collections import defaultdict
from datetime import datetime
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Sequence

from sqlalchemy import and_
from sqlalchemy import case
from sqlalchemy import func
from sqlalchemy import not_
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.attack_surface.models.attack_surface import AttackSurfaceAgentDecision
from app.attack_surface.models.attack_surface import AttackSurfaceAgentMatch
from app.attack_surface.models.attack_surface import AttackSurfaceAgentSoftware
from app.attack_surface.models.attack_surface import AttackSurfaceAgentVulnerability
from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceMatchSoftware
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.schema.inventory import AgentDecisionOut
from app.attack_surface.schema.inventory import AgentMatch
from app.attack_surface.schema.inventory import AgentRef
from app.attack_surface.schema.inventory import KevOut
from app.attack_surface.schema.inventory import SoftwareOut
from app.attack_surface.schema.inventory import VulnerabilityOut
from app.attack_surface.services.agent_matching import scanned_lately
from app.attack_surface.services.changes import OPEN
from app.attack_surface.services.common import joined_as_written
from app.attack_surface.services.exposure import SEVERITIES
from app.attack_surface.services.port_software import RATINGS
from app.attack_surface.services.scope import IN_SCOPE
from app.attack_surface.utils.agent_matching import MATCHED
from app.db.universal_models import Agents
from app.threat_intel.services import epss_scores
from app.threat_intel.services import kev_list
from app.threat_intel.services.epss_scores import EpssScores
from app.threat_intel.services.kev_list import KevList

#: The most vulnerabilities a port's page lists of a piece of software.
MAX_LISTED = 500

#: What ``ServiceOut.vulnerable`` says.
LISTED, NOTHING, UNKNOWN = "listed", "none", "unknown"

#: ``CVE-2026-0002`` is a whole one, and not the beginning of ``CVE-2026-00021``.
_WHOLE_CVE = re.compile("CVE-[0-9]{4}-[0-9]{4,}")

AGENT_COLUMNS = (Agents.agent_id, Agents.hostname, Agents.os, Agents.criticality, Agents.wazuh_last_seen)
_SOFTWARE, _LINK, _VULNERABILITY = AttackSurfaceAgentSoftware, AttackSurfaceMatchSoftware, AttackSurfaceAgentVulnerability
#: The indexes by which a match's agent and its software are found.
_BY = {Agents: "PRIMARY", _LINK: "uq_attack_surface_match_software_match_software", _SOFTWARE: "PRIMARY"}


def no_findings() -> Dict[str, int]:
    return dict.fromkeys(SEVERITIES, 0)


def no_vulnerabilities() -> Dict[str, int]:
    return dict.fromkeys(RATINGS, 0)


def _rank(severity: Any) -> Any:
    """How bad a vulnerability's severity is, from 0 for the worst."""
    return case({rating: rank for rank, rating in enumerate(RATINGS)}, value=severity, else_=len(RATINGS) - 1)


# --- clauses about a port ---------------------------------------------------------------------------
#
# ``service_id``: the port's, in the query around.


def still_theirs(row: Any = AttackSurfaceAgentMatch) -> Any:
    """What joins a match, or what a person said, to its agent."""
    return and_(Agents.id == row.agent_row_id, Agents.customer_code == row.customer_code)


def has_agent(service_id: Any, *where: Any) -> Any:
    """Whether a port has an agent like that."""
    match, port = AttackSurfaceAgentMatch, aliased(AttackSurfaceService)
    found = joined_as_written(select(match.id), _BY).join(Agents, still_theirs()).join(port, port.id == match.service_id)
    return found.where(match.service_id == service_id, port.state == OPEN, *where).correlate(service_id.class_).exists()


def has_agent_called(service_id: Any, part: str) -> Any:
    """Whether a port has an agent with that in its name, in any case: MySQL tells ``WEB-01`` from ``web-01`` there."""
    return has_agent(service_id, func.lower(Agents.hostname).contains(part.lower(), autoescape=True))


def by_agent(service_id: Any) -> Dict[str, Any]:
    """The values of ``ServiceQuery.agent``: every port is one of them."""
    matched, any_agent = has_agent(service_id, AttackSurfaceAgentMatch.state == MATCHED), has_agent(service_id)
    return {"matched": matched, "suggested": and_(any_agent, not_(matched)), "none": not_(any_agent)}


def _with_software(query: Any) -> Any:
    """Matches, those that count, each with its software: a row without any for one whose software isn't known, or that
    nobody has looked at yet."""
    match = AttackSurfaceAgentMatch
    joined = joined_as_written(query, _BY).join(Agents, still_theirs()).outerjoin(_LINK, _LINK.match_id == match.id)
    return joined.outerjoin(_SOFTWARE, _SOFTWARE.id == _LINK.software_id).where(match.state == MATCHED)


def _has_software(service_id: Any, *where: Any) -> Any:
    """Whether there is software like that behind a port."""
    match, port = AttackSurfaceAgentMatch, aliased(AttackSurfaceService)
    found = _with_software(select(match.id).join(port, port.id == match.service_id))
    return found.where(match.service_id == service_id, port.state == OPEN, *where).correlate(service_id.class_).exists()


def is_called(part: str) -> Any:
    """Whether software has that in its name, or has that vulnerability: one whose CVE begins with it while it isn't a whole
    one."""
    cve = part.upper()
    if not cve.startswith("CVE-"):
        return func.lower(_SOFTWARE.name).contains(part.lower(), autoescape=True)
    that = _VULNERABILITY.cve == cve if _WHOLE_CVE.fullmatch(cve) else _VULNERABILITY.cve.startswith(cve, autoescape=True)
    return select(_VULNERABILITY.id).where(_VULNERABILITY.software_id == _SOFTWARE.id, that).correlate(_SOFTWARE).exists()


def is_that_cve(cve: str, part: str) -> bool:
    """Whether a search for ``part`` finds software for this CVE, as ``is_called`` does."""
    asked = part.upper()
    return cve == asked if _WHOLE_CVE.fullmatch(asked) else asked.startswith("CVE-") and cve.startswith(asked)


def has_software_called(service_id: Any, part: str) -> Any:
    """Whether there is software behind a port that ``is_called`` that."""
    return _has_software(service_id, is_called(part))


def _told(service_id: Any) -> Dict[str, Any]:
    """What is known of a port's vulnerabilities. None of it when no agent counts there."""
    listed = _has_software(service_id, _SOFTWARE.severity.is_not(None))
    unknown = _has_software(service_id, or_(_SOFTWARE.id.is_(None), _SOFTWARE.problem.is_not(None)))
    return {LISTED: listed, UNKNOWN: and_(unknown, not_(listed)), NOTHING: and_(_has_software(service_id), not_(or_(listed, unknown)))}


def by_vulnerability(service_id: Any) -> Dict[str, Any]:
    """The values of ``ServiceQuery.vulnerable``."""
    told = _told(service_id)
    return {
        "critical": _has_software(service_id, _SOFTWARE.severity == RATINGS[0]),
        "high": _has_software(service_id, _SOFTWARE.severity.in_(RATINGS[:2])),
        "any": told[LISTED],
        "none": told[NOTHING],
        "unknown": told[UNKNOWN],
    }


def worst_by_port(codes: List[str]) -> Any:
    """The highest EPSS score and the worst severity of what is listed behind each port that has any, for its order."""
    match = AttackSurfaceAgentMatch
    worst = _with_software(
        select(match.service_id, func.max(_SOFTWARE.epss).label("epss"), func.min(_rank(_SOFTWARE.severity)).label("rank")),
    )
    return worst.where(match.customer_code.in_(codes), _SOFTWARE.severity.is_not(None)).group_by(match.service_id).subquery()


async def count_vulnerable(session: AsyncSession, codes: List[str]) -> Dict[str, Dict[str, int]]:
    """Each customer's open ports with anything listed, by the worst of it."""
    asset, service, match = AttackSurfaceAsset, AttackSurfaceService, AttackSurfaceAgentMatch
    worst = select(match.customer_code, func.min(_rank(_SOFTWARE.severity)).label("rank")).join(service, service.id == match.service_id)
    worst = _with_software(worst.join(asset, asset.id == service.asset_id)).where(
        match.customer_code.in_(codes),
        service.state == OPEN,
        asset.scope == IN_SCOPE,
        _SOFTWARE.severity.is_not(None),
    )
    ports = worst.group_by(match.customer_code, match.service_id).subquery()
    counted = select(ports.c.customer_code, ports.c.rank, func.count()).group_by(ports.c.customer_code, ports.c.rank)
    found: Dict[str, Dict[str, int]] = defaultdict(no_vulnerabilities)
    for code, rank, count in (await session.execute(counted)).all():
        found[code][RATINGS[rank]] = count
    return found


class OpenPorts(NamedTuple):
    """The open ports of some customers, as far as scans still tell."""

    total: int
    #: Those of which it isn't known whether what answers there is vulnerable: no agent counts there, or it is ``UNKNOWN`` as
    #: ``_told`` says it.
    unknown: int
    #: And beside them those that no scan has looked at for long.
    unscanned: int


async def count_open(session: AsyncSession, codes: List[str], now: datetime) -> OpenPorts:
    asset, service, match = AttackSurfaceAsset, AttackSurfaceService, AttackSurfaceAgentMatch
    theirs, lately = (service.customer_code.in_(codes), service.state == OPEN, asset.scope == IN_SCOPE), scanned_lately(now)
    ports = select(func.count(), func.count(case((and_(*lately), 1)))).select_from(service).join(asset, asset.id == service.asset_id)
    behind = select(match.service_id).join(service, service.id == match.service_id).join(asset, asset.id == service.asset_id)
    listed = func.max(case((_SOFTWARE.severity.is_not(None), 1), else_=0))
    missing = func.max(case((or_(_SOFTWARE.id.is_(None), _SOFTWARE.problem.is_not(None)), 1), else_=0))
    known = _with_software(behind).where(*theirs, *lately).group_by(match.service_id).having(or_(listed == 1, missing == 0))
    every, total = (await session.execute(ports.where(*theirs))).one()
    told = (await session.execute(select(func.count()).select_from(known.subquery()))).scalar_one()
    return OpenPorts(total, total - told, every - total)


# --- what a list shows ------------------------------------------------------------------------------


def agent_ref(row: Any) -> AgentRef:
    """An agent, from its ``AGENT_COLUMNS``."""
    return AgentRef(agent_id=row.agent_id, hostname=row.hostname, os=row.os, criticality=row.criticality, last_seen=row.wazuh_last_seen)


async def read_behind(session: AsyncSession, service_ids: Iterable[Optional[int]]) -> Dict[Optional[int], Dict[str, Any]]:
    """What a list shows of each port that its row doesn't hold: its agents, those that count first, with their software,
    what is known of its vulnerabilities, and its open findings."""
    service, match, finding = AttackSurfaceService, AttackSurfaceAgentMatch, AttackSurfaceFinding
    wanted = sorted({service_id for service_id in service_ids if service_id is not None})
    behind: Dict[Optional[int], Dict[str, Any]] = defaultdict(
        lambda: {
            "agents": [],
            "open_findings": no_findings(),
            "vulnerable": None,
            "vulnerabilities": no_vulnerabilities(),
            "epss": None,
        },
    )
    if not wanted:
        return behind
    columns = (match.id, match.service_id, match.state, match.method, match.evidence, match.matched_at, match.confirmed_at)
    agents = joined_as_written(select(*columns, *AGENT_COLUMNS), _BY).join(Agents, still_theirs())
    agents = agents.join(service, service.id == match.service_id)
    agents = agents.where(match.service_id.in_(wanted), service.state == OPEN)
    counting: Dict[int, AgentMatch] = {}
    for row in (await session.execute(agents.order_by(match.state, Agents.hostname, Agents.id))).all():
        said = {name: getattr(row, name) for name in ("state", "method", "matched_at", "confirmed_at")}
        found = AgentMatch(agent=agent_ref(row), evidence=row.evidence or {}, **said)
        behind[row.service_id]["agents"].append(found)
        if row.state == MATCHED:
            counting[row.id] = found
    counted = select(finding.service_id, finding.severity, func.count()).where(finding.service_id.in_(wanted), finding.status == "open")
    for service_id, severity, count in (await session.execute(counted.group_by(finding.service_id, finding.severity))).all():
        behind[service_id]["open_findings"][severity] = count
    if counting:
        await _add_software(session, counting)
        await _add_vulnerabilities(session, wanted, behind)
    return behind


async def _add_software(session: AsyncSession, matches: Dict[int, AgentMatch]) -> None:
    """The software of each of these agents on its port, with how much Wazuh lists in it."""
    link, software = _LINK, _SOFTWARE
    columns = (software.id, software.name, software.version, software.packages, software.problem, software.epss, software.checked_at)
    links = select(link.match_id, link.method, link.evidence, link.problem.label("untraced"), *columns)
    links = links.outerjoin(software, software.id == link.software_id).where(link.match_id.in_(sorted(matches)))
    found: Dict[int, List[SoftwareOut]] = defaultdict(list)
    for row in (await session.execute(links.order_by(link.id))).all():
        one = SoftwareOut(
            id=row.id,
            name=row.name,
            version=row.version,
            packages=row.packages,
            method=row.method,
            evidence=row.evidence or {},
            problem=row.untraced or row.problem,
            vulnerabilities=no_vulnerabilities(),
            epss=row.epss,
            checked_at=row.checked_at,
        )
        matches[row.match_id].software.append(one)
        found[row.id or 0].append(one)
    listed = _VULNERABILITY
    counted = select(listed.software_id, listed.severity, func.count()).where(listed.software_id.in_(sorted(found)))
    for software_id, severity, count in (await session.execute(counted.group_by(listed.software_id, listed.severity))).all():
        for one in found[software_id]:
            one.vulnerabilities[severity] = count


async def _add_vulnerabilities(session: AsyncSession, service_ids: Sequence[int], behind: Dict[Optional[int], Dict[str, Any]]) -> None:
    """What is known of the vulnerabilities behind each port. A CVE that is in several of its programs counts once."""
    service, match = AttackSurfaceService, AttackSurfaceAgentMatch
    told = _told(service.id)
    known = select(service.id, case(*((clause, said) for said, clause in told.items()))).where(service.id.in_(service_ids))
    for service_id, said in (await session.execute(known)).all():
        behind[service_id]["vulnerable"] = said
    each = select(match.service_id, func.min(_rank(_VULNERABILITY.severity)).label("rank")).join(service, service.id == match.service_id)
    each = _with_software(each).join(_VULNERABILITY, _VULNERABILITY.software_id == _SOFTWARE.id)
    each = each.where(match.service_id.in_(service_ids), service.state == OPEN).group_by(match.service_id, _VULNERABILITY.cve).subquery()
    counted = select(each.c.service_id, each.c.rank, func.count()).group_by(each.c.service_id, each.c.rank)
    for service_id, rank, count in (await session.execute(counted)).all():
        behind[service_id]["vulnerabilities"][RATINGS[rank]] = count
    for found in behind.values():
        scores = [one.epss for agent in found["agents"] for one in agent.software if one.epss is not None]
        found["epss"] = max(scores, default=None)


class Exploitation(NamedTuple):
    """What CoPilot keeps of which vulnerabilities are exploited: FIRST's scores and CISA's list. None while it has none."""

    scores: Optional[EpssScores]
    known: Optional[KevList]

    def epss(self, cve: str) -> Optional[float]:
        score = self.scores.get(cve) if self.scores else None
        return score.epss if score else None

    def kev(self, cve: str) -> Optional[KevOut]:
        entry = self.known.entries.get(cve) if self.known else None
        return KevOut(added=entry.added, ransomware=entry.ransomware) if entry else None

    def has_kev(self, now: datetime) -> bool:
        """Whether it has CISA's list as it was within the last month: without that, one that isn't on it may be by now."""
        return self.known is not None and self.known.is_recent(now)


async def read_exploitation() -> Exploitation:
    """Never raises. MinIO can be asked for both, so nothing should be held meanwhile."""
    return Exploitation(*await asyncio.gather(epss_scores.current(), kev_list.current()))


async def list_vulnerabilities(session: AsyncSession, agents: Sequence[AgentMatch], now: datetime) -> bool:
    """Add to a port's software what Wazuh lists in it, as ``likeliest`` sorts it. False when CoPilot has no recent list of CISA's
    to compare that with."""
    software = {one.id: one for agent in agents for one in agent.software if one.id is not None}
    if not software:
        return True
    listed = _VULNERABILITY
    rows = (await session.execute(select(listed).where(listed.software_id.in_(sorted(software))))).scalars().all()
    for one in software.values():
        one.listed = []
    found = [(row.software_id, VulnerabilityOut.model_validate(row)) for row in rows]
    await session.commit()
    told = await read_exploitation()
    for software_id, one in found:
        one.epss, one.kev = told.epss(one.cve), told.kev(one.cve)
        software[software_id].listed.append(one)
    for one in software.values():
        one.listed = sorted(one.listed, key=likeliest)[:MAX_LISTED]
    return not found or told.has_kev(now)


def likeliest(one: Any) -> Any:
    """Sorts vulnerabilities: those known to be exploited first, then the likeliest to be, then the worst."""
    # A CVE without a score isn't one with a score of 0.
    return (one.kev is None, one.epss is None, -(one.epss or 0), RATINGS.index(one.severity), -(one.cvss or 0), one.cve)


def worst(one: Any) -> Any:
    """Sorts vulnerabilities: the worst first, then as ``likeliest`` does."""
    return (RATINGS.index(one.severity), *likeliest(one))


# --- what people said -------------------------------------------------------------------------------


async def read_decisions(session: AsyncSession, asset: AttackSurfaceAsset) -> List[AgentDecisionOut]:
    """What people said about an asset's agents."""
    decision = AttackSurfaceAgentDecision
    columns = (decision.transport, decision.port, decision.is_match, decision.decided_by_username, decision.decided_at)
    query = select(*columns, *AGENT_COLUMNS).join(Agents, still_theirs(decision)).where(decision.asset_id == asset.id)
    order = (decision.port, decision.transport, decision.is_match.desc(), Agents.hostname, Agents.id)
    return [
        AgentDecisionOut(
            agent=agent_ref(row),
            transport=row.transport or None,
            port=row.port if row.transport else None,
            is_match=row.is_match,
            decided_by_username=row.decided_by_username,
            decided_at=row.decided_at,
        )
        for row in (await session.execute(query.order_by(*order))).all()
    ]
