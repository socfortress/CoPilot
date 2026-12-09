import asyncio
from datetime import datetime
from enum import Enum
from typing import Any
from typing import Optional

from fastapi import HTTPException
from loguru import logger

from app.agents.schema.agents import AgentModifyResponse
from app.agents.schema.agents import AgentWazuhUpgradeResponse
from app.agents.wazuh.schema.agents import WazuhAgent
from app.agents.wazuh.schema.agents import WazuhAgentsList
from app.connectors.wazuh_manager.utils.universal import send_delete_request
from app.connectors.wazuh_manager.utils.universal import send_get_request
from app.connectors.wazuh_manager.utils.universal import send_put_request


def registration_time(date_add: Any) -> Optional[datetime]:
    """When an agent was registered, from Wazuh's ``dateAdd``; None when it can't be read. Like
    ``agent_last_seen_as_datetime``, it is in UTC, without a time zone."""
    try:
        return datetime.strptime(date_add, "%Y-%m-%dT%H:%M:%S%z").replace(tzinfo=None)
    except (TypeError, ValueError):
        return None


async def collect_wazuh_agents() -> WazuhAgentsList:
    """
    Collects all agents from Wazuh Manager.

    Returns:
        WazuhAgentsList: A list of WazuhAgent objects representing the collected agents.
    """
    logger.info("Collecting all agents from Wazuh Manager")
    agents_collected = await send_get_request(
        endpoint="/agents",
        params={"limit": 500},
    )
    total_affected_items = agents_collected.get("data", {}).get("data", {}).get("total_affected_items", 0)

    # If the number of agents is less than total_affected_items, make another request with the limit being total_affected_items
    if len(agents_collected.get("data", {}).get("data", {}).get("affected_items", [])) < total_affected_items:
        logger.info(
            f"Total items: {total_affected_items}.\n"
            f"Collected {len(agents_collected.get('data', {}).get('data', {}).get('affected_items', []))} agents.\n"
            "Making another request.",
        )
        # sleep for 2 seconds before making another request
        await asyncio.sleep(2)
        agents_collected = await send_get_request(
            endpoint="/agents",
            params={"limit": total_affected_items},
        )

    if agents_collected.get("success") is False:
        raise HTTPException(
            status_code=500,
            detail=agents_collected.get("message", "Unknown error"),
        )
    try:
        if agents_collected.get("success"):
            wazuh_agents_list = []
            for agent in agents_collected.get("data", {}).get("data", {}).get("affected_items", []):
                os_name = agent.get("os", {}).get("name", "Unknown")
                last_keep_alive = agent.get("lastKeepAlive", "Unknown")
                agent_groups = [group for group in agent.get("group") or [] if isinstance(group, str)]

                wazuh_agent = WazuhAgent(
                    agent_id=agent.get("id", "Unknown"),
                    agent_name=agent.get("name", "Unknown"),
                    agent_ip=agent.get("ip", "Unknown"),
                    agent_os=os_name,
                    agent_label=agent_groups[0] if agent_groups else "Unknown",
                    agent_groups=agent_groups,
                    agent_last_seen=last_keep_alive,
                    registered_at=registration_time(agent.get("dateAdd")),
                    wazuh_agent_version=agent.get("version", "n/a"),
                    wazuh_agent_status=agent.get("status", "n/a"),
                )
                wazuh_agents_list.append(wazuh_agent)

            return WazuhAgentsList(
                agents=wazuh_agents_list,
                success=True,
                message="Agents collected successfully",
            )

    except (KeyError, IndexError, HTTPException) as e:
        # Handle or log the error as needed
        logger.error(f"An error occurred: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to collect agents: {e}",
        )

    except Exception as e:
        # Catch-all for other exceptions
        logger.error(f"An unexpected error occurred: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to collect agents: {e}",
        )


class WazuhAgentCheck(str, Enum):
    """What the Wazuh manager's agent with an id is, against the host CoPilot's row names (#1414)."""

    SAME_HOST = "same_host"
    #: The manager has no agent with the id: nothing to delete there.
    ABSENT = "absent"
    #: The id is another host's on the manager now: a replaced manager starts again at 001.
    OTHER_HOST = "other_host"


class WazuhAgentCheckFailed(Exception):
    """The manager couldn't be asked, or its answer couldn't be read."""


#: The Wazuh API's error code for an agent id it doesn't know.
WAZUH_AGENT_DOES_NOT_EXIST = 1701


async def check_wazuh_agent(agent_id: str, hostname: Optional[str]) -> WazuhAgentCheck:
    """Whether the Wazuh manager's agent with ``agent_id`` is still ``hostname``.

    An agent id is unique per manager only, so the id a CoPilot row holds can belong to another host
    on the manager now. The names are compared exactly: the sync sets a row's host name from the
    manager's agent name. Raises ``WazuhAgentCheckFailed`` when the manager can't be asked or its
    answer read, so that nothing is deleted on a guess.
    """
    response = await send_get_request(endpoint="/agents", params={"agents_list": agent_id})
    if not response or not response.get("success"):
        raise WazuhAgentCheckFailed("the Wazuh manager could not be asked about the agent")
    body = response.get("data")
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, dict):
        raise WazuhAgentCheckFailed("the Wazuh manager's answer could not be read")
    items = data.get("affected_items") or []
    failed = data.get("failed_items") or []
    if not isinstance(items, list) or not isinstance(failed, list):
        raise WazuhAgentCheckFailed("the Wazuh manager's answer could not be read")
    for item in items:
        if isinstance(item, dict) and item.get("id") == agent_id:
            name = item.get("name")
            if not isinstance(name, str):
                raise WazuhAgentCheckFailed("the Wazuh manager's answer could not be read")
            return WazuhAgentCheck.SAME_HOST if name == hostname else WazuhAgentCheck.OTHER_HOST
    unknown = any(
        isinstance(item, dict) and isinstance(item.get("error"), dict) and item["error"].get("code") == WAZUH_AGENT_DOES_NOT_EXIST
        for item in failed
    )
    if not items and unknown:
        return WazuhAgentCheck.ABSENT
    raise WazuhAgentCheckFailed("the Wazuh manager's answer did not name the agent")


def handle_agent_deletion_response(agent_deleted: dict, agent_id: str):
    """
    Handles the response of agent deletion from the Wazuh Manager.

    Args:
        agent_deleted (dict): The response of agent deletion.
        agent_id (str): The ID of the agent.

    Returns:
        AgentModifyResponse: An instance of AgentModifyResponse if the agent is deleted successfully.

    Raises:
        HTTPException: If the agent deletion fails, an HTTPException is raised with the appropriate error message.
    """
    if agent_deleted["success"]:
        return AgentModifyResponse(success=True, message="Agent deleted successfully")
    else:
        raise HTTPException(
            status_code=400,
            detail=f"Failed to delete agent {agent_id} from Wazuh Manager: {agent_deleted.get('message', 'Unknown error')}",
        )


async def delete_agent_wazuh(agent_id: str) -> AgentModifyResponse:
    """Delete agent from Wazuh Manager.

    Args:
        agent_id (str): The ID of the agent to be deleted.

    Returns:
        AgentModifyResponse: The response indicating the status of the agent deletion.

    Raises:
        HTTPException: If there is an HTTP error during the deletion process.
    """
    logger.info(f"Deleting agent {agent_id} from Wazuh Manager")

    params = {
        "purge": True,
        "agents_list": [agent_id],
        "status": "all",
        "older_than": "0s",
    }

    try:
        agent_deleted = await send_delete_request(endpoint="/agents", params=params)
        return handle_agent_deletion_response(agent_deleted, agent_id)

    except HTTPException as http_e:
        # * Catch any HTTPException and re-raise it
        raise http_e

    except Exception as e:
        # * Catch-all for other exceptions
        raise HTTPException(
            status_code=500,
            detail=f"Failed to delete agent {agent_id} from Wazuh Manager: {e}",
        )


def handle_agent_upgrade_response(agent_upgraded: dict) -> AgentWazuhUpgradeResponse:
    """
    Handle the response from the agent upgrade request.

    Args:
        agent_upgraded (dict): The response from the agent upgrade request.

    Returns:
        AgentWazuhUpgradeResponse: The response indicating the status of the agent upgrade.
    """
    data = agent_upgraded.get("data", {}).get("data", {})
    total_failed_items = data.get("total_failed_items", 0)

    if total_failed_items == 0:
        # Upgrade was successful
        return AgentWazuhUpgradeResponse(
            success=True,
            message=agent_upgraded.get("data", {}).get("message", "Unknown error"),
        )
    else:
        # Upgrade failed
        failed_items = data.get("failed_items", [{}])
        error_message = failed_items[0].get("error", {}).get("message", "Unknown error")
        return AgentWazuhUpgradeResponse(
            success=False,
            message=error_message,
        )


async def upgrade_wazuh_agent(agent_id: str) -> AgentWazuhUpgradeResponse:
    """Upgrade agent from Wazuh Manager.

    Args:
        agent_id (str): The ID of the agent to be upgraded.

    Returns:
        AgentWazuhUpgradeResponse: The response indicating the status of the agent upgrade.

    Raises:
        HTTPException: If there is an HTTP error during the upgrade process.
    """
    logger.info(f"Upgrading agent {agent_id} from Wazuh Manager")

    params = {
        "agents_list": [agent_id],
    }

    try:
        agent_upgraded = await send_put_request(endpoint="/agents/upgrade", data=None, params=params)
        logger.info(f"Agent upgrade response: {agent_upgraded}")
        return handle_agent_upgrade_response(agent_upgraded)

    except HTTPException as http_e:
        # * Catch any HTTPException and re-raise it
        raise http_e

    except Exception as e:
        # * Catch-all for other exceptions
        raise HTTPException(
            status_code=500,
            detail=f"Failed to upgrade agent {agent_id} from Wazuh Manager: {e}",
        )
