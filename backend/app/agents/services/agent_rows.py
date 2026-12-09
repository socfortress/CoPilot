"""An agent's own rows in ``agent_datastore`` and ``agent_vulnerabilities`` (#1414).

Neither an agent's Wazuh id nor its row stays one machine's. The id is unique per Wazuh manager only:
another customer's agent may carry the same one, and so may a stale row beside a new one after a manager
was replaced. And the sync finds an agent's row by host name, which Wazuh gives to the next machine that
registers with it.

A collected file keeps what it was collected with: the agent's row, its customer, its Wazuh id and its
Velociraptor client (``file_owner``). An agent shows the files of its present customer that came from it
or from its present client (``file_rows``), so:

- an agent that gets a new Wazuh id keeps its files;
- another customer's machine that takes the agent's name doesn't get them;
- a machine that comes back as another agent of its customer, with the same client, finds them there;
- a file of no customer is for admins only.

A file's customer changes only when the agent's Wazuh groups move the same machine to another customer
(``move_files_to_customer``), and when the customer is deleted (``release_customer_files``). An agent that
is in no customer's group for a while leaves its files with their customer.

A vulnerability names only the Wazuh id and the customer. While no other ``agents`` row carries the id,
every one with it is the agent's; otherwise those of its customer, and one of no customer stays where it
is. Two agents of one customer with one id can't be told apart by them: those go with either. They are
derived data, read again from the Wazuh indexer by the next vulnerability sync.

No foreign key backs ``agent_id`` in either table, since InnoDB applied a key's actions to every row with
the id, so CoPilot keeps the rows here.
"""

from datetime import datetime
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from sqlalchemy import and_
from sqlalchemy import delete
from sqlalchemy import false
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.db.universal_models import AgentDataStore
from app.db.universal_models import Agents
from app.db.universal_models import AgentVulnerabilities


async def id_carried_by_another_agent(session: AsyncSession, agent_id: str, row_id: int) -> bool:
    """Whether an ``agents`` row other than ``row_id`` carries ``agent_id``."""
    query = select(Agents.id).where(Agents.agent_id == agent_id, Agents.id != row_id).limit(1)
    return (await session.execute(query)).first() is not None


def has_velociraptor_client(velociraptor_id: Optional[str]) -> bool:
    return bool(velociraptor_id) and velociraptor_id != "Unknown"


# ── collected files ──────────────────────────────────────────────────────────────────────────────


def file_owner(agent: Agents) -> Dict[str, Any]:
    """The ``AgentDataStore`` columns saying whose a file collected from ``agent`` is. Take them when the
    collection starts: the sync may change the agent while it runs."""
    return {"agent_row_id": agent.id, "customer_code": agent.customer_code, "agent_id": agent.agent_id}


def _files_for(customer_code: Optional[str]) -> ColumnElement:
    return AgentDataStore.customer_code == customer_code if customer_code else AgentDataStore.customer_code.is_(None)


def file_rows(agent: Agents, *, admin: bool) -> ColumnElement:
    """The condition picking the files ``agent`` shows.

    An admin also gets those of no customer, and on an agent without a customer, which only admins see,
    whatever was collected from it. The files from before ``agent_row_id`` whose agent nothing told
    (migration 539e6a04250b) are of no customer; they are found by the Wazuh id they had then."""
    collected = AgentDataStore.agent_row_id == agent.id
    if has_velociraptor_client(agent.velociraptor_id):
        collected = or_(collected, AgentDataStore.velociraptor_id == agent.velociraptor_id)
    if not admin:
        return and_(collected, _files_for(agent.customer_code)) if agent.customer_code else false()
    if agent.customer_code:
        collected = and_(collected, or_(_files_for(agent.customer_code), _files_for(None)))
    unplaced = and_(AgentDataStore.agent_row_id.is_(None), _files_for(None), AgentDataStore.agent_id == agent.agent_id)
    return or_(collected, unplaced)


async def move_files_to_customer(
    session: AsyncSession,
    agent: Agents,
    *,
    registered_at: Optional[datetime],
    customer_code: str,
) -> None:
    """Move the agent's files with it when its Wazuh groups give it another customer.

    Only what was collected since it was registered, under the Wazuh id and from the Velociraptor client
    it has: anything else can be another machine's, and stays with the customer it was collected for. The
    time alone doesn't tell: it is when the file was stored, and until the sync notices a new
    registration, collections still go to the machine before. Runs in the caller's transaction; the
    caller commits."""
    files = [
        AgentDataStore.agent_row_id == agent.id,
        AgentDataStore.agent_id == agent.agent_id,
        AgentDataStore.velociraptor_id == agent.velociraptor_id,
    ]
    if registered_at is not None:
        files.append(AgentDataStore.collection_time >= registered_at)
    await session.execute(
        update(AgentDataStore).where(*files).values(customer_code=customer_code).execution_options(synchronize_session=False),
    )


async def release_customer_files(session: AsyncSession, customer_code: str) -> None:
    """Leave a customer's files without one, as deleting the customer leaves its agents. Runs in the
    caller's transaction; the caller commits."""
    await session.execute(
        update(AgentDataStore)
        .where(AgentDataStore.customer_code == customer_code)
        .values(customer_code=None)
        .execution_options(synchronize_session=False),
    )


# ── vulnerabilities ──────────────────────────────────────────────────────────────────────────────


def vulnerability_rows(agent_id: str, *, shared: bool, customer_code: Optional[str]) -> List:
    """The conditions picking the agent's ``agent_vulnerabilities`` rows."""
    conditions = [AgentVulnerabilities.agent_id == agent_id]
    if shared:
        conditions.append(
            AgentVulnerabilities.customer_code.is_(None) if customer_code is None else AgentVulnerabilities.customer_code == customer_code,
        )
    return conditions


async def replace_vulnerability_id(
    session: AsyncSession,
    *,
    row_id: int,
    old_agent_id: str,
    new_agent_id: str,
    customer_code: Optional[str],
    same_machine: bool,
) -> None:
    """When the sync gives the agent a new Wazuh id (it was registered again), give it to the agent's
    vulnerabilities too; delete them when the id may be another customer's machine's.

    ``customer_code`` is the agent's before the sync's update: that is what they were written with. Runs
    in the caller's transaction; the caller commits."""
    shared = await id_carried_by_another_agent(session, old_agent_id, row_id)
    change = update(AgentVulnerabilities).values(agent_id=new_agent_id) if same_machine else delete(AgentVulnerabilities)
    await session.execute(
        change.where(*vulnerability_rows(old_agent_id, shared=shared, customer_code=customer_code)).execution_options(
            synchronize_session=False,
        ),
    )


# ── deleting an agent ────────────────────────────────────────────────────────────────────────────


async def delete_agent_rows(session: AsyncSession, *, row_id: int, agent_id: str, customer_code: Optional[str]) -> None:
    """Delete the agent's row (``agents.id`` = ``row_id``) and its own child rows; never another row
    with the same ``agent_id``. Runs in the caller's transaction; the caller commits.

    Its files are those collected from it for its customer. Any others, such as an earlier machine's
    under the same name, only lose their link to the row. The files' rows go without their MinIO objects,
    as they always have."""
    shared = await id_carried_by_another_agent(session, agent_id, row_id)
    await session.execute(
        delete(AgentDataStore)
        .where(AgentDataStore.agent_row_id == row_id, _files_for(customer_code))
        .execution_options(synchronize_session=False),
    )
    await session.execute(
        update(AgentDataStore)
        .where(AgentDataStore.agent_row_id == row_id)
        .values(agent_row_id=None)
        .execution_options(synchronize_session=False),
    )
    await session.execute(
        delete(AgentVulnerabilities)
        .where(*vulnerability_rows(agent_id, shared=shared, customer_code=customer_code))
        .execution_options(synchronize_session=False),
    )
    await session.execute(delete(Agents).where(Agents.id == row_id))
