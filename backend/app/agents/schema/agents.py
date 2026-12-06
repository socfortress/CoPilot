from typing import List
from typing import Literal
from typing import Optional

from pydantic import BaseModel
from pydantic import Field

from app.agents.velociraptor.schema.agents import VelociraptorAgent
from app.agents.wazuh.schema.agents import WazuhAgent
from app.db.universal_models import Agents


class AgentsResponse(BaseModel):
    agents: List[Agents]
    success: bool
    message: str


class SyncedAgent(WazuhAgent, VelociraptorAgent):
    pass


class SyncedWazuhAgent(WazuhAgent):
    pass


class SyncedAgentsResponse(BaseModel):
    # agents_added: List[SyncedAgent]
    success: bool
    message: str


class AgentModifyResponse(BaseModel):
    success: bool
    message: str


class AgentVelociraptorIdResponse(AgentModifyResponse):
    #: Set when another agent has the client too.
    warning: Optional[str] = None


class OutdatedWazuhAgentsResponse(BaseModel):
    outdated_wazuh_agents: List[Agents]
    success: bool
    message: str


class OutdatedVelociraptorAgentsResponse(BaseModel):
    outdated_velociraptor_agents: List[Agents]
    success: bool
    message: str


class AgentUpdateCustomerCodeBody(BaseModel):
    customer_code: str = Field(None, description="Customer code to be updated")


class AgentUpdateCustomerCodeResponse(BaseModel):
    success: bool
    message: str


class AgentWazuhUpgradeResponse(BaseModel):
    success: bool
    message: str


class AgentToDelete(BaseModel):
    """One agent to delete. An agent id is unique per Wazuh manager only (#1414): the customer, and
    within one customer the host name, say which agent when several carry the id."""

    agent_id: str
    customer_code: Optional[str] = None
    hostname: Optional[str] = None


class BulkDeleteAgentRequest(BaseModel):
    agent_ids: List[str] = Field(
        default_factory=list,
        description="Agent IDs to delete. An id that more than one of your agents carries is refused: name those in `agents`",
    )
    agents: List[AgentToDelete] = Field(default_factory=list, description="Agents to delete, each with its customer and host name")

    def targets(self) -> List[AgentToDelete]:
        return [AgentToDelete(agent_id=agent_id) for agent_id in self.agent_ids] + list(self.agents)


class BulkDeleteFilterRequest(BaseModel):
    customer_code: Optional[str] = Field(None, description="Filter by customer code")
    status: Optional[Literal["disconnected", "never_connected", "active"]] = Field(None, description="Filter by agent status")
    disconnected_days: Optional[int] = Field(None, description="Filter agents disconnected for more than X days", ge=1)


class BulkDeleteAgentResult(BaseModel):
    agent_id: str
    success: bool
    message: str
    #: The agent's, once found; else what the request named.
    customer_code: Optional[str] = None
    hostname: Optional[str] = None


class BulkDeleteAgentsResponse(BaseModel):
    success: bool
    message: str
    total_requested: int
    successful_deletions: int
    failed_deletions: int
    results: List[BulkDeleteAgentResult]
