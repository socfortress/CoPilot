"""What to fix first (#1468): the exposures that the scans found and the vulnerable software behind the open ports, in the
order that ``utils/fixes.py`` gives them.

**None of it is stored.** A scan, a criticality or a confirmed agent counts the next time that somebody looks, and so does
CISA's list of known exploited vulnerabilities. An EPSS score does once the job has stored it with the software, within half an
hour.

**All of it is read to put it in order, but little of each.** Only what a page shows is then read in full.

**Facing the internet doesn't count twice.** Everything here does. A rule that makes each server Critical for it, as the one
that comes with CoPilot, would raise them all and put none before another. So an agent that has its level from the rules has
the one here that its other tags give it (``_levels``). A level that a person chose counts as it is.

**What nobody scans any more isn't in it**, as when scanning is switched off: CoPilot would never see that it was fixed.

**A port is under the exposure that says the most of it** (``Rule.includes``). A database that needs no password is open to the
internet as well, and one place in the list is enough to fix both.

**What isn't known never reads as fine**: the answer says of how many open ports CoPilot can't tell whether they are vulnerable, how
many it leaves out, and whether it has the scores and the list that the order goes by.
"""

import asyncio
import ipaddress
from collections import Counter
from collections import defaultdict
from datetime import datetime
from itertools import chain
from typing import Any
from typing import AsyncIterator
from typing import Collection
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Sequence
from typing import Set
from typing import Tuple

from sqlalchemy import and_
from sqlalchemy import case
from sqlalchemy import false
from sqlalchemy import func
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy import true
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.services.criticality_rules import levels_without
from app.agents.asset_context.utils.criticality import normalize_criticality
from app.agents.asset_context.utils.priority import PRIORITIES
from app.agents.asset_context.utils.priority import WEIGHT_CRITICAL
from app.agents.asset_context.utils.priority import WEIGHTS
from app.agents.asset_context.utils.priority import criticality_weight
from app.agents.asset_context.utils.software import EXPOSED
from app.agents.asset_context.utils.software import PUBLIC_IP
from app.attack_surface.models.attack_surface import AttackSurfaceAgentMatch
from app.attack_surface.models.attack_surface import AttackSurfaceAgentSoftware
from app.attack_surface.models.attack_surface import AttackSurfaceAgentVulnerability
from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceMatchSoftware
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.schema.inventory import AgentRef
from app.attack_surface.schema.inventory import AssetRef
from app.attack_surface.schema.inventory import FixAgent
from app.attack_surface.schema.inventory import FixOut
from app.attack_surface.schema.inventory import FixPlace
from app.attack_surface.schema.inventory import FixQuery
from app.attack_surface.schema.inventory import FixSoftware
from app.attack_surface.schema.inventory import KevOut
from app.attack_surface.schema.inventory import VulnerabilityOut
from app.attack_surface.services.agent_matching import scanned_lately
from app.attack_surface.services.behind import AGENT_COLUMNS
from app.attack_surface.services.behind import Exploitation
from app.attack_surface.services.behind import OpenPorts
from app.attack_surface.services.behind import agent_ref
from app.attack_surface.services.behind import count_open
from app.attack_surface.services.behind import is_called
from app.attack_surface.services.behind import is_that_cve
from app.attack_surface.services.behind import likeliest
from app.attack_surface.services.behind import no_vulnerabilities
from app.attack_surface.services.behind import read_exploitation
from app.attack_surface.services.behind import still_theirs
from app.attack_surface.services.behind import worst
from app.attack_surface.services.changes import OPEN
from app.attack_surface.services.common import in_turns
from app.attack_surface.services.common import joined_as_written
from app.attack_surface.services.exposure import RULES
from app.attack_surface.services.scope import IN_SCOPE
from app.attack_surface.utils.agent_matching import MATCHED
from app.attack_surface.utils.agent_matching import SUGGESTED
from app.attack_surface.utils.fixes import BY_EPSS
from app.attack_surface.utils.fixes import BY_KEV
from app.attack_surface.utils.fixes import BY_SEVERITY
from app.attack_surface.utils.fixes import EXPOSURE
from app.attack_surface.utils.fixes import Fix
from app.attack_surface.utils.fixes import Place
from app.attack_surface.utils.fixes import Software
from app.attack_surface.utils.fixes import exposures
from app.attack_surface.utils.fixes import is_asked_for
from app.attack_surface.utils.fixes import ranked
from app.attack_surface.utils.fixes import vulnerable
from app.db.universal_models import Agents
from app.db.universal_models import Customers
from app.threat_intel.services.kev_list import KevList

#: The most agents, ports and vulnerabilities a row names. The lists and pages have them all.
MAX_AGENTS, MAX_PLACES, MAX_LISTED = 10, 50, 3

#: What ``FixSoftware.listed_by`` says when it isn't a row's ``basis``.
SEARCH = "search"

#: The tags of a server that faces the internet.
FACING: FrozenSet[str] = frozenset({PUBLIC_IP[0], EXPOSED[0]})

_MEANWHILE = "Until then, let only those who need it reach the port."
UPDATE = f"Update it to a version that no longer has these vulnerabilities. {_MEANWHILE}"
UPDATE_WINDOWS = f"Install the latest Windows updates. {_MEANWHILE}"
#: And when attackers are known to exploit one of them.
LOOK = "Attackers may have got in already, so look for signs of that too."


class Listed(NamedTuple):
    fixes: List[FixOut]
    total: int
    priorities: Dict[str, int]
    ports: OpenPorts
    has_epss: bool
    has_kev: bool


class _Asked(NamedTuple):
    """What the filters ask for of a port."""

    #: What is searched for, in lower case, or nothing. And the triage of its address or name, any of these.
    part: str
    triage: Sequence[str]


class _Behind(NamedTuple):
    """The agents behind the ports."""

    #: Those that count on each port, by its id.
    counting: Dict[int, List[int]]
    #: Those that are searched for, by ``agents.id``. And the ports on which one of them is only suggested.
    asked: Set[int]
    maybe: Set[int]


class _Levels(NamedTuple):
    #: The criticality of each agent as it counts here, by ``agents.id``. None and a missing one are Not set.
    counting: Dict[int, Optional[str]]
    #: Those whose level doesn't count, since a rule gave it for facing the internet.
    facing: FrozenSet[int]

    def weight(self, row_id: int) -> int:
        return criticality_weight(self.counting.get(row_id))

    def heaviest(self, row: Fix) -> List[int]:
        """A row's agents, the most critical first."""
        return sorted(row.agents, key=lambda row_id: (-self.weight(row_id), row_id))

    def not_counting(self, row: Fix) -> Optional[int]:
        """The first of them whose level doesn't count."""
        return next((row_id for row_id in self.heaviest(row) if row_id in self.facing), None)


class _Found(NamedTuple):
    """All there is to fix, as ``utils/fixes.py`` takes it."""

    places: List[Place]
    software: List[Software]
    behind: _Behind
    levels: _Levels


async def list_fixes(session: AsyncSession, codes: List[str], query: FixQuery, now: datetime) -> Listed:
    """A page of what to fix, how much there is, and how much of each priority."""
    await session.commit()
    told = await read_exploitation()
    if not codes:
        return Listed([], 0, dict.fromkeys(PRIORITIES, 0), OpenPorts(0, 0, 0), True, True)
    asked = _Asked((query.q or "").lower(), query.triage)
    found = await _read(session, codes, asked, told.known, now)
    # Tens of thousands of rows would keep the event loop busy for a while.
    rows, priorities = await asyncio.to_thread(_rank, found, query)
    page = rows[query.offset : query.offset + query.limit]
    fixes = await _in_full(session, page, found, asked, told, now)
    # The order goes by the scores that the job stored, whether CoPilot can read them now or not.
    has_epss = not found.software or any(one.epss is not None for one in found.software)
    has_kev = not found.software or told.has_kev(now)
    return Listed(fixes, len(rows), priorities, await count_open(session, codes, now), has_epss, has_kev)


def _rank(found: _Found, query: FixQuery) -> Tuple[List[Fix], Dict[str, int]]:
    levels = found.levels.counting
    rows = [*exposures(found.places, found.behind.counting, levels), *vulnerable(found.software, levels)]
    return ranked([row for row in rows if row.hit and query.kind in (None, row.kind)], query.priority)


# --- all there is, to put it in order ---------------------------------------------------------------


async def _rows(session: AsyncSession, query: Any) -> AsyncIterator[Any]:
    """The rows of a long answer, with turns for the event loop. A session makes all of them before it gives the first."""
    async for row in in_turns(await (await session.connection()).execute(query)):
        yield row


async def _read(session: AsyncSession, codes: List[str], asked: _Asked, known: Optional[KevList], now: datetime) -> _Found:
    behind = await _read_agents(session, codes, asked.part)
    places = await _read_exposures(session, codes, asked, behind, now)
    software = await _read_software(session, codes, asked, known, now)
    return _Found(places, software, behind, await _levels(session, codes))


def _agent_called(part: str) -> Any:
    """Whether an agent has that in its name, in any case: MySQL tells ``WEB-01`` from ``web-01`` there."""
    return func.lower(Agents.hostname).contains(part, autoescape=True)


async def _read_agents(session: AsyncSession, codes: List[str], part: str) -> _Behind:
    match = AttackSurfaceAgentMatch
    counts, called = match.state == MATCHED, _agent_called(part) if part else false()
    query = select(match.service_id, match.agent_row_id, counts.label("counts"), called.label("called"))
    query = query.join(Agents, still_theirs()).where(match.customer_code.in_(codes), or_(counts, called))
    behind = _Behind(defaultdict(list), set(), set())
    async for row in _rows(session, query):
        if row.counts:
            behind.counting[row.service_id].append(row.agent_row_id)
        if row.called:
            behind.asked.add(row.agent_row_id)
            if not row.counts:
                behind.maybe.add(row.service_id)
    return behind


async def _read_exposures(session: AsyncSession, codes: List[str], asked: _Asked, behind: _Behind, now: datetime) -> List[Place]:
    asset, service, finding = AttackSurfaceAsset, AttackSurfaceService, AttackSurfaceFinding
    query = select(
        finding.id,
        finding.customer_code,
        finding.rule,
        finding.severity,
        finding.service_id,
        service.port,
        service.tls_cert_sha256,
        asset.value,
        asset.network["a"].label("a"),
        asset.network["aaaa"].label("aaaa"),
        asset.criticality,
        asset.triage_status,
    )
    query = joined_as_written(query).join(asset, asset.id == finding.asset_id).join(service, service.id == finding.service_id)
    query = query.where(finding.customer_code.in_(codes), finding.status == "open", asset.scope == IN_SCOPE, *scanned_lately(now))
    found = []
    async for row in _rows(session, query):
        rule = RULES.get(row.rule)
        triaged = not asked.triage or row.triage_status in asked.triage
        called = asked.part in row.value or asked.part in _title(row.rule).lower()
        found.append(
            Place(
                finding_id=row.id,
                customer_code=row.customer_code,
                rule=row.rule,
                severity=row.severity,
                service_id=row.service_id,
                port=row.port,
                asset=row.value,
                # DNS gives them in another order each time.
                address=min(row.a or row.aaaa or (), default=None),
                certificate=row.tls_cert_sha256 if rule and rule.of_certificate else None,
                criticality=row.criticality,
                triage=row.triage_status,
                hit=triaged and (called or not behind.asked.isdisjoint(behind.counting.get(row.service_id, ()))),
                maybe=triaged and row.service_id in behind.maybe,
            ),
        )
    included = {(place.service_id, RULES[place.rule].includes) for place in found if place.rule in RULES}
    return [place for place in found if (place.service_id, place.rule) not in included]


def _title(rule: str) -> str:
    return RULES[rule].title if rule in RULES else rule


def _on_ports(now: datetime, *columns: Any) -> Any:
    """Vulnerable software, a row for each open port that it answers on."""
    asset, service, match, link = AttackSurfaceAsset, AttackSurfaceService, AttackSurfaceAgentMatch, AttackSurfaceMatchSoftware
    software = AttackSurfaceAgentSoftware
    query = joined_as_written(select(*columns)).select_from(software).join(link, link.software_id == software.id)
    query = query.join(match, match.id == link.match_id).join(Agents, still_theirs())
    query = query.join(service, service.id == match.service_id).join(asset, asset.id == service.asset_id)
    there = match.state == MATCHED, service.state == OPEN, asset.scope == IN_SCOPE, *scanned_lately(now)
    return query.where(*there, software.severity.is_not(None))


def _hit(asked: _Asked) -> Any:
    """1 when the filters ask for what ``_on_ports`` reads on that port, or else 0."""
    asset, part = AttackSurfaceAsset, asked.part
    clauses = [asset.triage_status.in_(asked.triage)] if asked.triage else []
    if part:
        clauses.append(or_(_agent_called(part), asset.value.contains(part, autoescape=True), is_called(part)))
    return case((and_(true(), *clauses), 1), else_=0)


async def _read_exploited(session: AsyncSession, codes: List[str], known: Optional[KevList]) -> Set[int]:
    """The software in which Wazuh lists a vulnerability that is on CISA's list, by its id."""
    if known is None:
        return set()
    software, listed = AttackSurfaceAgentSoftware, AttackSurfaceAgentVulnerability
    query = joined_as_written(select(software.id).distinct(), {listed: "uq_attack_surface_agent_vulnerability_software_cve"})
    query = query.join(listed, listed.software_id == software.id)
    query = query.where(software.customer_code.in_(codes), listed.cve.in_(known.entries))
    return {row.id async for row in _rows(session, query)}


async def _read_software(session: AsyncSession, codes: List[str], asked: _Asked, known: Optional[KevList], now: datetime) -> List[Software]:
    exploited = await _read_exploited(session, codes, known)
    software = AttackSurfaceAgentSoftware
    query = _on_ports(
        now,
        software.id,
        software.customer_code,
        software.agent_row_id,
        software.name,
        software.severity,
        software.epss,
        software.packages.is_(None).label("windows"),
        func.max(case(WEIGHTS, value=AttackSurfaceAsset.criticality)).label("weight"),
        func.max(_hit(asked)).label("hit"),
    )
    query = query.where(software.customer_code.in_(codes)).group_by(software.id)
    return [
        Software(
            id=row.id,
            customer_code=row.customer_code,
            agent_row_id=row.agent_row_id,
            name=row.name,
            severity=row.severity,
            epss=row.epss,
            weight=row.weight,
            kev=row.id in exploited,
            windows=bool(row.windows),
            hit=bool(row.hit),
        )
        async for row in _rows(session, query)
    ]


async def _levels(session: AsyncSession, codes: List[str]) -> _Levels:
    """How critical the agents behind these customers' ports are, facing the internet aside."""
    match = AttackSurfaceAgentMatch
    behind = select(match.agent_row_id).where(match.customer_code.in_(codes), match.state == MATCHED)
    query = select(Agents.id, Agents.criticality).where(Agents.id.in_(behind), Agents.criticality.is_not(None))
    levels = dict((await session.execute(query)).all())
    others = await levels_without(FACING, list(levels), session)
    return _Levels({**levels, **others}, frozenset(others))


# --- a page in full ---------------------------------------------------------------------------------

_PLACE = (
    AttackSurfaceService.id.label("service_id"),
    AttackSurfaceService.transport,
    AttackSurfaceService.port,
    AttackSurfaceAsset.id.label("asset_id"),
    AttackSurfaceAsset.kind,
    AttackSurfaceAsset.value,
    AttackSurfaceAsset.scope,
    AttackSurfaceAsset.criticality,
    AttackSurfaceAsset.triage_status,
    AttackSurfaceAsset.triage_assignee,
)

#: ``Fix.key``.
Key = Tuple[str, int]


class _Ports(NamedTuple):
    """The ports of a row."""

    #: The first of them, and how many there are.
    shown: List[FixPlace]
    total: int
    #: Of their addresses and names that count, the first with the highest level: that level, and it. None twice when none does.
    most_critical: Tuple[Optional[str], Optional[str]]
    #: How many of them are on one with each triage status.
    triage: Dict[str, int]


class _Agents(NamedTuple):
    """The agents of a row."""

    #: The most critical one, then those that are searched for. When none counts, those that it could be. And how many there are.
    shown: List[FixAgent]
    total: int
    #: The level of the most critical one, as it counts here.
    level: Optional[str]
    #: The first whose level doesn't count, since a rule gave it for facing the internet.
    facing: Optional[AgentRef]


async def _in_full(
    session: AsyncSession,
    page: List[Fix],
    found: _Found,
    asked: _Asked,
    told: Exploitation,
    now: datetime,
) -> List[FixOut]:
    if not page:
        return []
    codes = {row.customer_code for row in page}
    names = await session.execute(select(Customers.customer_code, Customers.customer_name).where(Customers.customer_code.in_(codes)))
    called = dict(names.all())
    ports = {**await _exposed_ports(session, page, found.behind), **await _software_ports(session, page, asked, now)}
    agents = await _agents(session, page, found)
    software = await _software(session, page, asked.part, told)
    return [_out(row, called.get(row.customer_code), agents[row.key], ports[row.key], software.get(row.key)) for row in page]


def _out(row: Fix, customer_name: Optional[str], agents: _Agents, ports: _Ports, software: Optional[FixSoftware]) -> FixOut:
    if software is None:
        remediation = RULES[row.name].remediation if row.name in RULES else ""
    else:
        remediation = UPDATE if software.packages else UPDATE_WINDOWS
        if software.kev:
            remediation = f"{remediation} {LOOK}"
    # An agent has that level before an address or a name does.
    of_agent = bool(row.agents) and criticality_weight(agents.level) == row.weight
    criticality, criticality_of = (agents.level, None) if of_agent else ports.most_critical
    # Nothing moves what is Critical in any case.
    facing = agents.facing if row.weight != WEIGHT_CRITICAL else None
    return FixOut(
        id=row.id,
        kind=row.kind,
        customer_code=row.customer_code,
        customer_name=customer_name,
        priority=row.priority,
        start=PRIORITIES[row.start - 1],
        basis=row.basis,
        severity=row.severity,
        epss=row.epss,
        change=row.change,
        criticality=criticality,
        criticality_of=criticality_of,
        facing=facing,
        rule=row.name if software is None else None,
        title=_title(row.name) if software is None else None,
        software=software,
        remediation=remediation,
        agents=agents.shown,
        agents_total=agents.total,
        places=ports.shown,
        places_total=ports.total,
        triage=ports.triage,
    )


# --- its ports ---


def _by_number(value: str, port: int) -> Tuple[Any, ...]:
    """Sorts ports: those of addresses by their number, then those of names."""
    try:
        return 0, int(ipaddress.ip_address(value)), "", port
    except ValueError:
        return 1, 0, value, port


def _said(assets: Iterable[Tuple[str, Optional[str]]]) -> Tuple[Optional[str], Optional[str]]:
    """``_Ports.most_critical`` of these addresses and names, each with its level."""
    counting = [(normalize_criticality(level), value) for value, level in assets]
    return max(counting, key=lambda one: criticality_weight(one[0]), default=(None, None))


def _place(row: Any, **more: Any) -> FixPlace:
    asset = AssetRef(id=row.asset_id, kind=row.kind, value=row.value, scope=row.scope, criticality=row.criticality)
    its = {name: getattr(row, name) for name in ("service_id", "transport", "port", "triage_status", "triage_assignee")}
    return FixPlace(asset=asset, **its, **more)


async def _exposed_ports(session: AsyncSession, page: Sequence[Fix], behind: _Behind) -> Dict[Key, _Ports]:
    """The ports of the exposures, each with what was found there."""
    asset, service, finding = AttackSurfaceAsset, AttackSurfaceService, AttackSurfaceFinding
    ports: Dict[Key, _Ports] = {}
    first: Dict[int, Key] = {}
    for row in page:
        if row.kind == EXPOSURE:
            places = sorted(row.places, key=lambda place: (not is_asked_for(place, row.agents), *_by_number(place.asset, place.port)))
            # Without a level, one only counts while no agent does there.
            counting = [place for place in places if place.criticality or not behind.counting.get(place.service_id)]
            said = _said((place.asset, place.criticality) for place in counting)
            ports[row.key] = _Ports([], len(places), said, Counter(place.triage for place in places))
            first.update((place.finding_id, row.key) for place in places[:MAX_PLACES])
    if first:
        query = joined_as_written(select(finding.id, finding.severity, finding.evidence, finding.opened_at, *_PLACE))
        query = query.join(asset, asset.id == finding.asset_id).join(service, service.id == finding.service_id)
        rows = {row.id: row for row in (await session.execute(query.where(finding.id.in_(first)))).all()}
        for finding_id, key in first.items():
            row = rows[finding_id]
            ports[key].shown.append(_place(row, severity=row.severity, evidence=row.evidence, opened_at=row.opened_at))
    return ports


async def _software_ports(session: AsyncSession, page: Sequence[Fix], asked: _Asked, now: datetime) -> Dict[Key, _Ports]:
    software = AttackSurfaceAgentSoftware
    keys = {software_id: row.key for row in page for software_id in row.software}
    if not keys:
        return {}
    query = _on_ports(now, software.id, _hit(asked).label("hit"), *_PLACE).where(software.id.in_(keys))
    each: Dict[Key, Dict[int, Any]] = defaultdict(dict)
    for row in (await session.execute(query)).all():
        its = each[keys[row.id]]
        # Two parts of Windows can answer on one port, and the filters ask for one of them.
        if row.hit or row.service_id not in its:
            its[row.service_id] = row
    ports = {}
    for key, its in each.items():
        rows = sorted(its.values(), key=lambda row: (not row.hit, *_by_number(row.value, row.port)))
        said = _said((row.value, row.criticality) for row in rows)
        ports[key] = _Ports([_place(row) for row in rows[:MAX_PLACES]], len(rows), said, Counter(row.triage_status for row in rows))
    return ports


# --- its agents, and its software ---


async def _agents(session: AsyncSession, page: Sequence[Fix], found: _Found) -> Dict[Key, _Agents]:
    levels, asked = found.levels, found.behind.asked
    confirmed = [row for row in page if row.agents]
    first: Dict[Key, List[int]] = {}
    for row in confirmed:
        heaviest, *others = levels.heaviest(row)
        first[row.key] = [heaviest, *sorted(others, key=lambda row_id: row_id not in asked)][:MAX_AGENTS]
    facing = {row.key: levels.not_counting(row) for row in confirmed}
    wanted = {*chain(*first.values()), *facing.values()} - {None}
    query = select(Agents.id, *AGENT_COLUMNS).where(Agents.id.in_(wanted))
    known = {row.id: agent_ref(row) for row in (await session.execute(query)).all()}
    agents = await _could_be(session, [row for row in page if not row.agents], asked)
    for row in confirmed:
        shown = [FixAgent(agent=known[row_id], state=MATCHED) for row_id in first[row.key]]
        level = normalize_criticality(levels.counting.get(first[row.key][0]))
        agents[row.key] = _Agents(shown, len(row.agents), level, known.get(facing[row.key]))
    return agents


async def _could_be(session: AsyncSession, rows: Sequence[Fix], asked: Set[int]) -> Dict[Key, _Agents]:
    """The agents that are only suggested, of rows on whose ports none counts."""
    match = AttackSurfaceAgentMatch
    found: Dict[Key, Dict[int, FixAgent]] = {row.key: {} for row in rows}
    on: Dict[int, List[Key]] = defaultdict(list)
    for row in rows:
        for place in row.places:
            on[place.service_id].append(row.key)
    if on:
        query = select(match.service_id, Agents.id, *AGENT_COLUMNS).join(Agents, still_theirs())
        query = query.where(match.service_id.in_(on), match.state == SUGGESTED).order_by(Agents.hostname, Agents.id)
        for agent in sorted((await session.execute(query)).all(), key=lambda agent: agent.id not in asked):
            for key in on[agent.service_id]:
                found[key][agent.id] = FixAgent(agent=agent_ref(agent), state=SUGGESTED)
    return {key: _Agents(list(its.values())[:MAX_AGENTS], len(its), None, None) for key, its in found.items()}


class _Vulnerability(NamedTuple):
    """What ``likeliest`` and ``worst`` go by."""

    id: int
    cve: str
    severity: str
    cvss: Optional[float]
    epss: Optional[float]
    kev: Optional[KevOut]


def _picked(row: Fix, found: Collection[_Vulnerability], part: str) -> Tuple[str, List[_Vulnerability]]:
    """The vulnerabilities to name of a row, and what they are the first by: the search, or what the row's start goes by."""
    asked = [one for one in found if is_that_cve(one.cve, part)]
    if asked:
        return SEARCH, sorted(asked, key=likeliest)[:MAX_LISTED]
    if row.basis == BY_KEV:
        return BY_KEV, sorted((one for one in found if one.kev), key=likeliest)[:MAX_LISTED]
    # The highest score is stored with the software, and whose it is can't be told while the scores can't be read.
    if row.basis == BY_EPSS and any(one.epss is not None for one in found):
        return BY_EPSS, sorted(found, key=likeliest)[:MAX_LISTED]
    return BY_SEVERITY, sorted(found, key=worst)[:MAX_LISTED]


async def _software(session: AsyncSession, page: Sequence[Fix], part: str, told: Exploitation) -> Dict[Key, FixSoftware]:
    """What the rows of vulnerable software are about, with how much Wazuh lists in it and the first of that."""
    rows = {software_id: row for row in page for software_id in row.software}
    if not rows:
        return {}
    software, listed = AttackSurfaceAgentSoftware, AttackSurfaceAgentVulnerability
    # A CVE can be about several parts of Windows.
    found: Dict[Key, Dict[str, _Vulnerability]] = defaultdict(dict)
    columns = (listed.id, listed.software_id, listed.cve, listed.severity, listed.cvss)
    async for one in _rows(session, select(*columns).where(listed.software_id.in_(rows))):
        its = _Vulnerability(one.id, one.cve, one.severity, one.cvss, told.epss(one.cve), told.kev(one.cve))
        found[rows[one.software_id].key][one.cve] = its
    parts: Dict[Key, List[Any]] = defaultdict(list)
    query = select(software.id, software.name, software.version, software.packages).where(software.id.in_(rows))
    for one in (await session.execute(query.order_by(software.name, software.id))).all():
        parts[rows[one.id].key].append(one)
    picked = {row.key: _picked(row, found[row.key].values(), part) for row in rows.values()}
    first = [one.id for _, its in picked.values() for one in its]
    in_full = {one.id: one for one in (await session.execute(select(listed).where(listed.id.in_(first)))).scalars()}
    shown = {}
    for key, (listed_by, its) in picked.items():
        counts = no_vulnerabilities()
        for one in found[key].values():
            counts[one.severity] += 1
        shown[key] = FixSoftware(
            names=[one.name for one in parts[key]],
            version=parts[key][0].version,
            packages=parts[key][0].packages,
            vulnerabilities=counts,
            kev=sum(one.kev is not None for one in found[key].values()),
            listed=[VulnerabilityOut.model_validate(in_full[one.id]).model_copy(update={"epss": one.epss, "kev": one.kev}) for one in its],
            listed_by=listed_by,
        )
    return shown
