"""Editing the criticality and asset context of many agents at once (#1430).

``preview`` reads the agents and answers what would change. ``apply`` reads them again under their
locks, refuses (409) unless they still read as the review saw them, and writes the changes and their
audit rows in one transaction. Both go by ``utils/bulk.py``'s plans, so the edit does what the review said.

Tenancy:

- **An agent is found among the caller's customers' agents, by its id, customer and host name together**
  (#1414). Another customer's is left out as "not found", like one that doesn't exist; two that answer
  to the same request are left out too, never guessed.
- **What the customer's portal users read** (role, services, owner, business unit) **goes to one
  customer's agents at a time.**
- **Context written for an agent's previous customer** is never in a review, and goes with the agent's
  next change of context, as in a single edit.

Locks (MySQL, REPEATABLE READ):

- The ``agents`` rows first, in id order, so two edits never wait for each other in a circle. A Talon
  response action holds its host's row for minutes: past ``LOCK_WAIT_SECONDS`` the edit gives up (409).
- A new context or tag needs its agent's row, so from then on none can appear. A context that exists is
  locked too, or a single save in between would be lost. **A missing one never is**: its lock would be on
  the gap beside it, and everyone saving a first context there would wait, or deadlock with this edit.
- The plain reads come after the locks, in a transaction that has read nothing yet, so they see whatever
  the edit waited for.
"""

from collections import Counter
from collections import defaultdict
from contextlib import asynccontextmanager
from dataclasses import dataclass
from dataclasses import field
from typing import Any
from typing import AsyncIterator
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple
from uuid import uuid4

from fastapi import HTTPException
from fastapi import Request
from loguru import logger
from sqlalchemy import delete
from sqlalchemy import insert
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.schema.bulk import AgentToEdit
from app.agents.asset_context.schema.bulk import BulkEditBody
from app.agents.asset_context.schema.bulk import BulkEditResponse
from app.agents.asset_context.schema.bulk import BulkPreviewBody
from app.agents.asset_context.schema.bulk import BulkReview
from app.agents.asset_context.schema.bulk import CustomerCount
from app.agents.asset_context.schema.bulk import FieldReview
from app.agents.asset_context.schema.bulk import ItemReview
from app.agents.asset_context.schema.bulk import LeftOutAgent
from app.agents.asset_context.schema.bulk import LoweredAgent
from app.agents.asset_context.schema.bulk import ReplacedValue
from app.agents.asset_context.schema.bulk import RuleEffect
from app.agents.asset_context.services.asset_context import STALE_DETAILS
from app.agents.asset_context.services.asset_context import same_customer
from app.agents.asset_context.services.criticality import VIA_BULK
from app.agents.asset_context.services.criticality import rules_behind
from app.agents.asset_context.services.criticality import set_criticality_of
from app.agents.asset_context.services.criticality_rules import after_edit
from app.agents.asset_context.services.criticality_rules import apply_now
from app.agents.asset_context.utils.bulk import AMBIGUOUS
from app.agents.asset_context.utils.bulk import CRITICALITY
from app.agents.asset_context.utils.bulk import NOT_FOUND
from app.agents.asset_context.utils.bulk import REASONS
from app.agents.asset_context.utils.bulk import Changes
from app.agents.asset_context.utils.bulk import Held
from app.agents.asset_context.utils.bulk import HeldTag
from app.agents.asset_context.utils.bulk import Plan
from app.agents.asset_context.utils.bulk import plan
from app.agents.asset_context.utils.bulk import review_token
from app.agents.asset_context.utils.bulk import tag_text
from app.agents.asset_context.utils.criticality import criticality_rank
from app.agents.asset_context.utils.criticality import is_critical
from app.agents.asset_context.utils.criticality import normalize_criticality
from app.agents.asset_context.utils.criticality_rules import Outcome
from app.audit.models.audit import AuditAction
from app.audit.services.audit import _client_ip
from app.audit.services.audit import add_audit_events
from app.auth.models.users import User
from app.db.lock_wait import is_lock_conflict
from app.db.lock_wait import lock_wait
from app.db.universal_models import AgentAssetContext
from app.db.universal_models import AgentAssetTag
from app.db.universal_models import Agents
from app.middleware.customer_access import scoped_customer_codes
from app.time_utils import now_utc

#: How long the edit waits for an agent another change holds.
LOCK_WAIT_SECONDS = 5
#: The most agents leaving Critical or High a review names, and the most replaced values per field.
LOWERED_SHOWN = 50
REPLACED_SHOWN = 20

#: How an edit's audit rows begin, before its id: ``Bulk edit 4f1c09ab72de of 3 agent(s): dc01``.
EDIT_LABEL = "Bulk edit"

ONE_CUSTOMER = "Role, services, owner and business unit can be changed for one customer's agents at a time"
CHANGED = "One of these agents changed after the review, so nothing was saved. Review the changes again"
BUSY = "One of these agents is in use by a response action or another edit, so nothing was saved. Try again in a few minutes"
TAG_CLASH = "One of these agents already has one of these tags in another spelling, so nothing was saved"

_HIGH = criticality_rank("High")


@dataclass(frozen=True)
class Found:
    """An agent the request names, as first read."""

    id: int
    agent_id: str
    customer_code: Optional[str]
    hostname: str


@dataclass
class Reading:
    """The agents as read for the review, or under their locks for the edit."""

    held: List[Held] = field(default_factory=list)
    #: The agents' own context rows, and the agents whose row is a previous customer's.
    contexts: Dict[int, Any] = field(default_factory=dict)
    stale_contexts: Set[int] = field(default_factory=set)
    #: Tags written for an agent's previous customer, by agent.
    stale_tags: Dict[int, List[int]] = field(default_factory=lambda: defaultdict(list))


# ── reading ──────────────────────────────────────────────────────────────────────────────────────


async def _find(targets: List[AgentToEdit], user: User, session: AsyncSession) -> Tuple[List[Found], List[LeftOutAgent]]:
    """The agents the request names, each once and in id order, and those it names that aren't one agent
    the caller can see."""
    scope = await scoped_customer_codes(user, None, session)
    by_agent_id: Dict[str, List[Found]] = defaultdict(list)
    if scope != []:
        query = select(Agents.id, Agents.agent_id, Agents.customer_code, Agents.hostname)
        query = query.where(Agents.agent_id.in_(sorted({target.agent_id for target in targets})))
        if scope is not None:
            query = query.where(Agents.customer_code.in_(scope))
        for row in (await session.execute(query)).all():
            by_agent_id[row.agent_id].append(Found(*row))
    found: Dict[int, Found] = {}
    left_out = []
    for target in targets:
        matches = [agent for agent in by_agent_id.get(target.agent_id, ()) if _answers(agent, target)]
        if len(matches) == 1:
            found[matches[0].id] = matches[0]
        else:
            left_out.append(_left_out(target, AMBIGUOUS if matches else NOT_FOUND))
    return [found[row_id] for row_id in sorted(found)], left_out


def _answers(agent: Found, target: AgentToEdit) -> bool:
    return (target.customer_code is None or same_customer(agent.customer_code, target.customer_code)) and (
        target.hostname is None or (agent.hostname or "").casefold() == target.hostname.casefold()
    )


def _left_out(agent: Any, reason: str) -> LeftOutAgent:
    return LeftOutAgent(
        agent_id=agent.agent_id,
        hostname=agent.hostname,
        customer_code=agent.customer_code,
        reason=reason,
        message=REASONS[reason],
    )


async def read_agents(found: List[Found], session: AsyncSession, *, rules: bool, context: bool, lock: bool = False) -> Reading:
    """What the agents (in id order) hold: the rules behind their levels when ``rules``, their context and
    tags when ``context``; their rows locked when ``lock``. A 409 when one is gone, renamed or another
    customer's since it was found."""
    read = Reading()
    row_ids = [agent.id for agent in found]
    query = select(Agents.id, Agents.agent_id, Agents.customer_code, Agents.hostname, Agents.criticality, Agents.critical_asset)
    query = query.where(Agents.id.in_(row_ids)).order_by(Agents.id)
    agents = (await session.execute(query.with_for_update() if lock else query)).all()
    if [Found(*agent[:4]) for agent in agents] != found:
        raise HTTPException(status_code=409, detail=CHANGED)
    given = await rules_behind(row_ids, session) if rules else {}
    tags: Dict[int, List[HeldTag]] = defaultdict(list)
    if context:
        customers = {agent.id: agent.customer_code for agent in agents}
        for row in await _context_rows(row_ids, session, lock):
            if same_customer(row.customer_code, customers[row.agent_row_id]):
                read.contexts[row.agent_row_id] = row
            else:
                read.stale_contexts.add(row.agent_row_id)
        tag = AgentAssetTag
        query = select(tag.id, tag.agent_row_id, tag.customer_code, tag.tag_key, tag.tag_value)
        for row in (await session.execute(query.where(tag.agent_row_id.in_(row_ids)).order_by(tag.id))).all():
            if same_customer(row.customer_code, customers[row.agent_row_id]):
                tags[row.agent_row_id].append(HeldTag(row.id, row.tag_key, row.tag_value or ""))
            else:
                read.stale_tags[row.agent_row_id].append(row.id)
    for agent in agents:
        context = read.contexts.get(agent.id)
        read.held.append(
            Held(
                row_id=agent.id,
                agent_id=agent.agent_id,
                hostname=agent.hostname,
                customer_code=agent.customer_code,
                criticality=normalize_criticality(agent.criticality),
                critical_asset=bool(agent.critical_asset),
                rule=given.get((agent.id, normalize_criticality(agent.criticality))),
                role=context.role if context else None,
                owner=context.owner if context else None,
                business_unit=context.business_unit if context else None,
                services=tuple(context.services or ()) if context else (),
                tags=tuple(tags[agent.id]),
            ),
        )
    return read


async def _reading(found: List[Found], changes: Changes, session: AsyncSession, *, lock: bool = False) -> Reading:
    """``read_agents`` for what ``changes`` touches."""
    return await read_agents(found, session, rules=CRITICALITY in changes.fields, context=changes.needs_customer, lock=lock)


async def _context_rows(row_ids: List[int], session: AsyncSession, lock: bool) -> List[Any]:
    """The agents' context rows. To lock them, the ones that exist are looked up first."""
    table = AgentAssetContext.__table__
    if not lock:
        return (await session.execute(select(table).where(table.c.agent_row_id.in_(row_ids)))).all()
    existing = (await session.execute(select(table.c.agent_row_id).where(table.c.agent_row_id.in_(row_ids)))).scalars().all()
    if not existing:
        return []
    query = select(table).where(table.c.agent_row_id.in_(existing)).order_by(table.c.agent_row_id)
    return (await session.execute(query.with_for_update())).all()


def _planned(read: Reading, changes: Changes) -> List[Plan]:
    """A plan per agent. A 400 when what one customer's portal users read would go to two customers."""
    if changes.customer_texts and len({held.customer_code.casefold() for held in read.held if held.customer_code}) > 1:
        raise HTTPException(status_code=400, detail=ONE_CUSTOMER)
    return [plan(held, changes) for held in read.held]


# ── the review ───────────────────────────────────────────────────────────────────────────────────


async def preview(body: BulkPreviewBody, user: User, session: AsyncSession) -> BulkReview:
    """What the edit would do. Writes nothing and locks nothing."""
    changes = body.changes.asked(body.only_missing)
    found, left_out = await _find(body.agents, user, session)
    plans = _planned(await _reading(found, changes, session), changes)
    covered = [planned for planned in plans if planned.problem is None]
    customers = Counter(planned.held.customer_code for planned in covered)
    followed = await after_edit(covered, session)
    lowered = lowered_agents(covered, followed)
    return BulkReview(
        agents=len(covered),
        changing=sum(planned.changes for planned in covered),
        customers=[CustomerCount(customer_code=code, agents=count) for code, count in customers.most_common()],
        fields=[_field_review(name, value, covered) for name, value in changes.fields.items()],
        items=_item_reviews(changes, covered),
        lowered=lowered[:LOWERED_SHOWN],
        lowered_total=len(lowered),
        rules=rule_effects(followed.values()),
        left_out=left_out + _unplanned(plans),
        review=review_token(changes, plans),
    )


def _unplanned(plans: List[Plan]) -> List[LeftOutAgent]:
    return [_left_out(planned.held, planned.problem) for planned in plans if planned.problem is not None]


def _field_review(name: str, value: Optional[str], plans: List[Plan]) -> FieldReview:
    review = FieldReview(field=name, value=value)
    replaced: Counter = Counter()
    for planned in plans:
        current = getattr(planned.held, name)
        if name == CRITICALITY and planned.held.rule and (value is None or (name in planned.fields and current == value)):
            review.by_rule += 1
        elif name in planned.fields:
            if current:
                replaced[current] += 1
            else:
                review.filled += 1
        elif current == value:
            review.unchanged += 1
        else:
            review.kept += 1
    review.replaced = sum(replaced.values())
    review.replaced_values = [ReplacedValue(value=current, agents=count) for current, count in replaced.most_common(REPLACED_SHOWN)]
    return review


def _item_reviews(changes: Changes, plans: List[Plan]) -> List[ItemReview]:
    """How many agents gain or lose each service and tag."""
    counts: Counter = Counter()
    for planned in plans:
        if planned.services is not None:
            before = {name.casefold() for name in planned.held.services}
            after = {name.casefold() for name in planned.services}
            counts.update(("services", "add", name) for name in after - before)
            counts.update(("services", "remove", name) for name in before - after)
        counts.update(("tags", "add", tag_text(pair)) for pair in planned.add_tags)
        counts.update(("tags", "remove", tag_text((tag.key, tag.value)).casefold()) for tag in planned.remove_tags)
    asked = [("services", "add", name, name.casefold()) for name in changes.add_services]
    asked += [("services", "remove", name, name.casefold()) for name in changes.remove_services]
    asked += [("tags", "add", tag_text(pair), tag_text(pair)) for pair in changes.add_tags]
    asked += [("tags", "remove", tag_text(pair), tag_text(pair).casefold()) for pair in changes.remove_tags]
    return [
        ItemReview(
            field=name,
            action=action,
            value=value,
            changed=counts[(name, action, key)],
            unchanged=len(plans) - counts[(name, action, key)],
        )
        for name, action, value, key in asked
    ]


def rule_effects(outcomes: Iterable[Outcome]) -> List[RuleEffect]:
    effects = Counter((outcome.level, outcome.rule.name if outcome.rule else None) for outcome in outcomes)
    return [RuleEffect(criticality=level, rule=rule, agents=count) for (level, rule), count in effects.most_common()]


def lowered_agents(plans: List[Plan], followed: Dict[int, Outcome]) -> List[LoweredAgent]:
    """The agents that leave Critical or High for a lower level or Not set, once the criticality rules have
    ``followed`` the edit: the most critical first, then by host name."""
    lowered = []
    for planned in plans:
        held, outcome = planned.held, followed.get(planned.held.row_id)
        level = outcome.level if outcome else planned.fields.get(CRITICALITY, held.criticality)
        if criticality_rank(held.criticality) >= _HIGH and criticality_rank(level) < criticality_rank(held.criticality):
            lowered.append(held)
    lowered.sort(key=lambda held: (-criticality_rank(held.criticality), (held.hostname or "").casefold()))
    return [
        LoweredAgent(agent_id=held.agent_id, hostname=held.hostname, customer_code=held.customer_code, criticality=held.criticality)
        for held in lowered
    ]


# ── the edit ─────────────────────────────────────────────────────────────────────────────────────


async def apply(body: BulkEditBody, user: User, session: AsyncSession, request: Optional[Request] = None) -> BulkEditResponse:
    """Write what the review showed: all of it, or nothing."""
    changes = body.changes.asked(body.only_missing)
    found, left_out = await _find(body.agents, user, session)
    await session.commit()  # ends the snapshot these reads were made in
    edit_id = uuid4().hex[:12]
    async with all_or_nothing(session, adds_tags=bool(changes.add_tags)):
        read = await _reading(found, changes, session, lock=True)
        plans = _planned(read, changes)
        if review_token(changes, plans) != body.review:
            raise HTTPException(status_code=409, detail=CHANGED)
        changing = [planned for planned in plans if planned.changes]
        if changing:
            await write_plans(changing, read, edit_id, user, request, session)
    if changing:
        logger.info(f"Bulk edit {edit_id} by {user.username}: {len(changing)} agent(s) changed")
        followed = [planned.held.row_id for planned in changing if planned.rules_follow]
        if followed:
            await apply_now(followed, session)
    return BulkEditResponse(
        success=True,
        message=f"{len(changing)} agent(s) updated" if changing else "Nothing to change",
        updated=len(changing),
        left_out=left_out + _unplanned(plans),
        edit_id=edit_id if changing else None,
    )


@asynccontextmanager
async def all_or_nothing(session: AsyncSession, *, adds_tags: bool) -> AsyncIterator[None]:
    """The block's writes committed together, or none of them. Its statements wait ``LOCK_WAIT_SECONDS`` for
    a row lock; a lock held longer, or a tag an agent has in another spelling, is a 409 with nothing saved."""
    try:
        async with lock_wait(session, LOCK_WAIT_SECONDS):
            yield
        await session.commit()
    except HTTPException:
        await session.rollback()
        raise
    except DBAPIError as e:
        await session.rollback()
        if isinstance(e, IntegrityError):
            raise HTTPException(status_code=409, detail=TAG_CLASH if adds_tags else CHANGED) from None
        if is_lock_conflict(e):
            raise HTTPException(status_code=409, detail=BUSY) from None
        raise


async def write_plans(
    plans: List[Plan],
    read: Reading,
    edit_id: str,
    user: User,
    request: Optional[Request],
    session: AsyncSession,
    *,
    via: str = VIA_BULK,
    label: str = EDIT_LABEL,
) -> None:
    """The plans' changes and their audit rows, in as many statements for one agent as for 2,000. ``via`` and
    ``label`` say in the audit rows how they were asked for: an edit, or an imported asset list."""
    levels: Dict[Optional[str], List[int]] = defaultdict(list)
    for planned in plans:
        if CRITICALITY in planned.fields:
            levels[planned.fields[CRITICALITY]].append(planned.held.row_id)
    for level, row_ids in levels.items():
        await set_criticality_of(row_ids, level, session)

    # An agent whose context or tags change loses what was written for its previous customer.
    described = [planned.held.row_id for planned in plans if planned.context_changes or planned.tags_change]
    rewritten = [planned for planned in plans if planned.context_changes]
    contexts, tags = AgentAssetContext.__table__, AgentAssetTag.__table__
    old_contexts = [row_id for row_id in described if row_id in read.stale_contexts]
    old_contexts += [planned.held.row_id for planned in rewritten if planned.held.row_id in read.contexts]
    old_tags = [tag_id for row_id in described for tag_id in read.stale_tags.get(row_id, ())]
    old_tags += [tag.id for planned in plans for tag in planned.remove_tags]
    now = now_utc()
    if old_contexts:
        await session.execute(delete(contexts).where(contexts.c.agent_row_id.in_(old_contexts)))
    if old_tags:
        await session.execute(delete(tags).where(tags.c.id.in_(old_tags)))
    if rewritten:
        await session.execute(insert(contexts), [_context_row(planned, read, user, now) for planned in rewritten])
    new_tags = [
        {
            "agent_row_id": planned.held.row_id,
            "customer_code": planned.held.customer_code,
            "tag_key": key,
            "tag_value": value,
            "created_at": now,
            "created_by_username": user.username,
        }
        for planned in plans
        for key, value in planned.add_tags
    ]
    if new_tags:
        await session.execute(insert(tags), new_tags)
    await add_audit_events(session, _audit_events(plans, read, edit_id, user, _client_ip(request), via, label))


def _context_row(planned: Plan, read: Reading, user: User, now: Any) -> Dict[str, Any]:
    """The agent's whole context row after the edit, its notes as they were."""
    held = planned.held
    before = read.contexts.get(held.row_id)
    return {
        "agent_row_id": held.row_id,
        "customer_code": held.customer_code,
        **{name: planned.fields.get(name, getattr(held, name)) for name in ("role", "owner", "business_unit")},
        "services": list(held.services if planned.services is None else planned.services),
        "notes": before.notes if before else None,
        "version": before.version + 1 if before else 1,
        "created_at": before.created_at if before else now,
        "updated_at": now,
        "updated_by_user_id": user.id,
        "updated_by_username": user.username,
    }


def _audit_events(
    plans: List[Plan],
    read: Reading,
    edit_id: str,
    user: User,
    source_ip: Optional[str],
    via: str,
    label: str,
) -> List[Dict[str, Any]]:
    """The rows a single edit writes, with only what changed, and one row for all the tags an agent gains
    or loses. The edit's id is in the details, which the audit log's search covers."""
    events = []
    for planned in plans:
        held = planned.held
        details = f"{label} {edit_id} of {len(plans)} agent(s): {held.hostname}"
        described = planned.context_changes or planned.tags_change
        if described and (held.row_id in read.stale_contexts or held.row_id in read.stale_tags):
            details = f"{details}; {STALE_DETAILS}"
        for action, old, new in _changes_of(planned):
            events.append(
                {
                    "action": action,
                    "actor_user_id": user.id,
                    "actor_username": user.username,
                    "customer_code": held.customer_code,
                    "entity_type": "agent",
                    "entity_id": held.agent_id,
                    "old_value": old,
                    "new_value": {**(new or {}), "via": via},
                    "source_ip": source_ip,
                    "details": details,
                },
            )
    return events


def _changes_of(planned: Plan) -> List[Tuple[AuditAction, Optional[Dict[str, Any]], Optional[Dict[str, Any]]]]:
    """What changed on one agent, as (action, old value, new value)."""
    held = planned.held
    rows: List[Tuple[AuditAction, Optional[Dict[str, Any]], Optional[Dict[str, Any]]]] = []
    if CRITICALITY in planned.fields:
        level = planned.fields[CRITICALITY]
        old = {"criticality": held.criticality, "critical_asset": held.critical_asset, **({"rule": held.rule} if held.rule else {})}
        rows.append((AuditAction.AGENT_CRITICALITY_CHANGE, old, {"criticality": level, "critical_asset": is_critical(level)}))
    if planned.context_changes:
        new = {name: value for name, value in planned.fields.items() if name != CRITICALITY}
        old = {name: getattr(held, name) for name in new}
        if planned.services is not None:
            old["services"], new["services"] = list(held.services), list(planned.services)
        rows.append((AuditAction.AGENT_ASSET_CONTEXT_UPDATE, old, new))
    if planned.add_tags:
        rows.append((AuditAction.AGENT_ASSET_TAG_ADD, None, {"tags": [tag_text(pair) for pair in planned.add_tags]}))
    if planned.remove_tags:
        gone = [tag_text((tag.key, tag.value)) for tag in planned.remove_tags]
        rows.append((AuditAction.AGENT_ASSET_TAG_REMOVE, {"tags": gone}, None))
    return rows
