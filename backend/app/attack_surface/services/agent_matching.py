"""Which of a customer's agents answers on each open port (#1468): stored, and kept up to date. Nothing else writes
``attack_surface_agent_match``. The rules are ``utils/agent_matching.py``'s, and what is known of the agents comes
from ``agent_facts.py``.

- **The agents are read before anything is locked**: Wazuh and Velociraptor can take minutes. The locked part works
  every changed port out again, from the scans' results and people's decisions as they are by then.
- **A website's agents are its addresses'**, so addresses come first. Only an address is in the journal.
- **Locks on MySQL, always in this order**: the customer's settings (shared), the assets and then the agents, both
  in id order, and last the matches. A customer's deletion begins with the settings too, and an agent's ends with its
  matches. What another transaction holds is left for the next run.
- **Only what changes is written.** A match that still holds gets its date once a day.

``read_exposed`` says which agents the internet reaches, for their ``internet-exposed`` tag.

``match_ports`` is the job's work. What a person says is worked out at once (``decisions.py``), with ``matching_for``
before it and ``follow`` after it.
"""

import asyncio
from collections import defaultdict
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Collection
from typing import DefaultDict
from typing import Dict
from typing import List
from typing import Mapping
from typing import NamedTuple
from typing import Optional
from typing import Sequence
from typing import Set
from typing import Tuple

from loguru import logger
from sqlalchemy import insert
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.services.asset_context import same_customer
from app.agents.asset_context.services.automatic_tags import Reached
from app.agents.asset_context.services.automatic_tags import set_exposed
from app.agents.asset_context.services.criticality_rules import apply_now
from app.attack_surface.models.attack_surface import AttackSurfaceAgentDecision
from app.attack_surface.models.attack_surface import AttackSurfaceAgentMatch
from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.models.attack_surface import AttackSurfaceSettings
from app.attack_surface.services.agent_facts import Question
from app.attack_surface.services.agent_facts import known_by_name
from app.attack_surface.services.agent_facts import read_agents
from app.attack_surface.services.agent_facts import read_fleet
from app.attack_surface.services.changes import OPEN
from app.attack_surface.services.common import delete_by_id
from app.attack_surface.services.common import in_turns
from app.attack_surface.services.common import locked_by_id
from app.attack_surface.services.common import naive_now
from app.attack_surface.services.findings import add_events
from app.attack_surface.services.findings import batches
from app.attack_surface.services.scope import IN_SCOPE
from app.attack_surface.services.scope import IP
from app.attack_surface.services.scope import NAME
from app.attack_surface.utils.agent_matching import KEPT
from app.attack_surface.utils.agent_matching import MANUAL
from app.attack_surface.utils.agent_matching import MATCHED
from app.attack_surface.utils.agent_matching import VIA
from app.attack_surface.utils.agent_matching import Agents
from app.attack_surface.utils.agent_matching import Held
from app.attack_surface.utils.agent_matching import Match
from app.attack_surface.utils.agent_matching import OpenPort
from app.attack_surface.utils.agent_matching import Port
from app.attack_surface.utils.agent_matching import Said
from app.attack_surface.utils.agent_matching import match_address
from app.attack_surface.utils.agent_matching import match_name
from app.attack_surface.utils.host_names import parse
from app.db.lock_wait import is_lock_conflict
from app.db.lock_wait import lock_wait
from app.db.universal_models import Agents as AgentRow

#: Assets in one transaction.
CHUNK = 200
#: A Talon response action keeps its host's row locked while Velociraptor runs.
LOCK_WAIT_SECONDS = 5
#: How long someone who waits for an answer waits for Wazuh and Velociraptor, and how much of that is Velociraptor's.
ASK_SECONDS, CLIENT_SECONDS = 10, 4
#: How often a match that still holds gets a new date.
CONFIRMED_EVERY = timedelta(days=1)
#: How many agents one entry in the journal names.
MAX_NAMED = 10
#: How long an agent is still taken for exposed after a scan last saw its port open. Many ports are only looked at
#: by the weekly scan, and a customer with many addresses waits several weeks for its turn.
SEEN_OPEN = timedelta(days=90)

AGENTS_CHANGED = "agents_changed"

_ASSET = tuple(getattr(AttackSurfaceAsset, name) for name in ("id", "kind", "value", "network", "scope", "gone_at"))
_MATCH = tuple(
    getattr(AttackSurfaceAgentMatch, name)
    for name in ("id", "service_id", "agent_row_id", "state", "method", "evidence", "matched_at", "confirmed_at")
)


class Moved(Exception):
    """An agent was deleted, or given to another customer, since it was read."""


class Matched(NamedTuple):
    ports: int
    #: Matches that are new, different or gone.
    changed: int
    #: Assets left for the next run.
    failed: int


@dataclass
class Changes:
    """What some assets' stored matches need."""

    #: The assets something is written for.
    assets: Set[int] = field(default_factory=set)
    added: List[Dict[str, Any]] = field(default_factory=list)
    updated: List[Dict[str, Any]] = field(default_factory=list)
    removed: List[int] = field(default_factory=list)
    events: List[Dict[str, Any]] = field(default_factory=list)
    #: Matches that only get a new date.
    confirmed: DefaultDict[datetime, List[int]] = field(default_factory=lambda: defaultdict(list))
    #: Every agent whose matches are written, and the customer it still has to be of. None when it has no match afterwards.
    written: Dict[int, Optional[str]] = field(default_factory=dict)
    #: The agents that answer on a port now and didn't before, or the other way round.
    agents: Set[int] = field(default_factory=set)


def _there() -> Tuple[Any, ...]:
    """The assets whose ports have agents: those that are the customer's, and still there."""
    return AttackSurfaceAsset.scope == IN_SCOPE, AttackSurfaceAsset.gone_at.is_(None)


class Matching:
    """One customer's ports and agents, at one time. ``settings_id``: its row in ``attack_surface_settings``.
    ``fleet``: ``agent_facts.read_fleet``'s rows, by ``agents.id``."""

    def __init__(
        self,
        session: AsyncSession,
        code: str,
        settings_id: Optional[int],
        agents: Agents,
        fleet: Mapping[int, Any],
        now: datetime,
    ) -> None:
        self.session = session
        self.code = code
        self.settings_id = settings_id
        self.agents = agents
        self.fleet = fleet
        self.now = now

    # --- working it out ---------------------------------------------------------------------------

    async def said(self, ids: Sequence[int]) -> Dict[int, List[Said]]:
        """What people said about these assets' agents."""
        decision = AttackSurfaceAgentDecision
        columns = (decision.asset_id, decision.transport, decision.port, decision.agent_row_id, decision.is_match)
        query = select(*columns, decision.decided_by_username, decision.decided_at).where(decision.asset_id.in_(ids))
        said: Dict[int, List[Said]] = {asset_id: [] for asset_id in ids}
        for row in (await self.session.execute(query.order_by(decision.id))).all():
            port = (row.transport, row.port) if row.transport else None
            said[row.asset_id].append(Said(row.agent_row_id, port, row.is_match, row.decided_by_username, row.decided_at))
        return said

    async def changes(self, assets: Sequence[Any], said: Optional[Mapping[int, List[Said]]] = None) -> Changes:
        """What has to change for the stored matches of these assets to be right. ``assets``: rows of ``_ASSET``.
        ``said``: what people said, when that isn't stored yet."""
        ids = [asset.id for asset in assets]
        service, match = AttackSurfaceService, AttackSurfaceAgentMatch
        ports: Dict[int, Dict[Port, Any]] = {asset_id: {} for asset_id in ids}
        columns = (service.id, service.asset_id, service.transport, service.port, service.last_seen_at)
        query = select(*columns, service.host_name, service.host_name_source).where(service.asset_id.in_(ids), service.state == OPEN)
        for row in (await self.session.execute(query)).all():
            ports[row.asset_id][(row.transport, row.port)] = row
        stored: Dict[int, Dict[int, Dict[int, Any]]] = {asset_id: {} for asset_id in ids}
        query = select(*_MATCH, service.asset_id).join(service, service.id == match.service_id).where(service.asset_id.in_(ids))
        for row in (await self.session.execute(query)).all():
            stored[row.asset_id].setdefault(row.service_id, {})[row.agent_row_id] = row
        said = said or await self.said(ids)
        led_to = await self._led_to([asset for asset in assets if asset.kind == NAME])

        changes = Changes()
        for asset in assets:
            wanted: Dict[Port, List[Match]] = {}
            there = ports[asset.id] if asset.scope == IN_SCOPE and asset.gone_at is None else {}
            if asset.kind == NAME:
                wanted = {port: match_name(port, self.agents.by_id, said[asset.id], led_to[asset.id].get(port, ())) for port in there}
            elif there:
                held = {port: [_held(row) for row in stored[asset.id].get(row.id, {}).values()] for port, row in there.items()}
                opened = [OpenPort(port, row.last_seen_at, row.host_name, row.host_name_source) for port, row in there.items()]
                wanted = match_address(asset.value, opened, self.agents, said[asset.id], held, self.now)
            by_service = {there[port].id: matches for port, matches in wanted.items()}
            self._compare(asset, stored[asset.id], by_service, changes)
        return changes

    async def _led_to(self, names: Sequence[Any]) -> Dict[int, Dict[Port, List[Tuple[str, Held]]]]:
        """The agents that count at the addresses each name leads to, by port."""
        leads = {name.id: [*(name.network or {}).get("a", ()), *(name.network or {}).get("aaaa", ())] for name in names}
        addresses = {address for led in leads.values() for address in led}
        asset, service, match = AttackSurfaceAsset, AttackSurfaceService, AttackSurfaceAgentMatch
        there: Dict[str, List[Any]] = {}
        for batch in batches(sorted(addresses)):
            query = select(asset.value, service.transport, service.port, *_MATCH).join(service, service.asset_id == asset.id)
            query = query.join(match, match.service_id == service.id).where(
                asset.customer_code == self.code,
                asset.kind == IP,
                asset.value.in_(batch),
                *_there(),
                service.state == OPEN,
                match.state == MATCHED,
            )
            for row in (await self.session.execute(query.order_by(match.agent_row_id))).all():
                there.setdefault(row.value, []).append(row)
        led_to: Dict[int, Dict[Port, List[Tuple[str, Held]]]] = {}
        for name_id, led in leads.items():
            led_to[name_id] = {}
            for row in (row for address in led for row in there.get(address, ())):
                led_to[name_id].setdefault((row.transport, row.port), []).append((row.value, _held(row)))
        return led_to

    def _compare(
        self,
        asset: Any,
        stored: Mapping[int, Mapping[int, Any]],
        wanted: Mapping[int, List[Match]],
        changes: Changes,
    ) -> None:
        for service_id in sorted({*stored, *wanted}):
            rows, matches = stored.get(service_id, {}), {match.agent_row_id: match for match in wanted.get(service_id, ())}
            for agent_row_id, match in matches.items():
                if self._one(service_id, rows.get(agent_row_id), match, changes):
                    changes.written[agent_row_id] = self.code
                    changes.assets.add(asset.id)
            for agent_row_id, row in rows.items():
                if agent_row_id not in matches:
                    changes.removed.append(row.id)
                    changes.written.setdefault(agent_row_id, None)
                    changes.assets.add(asset.id)
            counted = {row_id for row_id, row in rows.items() if row.state == MATCHED}
            counts = {row_id for row_id, match in matches.items() if match.counts}
            changes.agents |= counted ^ counts
            # A port that closed, and an asset that isn't the customer's, have entries of their own.
            if counted != counts and service_id in wanted and asset.kind == IP:
                changes.events.append(self._event(asset.id, service_id, counted, counts))

    def _one(self, service_id: int, row: Optional[Any], match: Match, changes: Changes) -> bool:
        """Whether something has to be written for a match, which is stored as ``row`` if it is."""
        confirmed_at = match.confirmed_at or self.now
        said = {"state": match.state, "method": match.method, "evidence": match.evidence}
        if row is None:
            its = {"customer_code": self.code, "service_id": service_id, "agent_row_id": match.agent_row_id}
            changes.added.append({**its, **said, "matched_at": self.now, "confirmed_at": confirmed_at})
        elif (row.state, row.method, row.evidence or {}) != (match.state, match.method, match.evidence):
            matched_at = row.matched_at if row.state == match.state else self.now
            changes.updated.append({"id": row.id, **said, "matched_at": matched_at, "confirmed_at": confirmed_at})
        elif confirmed_at - row.confirmed_at >= CONFIRMED_EVERY:
            changes.confirmed[confirmed_at].append(row.id)
        else:
            return False
        return True

    def _event(self, asset_id: int, service_id: int, before: Set[int], after: Set[int]) -> Dict[str, Any]:
        def names(agents: Set[int]) -> List[str]:
            return sorted(self.fleet[row_id].hostname for row_id in agents if row_id in self.fleet)[:MAX_NAMED]

        return {
            "customer_code": self.code,
            "asset_id": asset_id,
            "service_id": service_id,
            "scan_id": None,
            "kind": AGENTS_CHANGED,
            # That CoPilot finds a port's first agent isn't a change of the port.
            "baseline": not before,
            "detail": {"before": names(before), "after": names(after)},
            "actor_username": None,
            "observed_at": self.now,
            "recorded_at": self.now,
        }

    # --- storing it -------------------------------------------------------------------------------

    async def write(self, changes: Changes) -> None:
        """Store the changes, in the caller's transaction, which has the assets locked."""
        await lock_agents(self.session, changes.written)
        match = AttackSurfaceAgentMatch
        await delete_by_id(self.session, match, changes.removed)
        if changes.updated:
            await self.session.execute(update(match), changes.updated)
        for batch in batches(changes.added):
            await self.session.execute(insert(match.__table__), batch)
        for at, ids in changes.confirmed.items():
            for batch in batches(sorted(ids)):
                dated = update(match).where(match.id.in_(batch)).values(confirmed_at=at)
                await self.session.execute(dated.execution_options(synchronize_session=False))
        for batch in batches(changes.events):
            await add_events(self.session, batch)


async def lock_agents(session: AsyncSession, agents: Mapping[int, Optional[str]]) -> None:
    """Lock these agents, all customers' in the order of their ids. Each has to be this customer's still, if it says one."""
    for batch in batches(sorted(agents)):
        rows = (await session.execute(locked_by_id(select(AgentRow.id, AgentRow.customer_code), AgentRow, batch, read=True))).all()
        theirs = {row.id: row.customer_code for row in rows}
        if any(agents[row_id] and not same_customer(agents[row_id], theirs.get(row_id)) for row_id in batch):
            raise Moved


def _held(row: Any) -> Held:
    return Held(row.agent_row_id, row.state, row.method, row.evidence, row.confirmed_at)


# --- the job ----------------------------------------------------------------------------------------


@dataclass
class _Work:
    """What there is to do for a customer."""

    question: Question = field(default_factory=Question)
    #: The assets with open ports or stored matches.
    assets: Dict[str, Set[int]] = field(default_factory=lambda: {IP: set(), NAME: set()})
    ports: int = 0


async def _read_work(session: AsyncSession) -> Tuple[Dict[str, _Work], bool]:
    """Every customer with an open port, or with a match from when it had one. And whether an address has a port
    that nothing counts for."""
    asset, service, match = AttackSurfaceAsset, AttackSurfaceService, AttackSurfaceAgentMatch
    work: Dict[str, _Work] = defaultdict(_Work)
    counted: Set[int] = set()
    unknown = False
    stored = select(asset.customer_code, asset.id, asset.kind, match.service_id, match.agent_row_id, match.state).select_from(match)
    stored = stored.join(service, service.id == match.service_id).join(asset, asset.id == service.asset_id)
    async for row in in_turns(await session.execute(stored)):
        work[row.customer_code].assets[row.kind].add(row.id)
        work[row.customer_code].question.agents.add(row.agent_row_id)
        if row.state == MATCHED:
            counted.add(row.service_id)
    columns = (service.id.label("service_id"), service.transport, service.port, service.host_name, service.host_name_source)
    opened = select(asset.customer_code, asset.id, asset.kind, asset.value, *columns).join(service, service.asset_id == asset.id)
    async for row in in_turns(await session.execute(opened.where(service.state == OPEN, *_there()))):
        work[row.customer_code].assets[row.kind].add(row.id)
        work[row.customer_code].ports += 1
        if row.kind == IP:
            ask(work[row.customer_code].question, row)
            unknown = unknown or row.service_id not in counted
    return dict(work), unknown


def ask(question: Question, port: Any) -> None:
    """Add an address's port, a row with its asset's ``value``, to what is asked about the agents."""
    question.addresses.add(port.value)
    question.ports.add((port.transport, port.port))
    name = parse(port.host_name) if port.host_name_source else None
    if name is not None:
        question.names.add(name)


async def match_ports(session: AsyncSession, now: Optional[datetime] = None) -> Matched:
    """One run over every customer. Raises when Wazuh's inventory couldn't be read, with nothing changed."""
    now = now or naive_now()
    work, unknown = await _read_work(session)
    if not work:
        await session.commit()
        return Matched(0, 0, 0)
    fleet = await read_fleet(session)
    settings_ids = await _settings_ids(session, list(work))
    await session.commit()
    found = await read_agents(fleet, {code: todo.question for code, todo in work.items()}, ask_clients=unknown)
    by_id = {row.id: row for row in fleet}

    changed = failed = 0
    for code, todo in sorted(work.items()):
        matching = Matching(session, code, settings_ids.get(code), found[code], by_id, now)
        for kind in (IP, NAME):
            for ids in batches(sorted(todo.assets[kind]), CHUNK):
                try:
                    changed += await _match_chunk(matching, ids)
                except (DBAPIError, Moved) as e:
                    await session.rollback()
                    if isinstance(e, DBAPIError) and not (isinstance(e, IntegrityError) or is_lock_conflict(e)):
                        raise
                    failed += len(ids)
                    logger.warning(f"Matching ports to agents: {len(ids)} asset(s) of {code} left for the next run: {type(e).__name__}")
    return Matched(sum(todo.ports for todo in work.values()), changed, failed)


async def _settings_ids(session: AsyncSession, codes: List[str]) -> Dict[str, int]:
    settings = AttackSurfaceSettings
    query = select(settings.customer_code, settings.id).where(settings.customer_code.in_(codes))
    return {row.customer_code: row.id for row in (await session.execute(query)).all()}


async def _match_chunk(matching: Matching, ids: List[int]) -> int:
    """Bring these assets' matches up to date. Returns how many changed."""
    session, asset = matching.session, AttackSurfaceAsset
    own = select(*_ASSET).where(asset.customer_code == matching.code)
    changes = await matching.changes((await session.execute(own.where(asset.id.in_(ids)).order_by(asset.id))).all())
    await session.commit()
    if not changes.assets or matching.settings_id is None:
        return 0
    async with lock_wait(session, LOCK_WAIT_SECONDS):
        await lock_customer(session, matching.settings_id)
        assets = (await session.execute(locked_by_id(own, asset, changes.assets))).all()
        changes = await matching.changes(assets)
        await matching.write(changes)
    await session.commit()
    return len(changes.added) + len(changes.updated) + len(changes.removed)


async def lock_customer(session: AsyncSession, settings_id: int) -> None:
    """Keep the customer from being deleted while its assets and agents are locked: that locks both too."""
    settings = AttackSurfaceSettings
    await session.execute(select(settings.id).where(settings.id == settings_id).with_for_update(read=True))


# --- a person's word --------------------------------------------------------------------------------


async def matching_for(session: AsyncSession, code: str, asset_id: int, now: datetime, ask_clients: bool) -> Matching:
    """What it takes to work out one asset's agents while someone waits. Wazuh has ten seconds to say what it knows of
    them. ``ask_clients``: whether to ask Velociraptor too. The job finds out the rest."""
    asset, service, match = AttackSurfaceAsset, AttackSurfaceService, AttackSurfaceAgentMatch
    question = Question()
    columns = (asset.value, service.transport, service.port, service.host_name, service.host_name_source)
    opened = select(*columns).join(service, service.asset_id == asset.id)
    # A website's agents are its addresses': there is nothing to ask.
    opened = opened.where(asset.id == asset_id, asset.customer_code == code, asset.kind == IP, service.state == OPEN)
    for port in (await session.execute(opened)).all():
        ask(question, port)
    stored = select(match.agent_row_id).join(service, service.id == match.service_id).where(service.asset_id == asset_id)
    question.agents.update((await session.execute(stored)).scalars())
    fleet = await read_fleet(session)
    settings_id = (await _settings_ids(session, [code])).get(code)
    await session.commit()
    agents = None
    if question.addresses:
        try:
            asked = read_agents(fleet, {code: question}, ask_clients, client_seconds=CLIENT_SECONDS)
            agents = (await asyncio.wait_for(asked, ASK_SECONDS))[code]
        except Exception as e:  # noqa: BLE001 - what was found before stays, and the job looks again
            logger.warning(f"Matching ports to agents: Wazuh didn't say what it knows of an asset's agents: {type(e).__name__}")
    return Matching(session, code, settings_id, agents or known_by_name(fleet, code), {row.id: row for row in fleet}, now)


async def follow(matching: Matching, names: Sequence[str], agents: Set[int]) -> None:
    """What a person's word on an asset changes elsewhere, once it is stored: the websites that lead there (``names``),
    and the tag and the criticality of these ``agents``. Best effort: the job does what is left."""
    session, asset = matching.session, AttackSurfaceAsset
    try:
        own = select(asset.id).where(asset.customer_code == matching.code, asset.kind == NAME, asset.value.in_(list(names)), *_there())
        websites = sorted((await session.execute(own)).scalars()) if names else []
        await session.commit()
        for ids in batches(websites, CHUNK):
            await _match_chunk(matching, ids)
        if agents:
            tagged = await set_exposed(await read_exposed(session, agents), session, agents)
            if tagged.added or tagged.removed:
                await apply_now(sorted(agents), session)
    except Exception as e:  # noqa: BLE001 - the word itself is stored
        await session.rollback()
        logger.warning(f"Matching ports to agents: what follows from a person's choice is left for the next run: {type(e).__name__}")


# --- the tag ----------------------------------------------------------------------------------------


def scanned_lately(now: datetime) -> Tuple[Any, ...]:
    """The ports that scans still tell something of. One stays open in CoPilot while nothing looks at it, as with scanning
    switched off, so its address has to be scanned still."""
    return AttackSurfaceAsset.last_checked_at >= now - KEPT, AttackSurfaceService.last_seen_at >= now - SEEN_OPEN


async def read_exposed(
    session: AsyncSession,
    among: Optional[Collection[int]] = None,
    now: Optional[datetime] = None,
) -> Dict[int, Reached]:
    """Where external scans reach each agent, by ``agents.id``: what counts, on the ports that are open as far as scans
    still tell. A website is named only when a person said who answers it: otherwise its address says as much. ``among``: of
    these agents only."""
    asset, service, match, now = AttackSurfaceAsset, AttackSurfaceService, AttackSurfaceAgentMatch, now or naive_now()
    query = (
        select(match.agent_row_id, match.evidence, AgentRow.customer_code, asset.value, service.transport, service.port)
        .select_from(match)
        .join(service, service.id == match.service_id)
        .join(asset, asset.id == service.asset_id)
        .join(AgentRow, AgentRow.id == match.agent_row_id)
        .where(
            match.state == MATCHED,
            or_(asset.kind == IP, match.method == MANUAL),
            service.state == OPEN,
            *scanned_lately(now),
            *_there(),
            AgentRow.customer_code == match.customer_code,
        )
    )
    if among is not None:
        query = query.where(match.agent_row_id.in_(sorted(among)))
    reached: Dict[int, Reached] = {}
    async for row in in_turns(await session.execute(query)):
        if VIA not in (row.evidence or {}):
            ports = reached.setdefault(row.agent_row_id, Reached(row.customer_code, {})).at
            ports.setdefault(row.value, []).append((row.transport, row.port))
    return reached
