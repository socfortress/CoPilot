"""The one writer of an agent's criticality (#1410).

``agents.criticality`` and ``agents.critical_asset`` change together, here and nowhere else (a test
reads the backend's source for any other write to either). ``critical_asset`` is always
``criticality == "Critical"``: talon-analyst reads it over its read-only MySQL user, and the older
``/critical`` and ``/noncritical`` routes still speak in it.

Both columns go into one UPDATE whatever changed. An ORM flush writes only the attributes it saw
change, so two requests at once (Low → High beside High → Critical) could otherwise leave a High agent
flagged critical. The current values are read under the row's lock first, so the audit row's old value
is what was really replaced. A write that changes nothing writes and audits nothing.
"""

from typing import Any
from typing import Callable
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

from fastapi import HTTPException
from fastapi import Request
from loguru import logger
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.agents.asset_context.utils.criticality import CRITICAL
from app.agents.asset_context.utils.criticality import is_critical
from app.agents.asset_context.utils.criticality import normalize_criticality
from app.audit.models.audit import AuditAction
from app.audit.services.audit import record_audit_event
from app.auth.models.users import User
from app.db.universal_models import Agents

#: How the change was asked for, in the audit row.
VIA_CRITICALITY = "criticality"
VIA_CRITICAL = "critical"
VIA_NONCRITICAL = "noncritical"
VIA_SYNC = "sync"
VIA_BULK = "bulk"

AGENT_NOT_FOUND = "Agent not found"


async def _locked_current(agent: Agents, session: AsyncSession) -> Tuple[Optional[str], bool]:
    """The stored criticality and flag, read under the row's lock (columns, not the entity: the
    identity map would hand back the values this request read before)."""
    query = select(Agents.criticality, Agents.critical_asset).where(Agents.id == agent.id).with_for_update()
    row = (await session.execute(query)).first()
    if row is None:  # deleted since this request found it
        raise HTTPException(status_code=404, detail=AGENT_NOT_FOUND)
    return normalize_criticality(row.criticality), bool(row.critical_asset)


async def _write(
    agent: Agents,
    decide: Callable[[Optional[str]], Optional[str]],
    user: User,
    session: AsyncSession,
    request: Optional[Request],
    via: str,
) -> bool:
    old_level, old_flag = await _locked_current(agent, session)
    level = decide(old_level)
    flag = is_critical(level)
    if (old_level, old_flag) == (level, flag):
        await session.commit()  # releases the lock; nothing was written
        _sync(agent, level, flag)
        return False
    await session.execute(update(Agents).where(Agents.id == agent.id).values(criticality=level, critical_asset=flag))
    await session.commit()
    _sync(agent, level, flag)
    await record_audit_event(
        action=AuditAction.AGENT_CRITICALITY_CHANGE,
        actor_user_id=user.id,
        actor_username=user.username,
        customer_code=agent.customer_code,
        entity_type="agent",
        entity_id=agent.agent_id,
        old_value={"criticality": old_level, "critical_asset": old_flag},
        new_value={"criticality": level, "critical_asset": flag, "via": via},
        request=request,
    )
    logger.info(f"Agent {agent.agent_id} criticality: {old_level or 'Not set'} -> {level or 'Not set'} by {user.username}")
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
    """Set the level (None for Not set). True when it changed."""
    wanted = normalize_criticality(level)
    return await _write(agent, lambda _current: wanted, user, session, request, via)


async def clear_critical(agent: Agents, user: User, session: AsyncSession, request: Optional[Request] = None) -> bool:
    """``/noncritical``: a Critical agent becomes Not set; any other level stays as it is (High stays
    High), its flag cleared if a hand edit had left it set. True when it changed."""
    return await _write(agent, lambda current: None if current == CRITICAL else current, user, session, request, VIA_NONCRITICAL)


async def clear_for_another_machine(agent: Agents, session: AsyncSession) -> Optional[Dict[str, Any]]:
    """For the agent sync, when another customer's machine took over the agent's row: the level was the
    earlier machine's, so it goes back to Not set. In the caller's transaction: the caller commits, and
    then audits with the replaced values this returns (None when nothing was set)."""
    level, flag = await _locked_current(agent, session)
    if level is None and not flag:
        return None
    await session.execute(update(Agents).where(Agents.id == agent.id).values(criticality=None, critical_asset=False))
    _sync(agent, None, False)
    return {"criticality": level, "critical_asset": flag}


async def set_criticality_of(row_ids: List[int], level: Optional[str], session: AsyncSession) -> None:
    """One level for many agents, by ``agents.id``, for the bulk edit (#1430). In the caller's
    transaction: the caller holds the rows' locks, writes the audit rows and commits."""
    wanted = normalize_criticality(level)
    await session.execute(
        update(Agents)
        .where(Agents.id.in_(row_ids))
        .values(criticality=wanted, critical_asset=is_critical(wanted))
        .execution_options(synchronize_session=False),
    )
