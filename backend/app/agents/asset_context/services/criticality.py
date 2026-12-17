"""The one writer of an agent's criticality (#1410).

``agents.criticality`` and ``agents.critical_asset`` change together, here and nowhere else (a test
reads the backend's source for any other write to either). ``critical_asset`` is always
``criticality == "Critical"``: talon-analyst reads it over its read-only MySQL user, and the older
``/critical`` and ``/noncritical`` routes still speak in it.

Both columns go into one UPDATE whatever changed. An ORM flush writes only the attributes it saw
change, so two requests at once (Low → High beside High → Critical) could otherwise leave a High agent
flagged critical. The current values are read under the row's lock first, so the audit row's old value
is what was really replaced. A write that changes nothing writes and audits nothing.

``agent_rule_level`` holds the levels that criticality rules gave (#1434), and is written here too, under
the same lock:

- **A level set by hand is the person's from then on**, also when a rule had given the same one: the
  agent's row goes.
- **Not set hands the agent to the rules.** Those that match apply at once, and clearing a level a rule
  gave changes nothing.
"""

from collections import defaultdict
from typing import Any
from typing import Callable
from typing import Dict
from typing import List
from typing import Optional
from typing import Sequence
from typing import Tuple

from fastapi import HTTPException
from fastapi import Request
from loguru import logger
from sqlalchemy import delete
from sqlalchemy import insert
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.agents.asset_context.utils.criticality import CRITICAL
from app.agents.asset_context.utils.criticality import is_critical
from app.agents.asset_context.utils.criticality import normalize_criticality
from app.agents.asset_context.utils.criticality_rules import Outcome
from app.audit.models.audit import AuditAction
from app.audit.services.audit import record_audit_event
from app.auth.models.users import User
from app.db.universal_models import AgentRuleLevel
from app.db.universal_models import Agents
from app.db.universal_models import CriticalityRule
from app.time_utils import now_utc

#: How the change was asked for, in the audit row.
VIA_CRITICALITY = "criticality"
VIA_CRITICAL = "critical"
VIA_NONCRITICAL = "noncritical"
VIA_SYNC = "sync"
VIA_BULK = "bulk"
#: An imported asset list (#1430).
VIA_IMPORT = "import"
VIA_RULE = "rule"

AGENT_NOT_FOUND = "Agent not found"


async def _locked_current(agent: Agents, session: AsyncSession) -> Tuple[Optional[str], bool]:
    """The stored criticality and flag, read under the row's lock (columns, not the entity: the
    identity map would hand back the values this request read before)."""
    query = select(Agents.criticality, Agents.critical_asset).where(Agents.id == agent.id).with_for_update()
    row = (await session.execute(query)).first()
    if row is None:  # deleted since this request found it
        raise HTTPException(status_code=404, detail=AGENT_NOT_FOUND)
    return normalize_criticality(row.criticality), bool(row.critical_asset)


async def _rule_under_lock(agent: Agents, level: Optional[str], session: AsyncSession) -> Optional[str]:
    """The name of the rule that gave the agent this level. The agent's row is locked, and so is what is
    stored for it here, but never the rule: whoever changes a rule locks it before the agents."""
    query = select(AgentRuleLevel.rule_id, AgentRuleLevel.level).where(AgentRuleLevel.agent_row_id == agent.id).with_for_update()
    given = (await session.execute(query)).first()
    if given is None or given.level != level:
        return None
    name = (await session.execute(select(CriticalityRule.name).where(CriticalityRule.id == given.rule_id))).scalar()
    return name or str(given.rule_id)  # a rule added since this request's first read


async def _write(
    agent: Agents,
    decide: Callable[[Optional[str]], Optional[str]],
    user: User,
    session: AsyncSession,
    request: Optional[Request],
    via: str,
) -> bool:
    old_level, old_flag = await _locked_current(agent, session)
    rule = await _rule_under_lock(agent, old_level, session)
    level = decide(old_level)
    flag = is_critical(level)
    already_the_rules = rule is not None and (level is None or via == VIA_NONCRITICAL)
    if already_the_rules or (rule is None and (old_level, old_flag) == (level, flag)):
        await session.commit()  # releases the locks; nothing was written
        _sync(agent, old_level, old_flag)
        return False
    await set_criticality_of([agent.id], level, session)
    await session.commit()
    _sync(agent, level, flag)
    await record_audit_event(
        action=AuditAction.AGENT_CRITICALITY_CHANGE,
        actor_user_id=user.id,
        actor_username=user.username,
        customer_code=agent.customer_code,
        entity_type="agent",
        entity_id=agent.agent_id,
        old_value={"criticality": old_level, "critical_asset": old_flag, **({"rule": rule} if rule else {})},
        new_value={"criticality": level, "critical_asset": flag, "via": via},
        request=request,
    )
    logger.info(f"Agent {agent.agent_id} criticality: {old_level or 'Not set'} -> {level or 'Not set'} by {user.username}")
    if level is None:
        await follow_rules(agent, session)
    return True


def _sync(agent: Agents, level: Optional[str], flag: bool) -> None:
    """The request's copy of the agent, as stored, without marking it changed."""
    set_committed_value(agent, "criticality", level)
    set_committed_value(agent, "critical_asset", flag)


async def set_criticality(
    agent: Agents,
    level: Optional[str],
    user: User,
    session: AsyncSession,
    request: Optional[Request] = None,
    *,
    via: str = VIA_CRITICALITY,
) -> bool:
    """Set the level by hand (None for Not set). True when something changed: the level, or that a rule
    gave it. Put back to Not set, the agent may hold a rule's level afterwards."""
    wanted = normalize_criticality(level)
    return await _write(agent, lambda _current: wanted, user, session, request, via)


async def clear_critical(agent: Agents, user: User, session: AsyncSession, request: Optional[Request] = None) -> bool:
    """``/noncritical``: a Critical agent becomes Not set; any other level stays as it is (High stays
    High), its flag cleared if a hand edit had left it set. A level a rule gave stays. True when it changed."""
    return await _write(agent, lambda current: None if current == CRITICAL else current, user, session, request, VIA_NONCRITICAL)


async def follow_rules(agent: Agents, session: AsyncSession) -> None:
    """Apply the criticality rules to an agent right after a change that can alter what they say of it, and
    keep the request's copy of the agent as stored. The caller has committed the change."""
    # Imported here: the rules write through this module.
    from app.agents.asset_context.services.criticality_rules import apply_now

    changed = await apply_now([agent.id], session)
    if agent.id in changed:
        _sync(agent, changed[agent.id], is_critical(changed[agent.id]))


async def rules_behind(row_ids: List[int], session: AsyncSession) -> Dict[Tuple[int, str], str]:
    """The names of the rules that gave these agents a level, by ``agents.id`` and that level. An agent that
    has another level now was set by hand."""
    query = select(AgentRuleLevel.agent_row_id, AgentRuleLevel.level, CriticalityRule.name)
    query = query.join(CriticalityRule, CriticalityRule.id == AgentRuleLevel.rule_id).where(AgentRuleLevel.agent_row_id.in_(row_ids))
    return {(row_id, level): name for row_id, level, name in (await session.execute(query)).all()}


async def rule_behind(agent: Agents, session: AsyncSession) -> Optional[str]:
    """The name of the rule that gave the agent its level; None when it is Not set, or was set by hand."""
    return (await rules_behind([agent.id], session)).get((agent.id, normalize_criticality(agent.criticality)))


async def clear_for_another_machine(agent: Agents, session: AsyncSession) -> Optional[Dict[str, Any]]:
    """For the agent sync, when another customer's machine took over the agent's row: the level was the
    earlier machine's, so it goes back to Not set. In the caller's transaction: the caller commits, and
    then audits with the replaced values this returns (None when nothing was set)."""
    level, flag = await _locked_current(agent, session)
    if level is None and not flag:
        return None
    await set_criticality_of([agent.id], None, session)
    _sync(agent, None, False)
    return {"criticality": level, "critical_asset": flag}


async def _store(row_ids: List[int], level: Optional[str], session: AsyncSession) -> None:
    await session.execute(
        update(Agents)
        .where(Agents.id.in_(row_ids))
        .values(criticality=level, critical_asset=is_critical(level))
        .execution_options(synchronize_session=False),
    )


async def set_criticality_of(row_ids: List[int], level: Optional[str], session: AsyncSession) -> None:
    """One level for these agents, by ``agents.id``, set by hand. In the caller's transaction: the caller
    holds the rows' locks, writes the audit rows and commits."""
    await _store(row_ids, normalize_criticality(level), session)
    await session.execute(delete(AgentRuleLevel.__table__).where(AgentRuleLevel.agent_row_id.in_(row_ids)))


async def set_by_rules(outcomes: Sequence[Outcome], session: AsyncSession) -> None:
    """Store what the rules decided for these agents. In the caller's transaction: the caller locked the
    agents, read them after that, writes the audit rows and commits."""
    levels: Dict[Optional[str], List[int]] = defaultdict(list)
    for outcome in outcomes:
        if outcome.new_level:
            levels[outcome.level].append(outcome.agent.row_id)
    for level, row_ids in levels.items():
        await _store(row_ids, level, session)
    table, now = AgentRuleLevel.__table__, now_utc()
    # Only rows that exist: deleting a missing one locks the gap beside it, where another run may insert.
    stored = [outcome.agent.row_id for outcome in outcomes if outcome.agent.stored]
    if stored:
        await session.execute(delete(table).where(table.c.agent_row_id.in_(stored)))
    given = [
        {"agent_row_id": outcome.agent.row_id, "rule_id": outcome.rule.id, "level": outcome.level, "set_at": now}
        for outcome in outcomes
        if outcome.rule is not None
    ]
    if given:
        await session.execute(insert(table), given)


async def forget_rule(rule_id: int, session: AsyncSession) -> None:
    """Drop what is left of a rule about to be deleted. Its agents have been decided anew, so only a row
    somebody's SQL left behind is still there, and it would keep the rule from being deleted."""
    await session.execute(delete(AgentRuleLevel.__table__).where(AgentRuleLevel.rule_id == rule_id))
