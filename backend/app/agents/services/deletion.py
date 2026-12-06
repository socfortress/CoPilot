"""Deleting an agent everywhere it lives: the Wazuh manager, Velociraptor and CoPilot's own rows.

Every path that deletes an agent comes here: the single and bulk routes and the healthcheck's
"delete unhealthy agents" (#1291). Every deletion writes an ``agent.delete`` audit row.

An agent is one ``agents`` row (#1414). Its Wazuh id is unique per Wazuh manager only, so another row
may carry the same one: CoPilot deletes the row by its primary key with its own child rows only
(``agent_rows``), and the manager's agent only while the manager still names it as the row's host.
"""

from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from typing import List
from typing import Optional
from typing import Union

from fastapi import HTTPException
from fastapi import Request
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.schema.agents import BulkDeleteAgentResult
from app.agents.services.agent_rows import delete_agent_rows
from app.agents.services.agent_rows import has_velociraptor_client
from app.agents.velociraptor.services.agents import delete_agent_velociraptor
from app.agents.wazuh.services.agents import WazuhAgentCheck
from app.agents.wazuh.services.agents import check_wazuh_agent
from app.agents.wazuh.services.agents import delete_agent_wazuh
from app.audit.models.audit import AuditAction
from app.audit.models.audit import AuditResult
from app.audit.services.audit import record_audit_event
from app.auth.models.users import User
from app.db.universal_models import Agents
from app.middleware.customer_access import customer_access_handler

WAZUH = "wazuh"
VELOCIRAPTOR = "velociraptor"

#: What a response may say about a deletion: fixed texts. What Wazuh, Velociraptor or the database
#: said goes to the log and the audit row only.
WAZUH_OTHER_HOST = "Wazuh: the manager's agent with this id is another host now, so it was left there"
WAZUH_UNCONFIRMED = "Wazuh did not confirm the deletion"
VELOCIRAPTOR_UNCONFIRMED = "Velociraptor did not confirm the deletion"
DATABASE_FAILED = "Could not delete the agent from CoPilot"

#: Why ``find_agent_to_delete`` found no agent, and what a bulk result says about it.
NOT_FOUND = "not_found"
AMBIGUOUS = "ambiguous"
LOOKUP_MESSAGES = {
    NOT_FOUND: "Agent not found or access denied",
    AMBIGUOUS: "More than one of your agents has this id: send its customer_code and hostname",
}


@dataclass(frozen=True)
class AgentRef:
    """The agent's row, copied before anything is deleted.

    A rollback expires every ORM object in the session, and reading an expired one under an
    AsyncSession raises; a loop deleting many agents therefore works from these copies.
    """

    agent_id: str
    customer_code: Optional[str]
    hostname: Optional[str]
    velociraptor_id: Optional[str]
    wazuh_last_seen: Optional[datetime]
    velociraptor_last_seen: Optional[datetime]
    #: The row's primary key: what the deletion deletes (#1414). None only for a copy made by hand,
    #: which can't be deleted.
    row_id: Optional[int] = None

    @classmethod
    def of(cls, agent: Union[Agents, "AgentRef"]) -> "AgentRef":
        if isinstance(agent, AgentRef):
            return agent
        return cls(
            agent_id=agent.agent_id,
            customer_code=agent.customer_code,
            hostname=agent.hostname,
            velociraptor_id=agent.velociraptor_id,
            wazuh_last_seen=agent.wazuh_last_seen,
            velociraptor_last_seen=agent.velociraptor_last_seen,
            row_id=agent.id,
        )

    @property
    def has_velociraptor_client(self) -> bool:
        return has_velociraptor_client(self.velociraptor_id)


@dataclass
class AgentDeletion:
    """What deleting one agent did. ``deleted`` means CoPilot's row is gone; an upstream that did not
    confirm (the agent may still be enrolled there) is named in ``upstream_failures``."""

    agent_id: str
    deleted: bool
    upstream_failures: List[str] = field(default_factory=list)
    #: Fixed texts (``WAZUH_UNCONFIRMED``, …): safe to put in a response.
    errors: List[str] = field(default_factory=list)
    #: What Wazuh, Velociraptor or the database said: for the log and the audit row only.
    details: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class AgentLookup:
    """The one agent a request names, or why there isn't one (``NOT_FOUND``, ``AMBIGUOUS``)."""

    agent: Optional[AgentRef] = None
    problem: Optional[str] = None


async def find_agent_to_delete(
    session: AsyncSession,
    user: User,
    agent_id: str,
    *,
    customer_code: Optional[str] = None,
    hostname: Optional[str] = None,
) -> AgentLookup:
    """The caller's agent with ``agent_id``, narrowed to ``customer_code`` and ``hostname`` when given.

    An agent id is unique per Wazuh manager only: when more than one of the caller's agents still
    answers, the request is ``AMBIGUOUS`` and nothing is deleted. Another customer's agent is simply
    not found, like one that doesn't exist.
    """
    query = select(Agents).where(Agents.agent_id == agent_id)
    if customer_code is not None:
        query = query.where(Agents.customer_code == customer_code)
    if hostname is not None:
        query = query.where(Agents.hostname == hostname)
    query = await customer_access_handler.filter_query_by_customer_access(user, session, query, Agents.customer_code)
    rows = (await session.execute(query.order_by(Agents.id).limit(2))).scalars().all()
    if not rows:
        return AgentLookup(problem=NOT_FOUND)
    if len(rows) > 1:
        return AgentLookup(problem=AMBIGUOUS)
    return AgentLookup(agent=AgentRef.of(rows[0]))


async def delete_agent_from_database(db: AsyncSession, agent: AgentRef) -> None:
    """
    Delete the agent's row and its own vulnerability and data store rows, in one transaction.

    Raises after rolling back when the database refuses. A copy without a row id is refused: deleting
    by the Wazuh id alone would take every row that carries it.
    """
    if agent.row_id is None:
        raise ValueError(f"agent {agent.agent_id} has no row id")
    try:
        await delete_agent_rows(
            db,
            row_id=agent.row_id,
            agent_id=agent.agent_id,
            customer_code=agent.customer_code,
            velociraptor_id=agent.velociraptor_id,
        )
        await db.commit()
    except Exception:
        logger.opt(exception=True).error(f"Failed to delete agent {agent.agent_id} (row {agent.row_id}) from the database")
        await db.rollback()
        raise


def agent_snapshot(agent: AgentRef) -> dict:
    """The agent as it was, for the audit row: who it was and when each tool last saw it."""
    return {
        "hostname": agent.hostname,
        "customer_code": agent.customer_code,
        "velociraptor_id": agent.velociraptor_id,
        "wazuh_last_seen": agent.wazuh_last_seen.isoformat() if agent.wazuh_last_seen else None,
        "velociraptor_last_seen": agent.velociraptor_last_seen.isoformat() if agent.velociraptor_last_seen else None,
    }


def _error_text(error: Exception) -> str:
    return str(error.detail) if isinstance(error, HTTPException) else str(error)


async def _delete_from_wazuh(agent: AgentRef, result: AgentDeletion) -> None:
    """Delete the manager's agent with the row's id, only while the manager still names it as the
    row's host. Another host's agent is left there and reported; an id the manager doesn't know has
    nothing to delete."""
    try:
        check = await check_wazuh_agent(agent.agent_id, agent.hostname)
        if check == WazuhAgentCheck.SAME_HOST:
            await delete_agent_wazuh(agent.agent_id)
        elif check == WazuhAgentCheck.OTHER_HOST:
            logger.warning(
                f"Agent {agent.agent_id} ({agent.hostname}): the Wazuh manager's agent with this id is another host now; left on Wazuh",
            )
            result.upstream_failures.append(WAZUH)
            result.errors.append(WAZUH_OTHER_HOST)
            result.details.append(WAZUH_OTHER_HOST)
        else:
            logger.info(f"Agent {agent.agent_id} ({agent.hostname}): not on the Wazuh manager, nothing to delete there")
    except Exception as e:
        logger.warning(f"Agent {agent.agent_id}: Wazuh did not confirm the deletion: {_error_text(e)}")
        result.upstream_failures.append(WAZUH)
        result.errors.append(WAZUH_UNCONFIRMED)
        result.details.append(f"Wazuh: {_error_text(e)}")


async def delete_agent_everywhere(
    db: AsyncSession,
    agent: Union[Agents, AgentRef],
    *,
    actor: Optional[User],
    via: str,
    context: Optional[dict] = None,
    request: Optional[Request] = None,
) -> AgentDeletion:
    """
    Delete one agent from Wazuh, from Velociraptor (when it has a client there) and from CoPilot,
    in that order, and audit it as ``agent.delete``.

    Wazuh's agent goes only while the manager names it as the agent's host (its id may be another
    host's now). An upstream that refuses or cannot be reached does not stop CoPilot's own deletion:
    the result says which one did not confirm. Never raises.

    Args:
        db (AsyncSession): The database session.
        agent (Agents | AgentRef): The agent's row, read before the deletion.
        actor (User): Who asked; recorded on the audit row.
        via (str): Which path deleted it (``single``, ``bulk_delete``, ``healthcheck``, …); recorded on the audit row.
        context (dict): Anything else the audit row should carry, e.g. the healthcheck's threshold.
        request (Request): The incoming request, for the audit row's source address.

    Returns:
        AgentDeletion: What was deleted and what did not confirm.
    """
    agent = AgentRef.of(agent)
    agent_id = agent.agent_id
    snapshot = agent_snapshot(agent)
    result = AgentDeletion(agent_id=agent_id, deleted=False)

    await _delete_from_wazuh(agent, result)

    if agent.has_velociraptor_client:
        try:
            await delete_agent_velociraptor(agent.velociraptor_id)
        except Exception as e:
            logger.warning(f"Agent {agent_id}: Velociraptor did not confirm the deletion: {_error_text(e)}")
            result.upstream_failures.append(VELOCIRAPTOR)
            result.errors.append(VELOCIRAPTOR_UNCONFIRMED)
            result.details.append(f"Velociraptor: {_error_text(e)}")

    try:
        await delete_agent_from_database(db=db, agent=agent)
        result.deleted = True
    except Exception as e:
        result.errors.append(DATABASE_FAILED)
        result.details.append(f"Database: {_error_text(e)}")

    await record_audit_event(
        action=AuditAction.AGENT_DELETE,
        actor_user_id=actor.id if actor else None,
        actor_username=actor.username if actor else None,
        customer_code=agent.customer_code,
        entity_type="agent",
        entity_id=agent_id,
        result=AuditResult.SUCCESS if result.deleted else AuditResult.FAILURE,
        old_value=snapshot,
        new_value={"via": via, **(context or {})},
        details="; ".join(result.details) if result.details else None,
        request=request,
    )
    return result


async def delete_single_agent(
    db: AsyncSession,
    agent_id: str,
    agent: Union[Agents, AgentRef],
    *,
    actor: Optional[User] = None,
    via: str = "bulk_delete",
    request: Optional[Request] = None,
) -> BulkDeleteAgentResult:
    """
    Delete one agent of a bulk request and say what happened, in fixed texts.

    Args:
        db (AsyncSession): The database session.
        agent_id (str): The ID of the agent to delete.
        agent (Agents | AgentRef): The agent's row, read before the deletion.
        actor (User): Who asked; recorded on the audit row.
        via (str): Which path deleted it; recorded on the audit row.
        request (Request): The incoming request, for the audit row's source address.

    Returns:
        BulkDeleteAgentResult: The result of the deletion attempt.
    """
    agent = AgentRef.of(agent)
    deletion = await delete_agent_everywhere(db, agent, actor=actor, via=via, request=request)
    named = {"agent_id": agent_id, "customer_code": agent.customer_code, "hostname": agent.hostname}

    if not deletion.deleted:
        return BulkDeleteAgentResult(**named, success=False, message=f"Failed to delete agent: {'; '.join(deletion.errors)}")

    if deletion.errors:
        return BulkDeleteAgentResult(**named, success=True, message=f"Agent deleted from CoPilot; {'; '.join(deletion.errors)}")

    return BulkDeleteAgentResult(**named, success=True, message="Agent deleted successfully")
