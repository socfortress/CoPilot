"""The agents a request names by their Wazuh agent id, among the caller's customers' agents only.

An agent id is unique per Wazuh manager only (#1414): two customers' agents can carry one, and so can a
stale row beside a new one after a manager was replaced. ``customer_code`` and ``hostname`` say which
agent is meant. They narrow what the caller may see, never widen it.
"""

from typing import List
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.users import User
from app.db.universal_models import Agents
from app.middleware.customer_access import customer_access_handler
from app.middleware.customer_access import enforce_owned_object_access


async def find_agents(
    session: AsyncSession,
    user: User,
    agent_id: str,
    *,
    customer_code: Optional[str] = None,
    hostname: Optional[str] = None,
) -> List[Agents]:
    """The caller's agents with ``agent_id``, oldest row first."""
    query = select(Agents).where(Agents.agent_id == agent_id).order_by(Agents.id)
    if customer_code is not None:
        query = query.where(Agents.customer_code == customer_code)
    if hostname is not None:
        query = query.where(Agents.hostname == hostname)
    query = await customer_access_handler.filter_query_by_customer_access(user, session, query, Agents.customer_code)
    return list((await session.execute(query)).scalars().all())


async def require_agents(
    session: AsyncSession,
    user: User,
    agent_id: str,
    *,
    customer_code: Optional[str] = None,
    hostname: Optional[str] = None,
) -> List[Agents]:
    """``find_agents``, at least one. Otherwise the refusals of ``verify_agent_id_access``: a 403 to a
    caller limited to some customers, whether the agent is another customer's or nobody's, and a 404 to
    an admin."""
    agents = await find_agents(session, user, agent_id, customer_code=customer_code, hostname=hostname)
    if not agents:
        await enforce_owned_object_access(user, None, session, subject=f"agent {agent_id}")
        raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found")
    return agents


async def require_agent(
    session: AsyncSession,
    user: User,
    agent_id: str,
    *,
    customer_code: Optional[str] = None,
    hostname: Optional[str] = None,
) -> Agents:
    """The one agent a request acts on: when several still answer, a 409 rather than a guess."""
    agents = await require_agents(session, user, agent_id, customer_code=customer_code, hostname=hostname)
    if len(agents) > 1:
        raise HTTPException(
            status_code=409,
            detail=f"More than one of your agents has the id {agent_id}: send its customer_code and hostname",
        )
    return agents[0]
