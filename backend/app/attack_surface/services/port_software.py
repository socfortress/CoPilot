"""The software that answers on the open ports of matched agents, and what Wazuh lists as vulnerable in it (#1468):
stored, and kept up to date. Nothing else writes ``attack_surface_agent_software``, ``attack_surface_match_software``
and ``attack_surface_agent_vulnerability``.

The rules are ``utils/port_software.py``'s, and ``software_facts.py`` reads Wazuh for them.

- **Only an agent that counts** (``matched``) has software here, on the ports that are open.
- **Software is an agent's, not a port's**: hundreds of websites can be one web server. A port only says which of it
  answers there, or why that isn't known.
- **An agent is brought up to date as a whole**, or not at all. Wazuh is read before anything is locked, and the locked
  part looks again at what is stored by then. An agent with a port that was matched meanwhile is left to whoever matched
  it: they read Wazuh later than this run did.
- **One agent never holds up the rest**: what can't be read is left for the next run with the agents that were read
  together with it, and what the database doesn't take with that agent alone.
- **Locks on MySQL, in the order of ``agent_matching.py``**: the customers' settings (shared), the assets, the agents
  (shared), and last these tables, each in the order of their ids. What another transaction holds is left for the next
  run.
- **Only what changes is written.** What still holds gets its date once a day, and its EPSS score when that changes.
- **What is new is written first, and what goes is deleted last**: MySQL locks the gaps around what a transaction deletes,
  and two that then both wanted to insert there would wait for each other.

``find_software`` is the last part of the job. After a person's word on a port, ``follow_software`` does the same for its
agents at once.
"""

import asyncio
import hashlib
import json
import unicodedata
from collections import Counter
from dataclasses import dataclass
from dataclasses import field
from dataclasses import replace
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Collection
from typing import Dict
from typing import List
from typing import Mapping
from typing import NamedTuple
from typing import Optional
from typing import Sequence
from typing import Set
from typing import Tuple

from loguru import logger
from sqlalchemy import bindparam
from sqlalchemy import insert
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.exc import DataError
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.services.inventory import Pair
from app.agents.asset_context.utils.text import reported
from app.agents.vulnerabilities.services.findings import indexer
from app.attack_surface.models.attack_surface import AttackSurfaceAgentMatch
from app.attack_surface.models.attack_surface import AttackSurfaceAgentSoftware
from app.attack_surface.models.attack_surface import AttackSurfaceAgentVulnerability
from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceMatchSoftware
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.services.agent_facts import read_fleet
from app.attack_surface.services.agent_matching import ASK_SECONDS
from app.attack_surface.services.agent_matching import LOCK_WAIT_SECONDS
from app.attack_surface.services.agent_matching import Moved
from app.attack_surface.services.agent_matching import _settings_ids
from app.attack_surface.services.agent_matching import _there
from app.attack_surface.services.agent_matching import lock_agents
from app.attack_surface.services.agent_matching import lock_customer
from app.attack_surface.services.changes import OPEN
from app.attack_surface.services.common import delete_by_id
from app.attack_surface.services.common import in_turns
from app.attack_surface.services.common import locked_by_id
from app.attack_surface.services.common import naive_now
from app.attack_surface.services.findings import batches
from app.attack_surface.services.scope import IP
from app.attack_surface.services.software_facts import AGENTS
from app.attack_surface.services.software_facts import SEVERITIES
from app.attack_surface.services.software_facts import TEXT_MAX
from app.attack_surface.services.software_facts import Known
from app.attack_surface.services.software_facts import read_software
from app.attack_surface.utils.agent_matching import MATCHED
from app.attack_surface.utils.agent_matching import VIA
from app.attack_surface.utils.port_software import AMBIGUOUS
from app.attack_surface.utils.port_software import NO_DATA
from app.attack_surface.utils.port_software import Listed
from app.attack_surface.utils.port_software import Seen
from app.attack_surface.utils.port_software import Software
from app.attack_surface.utils.port_software import Traced
from app.attack_surface.utils.port_software import versions
from app.db.lock_wait import can_skip_locked
from app.db.lock_wait import is_lock_conflict
from app.db.lock_wait import lock_wait
from app.db.universal_models import Agents as AgentRow
from app.threat_intel.services import epss_scores
from app.threat_intel.services.epss_scores import EpssScores

#: Agents in one transaction.
CHUNK = 50
#: After how many reads of Wazuh in a row that fail a run gives up.
GIVE_UP_AFTER = 3
#: How often software that still holds gets a new date.
CONFIRMED_EVERY = timedelta(days=1)
#: How many of its packages are named.
MAX_PACKAGES = 10
DESCRIPTION_MAX = 500
#: A vulnerability that nobody has rated yet.
UNRATED = "unrated"
#: How bad a vulnerability can be, the worst first.
RATINGS = (*SEVERITIES, UNRATED)
#: How a scan tells what it recognised from a guess by the port's number.
PROBED = "probed"

#: Control and invisible characters, which a description has no use for.
_UNSEEN = frozenset({"Cc", "Cf", "Cs", "Co", "Zl", "Zp"})

_SOFTWARE, _LINK, _VULNERABILITY = AttackSurfaceAgentSoftware, AttackSurfaceMatchSoftware, AttackSurfaceAgentVulnerability


class Found(NamedTuple):
    #: Ports with an agent that counts, and those whose software is all known.
    ports: int
    known: int
    #: Agents whose software or vulnerabilities changed, and those left for the next run.
    changed: int
    failed: int


@dataclass
class _Agent:
    """An agent with open ports, or with software from when it had one."""

    code: str
    #: Match -> what the scan saw there.
    ports: Dict[int, Seen] = field(default_factory=dict)
    #: The assets with these ports, and those with a port something is stored of.
    assets: Set[int] = field(default_factory=set)


@dataclass
class _Wanted:
    """What has to be stored of an agent."""

    #: Identity -> its columns, and its vulnerabilities'.
    software: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    vulnerabilities: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)
    epss: Dict[str, Optional[float]] = field(default_factory=dict)
    #: Match -> what answers there: identity -> how that was found out, and None -> why it isn't known, or not all of it.
    links: Dict[int, Dict[Optional[str], Dict[str, Any]]] = field(default_factory=dict)

    def among(self, matches: Collection[int]) -> "_Wanted":
        """Without the other matches, and the software that only they have."""
        links = {match_id: theirs for match_id, theirs in self.links.items() if match_id in matches}
        left = {identity for theirs in links.values() for identity in theirs}
        return replace(self, links=links, software={identity: row for identity, row in self.software.items() if identity in left})


@dataclass
class _Changes:
    """What some agents' stored software needs."""

    #: The agents something other than a date or a score is written for.
    agents: Set[int] = field(default_factory=set)
    #: ``(agent, identity)`` that isn't stored, or is stored under this id and isn't right.
    added: List[Tuple[int, str]] = field(default_factory=list)
    rewritten: Dict[int, Tuple[int, str]] = field(default_factory=dict)
    removed: List[int] = field(default_factory=list)
    #: ``(agent, match, identity)`` that has no link yet, or whose link, with this id, says something else.
    links_added: List[Tuple[int, int, Optional[str]]] = field(default_factory=list)
    links_rewritten: Dict[int, Tuple[int, int, Optional[str]]] = field(default_factory=dict)
    links_removed: List[int] = field(default_factory=list)
    #: Software that still holds, with its score.
    confirmed: List[Dict[str, Any]] = field(default_factory=list)


# --- what there is to do --------------------------------------------------------------------------------


async def _read_ports(session: AsyncSession, among: Optional[Collection[int]]) -> Dict[int, _Agent]:
    """The agents that count on an open port, by ``agents.id``, and those with anything stored."""
    asset, service, match = AttackSurfaceAsset, AttackSurfaceService, AttackSurfaceAgentMatch
    agents: Dict[int, _Agent] = {}
    seen = (service.transport, service.port, service.method.label("scanned"), service.name, service.product)
    counted = (
        select(
            match.id,
            match.agent_row_id,
            match.customer_code,
            match.evidence,
            asset.id.label("asset_id"),
            asset.kind,
            asset.value,
            *seen,
        )
        .join(service, service.id == match.service_id)
        .join(asset, asset.id == service.asset_id)
        .join(AgentRow, AgentRow.id == match.agent_row_id)
        .where(match.state == MATCHED, service.state == OPEN, *_there(), AgentRow.customer_code == match.customer_code)
    )
    linked = select(match.agent_row_id, match.customer_code, service.asset_id).join(service, service.id == match.service_id)
    linked = linked.join(_LINK, _LINK.match_id == match.id)
    stored = select(_SOFTWARE.agent_row_id, _SOFTWARE.customer_code)
    if among is not None:
        counted, linked = (query.where(match.agent_row_id.in_(sorted(among))) for query in (counted, linked))
        stored = stored.where(_SOFTWARE.agent_row_id.in_(sorted(among)))
    async for row in in_turns(await session.execute(counted.order_by(match.id))):
        agent = agents.setdefault(row.agent_row_id, _Agent(row.customer_code))
        agent.ports[row.id] = _seen(row)
        agent.assets.add(row.asset_id)
    async for row in in_turns(await session.execute(linked.distinct())):
        agents.setdefault(row.agent_row_id, _Agent(row.customer_code)).assets.add(row.asset_id)
    async for row in in_turns(await session.execute(stored.distinct())):
        agents.setdefault(row.agent_row_id, _Agent(row.customer_code))
    return agents


def _seen(row: Any) -> Seen:
    # A website is at the address its agent was taken from. When a person named the agent, nothing says which.
    address = row.value if row.kind == IP else str((row.evidence or {}).get(VIA) or "")
    recognised = (row.name or "", row.product or "") if row.scanned == PROBED else ("", "")
    return Seen(address, (row.transport, row.port), *recognised)


# --- what it comes to -----------------------------------------------------------------------------------


def _plain(value: str, limit: int) -> str:
    """As it is written, but for what no database takes."""
    return value.encode("utf-8", "replace").decode()[:limit]


def shortened(text: str) -> str:
    """A description as one line, without characters nobody sees, cut where it gets long."""
    line = " ".join(text.split())
    if not line.isprintable():
        line = " ".join("".join(ch for ch in line if unicodedata.category(ch) not in _UNSEEN).split())
    return line if len(line) <= DESCRIPTION_MAX else f"{line[:DESCRIPTION_MAX - 1].rstrip()}…"


def _vulnerability(one: Listed) -> Dict[str, Any]:
    return {
        "cve": one.cve,
        "severity": one.severity or UNRATED,
        "cvss": one.cvss,
        "package_name": _plain(one.package, TEXT_MAX),
        "package_version": _plain(one.version, TEXT_MAX) or None,
        "fixed_in": _plain(one.fixed_in or "", TEXT_MAX) or None,
        "description": shortened(one.description) or None,
        "detected_at": one.detected_at,
    }


def _columns(software: Software, listed: Sequence[Listed], known: Known) -> Dict[str, Any]:
    severities = {one.severity or UNRATED for one in listed}
    # What Windows has is as old as Windows is.
    version = known.version if software.part else ", ".join(versions(software, listed))
    packages = [{"name": reported(one.name, TEXT_MAX), "version": reported(one.version, TEXT_MAX)} for one in software.packages]
    return {
        "name": reported(software.name, TEXT_MAX) or "?",
        "version": reported(version, TEXT_MAX) or None,
        "packages": None if software.part else packages[:MAX_PACKAGES],
        "problem": None if known.any_listed else NO_DATA,
        "severity": next((rating for rating in RATINGS if rating in severities), None),
    }


def _wanted(agent: _Agent, known: Known, scores: Optional[EpssScores]) -> _Wanted:
    wanted = _Wanted()
    for identity, software in known.software.items():
        listed = known.listed[identity]
        columns, vulnerabilities = _columns(software, listed, known), [_vulnerability(one) for one in listed]
        told = json.dumps([columns, vulnerabilities], default=str, sort_keys=True)
        wanted.software[identity] = {**columns, "digest": hashlib.sha256(told.encode()).hexdigest()}
        wanted.vulnerabilities[identity] = vulnerabilities
        found = [score.epss for score in (scores.get(one.cve) for one in listed) if score] if scores else []
        wanted.epss[identity] = max(found, default=None)
    for match_id, seen in agent.ports.items():
        traced = known.ports[seen]
        links = wanted.links[match_id] = {}
        for one in traced.software:
            links[one.identity] = {"method": one.method, "problem": None, "evidence": one.evidence}
        if traced.problem:
            links[None] = {"method": None, "problem": traced.problem, "evidence": traced.evidence}
    return wanted


# --- storing it -----------------------------------------------------------------------------------------


async def _changes(session: AsyncSession, agents: Mapping[int, _Agent], wanted: Mapping[int, _Wanted], now: datetime) -> _Changes:
    """What has to change for what is stored of these agents to be right."""
    software: Dict[int, Dict[str, Any]] = {row_id: {} for row_id in agents}
    identities: Dict[int, str] = {}
    columns = (_SOFTWARE.id, _SOFTWARE.agent_row_id, _SOFTWARE.customer_code, _SOFTWARE.identity)
    held = select(*columns, _SOFTWARE.digest, _SOFTWARE.epss, _SOFTWARE.checked_at).where(_SOFTWARE.agent_row_id.in_(list(agents)))
    for row in (await session.execute(held)).all():
        software[row.agent_row_id][row.identity], identities[row.id] = row, row.identity
    match = AttackSurfaceAgentMatch
    links: Dict[int, List[Any]] = {row_id: [] for row_id in agents}
    linked = select(_LINK, match.agent_row_id).join(match, match.id == _LINK.match_id).where(match.agent_row_id.in_(list(agents)))
    for row in (await session.execute(linked.execution_options(populate_existing=True))).all():
        links[row.agent_row_id].append(row[0])

    changes = _Changes()
    for row_id, agent in agents.items():
        if _compare(row_id, agent, wanted.get(row_id) or _Wanted(), software[row_id], links[row_id], identities, now, changes):
            changes.agents.add(row_id)
    return changes


def _compare(
    row_id: int,
    agent: _Agent,
    wanted: _Wanted,
    software: Mapping[str, Any],
    links: Sequence[AttackSurfaceMatchSoftware],
    identities: Mapping[int, str],
    now: datetime,
    changes: _Changes,
) -> bool:
    """Whether anything but a date or a score has to be written for an agent."""
    changed = False
    for identity, columns in wanted.software.items():
        row, epss = software.get(identity), wanted.epss[identity]
        if row is None:
            changes.added.append((row_id, identity))
        elif (row.digest, row.customer_code) != (columns["digest"], agent.code):
            changes.rewritten[row.id] = (row_id, identity)
        else:
            if row.epss != epss or now - row.checked_at >= CONFIRMED_EVERY:
                changes.confirmed.append({"id": row.id, "epss": epss, "checked_at": now})
            continue
        changed = True
    gone = [row.id for identity, row in software.items() if identity not in wanted.software]
    changes.removed += gone
    linked: Set[Tuple[int, Optional[str]]] = set()
    for link in links:
        identity = identities.get(link.software_id, "") if link.software_id else None
        right = wanted.links.get(link.match_id, {}).get(identity)
        if right is None or (link.match_id, identity) in linked:
            changes.links_removed.append(link.id)
            changed = True
            continue
        linked.add((link.match_id, identity))
        if right != {"method": link.method, "problem": link.problem, "evidence": link.evidence or {}}:
            changes.links_rewritten[link.id] = (row_id, link.match_id, identity)
            changed = True
    for match_id, theirs in wanted.links.items():
        missing = [identity for identity in theirs if (match_id, identity) not in linked]
        changes.links_added += [(row_id, match_id, identity) for identity in missing]
        changed = changed or bool(missing)
    return changed or bool(gone)


async def _confirm(session: AsyncSession, confirmed: List[Dict[str, Any]]) -> None:
    """Give software that still holds its date and its score. The agents aren't locked for this. What another transaction is
    writing or deleting is left to it: with some of the rows in hand, this one must never wait for the others."""
    table = _SOFTWARE.__table__
    dated = update(table).where(table.c.id == bindparam("its_id")).values(epss=bindparam("score"), checked_at=bindparam("at"))
    skip = await can_skip_locked(session)
    for batch in batches(sorted(confirmed, key=lambda row: row["id"])):
        free = locked_by_id(select(_SOFTWARE.id), _SOFTWARE, [row["id"] for row in batch], skip_locked=skip)
        held = set((await session.execute(free)).scalars())
        rows = [{"its_id": row["id"], "score": row["epss"], "at": row["checked_at"]} for row in batch if row["id"] in held]
        if rows:
            # Not the ORM's update by primary key, which wants every row to be there.
            await (await session.connection()).execute(dated, rows)


async def _write(
    session: AsyncSession,
    agents: Mapping[int, _Agent],
    wanted: Mapping[int, _Wanted],
    changes: _Changes,
    now: datetime,
) -> None:
    """Store the changes, in a transaction that has the agents' assets locked. What is new goes in in the order of its table's
    unique index, as everyone's does, and what goes is deleted last."""

    def row(row_id: int, identity: str) -> Dict[str, Any]:
        mine = wanted[row_id]
        return {**mine.software[identity], "customer_code": agents[row_id].code, "epss": mine.epss[identity], "checked_at": now}

    def answer(row_id: int, match_id: int, identity: Optional[str]) -> Dict[str, Any]:
        software_id = ids[(row_id, identity)] if identity else None
        return {"match_id": match_id, "software_id": software_id, **wanted[row_id].links[match_id][identity]}

    await _insert(session, _SOFTWARE, [{"agent_row_id": its[0], "identity": its[1], **row(*its)} for its in sorted(changes.added)])
    await _update(session, _SOFTWARE, [{"id": software_id, **row(*its)} for software_id, its in changes.rewritten.items()])

    stored = select(_SOFTWARE.id, _SOFTWARE.agent_row_id, _SOFTWARE.identity).where(_SOFTWARE.agent_row_id.in_(sorted(changes.agents)))
    ids = {(one.agent_row_id, one.identity): one.id for one in (await session.execute(stored)).all()}
    links = [answer(*its) for its in changes.links_added]
    await _insert(session, _LINK, sorted(links, key=lambda link: (link["match_id"], link["software_id"] or 0)))
    await _update(session, _LINK, [{"id": link_id, **answer(*its)} for link_id, its in changes.links_rewritten.items()])

    before = await _read_vulnerabilities(session, changes.rewritten)
    added, changed = [], []
    for row_id, identity in (*changes.added, *changes.rewritten.values()):
        software_id = ids[(row_id, identity)]
        for one in wanted[row_id].vulnerabilities[identity]:
            its = before.pop((software_id, one["cve"]), None)
            if its is None:
                added.append({"software_id": software_id, **one})
            elif any(its[name] != value for name, value in one.items()):
                changed.append({"id": its["id"], **one})
    await _insert(session, _VULNERABILITY, sorted(added, key=lambda one: (one["software_id"], one["cve"])))
    await _update(session, _VULNERABILITY, changed)

    await delete_by_id(session, _VULNERABILITY, [its["id"] for its in before.values()])
    await delete_by_id(session, _LINK, changes.links_removed)
    await delete_by_id(session, _SOFTWARE, changes.removed)


async def _insert(session: AsyncSession, model: Any, rows: List[Dict[str, Any]]) -> None:
    for batch in batches(rows):
        await session.execute(insert(model.__table__), batch)


async def _update(session: AsyncSession, model: Any, rows: List[Dict[str, Any]]) -> None:
    for batch in batches(sorted(rows, key=lambda row: row["id"])):
        await session.execute(update(model), batch)


async def _read_vulnerabilities(session: AsyncSession, software: Collection[int]) -> Dict[Tuple[int, str], Mapping[str, Any]]:
    """What is stored of this software's, by its id and the CVE."""
    table = _VULNERABILITY.__table__
    found: Dict[Tuple[int, str], Mapping[str, Any]] = {}
    for batch in batches(sorted(software)):
        async for row in in_turns((await session.execute(select(table).where(table.c.software_id.in_(batch)))).mappings()):
            found[(row["software_id"], row["cve"])] = row
    return found


async def _store(
    session: AsyncSession,
    agents: Mapping[int, _Agent],
    wanted: Mapping[int, _Wanted],
    settings_ids: Mapping[str, int],
    now: datetime,
) -> int:
    """Bring what is stored of these agents up to date. Returns for how many something changed."""
    changes = await _changes(session, agents, wanted, now)
    await _confirm(session, changes.confirmed)
    await session.commit()
    if not changes.agents:
        return 0
    agents = {row_id: agents[row_id] for row_id in changes.agents}
    async with lock_wait(session, LOCK_WAIT_SECONDS):
        codes = {agent.code for agent in agents.values()}
        for settings_id in sorted(settings_ids[code] for code in codes if code in settings_ids):
            await lock_customer(session, settings_id)
        asset = AttackSurfaceAsset
        for batch in batches(sorted({asset_id for agent in agents.values() for asset_id in agent.assets})):
            await session.execute(locked_by_id(select(asset.id), asset, batch))
        await lock_agents(session, {row_id: agent.code if agent.ports else None for row_id, agent in agents.items()})
        # A port may have closed since, or a person have said that another agent answers on it.
        there = await _read_ports(session, agents)
        agents = {row_id: one for row_id, one in agents.items() if row_id not in there or there[row_id].ports.keys() <= one.ports.keys()}
        ports = {row_id: there[row_id].ports if row_id in there else {} for row_id in agents.keys() & wanted.keys()}
        wanted = {row_id: wanted[row_id].among(theirs) for row_id, theirs in ports.items()}
        changes = await _changes(session, agents, wanted, now)
        await _write(session, agents, wanted, changes, now)
    await session.commit()
    return len(changes.agents)


# --- the job --------------------------------------------------------------------------------------------


async def _work_out(
    client: Any,
    agents: Mapping[int, _Agent],
    fleet: Mapping[int, Pair],
    alone: Collection[Pair],
    scores: Optional[EpssScores],
    seconds: Optional[int],
) -> Dict[int, _Wanted]:
    """What has to be stored of these agents. ``fleet``: how Wazuh names each, and ``alone`` the names that only one has."""
    pairs = {row_id: fleet[row_id] for row_id, agent in agents.items() if agent.ports and row_id in fleet}
    asked = {pair: set(agents[row_id].ports.values()) for row_id, pair in pairs.items() if pair in alone}
    told = await asyncio.wait_for(read_software(client, asked), seconds) if asked else {}
    wanted: Dict[int, _Wanted] = {}
    for row_id, pair in pairs.items():
        found = told.get(pair) or Known(ports=dict.fromkeys(agents[row_id].ports.values(), Traced(problem=AMBIGUOUS)))
        wanted[row_id] = _wanted(agents[row_id], found, scores)
        await asyncio.sleep(0)
    return wanted


async def _store_each(
    session: AsyncSession,
    agents: Mapping[int, _Agent],
    wanted: Mapping[int, _Wanted],
    settings_ids: Mapping[str, int],
    now: datetime,
) -> Tuple[int, int]:
    """Store what these agents need, some of them at a time. Returns for how many something changed, and how many are left
    for the next run."""
    changed = failed = 0
    chunks = [list(chunk) for chunk in batches(sorted(agents), CHUNK)]
    while chunks:
        chunk = chunks.pop(0)
        theirs = {row_id: wanted[row_id] for row_id in chunk if row_id in wanted}
        try:
            changed += await _store(session, {row_id: agents[row_id] for row_id in chunk}, theirs, settings_ids, now)
        except (DBAPIError, Moved) as e:
            await session.rollback()
            if isinstance(e, DataError) and len(chunk) > 1:
                # The database doesn't take something of one of them. Each by itself, only that one is left.
                chunks[:0] = [[row_id] for row_id in chunk]
                continue
            if isinstance(e, DBAPIError) and not (isinstance(e, (DataError, IntegrityError)) or is_lock_conflict(e)):
                raise
            failed += len(chunk)
            which = f"agent {chunk[0]}" if len(chunk) == 1 else f"{len(chunk)} agents"
            logger.warning(f"Software on open ports: {which} left for the next run: {type(e).__name__}")
    return changed, failed


async def find_software(session: AsyncSession, among: Optional[Collection[int]] = None, seconds: Optional[int] = None) -> Found:
    """One run over every matched agent, or over ``among`` them (``agents.id``). ``seconds``: how long Wazuh has when
    someone waits. What can't be read stays as it was. Raises when that is all of it, or so much that Wazuh seems to be
    gone."""
    now = naive_now()
    agents = await _read_ports(session, among)
    if not agents:
        await session.commit()
        return Found(0, 0, 0, 0)
    fleet = {row.id: (row.agent_id, row.hostname) for row in await read_fleet(session)}
    settings_ids = await _settings_ids(session, sorted({agent.code for agent in agents.values()}))
    await session.commit()
    alone = {pair for pair, count in Counter(fleet.values()).items() if count == 1}
    scores = await epss_scores.current()
    known = changed = failed = unread = 0
    async with indexer() as client:
        todo = [{row_id: agents[row_id] for row_id in batch} for batch in batches(sorted(agents), AGENTS)]
        for batch in todo:
            try:
                wanted = await _work_out(client, batch, fleet, alone, scores, seconds)
            except Exception as e:  # noqa: BLE001 - the others may be fine
                unread += 1
                if seconds or unread in (GIVE_UP_AFTER, len(todo)):
                    raise
                failed += len(batch)
                logger.warning(f"Software on open ports: {len(batch)} agents left for the next run: {type(e).__name__}: {e}")
                continue
            unread = 0
            known += sum(1 for one in wanted.values() for links in one.links.values() if None not in links)
            stored = await _store_each(session, batch, wanted, settings_ids, now)
            changed, failed = changed + stored[0], failed + stored[1]
    return Found(sum(len(agent.ports) for agent in agents.values()), known, changed, failed)


async def follow_software(session: AsyncSession, agents: Collection[int]) -> None:
    """The software of these agents, after a person's word on their ports. Best effort, while someone waits: the job does
    what is left."""
    if not agents:
        return
    try:
        await find_software(session, agents, ASK_SECONDS)
    except Exception as e:  # noqa: BLE001 - the word itself is stored
        await session.rollback()
        logger.warning(f"Software on open ports: what follows from a person's choice is left for the next run: {type(e).__name__}")
