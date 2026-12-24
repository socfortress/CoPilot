"""Agents, for the tests of which one answers on a scanned port (#1468), beside the scans of
``attack_surface_scan_support``.

``run_fleet`` gives a scenario a ``Fleet``: a ``Sky`` with agents in CoPilot, what Wazuh's inventory says of each
(``inventory_support``) and a Velociraptor. ``match()`` is this feature's part of the automatic tags job.
"""

import contextlib
from datetime import datetime
from typing import Any
from typing import Awaitable
from typing import Callable
from typing import Dict
from typing import Iterator
from typing import List
from typing import Optional
from typing import Tuple

from sqlalchemy import event
from sqlalchemy import update

from app.agents.asset_context.services import automatic_tags
from app.agents.asset_context.utils.software import EXPOSED
from app.agents.asset_context.utils.software import describe
from app.agents.vulnerabilities.services import findings as findings_service
from app.attack_surface.models.attack_surface import AttackSurfaceAgentDecision
from app.attack_surface.models.attack_surface import AttackSurfaceAgentMatch
from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.services import agent_facts
from app.attack_surface.services import agent_matching
from app.db.universal_models import AgentAutomaticTag
from app.db.universal_models import Agents
from tests import attack_surface_scan_support as scans
from tests.attack_surface_runner import Net
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import Sky
from tests.attack_surface_scan_support import run_scans
from tests.inventory_support import Documents
from tests.inventory_support import FakeInventory
from tests.inventory_support import host


def agent(row_id: int, hostname: str, code: Optional[str] = "ACME", **more: Any) -> Agents:
    row = {
        "agent_id": f"{row_id:03d}",
        "ip_address": "10.0.0.5",
        "os": "Microsoft Windows Server 2022",
        "label": hostname,
        "wazuh_last_seen": NOW,
        "wazuh_agent_version": "v4.14.1",
        "wazuh_agent_status": "active",
    }
    return Agents(id=row_id, hostname=hostname, customer_code=code, **{**row, **more})


def asset(value: str, **more: Any) -> AttackSurfaceAsset:
    """An address or a name that a scan has just looked at: that is how CoPilot knows its ports."""
    return scans.asset(value, **{"last_checked_at": NOW, **more})


def listening(*ports: int, process: str = "nginx") -> List[Tuple[str, str, int]]:
    """What listens on every address of a host."""
    return [(process, "0.0.0.0", port) for port in ports]


class Fleet:
    def __init__(self, sky: Sky) -> None:
        self.sky = sky
        self.db = sky.db
        self.clock = sky.clock
        #: What the inventory says of each agent, by ``agents.id``.
        self.hosts: Dict[int, Documents] = {}
        #: What it can't be asked, as ``FakeInventory`` takes it.
        self.problems: Dict[str, str] = {}
        #: Velociraptor org -> its clients, each with its last address, or an exception.
        self.clients: Dict[str, Any] = {}
        self.orgs_asked: List[str] = []
        #: How long it had for its last answer, in seconds. None is as long as it takes.
        self.patience: Optional[int] = None

    # --- agents

    async def agent(
        self,
        row_id: int,
        name: str,
        code: Optional[str] = "ACME",
        columns: Optional[Dict[str, Any]] = None,
        **inventory: Any,
    ) -> None:
        """An agent, with what the inventory says of it (``inventory_support.host``). ``name``: what Wazuh calls it."""
        row = agent(row_id, name, code, **{"wazuh_last_seen": self.clock.now, **(columns or {})})
        await self.db.add(row)
        self.hosts[row_id] = host(f"{row_id:03d}", name, **inventory)

    async def report(self, *row_ids: int, at: Optional[datetime] = None) -> None:
        """These agents, or all, are heard of now."""
        heard = update(Agents).values(wazuh_last_seen=at or self.clock.now)
        await self.db.run(heard.where(Agents.id.in_(row_ids)) if row_ids else heard)

    async def scan(self, *ports: int, **said: Any) -> None:
        """A scan looks at every address now, and sees these ports open, or all. ``said``: what they say this time."""
        await self.db.run(update(AttackSurfaceAsset).values(last_checked_at=self.clock.now, last_seen_at=self.clock.now))
        seen = update(AttackSurfaceService).values(last_seen_at=self.clock.now, **said)
        await self.db.run(seen.where(AttackSurfaceService.port.in_(ports)) if ports else seen)

    # --- the job

    async def connect(self, name: str) -> FakeInventory:
        self.db.check_idle()
        return FakeInventory(*self.hosts.values(), **self.problems)

    async def create(self, name: str) -> "Fleet":
        return self

    async def execute_query_async(self, query: str, org_id: str, timeout: Optional[int] = None) -> Dict[str, Any]:
        self.db.check_idle()
        assert query == agent_facts.CLIENTS
        self.orgs_asked.append(org_id)
        self.patience = timeout
        clients = self.clients.get(org_id, [])
        if isinstance(clients, Exception):
            raise clients
        return {"success": True, "results": [{"client_id": client, "last_ip": address} for client, address in clients]}

    async def match(self) -> agent_matching.Matched:
        async with self.db.session() as session:
            return await agent_matching.match_ports(session)

    async def tag(self) -> automatic_tags.Exposed:
        async with self.db.session() as session:
            return await automatic_tags.set_exposed(await agent_matching.read_exposed(session), session, now=self.clock.now)

    async def run_job(self) -> None:
        await self.match()
        await self.tag()

    # --- what is stored

    async def matches(self, value: str, code: str = "ACME") -> Dict[int, Dict[int, Tuple[str, str]]]:
        """An asset's open ports: number -> agent -> state and method."""
        return {
            port: {row_id: (row.state, row.method) for row_id, row in rows.items()}
            for port, rows in (await self.match_rows(value, code)).items()
            if rows
        }

    async def match_rows(self, value: str, code: str = "ACME") -> Dict[int, Dict[int, AttackSurfaceAgentMatch]]:
        ports = {row.id: number for number, row in (await self.sky.ports(value, code)).items()}
        found: Dict[int, Dict[int, AttackSurfaceAgentMatch]] = {number: {} for number in sorted(ports.values())}
        for row in await self.db.rows(AttackSurfaceAgentMatch, AttackSurfaceAgentMatch.service_id.in_(list(ports))):
            found[ports[row.service_id]][row.agent_row_id] = row
        return found

    async def tagged(self) -> Dict[int, str]:
        """The agents the internet reaches, with what the tag says."""
        key, value = EXPOSED
        rows = await self.db.rows(AgentAutomaticTag, AgentAutomaticTag.tag_key == key, AgentAutomaticTag.tag_value == value)
        return {row.agent_row_id: describe(key, value, row.evidence) for row in rows}

    async def close(self, port: int, value: str, code: str = "ACME") -> None:
        """What a scan writes when a port is closed."""
        service = (await self.sky.ports(value, code))[port]
        gone = update(AttackSurfaceService).where(AttackSurfaceService.id == service.id)
        await self.db.run(gone.values(state="gone", gone_at=self.clock.now))

    async def say(
        self,
        value: str,
        agent_row_id: int,
        is_match: bool = True,
        port: Optional[int] = None,
        code: str = "ACME",
        **more: Any,
    ) -> None:
        """A person's word, as the route stores it."""
        asset = await self.sky.asset(value, code)
        where = {"transport": "tcp", "port": port} if port else {}
        row = {"decided_by_username": "ana", "decided_at": self.clock.now, **where, **more}
        decision = AttackSurfaceAgentDecision(customer_code=code, asset_id=asset.id, agent_row_id=agent_row_id, is_match=is_match, **row)
        await self.db.add(decision)

    async def agents(self) -> Dict[int, Agents]:
        return {row.id: row for row in await self.db.rows(Agents)}

    @contextlib.contextmanager
    def statements(self) -> Iterator[List[str]]:
        """Every statement sent to the database meanwhile."""
        sent: List[str] = []

        def note(_connection: Any, _cursor: Any, statement: str, *_: Any) -> None:
            sent.append(statement)

        event.listen(self.db.engine.sync_engine, "before_cursor_execute", note)
        try:
            yield sent
        finally:
            event.remove(self.db.engine.sync_engine, "before_cursor_execute", note)


def run_fleet(scenario: Callable[[Fleet], Awaitable[Any]], monkeypatch: Any, net: Optional[Net] = None) -> Any:
    async def with_agents(sky: Sky) -> Any:
        fleet = Fleet(sky)

        async def is_verified() -> bool:
            return bool(fleet.clients)

        monkeypatch.setattr(findings_service, "create_wazuh_indexer_client_async", fleet.connect)
        monkeypatch.setattr(agent_facts, "is_velociraptor_verified", is_verified)
        monkeypatch.setattr(agent_facts, "UniversalService", fleet)
        return await scenario(fleet)

    return run_scans(with_agents, monkeypatch, net)
