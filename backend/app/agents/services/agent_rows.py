"""An agent's own rows in ``agent_vulnerabilities`` and ``agent_datastore`` (#1414).

Both tables name their agent by ``agent_id``, the Wazuh agent id, which is unique per Wazuh manager
only: another ``agents`` row may carry the same id (another customer's agent, or a stale row beside a
new one after a manager was replaced). No foreign key backs them any more, since InnoDB applied a
key's actions to every row with the id, so CoPilot keeps them here:

- while no other ``agents`` row carries the id, every child row with it is the agent's;
- otherwise only those that name the agent: vulnerabilities of its customer, data store files from its
  Velociraptor client. A row that names neither stays where it is: it may be the other agent's.

Two agents of one customer with one id can't be told apart by their vulnerabilities (a row names only
the id and the customer): those go with either. They are derived data, read again from the Wazuh
indexer by the next vulnerability sync.
"""

from typing import List
from typing import Optional

from sqlalchemy import delete
from sqlalchemy import false
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.universal_models import AgentDataStore
from app.db.universal_models import Agents
from app.db.universal_models import AgentVulnerabilities


async def id_carried_by_another_agent(session: AsyncSession, agent_id: str, row_id: int) -> bool:
    """Whether an ``agents`` row other than ``row_id`` carries ``agent_id``."""
    query = select(Agents.id).where(Agents.agent_id == agent_id, Agents.id != row_id).limit(1)
    return (await session.execute(query)).first() is not None


def vulnerability_rows(agent_id: str, *, shared: bool, customer_code: Optional[str]) -> List:
    """The conditions picking the agent's ``agent_vulnerabilities`` rows."""
    conditions = [AgentVulnerabilities.agent_id == agent_id]
    if shared:
        conditions.append(
            AgentVulnerabilities.customer_code.is_(None) if customer_code is None else AgentVulnerabilities.customer_code == customer_code,
        )
    return conditions


def has_velociraptor_client(velociraptor_id: Optional[str]) -> bool:
    return bool(velociraptor_id) and velociraptor_id != "Unknown"


def data_store_rows(agent_id: str, *, shared: bool, velociraptor_id: Optional[str]) -> List:
    """The conditions picking the agent's ``agent_datastore`` rows. Shared, an agent with no
    Velociraptor client has none: every file was collected from a client."""
    conditions = [AgentDataStore.agent_id == agent_id]
    if shared:
        conditions.append(AgentDataStore.velociraptor_id == velociraptor_id if has_velociraptor_client(velociraptor_id) else false())
    return conditions


async def delete_agent_rows(
    session: AsyncSession,
    *,
    row_id: int,
    agent_id: str,
    customer_code: Optional[str],
    velociraptor_id: Optional[str],
) -> None:
    """Delete the agent's row (``agents.id`` = ``row_id``) and its own child rows; never another row
    with the same ``agent_id``. Runs in the caller's transaction; the caller commits.

    The data store rows go without their MinIO objects, as they always have."""
    shared = await id_carried_by_another_agent(session, agent_id, row_id)
    await session.execute(
        delete(AgentDataStore)
        .where(*data_store_rows(agent_id, shared=shared, velociraptor_id=velociraptor_id))
        .execution_options(synchronize_session=False),
    )
    await session.execute(
        delete(AgentVulnerabilities)
        .where(*vulnerability_rows(agent_id, shared=shared, customer_code=customer_code))
        .execution_options(synchronize_session=False),
    )
    await session.execute(delete(Agents).where(Agents.id == row_id))


async def move_child_rows(
    session: AsyncSession,
    *,
    row_id: int,
    old_agent_id: str,
    new_agent_id: str,
    customer_code: Optional[str],
    velociraptor_id: Optional[str],
) -> None:
    """Give the agent's child rows its new id, when the sync gives it one (a re-registered agent).

    ``customer_code`` and ``velociraptor_id`` are the agent's before the sync's update: that is what its
    rows were written with. Runs in the caller's transaction; the caller commits."""
    shared = await id_carried_by_another_agent(session, old_agent_id, row_id)
    await session.execute(
        update(AgentVulnerabilities)
        .where(*vulnerability_rows(old_agent_id, shared=shared, customer_code=customer_code))
        .values(agent_id=new_agent_id)
        .execution_options(synchronize_session=False),
    )
    await session.execute(
        update(AgentDataStore)
        .where(*data_store_rows(old_agent_id, shared=shared, velociraptor_id=velociraptor_id))
        .values(agent_id=new_agent_id)
        .execution_options(synchronize_session=False),
    )
