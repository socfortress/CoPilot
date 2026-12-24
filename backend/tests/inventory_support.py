"""Wazuh's inventory of a few hosts (``wazuh-states-inventory-*``), for the automatic tags (#1434) and the
matching of scanned ports to agents (#1468): ``test_automatic_tags.py``, ``test_attack_surface_agent_*.py``
and, on a real OpenSearch, ``e2e/automatic_tags_indexer_e2e.py`` and
``e2e/attack_surface_agents_indexer_e2e.py``. Not collected by pytest.

The documents are shaped like those of Wazuh 4.14, and every host has what a real one always has: a
service that runs everywhere, a listening port nobody looks for, a private address.
"""

from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Tuple

from tests.exposure_support import FakeIndexer
from tests.exposure_support import FakeIndexerClient

KINDS = ("system", "services", "ports", "packages", "networks")
Documents = Dict[str, List[dict]]


def host(
    agent_id: str,
    name: str,
    platform: str = "windows",
    *,
    running: Iterable[str] = (),
    stopped: Iterable[str] = (),
    listening: Iterable[Tuple[str, str, int]] = (),
    packages: Iterable[Tuple[str, str]] = (),
    addresses: Iterable[str] = (),
    reports_services: bool = True,
    cluster: str = "wazuh",
    hostname: Optional[str] = None,
    connects_from: Optional[str] = None,
) -> Documents:
    """One host's documents. ``listening``: process, address and port. ``reports_services`` is False for a
    Wazuh agent older than 4.14. ``hostname``: the computer's own name, when Wazuh calls the agent something
    else. ``connects_from``: the only address the manager takes the agent from."""
    windows = platform == "windows"
    owner = {
        "agent": {"id": agent_id, "name": name, "version": "v4.14.1", **({"host": {"ip": connects_from}} if connects_from else {})},
        "wazuh": {"cluster": {"name": cluster, "node": "node01"}, "schema": {"version": "1.0"}},
    }

    def service(service_id: str, runs: bool) -> dict:
        if windows:
            return {"service": {"id": service_id, "name": service_id, "state": "RUNNING" if runs else "STOPPED"}}
        state = {"state": "active", "sub_state": "running"} if runs else {"state": "failed", "sub_state": "failed"}
        return {"service": {"id": service_id, **state}}

    def port(process: str, address: str, number: int, state: Any = "listening", transport: str = "tcp") -> dict:
        transport = f"{transport}6" if ":" in address else transport
        return {
            "interface": {"state": state},
            "network": {"transport": transport},
            "process": {"name": process, "pid": 4},
            "source": {"ip": address, "port": number},
        }

    ordinary = ("svchost.exe", 135) if windows else ("sshd", 22)
    everywhere = "RpcSs" if windows else "systemd-journald"
    services = [service(name, True) for name in (everywhere, *running)] + [service(name, False) for name in stopped]
    if not windows:
        # systemd calls a one-off task that has finished active too.
        services.append({"service": {"id": "postgresql", "state": "active", "sub_state": "exited"}})
    documents = {
        "system": [{"host": {"hostname": hostname or name, "os": {"platform": platform}}}],
        "services": services if reports_services else [],
        "ports": [
            port(ordinary[0], "0.0.0.0", ordinary[1]),
            port("mysqld", "10.0.0.5", 51544, state="established"),  # a connection, not a server
            port("named", "0.0.0.0", 53, state=None, transport="udp"),
            *(port(*listener) for listener in listening),
        ],
        "packages": [{"package": {"name": package, "version": version}} for package, version in packages],
        "networks": [
            {"network": {"ip": address, "type": "IPv6" if ":" in address else "IPv4"}}
            for address in ("10.0.0.5", "fe80::1", "2001:4860:4860::8888", *addresses)
        ],
    }
    return {kind: [{**owner, **document} for document in found] for kind, found in documents.items()}


class FakeInventory:
    """The inventory indices behind the Elasticsearch client's methods. ``unreadable`` names one that fails,
    ``cut_short`` one that loses its scroll after the first batch."""

    def __init__(self, *hosts: Documents, unreadable: str = "", cut_short: str = ""):
        self.clients = {
            kind: FakeIndexerClient(
                FakeIndexer([document for documents in hosts for document in documents[kind]], fail=kind == unreadable),
                scrolls=0 if kind == cut_short else 10**6,
            )
            for kind in KINDS
        }
        self.closed = False

    async def search(self, index: str, body: dict, **options: Any) -> dict:
        assert options["allow_partial_search_results"] is False, "part of an inventory looks like software that stopped"
        kind = index.removeprefix("wazuh-states-inventory-").removesuffix("-*")
        self.current = self.clients[kind]
        return await self.current.search(index, body, **options)

    async def scroll(self, scroll_id: str, scroll: str, **options: Any) -> dict:
        return await self.current.scroll(scroll_id, scroll, **options)

    async def clear_scroll(self, scroll_id: str) -> None:
        await self.current.clear_scroll(scroll_id)

    async def close(self) -> None:
        self.closed = True

    def bodies(self, kind: str) -> List[dict]:
        return self.clients[kind].indexer.bodies


__all__ = ["KINDS", "Documents", "FakeInventory", "host"]
