"""An agent's Velociraptor client, when a person sets it rather than the sync.

Whatever CoPilot does on an agent's machine goes to its stored client: collections, commands,
quarantine, file analysis; deleting the agent deletes that client too. An id set by hand is also
pinned, and the sync gives way to a pin (``velociraptor/utils/matching.py``). So the id is a tenant
boundary: another customer's client on an agent hands that machine to everyone who may act on the
agent. An admin sets any client; anyone else only one CoPilot can tell is the agent's customer's:

1. never a client on an agent that isn't this customer's;
2. a client one of this customer's agents has already (its own: saving it only pins it);
3. any other client while CoPilot has no other customer;
4. else a client in a Velociraptor org where this customer has agents and no other customer does.
   Never the root org: every client enrolled without an org of its own is in it.

Unpinning hands the agent back to the sync's host name matching, so while there are other customers
it is an admin's too.
"""

from typing import Any
from typing import Dict
from typing import Optional
from typing import Sequence
from typing import Tuple

from fastapi import HTTPException
from fastapi import Request
from loguru import logger
from sqlalchemy import and_
from sqlalchemy import func
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.asset_context.services.asset_context import same_customer
from app.audit.models.audit import AuditAction
from app.audit.models.audit import AuditResult
from app.audit.services.audit import record_audit_event
from app.auth.models.users import RoleEnum
from app.auth.models.users import User
from app.db.universal_models import Agents
from app.db.universal_models import Customers

#: One text for every refusal: it never says whose the client is, or whether it exists.
NOT_CONFIRMED = "CoPilot can't confirm that this Velociraptor client is this customer's. Ask an admin to set it."
UNPIN_ADMIN_ONLY = "Only an admin can unpin this agent while CoPilot has other customers."

ROOT_ORG = "root"
#: How many of the other agents with the client the warning and the audit row name.
NAMED_AGENTS = 5


def split_client_id(client_id: str) -> Tuple[str, str]:
    """A client id without its org, and the org, both in lower case. Outside the root org Velociraptor
    writes the org into the id (``C.<hex>-<ORG>``) and knows the client by that form only (#1015)."""
    bare, _, org = client_id.lower().partition("-")
    return bare, org or ROOT_ORG


async def _other_agents_with(client_id: str, agent: Agents, session: AsyncSession) -> Sequence[Any]:
    """The other agents that have this client, with or without an org in the stored id."""
    bare, _ = split_client_id(client_id)
    stored = func.lower(Agents.velociraptor_id)
    query = (
        select(Agents.hostname, Agents.customer_code, Agents.velociraptor_id)
        .where(Agents.id != agent.id, or_(stored == bare, stored.like(f"{bare}-%")))
        .order_by(Agents.id)
    )
    return (await session.execute(query)).all()


async def _has_other_customers(customer_code: Optional[str], session: AsyncSession) -> bool:
    codes = (await session.execute(select(Customers.customer_code))).scalars().all()
    return any(not same_customer(code, customer_code) for code in codes)


async def _only_customer_in_org(customer_code: Optional[str], org: str, session: AsyncSession) -> bool:
    """Whether this customer has agents in the Velociraptor org and no other customer does, by the org
    in the agents' client ids or the one the sync stored."""
    stored = func.lower(Agents.velociraptor_id)
    in_org = or_(
        and_(stored.like("c.%-%"), func.substr(stored, func.instr(stored, "-") + 1) == org),
        func.lower(Agents.velociraptor_org) == org,
    )
    codes = [code for code in (await session.execute(select(Agents.customer_code).where(in_org).distinct())).scalars().all() if code]
    return bool(codes) and all(same_customer(code, customer_code) for code in codes)


async def _is_customers_own(client_id: str, agent: Agents, others: Sequence[Any], session: AsyncSession) -> bool:
    """The module's four rules, in order."""
    if any(not same_customer(other.customer_code, agent.customer_code) for other in others):
        return False
    if client_id.lower() in {(row.velociraptor_id or "").lower() for row in (agent, *others)}:
        return True
    if not await _has_other_customers(agent.customer_code, session):
        return True
    _, org = split_client_id(client_id)
    return org != ROOT_ORG and await _only_customer_in_org(agent.customer_code, org, session)


def _named(others: Sequence[Any]) -> str:
    names = [f"{other.hostname} ({other.customer_code or 'no customer'})" for other in others[:NAMED_AGENTS]]
    if len(others) > NAMED_AGENTS:
        names.append(f"{len(others) - NAMED_AGENTS} more")
    return ", ".join(names)


async def _audit(
    agent: Agents,
    user: User,
    request: Optional[Request],
    new_value: Dict[str, Any],
    *,
    old_value: Optional[Dict[str, Any]] = None,
    refused: Optional[str] = None,
) -> None:
    await record_audit_event(
        action=AuditAction.AGENT_VELOCIRAPTOR_ID_CHANGE,
        actor_user_id=user.id,
        actor_username=user.username,
        customer_code=agent.customer_code,
        entity_type="agent",
        entity_id=agent.agent_id,
        result=AuditResult.FAILURE if refused else AuditResult.SUCCESS,
        old_value=old_value,
        new_value=new_value,
        details=refused,
        request=request,
    )


async def _save(agent: Agents, user: User, session: AsyncSession, request: Optional[Request], **new: Any) -> None:
    """Write exactly these columns. A flush would leave out one this request saw unchanged, and so
    could pin a client the sync put there since."""
    old = {column: getattr(agent, column) for column in new}
    if old == new:
        return
    await session.execute(update(Agents).where(Agents.id == agent.id).values(**new))
    await session.commit()
    await _audit(agent, user, request, new, old_value=old)


async def set_velociraptor_client(
    agent: Agents,
    client_id: str,
    user: User,
    session: AsyncSession,
    request: Optional[Request] = None,
) -> Optional[str]:
    """Set the agent's client, its format already checked, and pin it; a 403 by the module's rules.
    Returns a warning when another agent has the client too."""
    others = await _other_agents_with(client_id, agent, session)
    if user.role_id != RoleEnum.admin and not await _is_customers_own(client_id, agent, others, session):
        logger.warning(f"Refused {user.username} a Velociraptor client for agent {agent.agent_id} ({agent.customer_code})")
        refused = f"the client is on {_named(others)}" if others else "the client is not known to be this customer's"
        await _audit(agent, user, request, {"velociraptor_id": client_id}, refused=refused)
        raise HTTPException(status_code=403, detail=NOT_CONFIRMED)
    await _save(agent, user, session, request, velociraptor_id=client_id, velociraptor_id_pinned=True)
    if not others:
        return None
    return f"This Velociraptor client is also on {_named(others)}. One client is one machine: check which agent it belongs to."


async def unpin_velociraptor_client(agent: Agents, user: User, session: AsyncSession, request: Optional[Request] = None) -> None:
    """Let the sync match the agent again. Its client stays until the sync finds another."""
    if user.role_id != RoleEnum.admin and await _has_other_customers(agent.customer_code, session):
        await _audit(agent, user, request, {"velociraptor_id_pinned": False}, refused="only an admin may unpin it")
        raise HTTPException(status_code=403, detail=UNPIN_ADMIN_ONLY)
    await _save(agent, user, session, request, velociraptor_id_pinned=False)
