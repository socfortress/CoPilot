"""Wazuh's inventory of a few hosts (``wazuh-states-inventory-*``) and what it found in them
(``wazuh-states-vulnerabilities*``), for the automatic tags (#1434), the matching of scanned ports to agents and the
software behind them (#1468): ``test_automatic_tags.py``, ``test_attack_surface_agent_*.py``,
``test_attack_surface_software_*.py`` and, on a real OpenSearch, ``e2e/automatic_tags_indexer_e2e.py`` and
``e2e/attack_surface_agents_indexer_e2e.py``. Not collected by pytest.

The documents are shaped like those of Wazuh 4.14, and every host has what a real one always has: a
service that runs everywhere, a listening port nobody looks for, a private address, and processes with a password
among their arguments.
"""

import zlib
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Tuple
from typing import Union

from app.agents.vulnerabilities.services.findings import FINDINGS_INDEX
from tests.exposure_support import FakeIndexer
from tests.exposure_support import FakeIndexerClient

VULNERABILITIES = "vulnerabilities"
KINDS = ("system", "services", "ports", "packages", "networks", "processes", VULNERABILITIES)
Documents = Dict[str, List[dict]]

#: What no search may ask for.
PASSWORD = "--password=hunter2"
RPC = r"C:\Windows\system32\svchost.exe -k RPCSS -p"


def host(
    agent_id: str,
    name: str,
    platform: str = "windows",
    *,
    running: Iterable[Union[str, Tuple[str, int, str]]] = (),
    stopped: Iterable[str] = (),
    listening: Iterable[Tuple] = (),
    packages: Iterable[Tuple] = (),
    processes: Iterable[Tuple] = (),
    vulnerabilities: Iterable[dict] = (),
    addresses: Iterable[str] = (),
    os_version: Optional[str] = None,
    reports_services: bool = True,
    cluster: str = "wazuh",
    hostname: Optional[str] = None,
    connects_from: Optional[str] = None,
) -> Documents:
    """One host's documents. ``running``: services, and those of Windows that matter with their process ID and command
    line. ``listening``: process, address and port, and the process ID when it matters. ``packages``: name and version,
    the folder on Windows, and what installed it when that isn't the system. ``processes``: ID, name, parent's ID and
    start, for those that don't listen and those whose parent matters. ``vulnerabilities``: as ``flaw`` gives them.

    ``reports_services`` is False for a Wazuh agent older than 4.14. ``hostname``: the computer's own name, when Wazuh
    calls the agent something else. ``connects_from``: the only address the manager takes the agent from."""
    windows = platform == "windows"
    os_version = os_version or ("10.0.20348.2113" if windows else "12.5")
    owner = {
        "agent": {"id": agent_id, "name": name, "version": "v4.14.1", **({"host": {"ip": connects_from}} if connects_from else {})},
        "wazuh": {"cluster": {"name": cluster, "node": "node01"}, "schema": {"version": "1.0"}},
    }

    def service(service_id: str, pid: Optional[int] = None, command: str = "", runs: bool = True) -> dict:
        if not windows:
            state = {"state": "active", "sub_state": "running"} if runs else {"state": "failed", "sub_state": "failed"}
            unit = {"pid": 0, "executable": f"/usr/lib/systemd/system/{service_id}.service"}
            return {"service": {"id": service_id, **state}, "process": unit}
        state = {"id": service_id, "name": service_id, "state": "RUNNING" if runs else "STOPPED"}
        process = {"pid": (pid or _pid(service_id)) if runs else 0, "executable": command or f"{RPC} -s {service_id}"}
        return {"service": state, "process": process}

    def port(process: str, address: str, number: int, pid: Optional[int] = None, state: Any = "listening", transport: str = "tcp") -> dict:
        transport = f"{transport}6" if ":" in address else transport
        return {
            "interface": {"state": state},
            "network": {"transport": transport},
            "process": {"name": process, "pid": _pid(process) if pid is None else pid},
            "source": {"ip": address, "port": number},
        }

    def process(pid: int, called: str, parent: int, start: str = "2026-12-01T06:00:00Z") -> dict:
        arguments = {"args": [PASSWORD], "command_line": f"{called} {PASSWORD}"}
        return {"process": {"pid": pid, "name": called, "parent": {"pid": parent}, "start": start, **arguments}}

    ordinary = port("svchost.exe", "0.0.0.0", 135, 912) if windows else port("sshd", "0.0.0.0", 22)
    everywhere = ("RpcSs", 912, RPC) if windows else ("systemd-journald",)
    named = [service(*([one] if isinstance(one, str) else one)) for one in (everywhere, *running)]
    services = named + [service(name, runs=False) for name in stopped]
    if not windows:
        # systemd calls a one-off task that has finished active too.
        services.append({"service": {"id": "postgresql", "state": "active", "sub_state": "exited"}})
    ports = [
        ordinary,
        port("mysqld", "10.0.0.5", 51544, state="established"),  # a connection, not a server
        port("named", "0.0.0.0", 53, state=None, transport="udp"),
        *(port(*listener) for listener in listening),
    ]
    installer = "win" if windows else "deb" if platform in ("debian", "ubuntu") else "rpm"
    started = [(4, "System", 0), (640, "wininit.exe", 532), (760, "services.exe", 640)] if windows else [(1, "systemd", 0)]
    known = {one[0]: one for one in ((one["process"]["pid"], one["process"]["name"], started[-1][0]) for one in ports)}
    known.update({one[0]: one for one in (*started, *processes)})
    documents = {
        "system": [{"host": {"hostname": hostname or name, "os": {"platform": platform, "version": os_version}}}],
        "services": services if reports_services else [],
        "ports": ports,
        "packages": [{"package": {"type": installer, **dict(zip(("name", "version", "path", "type"), package))}} for package in packages],
        "networks": [
            {"network": {"ip": address, "type": "IPv6" if ":" in address else "IPv4"}}
            for address in ("10.0.0.5", "fe80::1", "2001:4860:4860::8888", *addresses)
        ],
        "processes": [process(*one) for one in known.values()],
        VULNERABILITIES: list(vulnerabilities),
    }
    return {kind: [{**owner, **document} for document in found] for kind, found in documents.items()}


def _pid(process: str) -> int:
    """A process's ID, when a test doesn't say: always the same for a name."""
    return 4 if process == "System" else 1000 + zlib.crc32(process.encode()) % 30_000


def flaw(
    cve: str,
    package: str = "",
    version: str = "1.0",
    severity: str = "High",
    score: Optional[float] = 7.5,
    description: str = "A flaw",
    fixed_in: str = "",
    detected: Optional[str] = "2026-12-01T10:00:00Z",
    installer: str = "",
) -> dict:
    """What Wazuh found in a package of a host, or in Windows itself when none is named. ``installer``: what installed the
    package, when that matters."""
    named = {"name": package or "Microsoft Windows Server 2022 Datacenter", "version": version}
    return {
        "package": {**named, **({"type": installer} if installer else {})},
        "vulnerability": {
            "id": cve,
            "category": "Packages" if package else "OS",
            "enumeration": "CVE",
            "severity": severity,
            "score": {"base": score, "version": "3.1"},
            "description": description,
            "detected_at": detected,
            "published_at": "2026-11-01T00:00:00Z",
            "scanner": {"condition": f"Package less than {fixed_in}" if fixed_in else "Unknown", "vendor": "Wazuh"},
        },
    }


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
        assert PASSWORD.partition("=")[0] not in str(body) and not {"process", "process.args", "process.command_line"} & {
            *body.get("_source", ()),
        }
        kind = VULNERABILITIES if index == FINDINGS_INDEX else index.removeprefix("wazuh-states-inventory-").removesuffix("-*")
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


__all__ = ["KINDS", "PASSWORD", "RPC", "VULNERABILITIES", "Documents", "FakeInventory", "flaw", "host"]
