"""Criticality rules (#1434): applying them, and changing them.

``utils/criticality_rules.py`` says which rule counts for an agent. Everything here goes by it:

- ``apply_rules``, the job, gives every agent its level after the automatic tags have been refreshed. An
  agent no rule matches any more goes back to Not set.
- ``apply_now`` does the same for one agent, or the agents of a bulk edit, right after a person changed
  their tags or put them back to Not set.
- ``preview`` shows what a change to a rule would do, and ``change`` makes it in one transaction, audit rows
  included: what was shown, or nothing (409).

Locks (MySQL, REPEATABLE READ), always in this order:

- The rules: for update to change one, else shared.
- The agents that change, in id order. Whoever sets a criticality locks the agent first, but nobody needs
  that lock to add or remove a tag: they apply the rules to the agent next, and wait for their turn.
- Plain reads come after the locks, in a transaction that has read nothing yet, so they see whatever it
  waited for.
"""

import asyncio
from collections import Counter
from collections import defaultdict
from dataclasses import dataclass
from dataclasses import replace
from functools import cached_property
from typing import AbstractSet
from typing import Any
from typing import Dict
from typing import Iterable
from typing import Iterator
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Sequence
from typing import Tuple

from fastapi import HTTPException
from fastapi import Request
from loguru import logger
from sqlalchemy import delete
from sqlalchemy import func
from sqlalchemy import insert
from sqlalchemy import select
from sqlalchemy import true
from sqlalchemy import update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.schema.asset_context import AssetTag
from app.agents.asset_context.schema.criticality_rules import ReviewedAgent
from app.agents.asset_context.schema.criticality_rules import RuleBody
from app.agents.asset_context.schema.criticality_rules import RuleOut
from app.agents.asset_context.schema.criticality_rules import RuleReview
from app.agents.asset_context.schema.criticality_rules import RuleReviewGroup
from app.agents.asset_context.services.asset_context import _iso
from app.agents.asset_context.services.asset_context import tag_join
from app.agents.asset_context.services.criticality import VIA_RULE
from app.agents.asset_context.services.criticality import forget_rule
from app.agents.asset_context.services.criticality import set_by_rules
from app.agents.asset_context.utils.bulk import CRITICALITY
from app.agents.asset_context.utils.bulk import Plan
from app.agents.asset_context.utils.bulk import fold_tag
from app.agents.asset_context.utils.bulk import tag_text
from app.agents.asset_context.utils.criticality import is_critical
from app.agents.asset_context.utils.criticality import normalize_criticality
from app.agents.asset_context.utils.criticality_rules import NEW
from app.agents.asset_context.utils.criticality_rules import Agent
from app.agents.asset_context.utils.criticality_rules import HeldTag
from app.agents.asset_context.utils.criticality_rules import Outcome
from app.agents.asset_context.utils.criticality_rules import Rule
from app.agents.asset_context.utils.criticality_rules import outcomes
from app.agents.asset_context.utils.criticality_rules import review_token
from app.audit.models.audit import AuditAction
from app.audit.services.audit import _client_ip
from app.audit.services.audit import add_audit_events
from app.auth.models.users import User
from app.db.lock_wait import is_lock_conflict
from app.db.lock_wait import lock_wait
from app.db.universal_models import AgentAssetTag
from app.db.universal_models import AgentAutomaticTag
from app.db.universal_models import AgentRuleLevel
from app.db.universal_models import Agents
from app.db.universal_models import CriticalityRule
from app.db.universal_models import Customers
from app.incidents.services.alert_priority import count_moved
from app.time_utils import now_utc

CHUNK = 500
#: Past this many agents, reading them all is cheaper than asking for each.
MANY = 2000
#: A Talon response action keeps its host's row locked while Velociraptor runs.
LOCK_WAIT_SECONDS = 5
MAX_RULES = 50
#: The most agents a review names per group.
SHOWN = 50
#: Who changed a level, in the audit row, when no admin changed a rule.
ACTOR = "criticality rules"
SHARED, FOR_UPDATE = "shared", "for update"

RULE_NOT_FOUND = "Rule not found"
NAME_TAKEN = "Another rule has this name"
TOO_MANY_RULES = f"At most {MAX_RULES} rules: delete one first"
UNKNOWN_CUSTOMER = "One of these customers doesn't exist"
RULE_CHANGED = "Someone else changed this rule after you opened it, so nothing was saved. Open it again"
CHANGED = "The rules or one of these agents changed after the review, so nothing was saved. Review the change again"
BUSY = "One of these agents is in use by a response action or another edit, so nothing was saved. Try again in a few minutes"

_RULES = CriticalityRule.__table__
_AGENT = (Agents.id, Agents.agent_id, Agents.hostname, Agents.customer_code, Agents.os, Agents.criticality, Agents.critical_asset)


class Applied(NamedTuple):
    #: Agents whose level changed.
    changed: int
    #: Agents left for the next run.
    failed: int


def _chunks(items: Sequence[Any]) -> Iterator[Sequence[Any]]:
    return (items[at : at + CHUNK] for at in range(0, len(items), CHUNK))


# ── reading ──────────────────────────────────────────────────────────────────────────────────────


def _rule(row: Any) -> Rule:
    return Rule(
        id=row.id,
        name=row.name,
        level=normalize_criticality(row.level),
        tags=tuple((tag["key"], tag["value"]) for tag in row.tags),
        servers_only=row.servers_only,
        listening_only=row.listening_only,
        customer_scope=row.customer_scope,
        customer_codes=tuple(row.customer_codes),
        enabled=row.enabled,
        version=row.version,
    )


async def _rules(session: AsyncSession, lock: Optional[str] = None) -> List[Rule]:
    query = select(_RULES).order_by(_RULES.c.id)
    if lock is not None:
        query = query.with_for_update(read=lock == SHARED)
    return [_rule(row) for row in (await session.execute(query)).all()]


def _switched_on(rules: Iterable[Rule]) -> List[Rule]:
    return [rule for rule in rules if rule.enabled]


async def _agents(rules: Sequence[Rule], session: AsyncSession, row_ids: Optional[Sequence[int]] = None) -> List[Agent]:
    """These agents, or every one with a tag of these rules or a level a rule gave, in id order. Of their
    tags, only the rules' are read, and only those that count for the customer the agent has now."""
    some = row_ids if row_ids is not None and len(row_ids) <= MANY else None

    def among(column: Any) -> list:
        return [] if some is None else [column.in_(some)]

    tags: Dict[int, List[HeldTag]] = defaultdict(list)
    keys = {key.lower() for rule in rules for key, _value in rule.tags}
    for tag, on_network in ((AgentAssetTag, true()), (AgentAutomaticTag, AgentAutomaticTag.listens_on_network)):
        query = select(tag.agent_row_id, tag.tag_key, tag.tag_value, on_network).join(Agents, tag_join(tag))
        query = query.where(func.lower(tag.tag_key).in_(keys), *among(tag.agent_row_id))
        for row_id, key, value, listens in (await session.execute(query)).all():
            tags[row_id].append(HeldTag(*fold_tag(key, value), tag is AgentAutomaticTag, bool(listens)))
    query = select(AgentRuleLevel.agent_row_id, AgentRuleLevel.rule_id, AgentRuleLevel.level)
    given = {row.agent_row_id: row for row in (await session.execute(query.where(*among(AgentRuleLevel.agent_row_id)))).all()}

    wanted = set(tags) | set(given) if row_ids is None else set(row_ids)
    query = select(*_AGENT).order_by(Agents.id)
    if len(wanted) <= MANY:
        query = query.where(Agents.id.in_(wanted))
    agents = []
    for number, row in enumerate((await session.execute(query)).all(), start=1):
        if number % CHUNK == 0:
            await asyncio.sleep(0)  # tens of thousands of agents: the event loop gets a turn now and then
        if row.id in wanted:
            level, stored = normalize_criticality(row.criticality), given.get(row.id)
            agents.append(
                Agent(
                    row_id=row.id,
                    agent_id=row.agent_id,
                    hostname=row.hostname or "",
                    customer_code=row.customer_code,
                    os=row.os or "",
                    level=level,
                    critical_asset=bool(row.critical_asset),
                    rule_id=stored.rule_id if stored is not None and stored.level == level else None,
                    tags=tuple(tags.get(row.id, ())),
                    stored=stored is not None,
                ),
            )
    return agents


async def levels_without(keys: AbstractSet[str], row_ids: Sequence[int], session: AsyncSession) -> Dict[int, Optional[str]]:
    """What the rules would give these agents if none went by a tag with one of these keys, by ``agents.id``: of those whose
    level a rule gave, the ones that would have another. ``keys`` are in lower case."""
    rules = _switched_on(await _rules(session))
    others = [replace(rule, tags=tuple(pair for pair in rule.tags if pair[0].lower() not in keys)) for rule in rules]
    if others == rules:
        return {}
    found = {}
    for chunk in _chunks(await _agents(others, session, row_ids)):
        # An agent without a level isn't one of them: the job may be about to give it one.
        given = (outcome for outcome in outcomes(others, chunk) if outcome.agent.level is not None)
        found.update({outcome.agent.row_id: outcome.level for outcome in given if outcome.new_level})
        await asyncio.sleep(0)
    return found


async def _lock(row_ids: Sequence[int], session: AsyncSession) -> None:
    for chunk in _chunks(sorted(row_ids)):
        await session.execute(select(Agents.id).where(Agents.id.in_(chunk)).order_by(Agents.id).with_for_update())


# ── applying ─────────────────────────────────────────────────────────────────────────────────────


async def apply_rules(session: AsyncSession) -> Applied:
    """One run of the job. Each chunk commits on its own, and one that another transaction stops is left for
    the next run."""
    rules = _switched_on(await _rules(session))
    agents = await _agents(rules, session) if rules else []  # a rule leaves no level behind when it is switched off
    waiting = [outcome.agent.row_id for outcome in outcomes(rules, agents) if outcome.changes]
    await session.commit()
    changed = failed = 0
    for chunk in _chunks(waiting):
        try:
            changed += len(await _apply(chunk, session))
        except DBAPIError as e:
            await session.rollback()
            if not (isinstance(e, IntegrityError) or is_lock_conflict(e)):
                raise
            failed += len(chunk)
            logger.warning(f"Criticality rules: {len(chunk)} agent(s) left for the next run: {type(e.orig).__name__}")
    return Applied(changed, failed)


async def apply_now(row_ids: Sequence[int], session: AsyncSession) -> Dict[int, Optional[str]]:
    """The rules for these agents, right after a person's change. The change is committed and stays whatever
    happens here: if this fails, the job does it. Returns the levels that changed, by ``agents.id``."""
    try:
        # A session of its own: rolling the request's back would expire what the request still reads.
        async with AsyncSession(session.bind) as own:
            return await _apply(row_ids, own)
    except Exception as e:  # noqa: BLE001 - the job does it
        logger.warning(f"Criticality rules: {len(row_ids)} agent(s) left for the next run: {type(e).__name__}")
        return {}


async def after_edit(plans: Sequence[Plan], session: AsyncSession) -> Dict[int, Outcome]:
    """What ``apply_now`` would do after a bulk edit, for its review: the agents whose level it changes, by
    ``agents.id``."""
    edits = {planned.held.row_id: planned for planned in plans if planned.rules_follow}
    rules = _switched_on(await _rules(session)) if edits else []
    if not rules:
        return {}
    edited = []
    for agent in await _agents(rules, session, list(edits)):
        planned = edits[agent.row_id]
        if CRITICALITY in planned.fields:
            agent = replace(agent, level=planned.fields[CRITICALITY], rule_id=None)
        if planned.tags_change:
            kept = [(tag.key, tag.value) for tag in planned.held.tags if tag not in planned.remove_tags]
            by_hand = (HeldTag(*fold_tag(*pair)) for pair in (*kept, *planned.add_tags))
            agent = replace(agent, tags=(*(tag for tag in agent.tags if tag.automatic), *by_hand))
        edited.append(agent)
    return {outcome.agent.row_id: outcome for outcome in outcomes(rules, edited) if outcome.new_level}


async def _apply(row_ids: Sequence[int], session: AsyncSession) -> Dict[int, Optional[str]]:
    """Give these agents what the rules say, in one transaction. Returns the levels that changed, by
    ``agents.id``."""
    changing: List[Outcome] = []
    async with lock_wait(session, LOCK_WAIT_SECONDS):
        rules = _switched_on(await _rules(session, SHARED))
        if rules:
            await _lock(row_ids, session)
            changing = [outcome for outcome in outcomes(rules, await _agents(rules, session, row_ids)) if outcome.changes]
            await _write(changing, rules, session)
    await session.commit()
    return {outcome.agent.row_id: outcome.level for outcome in changing if outcome.new_level}


async def _write(
    changing: Sequence[Outcome],
    rules: Sequence[Rule],
    session: AsyncSession,
    user: Optional[User] = None,
    request: Optional[Request] = None,
) -> None:
    """Store the outcomes with their audit rows. ``rules``: as they were, for the names of the rules that
    gave the levels being replaced."""
    names = {rule.id: rule.name for rule in rules}
    for chunk in _chunks(changing):
        await set_by_rules(chunk, session)
        events = [
            _audit_event(outcome, names.get(outcome.agent.rule_id), user, _client_ip(request)) for outcome in chunk if outcome.new_level
        ]
        await add_audit_events(session, events)


def _audit_event(outcome: Outcome, old_rule: Optional[str], user: Optional[User], source_ip: Optional[str]) -> Dict[str, Any]:
    agent, rule = outcome.agent, outcome.rule
    old = {"criticality": agent.level, "critical_asset": agent.critical_asset}
    new = {"criticality": outcome.level, "critical_asset": is_critical(outcome.level), "via": VIA_RULE}
    return {
        "action": AuditAction.AGENT_CRITICALITY_CHANGE,
        "actor_user_id": user.id if user else None,
        "actor_username": user.username if user else ACTOR,
        "customer_code": agent.customer_code,
        "entity_type": "agent",
        "entity_id": agent.agent_id,
        "old_value": {**old, "rule": old_rule} if old_rule else old,
        "new_value": {**new, "rule": rule.name} if rule else new,
        "source_ip": source_ip,
        "details": f'{agent.hostname}: rule "{rule.name}"' if rule else f'{agent.hostname}: no rule matches it any more (was "{old_rule}")',
    }


# ── the list ─────────────────────────────────────────────────────────────────────────────────────


async def list_rules(session: AsyncSession) -> List[RuleOut]:
    rows = (await session.execute(select(_RULES).order_by(_RULES.c.id))).all()
    rules = [_rule(row) for row in rows]
    agents = await _agents(rules, session)
    setting = Counter(agent.rule_id for agent in agents)
    return [
        RuleOut(
            id=rule.id,
            name=rule.name,
            level=rule.level,
            tags=[AssetTag(key=key, value=value) for key, value in rule.tags],
            servers_only=rule.servers_only,
            listening_only=rule.listening_only,
            customer_scope=rule.customer_scope,
            customer_codes=list(rule.customer_codes),
            enabled=rule.enabled,
            version=rule.version,
            updated_at=_iso(row.updated_at),
            updated_by=row.updated_by_username,
            matching=sum(rule.matches(agent) for agent in agents),
            setting=setting[rule.id],
        )
        for rule, row in zip(rules, rows)
    ]


# ── changing a rule ──────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Survey:
    """What a change to one rule would do."""

    #: The rule as it is, and as it would be: None before it exists, and once it is deleted.
    old: Optional[Rule]
    new: Optional[Rule]
    #: Every rule, as it is.
    rules: List[Rule]
    #: Agents the rule matches, switched on or not.
    matching: int
    #: What becomes of the agents the change is about: those the rule would match, switched on, and those
    #: whose level it gives now. The ones set by hand are apart.
    outcomes: List[Outcome]
    by_hand: List[Agent]

    @cached_property
    def changing(self) -> List[Outcome]:
        return [outcome for outcome in self.outcomes if outcome.changes]

    @cached_property
    def token(self) -> str:
        was = [self.old.id, self.old.version] if self.old else None
        return review_token([was, _audited(self.new) if self.new else None], self.changing)


def _audited(rule: Rule) -> Dict[str, Any]:
    """A rule as its audit row shows it."""
    return {
        "name": rule.name,
        "level": rule.level,
        "tags": [tag_text(pair) for pair in rule.tags],
        "servers_only": rule.servers_only,
        "listening_only": rule.listening_only,
        "customer_scope": rule.customer_scope,
        "customer_codes": list(rule.customer_codes),
        "enabled": rule.enabled,
    }


async def _survey(rule_id: Optional[int], body: Optional[RuleBody], session: AsyncSession) -> _Survey:
    rules = await _rules(session)
    old = next((rule for rule in rules if rule.id == rule_id), None)
    if rule_id is not None and old is None:
        raise HTTPException(status_code=404, detail=RULE_NOT_FOUND)
    new = await _asked(body, old, rules, session) if body is not None else None
    after = _switched_on(rule for rule in (*rules, new) if rule is not old and rule is not None)
    agents = await _agents([*after, new or old], session)
    matching = {agent.row_id for agent in agents if (new or old).matches(agent)}
    concerned = {agent.row_id for agent in agents if old is not None and agent.rule_id == old.id}
    if new is not None and new.enabled:
        concerned |= matching
    agents = [agent for agent in agents if agent.row_id in concerned]
    return _Survey(old, new, rules, len(matching), list(outcomes(after, agents)), [agent for agent in agents if agent.by_hand])


async def _asked(body: RuleBody, old: Optional[Rule], rules: Sequence[Rule], session: AsyncSession) -> Rule:
    """The rule as the request wants it, or a 422."""
    if any(rule is not old and rule.name.casefold() == body.name.casefold() for rule in rules):
        raise HTTPException(status_code=422, detail=NAME_TAKEN)
    if old is None and len(rules) >= MAX_RULES:
        raise HTTPException(status_code=422, detail=TOO_MANY_RULES)
    codes: List[str] = []
    if body.customer_codes:
        # A customer the rule already names may have been deleted since.
        known = [*(old.customer_codes if old else ()), *(await session.execute(select(Customers.customer_code))).scalars()]
        spelling = {code.casefold(): code for code in known}
        asked = {code.casefold() for code in body.customer_codes}
        if not asked <= set(spelling):
            raise HTTPException(status_code=422, detail=UNKNOWN_CUSTOMER)
        codes = sorted(spelling[code] for code in asked)
    return Rule(
        id=old.id if old else NEW,
        name=body.name,
        level=body.level,
        tags=tuple((tag.key, tag.value or "") for tag in body.tags),
        servers_only=body.servers_only,
        listening_only=body.listening_only,
        customer_scope=body.customer_scope,
        customer_codes=tuple(codes),
        enabled=body.enabled,
        version=old.version if old else 1,
    )


async def preview(rule_id: Optional[int], version: Optional[int], body: Optional[RuleBody], session: AsyncSession) -> RuleReview:
    """What the change would do: a rule saved, or without a ``body`` deleted. Writes nothing and locks nothing.
    A 409 unless the rule is still the ``version`` the caller has seen: a save replaces the whole rule, and
    would undo what someone else changed."""
    survey = await _survey(rule_id, body, session)
    if survey.old is not None and survey.old.version != version:
        raise HTTPException(status_code=409, detail=RULE_CHANGED)
    names = {rule.id: rule.name for rule in survey.rules}
    groups: Dict[Any, List[Agent]] = defaultdict(list)
    for outcome in survey.outcomes:
        now = (outcome.agent.level, names.get(outcome.agent.rule_id))
        groups[(not outcome.new_level, *now, outcome.level, outcome.rule.name if outcome.rule else None)].append(outcome.agent)
    new_levels = {outcome.agent.row_id: outcome.level for outcome in survey.outcomes if outcome.new_level}
    up, down = await count_moved(new_levels, session)
    reviewed = [
        RuleReviewGroup(
            criticality=level,
            rule=rule,
            new_criticality=new_level,
            new_rule=new_rule,
            agents=len(agents),
            shown=_shown(agents),
        )
        for (_same, level, rule, new_level, new_rule), agents in sorted(groups.items(), key=lambda group: (group[0][0], -len(group[1])))
    ]
    if survey.by_hand:
        reviewed.append(RuleReviewGroup(by_hand=True, agents=len(survey.by_hand), shown=_shown(survey.by_hand)))
    return RuleReview(
        matching=survey.matching,
        changing=len(new_levels),
        groups=reviewed,
        alerts_up=up,
        alerts_down=down,
        review=survey.token,
    )


def _shown(agents: Sequence[Agent]) -> List[ReviewedAgent]:
    first = sorted(agents, key=lambda agent: (agent.hostname.casefold(), agent.row_id))[:SHOWN]
    return [
        ReviewedAgent(agent_id=agent.agent_id, hostname=agent.hostname, customer_code=agent.customer_code, criticality=agent.level)
        for agent in first
    ]


async def change(
    rule_id: Optional[int],
    body: Optional[RuleBody],
    review: str,
    user: User,
    session: AsyncSession,
    request: Optional[Request] = None,
) -> Tuple[int, int]:
    """Save a rule, or without a ``body`` delete it, and do to the agents what the review showed: all of it, or
    nothing. Returns the rule's id and how many agents changed level."""
    survey = await _survey(rule_id, body, session)
    await session.commit()  # ends the snapshot these reads were made in
    if survey.token != review:
        raise HTTPException(status_code=409, detail=CHANGED)
    try:
        async with lock_wait(session, LOCK_WAIT_SECONDS):
            await _rules(session, FOR_UPDATE)  # from here on, no run gives an agent a rule's level
            await _lock([outcome.agent.row_id for outcome in survey.changing], session)
            survey = await _survey(rule_id, body, session)
            if survey.token != review:
                raise HTTPException(status_code=409, detail=CHANGED)
            saved_id = await _save(survey, user, request, session)
        await session.commit()
    except HTTPException:
        await session.rollback()
        raise
    except DBAPIError as e:
        await session.rollback()
        if isinstance(e, IntegrityError) and survey.new is not None:  # a name the collation reads as another rule's
            raise HTTPException(status_code=422, detail=NAME_TAKEN) from None
        if is_lock_conflict(e):
            raise HTTPException(status_code=409, detail=BUSY) from None
        raise
    changed = sum(outcome.new_level for outcome in survey.changing)
    logger.info(f"Criticality rule {saved_id} {'saved' if survey.new else 'deleted'} by {user.username}: {changed} agent(s) changed level")
    return saved_id, changed


async def _save(survey: _Survey, user: User, request: Optional[Request], session: AsyncSession) -> int:
    """The rule, its agents' levels and the audit rows. Returns the rule's id."""
    old, new, changing = survey.old, survey.new, survey.changing
    if old is None:
        rule_id = (await session.execute(insert(_RULES).values(**_columns(new, 1, user)))).inserted_primary_key[0]
        saved = replace(new, id=rule_id)
        changing = [replace(outcome, rule=saved) if outcome.rule is new else outcome for outcome in changing]
    else:
        rule_id = old.id
        if new is not None and new != old:
            await session.execute(update(_RULES).where(_RULES.c.id == rule_id).values(**_columns(new, old.version + 1, user)))
    await _write(changing, survey.rules, session, user, request)
    if new is None:
        await forget_rule(rule_id, session)
        await session.execute(delete(_RULES).where(_RULES.c.id == rule_id))
    if new != old:
        action = AuditAction.CRITICALITY_RULE_UPDATE
        if old is None or new is None:
            action = AuditAction.CRITICALITY_RULE_CREATE if old is None else AuditAction.CRITICALITY_RULE_DELETE
        event = {
            "action": action,
            "actor_user_id": user.id,
            "actor_username": user.username,
            "entity_type": "criticality_rule",
            "entity_id": rule_id,
            "old_value": _audited(old) if old else None,
            "new_value": _audited(new) if new else None,
            "source_ip": _client_ip(request),
            "details": f"{(new or old).name}: {sum(outcome.new_level for outcome in changing)} agent(s) changed level",
        }
        await add_audit_events(session, [event])
    return rule_id


def _columns(rule: Rule, version: int, user: User) -> Dict[str, Any]:
    return {
        **_audited(rule),
        "tags": [{"key": key, "value": value} for key, value in rule.tags],
        "version": version,
        "updated_at": now_utc(),
        "updated_by_username": user.username,
    }
