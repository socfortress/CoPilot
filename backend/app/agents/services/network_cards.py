"""Agents' network cards, read from Wazuh's inventory for the Velociraptor sync.

The sync asks only for the agents it can't match without them. Wazuh answers for one agent at a time
(its request for several is off by default), so a sync reads a limited number: agents never read come
first, then those read longest ago. What was read stays in memory for the syncs in between.
"""

import time
from typing import Dict
from typing import FrozenSet
from typing import Optional
from typing import Sequence
from typing import Tuple

from loguru import logger

from app.agents.velociraptor.utils.matching import AgentRef
from app.agents.velociraptor.utils.network_cards import cards_of
from app.connectors.wazuh_manager.utils.universal import send_get_request

#: Half of what the Wazuh API takes in a minute by default, so CoPilot's other requests still get through.
READS_PER_SYNC = 150
#: A sync started by hand waits for these reads.
SECONDS_PER_SYNC = 20
#: Wazuh isn't answering: the next sync asks again.
FAILURES_IN_A_ROW = 3
#: How `send_get_request` words an HTTP 400. Here that is Wazuh's answer for this one agent: the cluster
#: node it was last connected to is gone, say.
NO_INVENTORY = "400 Client Error"

#: By Wazuh agent id and host name (another machine gets another id): when they were read, and the cards.
_known: Dict[Tuple[str, str], Tuple[float, FrozenSet[str]]] = {}


async def _read_cards(agent_id: str) -> Optional[FrozenSet[str]]:
    """The agent's cards, none when Wazuh has no inventory for it. None when Wazuh didn't answer."""
    response = await send_get_request(endpoint=f"/syscollector/{agent_id}/netiface", params={"limit": 500})
    if not response.get("success"):
        return frozenset() if NO_INVENTORY in str(response.get("message")) else None
    body = response.get("data")
    data = body.get("data") if isinstance(body, dict) else None
    interfaces = data.get("affected_items") if isinstance(data, dict) else None
    return cards_of(interfaces if isinstance(interfaces, list) else ())


async def network_cards(agents: Sequence[AgentRef]) -> Dict[int, FrozenSet[str]]:
    """The agents' network cards by `AgentRef.key`, as far as this sync and the ones before it read them."""
    machines = {agent.key: (agent.agent_id, agent.hostname) for agent in agents if agent.agent_id and agent.agent_id.isdigit()}
    longest_unread = sorted(dict.fromkeys(machines.values()), key=lambda machine: _known[machine][0] if machine in _known else -1)
    started = time.monotonic()
    failures = 0
    for machine in longest_unread[:READS_PER_SYNC]:
        if failures == FAILURES_IN_A_ROW or time.monotonic() - started > SECONDS_PER_SYNC:
            logger.warning("Wazuh's network inventory answers slowly or not at all: the next agent sync reads the rest")
            break
        cards = await _read_cards(machine[0])
        failures = failures + 1 if cards is None else 0
        _known[machine] = (time.monotonic(), cards or frozenset())
    return {key: _known[machine][1] for key, machine in machines.items() if machine in _known}
