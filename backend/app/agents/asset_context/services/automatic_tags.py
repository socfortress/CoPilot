"""Automatic tags (#1434): what Wazuh's inventory says an agent runs, as tags beside the ones people add.

``refresh`` is the job's work. Nothing outside this module writes ``agent_automatic_tag`` or
``agent_inventory_check``.

One tag isn't the inventory's: ``internet-exposed`` is for the agents that external scans reach (#1468).
``set_exposed`` stores it, and the rules below aren't about it: it goes as soon as the scans say so.

- **Nothing is written unless all of the inventory was read** (``read_inventory`` raises).
- **An agent's documents are the ones with exactly its Wazuh id and host name.** When two agents in CoPilot
  share both, or two Wazuh clusters report them, nothing says whose the documents are: the agent is
  ``ambiguous`` and its tags stay as they were.
- **A tag is its customer's**: it is stored with the customer the agent had, and counts only while the agent
  still has it. One found for an earlier customer goes, unless the software is found now. When another
  customer's machine takes over an agent's row, the agent sync drops them all (``forget``).
- **Missing software keeps its tag** until the agent has reported on ``MISSING_DAYS`` different days without
  it. A day counts only when the agent was seen that day and its inventory would show the software
  (``could_be_found``), so an offline agent keeps its tags, and so does one whose inventory has gaps.
- **Replicas are safe.** Every write states a result, never an increment. Each chunk of agents commits on its
  own, and one that another transaction stops is left for the next run.
"""

from collections import Counter
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from typing import Any
from typing import Collection
from typing import Dict
from typing import List
from typing import Mapping
from typing import NamedTuple
from typing import Optional
from typing import Sequence
from typing import Tuple

from loguru import logger
from sqlalchemy import delete
from sqlalchemy import insert
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.services.asset_context import same_customer
from app.agents.asset_context.services.inventory import read_inventory
from app.agents.asset_context.utils.software import AMBIGUOUS
from app.agents.asset_context.utils.software import EXPOSED
from app.agents.asset_context.utils.software import FULL
from app.agents.asset_context.utils.software import MISSING_DAYS
from app.agents.asset_context.utils.software import NO_SERVICES
from app.agents.asset_context.utils.software import Inventory
from app.agents.asset_context.utils.software import could_be_found
from app.agents.asset_context.utils.software import exposed_evidence
from app.agents.asset_context.utils.software import find_software
from app.agents.asset_context.utils.software import inventory_status
from app.agents.asset_context.utils.software import listens_on_network
from app.db.lock_wait import is_lock_conflict
from app.db.lock_wait import lock_wait
from app.db.universal_models import AgentAutomaticTag
from app.db.universal_models import AgentInventoryCheck
from app.db.universal_models import Agents
from app.time_utils import now_utc
from app.time_utils import to_naive_utc

CHUNK = 500
#: A Talon response action keeps its host's row locked while Velociraptor runs.
LOCK_WAIT_SECONDS = 5


class Refreshed(NamedTuple):
    agents: int
    incomplete: int
    added: int
    removed: int
    #: Agents left for the next run.
    failed: int


@dataclass
class Changes:
    """What one agent's tags need."""

    agent: Any
    status: str
    added: List[dict] = field(default_factory=list)
    updated: Dict[int, dict] = field(default_factory=dict)
    removed: List[int] = field(default_factory=list)


def plan(agent: Any, tags: Sequence[Any], status: str, inventory: Optional[Inventory], now: datetime) -> Changes:
    """The changes that make an agent's stored tags say what its inventory says (the rules above)."""
    changes = Changes(agent, status)
    if inventory is None or status not in (FULL, NO_SERVICES):
        return changes
    found = find_software(inventory)
    today = now.date()
    for tag in tags:
        if (tag.tag_key, tag.tag_value) == EXPOSED:
            continue
        ours = same_customer(tag.customer_code, agent.customer_code)
        evidence = found.pop((tag.tag_key, tag.tag_value), None)
        if evidence is not None:
            network = listens_on_network(evidence)
            values = {
                "customer_code": agent.customer_code,
                "evidence": evidence,
                "listens_on_network": ours and tag.listens_on_network if network is None else network,
                "found_at": tag.found_at if ours else now,
                "missing_days": 0,
                "missing_on": None,
            }
            changed = {name: value for name, value in values.items() if getattr(tag, name) != value}
            if changed:
                changes.updated[tag.id] = changed
        elif not ours:
            changes.removed.append(tag.id)
        elif agent.wazuh_last_seen.date() >= today and tag.missing_on != today and could_be_found(tag.evidence, inventory):
            if tag.missing_days + 1 < MISSING_DAYS:
                changes.updated[tag.id] = {"missing_days": tag.missing_days + 1, "missing_on": today}
            else:
                changes.removed.append(tag.id)
    changes.added = [
        {
            "agent_row_id": agent.id,
            "customer_code": agent.customer_code,
            "tag_key": key,
            "tag_value": value,
            "evidence": evidence,
            "listens_on_network": bool(listens_on_network(evidence)),
            "found_at": now,
            "missing_days": 0,
        }
        for (key, value), evidence in found.items()
    ]
    return changes


async def forget(agent_row_id: int, session: AsyncSession) -> None:
    """Drop what was found on the machine that had this agent's row before. The caller commits."""
    for model in (AgentAutomaticTag, AgentInventoryCheck):
        await session.execute(delete(model).where(model.agent_row_id == agent_row_id))


async def refresh(session: AsyncSession, now: Optional[datetime] = None) -> Refreshed:
    """One run over every agent that has a customer."""
    now = to_naive_utc(now or now_utc()).replace(microsecond=0)
    inventory = await read_inventory()
    query = select(Agents.id, Agents.agent_id, Agents.hostname, Agents.customer_code, Agents.wazuh_last_seen).order_by(Agents.id)
    agents = (await session.execute(query)).all()
    await session.commit()
    shared = Counter((agent.agent_id, agent.hostname) for agent in agents)
    agents = [agent for agent in agents if agent.customer_code]

    incomplete = added = removed = failed = 0
    for at in range(0, len(agents), CHUNK):
        chunk = agents[at : at + CHUNK]
        try:
            tags: Dict[int, list] = {}
            stored = select(AgentAutomaticTag.__table__).where(AgentAutomaticTag.agent_row_id.in_([agent.id for agent in chunk]))
            for tag in (await session.execute(stored)).all():
                tags.setdefault(tag.agent_row_id, []).append(tag)
            changes = []
            for agent in chunk:
                pair = (agent.agent_id, agent.hostname)
                status = AMBIGUOUS if shared[pair] > 1 else inventory_status(inventory.get(pair))
                changes.append(plan(agent, tags.get(agent.id, []), status, inventory.get(pair), now))
            async with lock_wait(session, LOCK_WAIT_SECONDS):
                written = await _write(changes, now, session)
            await session.commit()
        except DBAPIError as e:
            await session.rollback()
            # The same rows written by another replica, an agent deleted meanwhile, or one in use.
            if not (isinstance(e, IntegrityError) or is_lock_conflict(e)):
                raise
            failed += len(chunk)
            logger.warning(f"Automatic tags: {len(chunk)} agent(s) left for the next run: {type(e.orig).__name__}")
            continue
        incomplete += sum(change.status != FULL for change in changes)
        added += sum(len(change.added) for change in written)
        removed += sum(len(change.removed) for change in written)
    return Refreshed(len(agents), incomplete, added, removed, failed)


class Reached(NamedTuple):
    """Where external scans reach an agent of a customer's."""

    customer_code: str
    #: Address or website -> the ports the agent answers on: ``tcp`` or ``udp``, and the number.
    at: Dict[str, List[Tuple[str, int]]]


class Exposed(NamedTuple):
    added: int
    removed: int
    #: Agents left for the next run.
    failed: int


async def set_exposed(
    reached: Mapping[int, Reached],
    session: AsyncSession,
    among: Optional[Collection[int]] = None,
    now: Optional[datetime] = None,
) -> Exposed:
    """Give the agents that external scans reach their tag, and take it from every other. ``reached`` is by
    ``agents.id``. ``among``: only these agents are looked at."""
    now = to_naive_utc(now or now_utc()).replace(microsecond=0)
    wanted = {
        row_id: {"customer_code": found.customer_code, "evidence": exposed_evidence(found.at)}
        for row_id, found in reached.items()
        if among is None or row_id in among
    }
    held = await _exposed(session, among)
    await session.commit()
    outdated = sorted(row_id for row_id in {*held, *wanted} if not _is_right(held.get(row_id), wanted.get(row_id)))

    added = removed = failed = 0
    for at in range(0, len(outdated), CHUNK):
        chunk = outdated[at : at + CHUNK]
        try:
            async with lock_wait(session, LOCK_WAIT_SECONDS):
                new, gone = await _write_exposed(chunk, wanted, now, session)
            await session.commit()
        except DBAPIError as e:
            await session.rollback()
            if not (isinstance(e, IntegrityError) or is_lock_conflict(e)):
                raise
            failed += len(chunk)
            logger.warning(f"Exposed to the internet: {len(chunk)} agent(s) left for the next run: {type(e.orig).__name__}")
            continue
        added, removed = added + new, removed + gone
    return Exposed(added, removed, failed)


async def _exposed(session: AsyncSession, among: Optional[Collection[int]]) -> Dict[int, Any]:
    """The stored ``EXPOSED`` tags, by agent."""
    tag = AgentAutomaticTag.__table__.c
    query = select(tag.id, tag.agent_row_id, tag.customer_code, tag.evidence)
    query = query.where(tag.tag_key == EXPOSED[0], tag.tag_value == EXPOSED[1])
    if among is not None:
        query = query.where(tag.agent_row_id.in_(sorted(among)))
    return {row.agent_row_id: row for row in (await session.execute(query)).all()}


def _is_right(held: Any, wanted: Optional[dict]) -> bool:
    if held is None or wanted is None:
        return held is wanted
    return (held.customer_code, held.evidence) == (wanted["customer_code"], wanted["evidence"])


async def _write_exposed(row_ids: Sequence[int], wanted: Mapping[int, dict], now: datetime, session: AsyncSession) -> Tuple[int, int]:
    """Bring these agents' tags up to date. The locks are ``_write``'s. An agent that was deleted or given to
    another customer since it was read gets none."""
    agents = select(Agents.id, Agents.customer_code).where(Agents.id.in_(row_ids)).order_by(Agents.id).with_for_update(read=True)
    owners = {agent.id: agent.customer_code for agent in (await session.execute(agents)).all()}
    held = await _exposed(session, row_ids)
    tag = AgentAutomaticTag.__table__
    new, gone = [], []
    for row_id in row_ids:
        row, values = held.get(row_id), wanted.get(row_id)
        if values is not None and not same_customer(values["customer_code"], owners.get(row_id)):
            values = None
        if values is None:
            gone += [row.id] if row is not None else []
        elif row is not None:
            await session.execute(update(tag).where(tag.c.id == row.id).values(**values))
        else:
            new.append(
                {
                    **values,
                    "agent_row_id": row_id,
                    "tag_key": EXPOSED[0],
                    "tag_value": EXPOSED[1],
                    "listens_on_network": True,
                    "found_at": now,
                    "missing_days": 0,
                },
            )
    if gone:
        await session.execute(delete(tag).where(tag.c.id.in_(gone)))
    if new:
        await session.execute(insert(tag), new)
    return len(new), len(gone)


async def _write(changes: List[Changes], now: datetime, session: AsyncSession) -> List[Changes]:
    """Store a chunk's checks and tags. Returns the changes of the agents whose tags were written."""
    check, tag = AgentInventoryCheck.__table__, AgentAutomaticTag.__table__
    ids = [change.agent.id for change in changes]
    known = set((await session.execute(select(check.c.agent_row_id).where(check.c.agent_row_id.in_(ids)))).scalars())
    writing = [c for c in changes if c.added or c.updated or c.removed or c.agent.id not in known]
    if writing:
        # A new row locks its agent's, so those locks come first, in id order: as the bulk edit and the agent
        # sync take them. An agent moved, registered again or deleted since it was read waits for the next run.
        columns = (Agents.id, Agents.agent_id, Agents.hostname, Agents.customer_code)
        locked = select(*columns).where(Agents.id.in_([c.agent.id for c in writing])).order_by(Agents.id).with_for_update(read=True)
        present = {tuple(row) for row in (await session.execute(locked)).all()}
        writing = [c for c in writing if (c.agent.id, c.agent.agent_id, c.agent.hostname, c.agent.customer_code) in present]

    for status in sorted({change.status for change in changes}):
        checked = [c.agent.id for c in changes if c.status == status and c.agent.id in known]
        if checked:
            await session.execute(update(check).where(check.c.agent_row_id.in_(checked)).values(status=status, checked_at=now))
    new = [{"agent_row_id": c.agent.id, "status": c.status, "checked_at": now} for c in writing if c.agent.id not in known]
    if new:
        await session.execute(insert(check), new)

    removed = [tag_id for c in writing for tag_id in c.removed]
    if removed:
        await session.execute(delete(tag).where(tag.c.id.in_(removed)))
    # Many tags often change the same way at once: one more day missing, say.
    alike: Dict[str, Tuple[dict, List[int]]] = {}
    for tag_id, values in (item for c in writing for item in c.updated.items()):
        alike.setdefault(repr(values), (values, []))[1].append(tag_id)
    for values, tag_ids in alike.values():
        await session.execute(update(tag).where(tag.c.id.in_(tag_ids)).values(**values))
    added = [row for c in writing for row in c.added]
    if added:
        await session.execute(insert(tag), added)
    return writing
