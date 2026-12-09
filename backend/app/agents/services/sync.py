from datetime import datetime
from datetime import timezone
from typing import Dict
from typing import List
from typing import Optional

from fastapi import HTTPException
from loguru import logger
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

import app.agents.velociraptor.services.agents as velociraptor_services
import app.agents.wazuh.services.agents as wazuh_services
from app.agents.asset_context.services import automatic_tags
from app.agents.asset_context.services.asset_context import same_customer
from app.agents.asset_context.services.criticality import VIA_SYNC
from app.agents.asset_context.services.criticality import clear_for_another_machine
from app.agents.schema.agents import SyncedAgentsResponse
from app.agents.schema.agents import SyncedWazuhAgent
from app.agents.services.agent_rows import has_velociraptor_client
from app.agents.services.agent_rows import move_files_to_customer
from app.agents.services.agent_rows import replace_vulnerability_id
from app.agents.services.network_cards import network_cards
from app.agents.velociraptor.schema.agents import VelociraptorAgent
from app.agents.velociraptor.schema.agents import VelociraptorClients
from app.agents.velociraptor.schema.agents import VelociraptorOrganizations
from app.agents.velociraptor.utils.matching import UNRESOLVED_AMBIGUOUS
from app.agents.velociraptor.utils.matching import UNRESOLVED_CONTESTED
from app.agents.velociraptor.utils.matching import UNRESOLVED_NO_MATCH
from app.agents.velociraptor.utils.matching import UNRESOLVED_PINNED_CLIENT_MISSING
from app.agents.velociraptor.utils.matching import UNRESOLVED_UNCONFIRMED
from app.agents.velociraptor.utils.matching import AgentRef
from app.agents.velociraptor.utils.matching import OrgClient
from app.agents.velociraptor.utils.matching import Resolution
from app.agents.velociraptor.utils.matching import resolve_velociraptor_clients
from app.agents.wazuh.schema.agents import WazuhAgent
from app.agents.wazuh.schema.agents import WazuhAgentsList
from app.agents.wazuh.utils.customer_groups import CustomerCodes
from app.agents.wazuh.utils.customer_groups import customer_from_groups
from app.audit.models.audit import AuditAction
from app.audit.services.audit import record_audit_event
from app.connectors.models import Connectors
from app.connectors.utils import is_connector_verified
from app.db.db_session import get_db_session
from app.db.universal_models import Agents
from app.db.universal_models import Customers

#: An agent's columns while it has no Velociraptor client.
NO_VELOCIRAPTOR_CLIENT = {
    "velociraptor_id": None,
    "velociraptor_id_pinned": False,
    "velociraptor_org": None,
    "velociraptor_last_seen": None,
    "velociraptor_agent_version": None,
    "quarantined": False,
}


async def get_customer_codes(session: AsyncSession) -> List[str]:
    """Every customer's code. With exactly one, every machine is that customer's. Before the first one
    exists, agents' machines may be of customers still to be added."""
    return list((await session.execute(select(Customers.customer_code))).scalars().all())


async def fetch_wazuh_agents() -> WazuhAgentsList:
    """
    Fetch agents from Wazuh service.

    This function retrieves a list of agents from the Wazuh service.
    It calls the `collect_wazuh_agents` function from the `wazuh_services` module
    and returns a `WazuhAgentsList` object containing the collected agents.

    Returns:
        WazuhAgentsList: A list of agents retrieved from the Wazuh service.

    """
    collected_wazuh_agents = await wazuh_services.collect_wazuh_agents()
    return WazuhAgentsList(
        agents=collected_wazuh_agents.agents,
        success=collected_wazuh_agents.success,
        message=collected_wazuh_agents.message,
    )


async def fetch_velociraptor_clients(org_id: str) -> VelociraptorClients:
    """
    Fetches clients from Velociraptor service.

    Args:
        None

    Returns:
        VelociraptorClientsList: The fetched clients.
    """
    collected_velociraptor_agents = await velociraptor_services.collect_velociraptor_clients(org_id=org_id)
    return VelociraptorClients(
        clients=collected_velociraptor_agents,
    )


async def fetch_velociraptor_organizations() -> VelociraptorOrganizations:
    """
    Fetches organizations from Velociraptor service.

    Args:
        None

    Returns:
        VelociraptorOrgsList: The fetched orgs.
    """
    collected_velociraptor_orgs = await velociraptor_services.collect_velociraptor_organizations()
    logger.info(f"Collected Velociraptor Orgs: {collected_velociraptor_orgs}")
    return VelociraptorOrganizations(
        organizations=collected_velociraptor_orgs,
    )


async def fetch_velociraptor_agent(agent_name: str) -> VelociraptorAgent:
    """
    Fetches agent details from Velociraptor service.

    Args:
        agent_name (str): The name of the agent to fetch.

    Returns:
        VelociraptorAgent: The fetched agent details.
    """
    return await velociraptor_services.collect_velociraptor_agent(agent_name)


async def fetch_velociraptor_agent_via_client_id(client_id: str) -> VelociraptorAgent:
    """
    Fetches agent details from Velociraptor service.

    Args:
        client_id (str): The client_id of the agent to fetch.

    Returns:
        VelociraptorAgent: The fetched agent details.
    """
    return await velociraptor_services.collect_velociraptor_agent_via_client_id(client_id)


async def add_wazuh_agent_in_db(
    session: AsyncSession,
    agent: WazuhAgent,
    customer_code: str,
):
    """Add new agent to database.

    Args:
        session (AsyncSession): The asynchronous session object for database operations.
        agent (WazuhAgent): The Wazuh agent object to be added.
        customer_code (str): The customer code for the agent.

    Returns:
        None

    """
    new_agent = Agents.create_wazuh_agent_from_model(agent, customer_code)
    session.add(new_agent)
    logger.info(f"Adding agent {agent.agent_name} to the database")
    try:
        await session.commit()  # Use the await keyword to commit asynchronously
    except Exception as e:
        logger.error(f"Failed to add agent {agent.agent_name} to the database: {e}")
        await session.rollback()
        raise HTTPException(status_code=500, detail=str(e))
    logger.info(f"Agent {agent.agent_name} added to the database")


async def update_wazuh_agent_in_db(
    session: AsyncSession,
    existing_agent: Agents,
    agent: WazuhAgent,
    customer_code: Optional[str],
    single_customer: bool = False,
):
    """Update existing agent in database.

    The row is found by host name, and Wazuh gives a removed or disconnected agent's name to the next
    machine that registers with it. When that isn't known to be the same customer's machine, what the row
    holds is the old machine's: its Velociraptor client goes, pinned or not, and so do its vulnerabilities
    and its automatic tags. Its criticality goes only from one customer to another: without a customer, it
    may be the same machine, not back in its group yet. Its collected files stay with the customer they were
    collected for (``agent_rows``).

    Args:
        session (AsyncSession): The async session object for database operations.
        existing_agent (Agents): The existing agent object in the database.
        agent (WazuhAgent): The updated agent object.
        customer_code (str): The customer code associated with the agent.
        single_customer (bool): Whether CoPilot has exactly one customer.

    Returns:
        None

    """
    # As they were: the agent's child rows were written with them (#1414).
    previous_agent_id = existing_agent.agent_id
    previous_customer_code = existing_agent.customer_code
    last_seen = existing_agent.wazuh_last_seen.replace(tzinfo=None)
    velociraptor_id = existing_agent.velociraptor_id
    pinned = existing_agent.velociraptor_id_pinned
    existing_agent.update_wazuh_agent_from_model(agent, customer_code)
    # Wazuh can give a new registration the old one's id: the highest id is free again once its agent is
    # removed, and a rebuilt manager starts again at 001.
    registered_since = agent.registered_at is not None and agent.registered_at > last_seen
    registered_again = existing_agent.agent_id != previous_agent_id or registered_since
    another_machine = registered_again and not single_customer and not same_customer(previous_customer_code, customer_code)
    drop_client = another_machine and has_velociraptor_client(velociraptor_id)
    old_criticality = None
    try:
        if registered_again:
            # Another agent's rows with the old id stay with that agent.
            await replace_vulnerability_id(
                session,
                row_id=existing_agent.id,
                old_agent_id=previous_agent_id,
                new_agent_id=existing_agent.agent_id,
                customer_code=previous_customer_code,
                same_machine=not another_machine,
            )
        elif customer_code and customer_code != previous_customer_code:
            await move_files_to_customer(session, existing_agent, registered_at=agent.registered_at, customer_code=customer_code)
        if drop_client:
            await session.execute(update(Agents).where(Agents.id == existing_agent.id).values(**NO_VELOCIRAPTOR_CLIENT))
        if another_machine:
            await automatic_tags.forget(existing_agent.id, session)
        if another_machine and previous_customer_code and customer_code:
            old_criticality = await clear_for_another_machine(existing_agent, session)
        await session.commit()  # Use the await keyword to commit asynchronously
    except Exception:
        # Roll back so the session stays usable for the remaining agents — without this
        # the failed transaction poisons every subsequent iteration of the sync loop.
        await session.rollback()
        raise
    logger.info(f"Agent {agent.agent_name} updated in the database")
    reason = (
        f"Wazuh agent {agent.agent_name} was registered again (id {previous_agent_id}, now {agent.agent_id}) "
        f"and isn't known to be the same customer's machine ({previous_customer_code}, now {customer_code})"
    )
    if drop_client:
        logger.warning(f"{reason}: removed its Velociraptor client {velociraptor_id}")
        await record_audit_event(
            action=AuditAction.AGENT_VELOCIRAPTOR_ID_CHANGE,
            actor_username="agent sync",
            customer_code=previous_customer_code,
            entity_type="agent",
            entity_id=agent.agent_id,
            old_value={"velociraptor_id": velociraptor_id, "velociraptor_id_pinned": pinned},
            new_value={"velociraptor_id": None, "velociraptor_id_pinned": False},
            details=reason,
        )
    if old_criticality:
        logger.warning(f"{reason}: cleared its criticality ({old_criticality['criticality']})")
        await record_audit_event(
            action=AuditAction.AGENT_CRITICALITY_CHANGE,
            actor_username="agent sync",
            customer_code=previous_customer_code,
            entity_type="agent",
            entity_id=agent.agent_id,
            old_value=old_criticality,
            new_value={"criticality": None, "critical_asset": False, "via": VIA_SYNC},
            details=reason,
        )


async def get_velociraptor_connector(session):
    """
    Retrieves the Velociraptor connector from the database.

    Args:
        session: The database session.

    Returns:
        The first result of the query as a scalar value.
    """
    connector_query = select(Connectors).filter(
        Connectors.connector_name == "Velociraptor",
    )
    result = await session.execute(connector_query)
    return result.scalars().first()


async def get_velociraptor_agent(agent_name):
    """
    Retrieves a Velociraptor agent with the specified name.

    Args:
        agent_name (str): The name of the agent to retrieve.

    Returns:
        VelociraptorAgent: The retrieved Velociraptor agent, or None if retrieval fails.
    """
    try:
        return await fetch_velociraptor_agent(agent_name)
    except Exception as e:
        logger.error(f"Failed to collect Velociraptor Agent for {agent_name}: {e}")
        return None


async def get_velociraptor_agent_by_client_id(client_id):
    """
    Retrieves a Velociraptor agent with the specified client_id.

    Args:
        client_id (str): The client_id of the agent to retrieve.

    Returns:
        VelociraptorAgent: The retrieved Velociraptor agent, or None if retrieval fails.
    """
    try:
        return await fetch_velociraptor_agent_via_client_id(client_id)
    except Exception as e:
        logger.error(f"Failed to collect Velociraptor Agent for {client_id}: {e}")
        return None


async def process_velociraptor_agent(session, agent, client_id=None):
    """
    Process the Velociraptor agent for a given Wazuh agent.

    Args:
        session (object): The session object for the connection.
        wazuh_agent (object): The Wazuh agent object.

    Returns:
        object: The Velociraptor agent object if successful, None otherwise.
    """
    try:
        velociraptor_connector = await get_velociraptor_connector(session)
        if velociraptor_connector.connector_verified:
            velociraptor_agent = await get_velociraptor_agent(agent)
            if client_id is not None:
                velociraptor_agent = await get_velociraptor_agent_by_client_id(client_id)
        else:
            velociraptor_agent = VelociraptorAgent(
                client_id="Unknown",
                client_last_seen="1970-01-01T00:00:00+00:00",
                client_version="Unknown",
            )
        return velociraptor_agent
    except Exception as e:
        logger.error(f"Failed to process agent {agent}: {e}")
        return None


async def sync_agents_wazuh() -> SyncedAgentsResponse:
    wazuh_agents_list = await fetch_wazuh_agents()
    logger.info(f"Collected Wazuh Agents: {wazuh_agents_list}")

    agents_added_list: List[WazuhAgent] = []
    failed_agents: List[str] = []
    contested_agents: List[str] = []

    async with get_db_session() as session:  # Create a new session here
        known_codes = await get_customer_codes(session)
        customer_codes = CustomerCodes(known_codes)
        for wazuh_agent in wazuh_agents_list.agents:
            # One bad agent must not abort the run. A single failure used to propagate out of
            # this loop and 500 the whole sync, leaving every agent after it unprocessed.
            try:
                # Any of the agent's groups may name its customer, not only the first (#1381).
                owner = customer_from_groups(wazuh_agent.agent_groups, customer_codes)
                customer_code = owner.customer_code
                if owner.group:
                    # The label shows the group the customer was read from, not `default`.
                    wazuh_agent = wazuh_agent.model_copy(update={"agent_label": owner.group})
                if owner.claimed_by:
                    contested_agents.append(f"{wazuh_agent.agent_name} ({', '.join(owner.claimed_by)})")
                    logger.warning(
                        f"Wazuh agent {wazuh_agent.agent_name} (agent_id {wazuh_agent.agent_id}) is in groups of several customers "
                        f"({', '.join(owner.claimed_by)}): left without a customer until it is in one customer's groups only",
                    )

                existing_agent_query = select(Agents).filter(
                    Agents.hostname == wazuh_agent.agent_name,
                )
                result = await session.execute(existing_agent_query)
                existing_agent = result.scalars().first()

                if existing_agent:
                    await update_wazuh_agent_in_db(
                        session,
                        existing_agent,
                        wazuh_agent,
                        customer_code,
                        single_customer=len(known_codes) == 1,
                    )
                else:
                    await add_wazuh_agent_in_db(session, wazuh_agent, customer_code)

                synced_wazuh_agent = SyncedWazuhAgent(**wazuh_agent.model_dump())
                agents_added_list.append(synced_wazuh_agent)
            except Exception as e:
                await session.rollback()
                failed_agents.append(wazuh_agent.agent_name)
                logger.opt(exception=True).error(
                    f"Failed to sync Wazuh agent {wazuh_agent.agent_name} " f"(agent_id {wazuh_agent.agent_id}): {type(e).__name__}: {e}",
                )

    logger.info(f"Agents Added List: {agents_added_list}")

    # Close the session
    await session.close()

    message = f"Agents synced successfully ({len(agents_added_list)} of {len(wazuh_agents_list.agents)})"
    if contested_agents:
        message += f". Left without a customer, in groups of several customers: {', '.join(contested_agents)}"
    if failed_agents:
        message += f". Failed to sync {len(failed_agents)}: {', '.join(failed_agents)}"
        logger.warning(f"Wazuh agent sync completed with {len(failed_agents)} failure(s): {failed_agents}")

    return SyncedAgentsResponse(
        success=True,
        message=message,
    )


async def update_agent_with_velociraptor_in_db(
    session: AsyncSession,
    agent: Agents,
    velociraptor_agent: VelociraptorAgent,
):
    """Update existing agent in database with Velociraptor details.

    Args:
        session (AsyncSession): The async session object for database operations.
        agent (Agents): The existing agent object in the database.
        client (VelociraptorAgent): The updated client object.

    Returns:
        None

    """
    logger.info(f"Updating agent {agent.hostname} with Velociraptor details in the database")
    agent.update_velociraptor_details(velociraptor_agent)
    session.add(agent)  # Add the updated agent back to the session
    await session.commit()  # Use the await keyword to commit asynchronously
    logger.info("Agent updated with Velociraptor details in the database")


async def is_velociraptor_verified() -> bool:
    """
    Checks whether the Velociraptor connector exists and is verified.

    Returns:
        bool: True when the connector is present and verified, False otherwise.
    """
    async with get_db_session() as session:
        return await is_connector_verified("Velociraptor", session)


def _agent_ref(agent: Agents) -> AgentRef:
    return AgentRef(
        key=agent.id,
        hostname=agent.hostname,
        velociraptor_id=agent.velociraptor_id,
        pinned=bool(agent.velociraptor_id_pinned),
        customer_code=agent.customer_code,
        agent_id=agent.agent_id,
    )


async def _match_clients(agents: List[AgentRef], clients: List[OrgClient], single_customer: bool) -> Dict[int, Resolution]:
    """Match the agents, asking Wazuh for the network cards of those that can't be matched without."""
    if single_customer:
        return resolve_velociraptor_clients(agents, clients)
    resolutions = resolve_velociraptor_clients(agents, clients, cards={})
    unsure = [agent for agent in agents if resolutions[agent.key].reason in (UNRESOLVED_AMBIGUOUS, UNRESOLVED_UNCONFIRMED)]
    if not unsure:
        return resolutions
    return resolve_velociraptor_clients(agents, clients, cards=await network_cards(unsure))


async def sync_agents_velociraptor() -> SyncedAgentsResponse:
    """
    Syncronizes the agents with Velociraptor. Collects the clients of every org, then
    matches them to the rows of the `Agents` table in one pass; see
    `app/agents/velociraptor/utils/matching.py` for the precedence (pinned id, stored id,
    hostname) and for what a new match needs when CoPilot has several customers. An agent
    that cannot be matched unambiguously keeps its current id.

    Deployments that only run the Wazuh Manager have no Velociraptor connector to talk
    to — that is a supported configuration, so this returns a successful no-op response
    instead of raising when the connector is missing, unverified, or unreachable.

    :param session: The database session to use for querying and updating agents.
    :type session: AsyncSession
    :return: The response indicating the success of the synchronization operation and the list of agents added.
    :rtype: SyncedAgentsResponse
    """
    agents_added_list: List[VelociraptorAgent] = []

    if not await is_velociraptor_verified():
        logger.info(
            "Velociraptor connector is not verified. Skipping Velociraptor agent sync.",
        )
        return SyncedAgentsResponse(
            success=True,
            message="Velociraptor connector is not verified. Skipped Velociraptor agent sync.",
            agents_added=agents_added_list,
        )

    try:
        velo_orgs = await fetch_velociraptor_organizations()
    except Exception as e:
        logger.error(f"Failed to collect Velociraptor organizations: {e}")
        return SyncedAgentsResponse(
            success=True,
            message=f"Skipped Velociraptor agent sync: failed to collect Velociraptor organizations: {e}",
            agents_added=agents_added_list,
        )
    logger.info(f"Collected Velociraptor Orgs: {velo_orgs}")

    # Every org is collected before any agent is matched (#1195). Matching org by org and
    # committing after each one let the last org processed win a hostname shared across
    # tenants. A run that cannot see every org is skipped outright: with one org missing, a
    # hostname shared by two clients looks unique and the agent would take the wrong one.
    all_clients: List[OrgClient] = []
    for org in velo_orgs.organizations:
        try:
            velociraptor_clients = await fetch_velociraptor_clients(org_id=org.OrgId)
        except Exception as e:
            logger.error(f"Failed to collect Velociraptor clients for org {org.OrgId}: {e}")
            return SyncedAgentsResponse(
                success=True,
                message=f"Skipped Velociraptor agent sync: failed to collect clients for org {org.OrgId}: {e}",
                agents_added=agents_added_list,
            )
        logger.info(f"Collected Velociraptor Clients: {velociraptor_clients}")
        all_clients.extend(OrgClient(org_id=org.OrgId, client=client) for client in velociraptor_clients.clients)

    async with get_db_session() as session:
        single_customer = len(await get_customer_codes(session)) == 1
        result = await session.execute(select(Agents))
        # Plain snapshots: a rollback expires every loaded row, and reading an expired
        # attribute under AsyncSession raises MissingGreenlet for the agents after it.
        agent_refs = [_agent_ref(agent) for agent in result.scalars().all()]

    # Outside the session: this may wait for Wazuh.
    resolutions = await _match_clients(agent_refs, all_clients, single_customer)

    unresolved: List[str] = []
    async with get_db_session() as session:
        for agent_ref in agent_refs:
            resolution = resolutions[agent_ref.key]
            if not resolution.resolved:
                _log_unresolved(agent_ref, resolution)
                if resolution.reason != UNRESOLVED_NO_MATCH:
                    unresolved.append(agent_ref.hostname)
                continue

            org_client = resolution.client
            try:
                # Velociraptor reports last_seen_at in microseconds since the epoch.
                last_seen_at = datetime.fromtimestamp(int(org_client.client.last_seen_at) / 1e6, tz=timezone.utc)
                velociraptor_agent = VelociraptorAgent(
                    velociraptor_id=org_client.client_id,
                    velociraptor_last_seen=last_seen_at.isoformat(timespec="seconds"),
                    velociraptor_agent_version=org_client.client.agent_information.version,
                    velociraptor_org=org_client.org_id,
                )
                agent = await session.get(Agents, agent_ref.key, with_for_update=True)
                if agent is None or _agent_ref(agent) != agent_ref:
                    # Deleted, set by hand or synced from Wazuh since it was matched.
                    await session.rollback()
                    logger.info(f"Agent {agent_ref.hostname} changed during the sync; the next one matches it")
                    continue
                await update_agent_with_velociraptor_in_db(session, agent, velociraptor_agent)
            except Exception as e:
                await session.rollback()
                logger.error(f"Failed to update Velociraptor details for {agent_ref.hostname}: {e}")
                continue
            agents_added_list.append(velociraptor_agent)

    logger.info(f"Agents Added List: {agents_added_list}")
    message = f"Agents synced successfully ({len(agents_added_list)} matched)"
    if unresolved:
        message += f". Left unchanged, needs review: {', '.join(unresolved)}"
    return SyncedAgentsResponse(
        success=True,
        message=message,
        agents_added=agents_added_list,
    )


def _log_unresolved(agent: AgentRef, resolution: Resolution) -> None:
    """Explain why an agent kept its current Velociraptor id."""
    subject = f"Agent {agent.hostname} (customer {agent.customer_code}, velociraptor_id {agent.velociraptor_id})"
    if resolution.reason == UNRESOLVED_PINNED_CLIENT_MISSING:
        logger.warning(f"{subject}: pinned Velociraptor client no longer exists in any org; left unchanged")
    elif resolution.reason == UNRESOLVED_AMBIGUOUS:
        logger.warning(
            f"{subject}: hostname matches several Velociraptor clients ({', '.join(resolution.candidates)}); "
            "left unchanged. Set the Velociraptor ID on the agent to pin it.",
        )
    elif resolution.reason == UNRESOLVED_UNCONFIRMED:
        logger.warning(
            f"{subject}: Velociraptor client {', '.join(resolution.candidates)} has its hostname, but the network cards "
            "Wazuh and Velociraptor report don't show it is the same machine; it may be another customer's. Left unchanged. "
            "If it is this agent's, set the Velociraptor ID on the agent.",
        )
    elif resolution.reason == UNRESOLVED_CONTESTED:
        logger.warning(
            f"{subject}: Velociraptor client {', '.join(resolution.candidates)} is claimed by more than one agent; "
            "left unchanged. Set the Velociraptor ID on the correct agent to pin it.",
        )
    else:
        logger.info(f"{subject}: no matching Velociraptor client")
