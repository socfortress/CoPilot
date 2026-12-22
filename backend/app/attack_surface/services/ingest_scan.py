"""Storing a port scan (#1468), host by host as the runner's result is read.

**A silent address nobody knew isn't an asset**, and a scan of a /16 names 65,536 of them: they cost a look
into a dictionary. A known one that is silent gets its date.

**What a scan didn't find counts only if it would have.** The pass that covers the port has to have finished
for that host without losing packets, and hosts whose closed ports have all turned filtered are taken for hosts
that block the scanner (``blocked``).

**More than ``MAX_PORTS`` open ports is a firewall that answers for everything.** The address is an asset,
without a row for each port.
"""

import ipaddress
from bisect import bisect_right
from datetime import datetime
from functools import partial
from typing import Any
from typing import AsyncIterator
from typing import Dict
from typing import List
from typing import Mapping
from typing import NamedTuple
from typing import Optional

from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.services import details
from app.attack_surface.services.changes import Port
from app.attack_surface.services.changes import said_at
from app.attack_surface.services.details import Said
from app.attack_surface.services.ingest_ports import Look
from app.attack_surface.services.ingest_ports import PortIngestion
from app.attack_surface.services.runner_client import parse_time
from app.attack_surface.services.scope import IN_SCOPE
from app.attack_surface.services.scope import IP
from app.attack_surface.utils.addresses import Address
from app.attack_surface.utils.ports import PortSet

ANSWERED = "answered"
NO_ANSWER = "no_answer"
TIMED_OUT = "timed_out"
NO_ROUTE = "no_route"
NO_RESULT = "no_result"
TOO_MANY_PORTS = "too_many_ports"

#: The passes that look for open ports. The others look closer at those they found.
TOP_PORTS = "top_ports"
MUST_NOT_MISS = "must_not_miss"
ALL_PORTS = "all_ports"
UDP = "udp"
SEARCHES = (TOP_PORTS, MUST_NOT_MISS, ALL_PORTS, UDP)

#: The runner looks no closer at a host with more (its ``MAX_ENRICHED_PORTS``).
MAX_PORTS = 256
#: How many of the addresses that ran out of time are listed.
MAX_TIMED_OUT = 1000
#: How many closed ports a host needs before it can be told that they stopped answering.
ENOUGH_CLOSED = 20


class _Answer(NamedTuple):
    port: Dict[str, Any]
    scripts: Dict[str, Dict[str, Any]]


class _Host(NamedTuple):
    value: str
    address: Address
    observed: datetime
    result: str
    answers: Dict[Port, _Answer]
    #: The searches that got to the end of it: how many of its ports were in which state.
    searched: Dict[str, Dict[str, int]]


def _blocked(before: Mapping[str, Any], now: Mapping[str, int]) -> bool:
    """Whether a host that turned packets away now swallows them."""
    closed = before.get("closed", 0)
    return closed >= ENOUGH_CLOSED and now.get("closed", 0) < closed / 2 and now.get("filtered", 0) > before.get("filtered", 0)


def _port_states(before: Mapping[str, Any], host: _Host) -> Dict[str, Any]:
    """``before`` brought up to date. A look that is as new stays: a scan that began earlier can end later,
    and this one may be stored for the second time."""
    at, states = said_at(host.observed), dict(before)
    for search, counts in host.searched.items():
        last = before.get(search, {})
        if last.get("at", "") < at:
            states[search] = {"open": 0, **counts, "at": at}
            if _blocked(last, counts):
                states[search]["blocked"] = True
    return states


class PortScan(PortIngestion):
    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self.timed_out: List[str] = []
        self.timed_out_total = 0
        #: (search, IP version) -> the ports it asked.
        self._asked = {
            (entry["name"], entry["family"]): PortSet(entry["ports"])
            for entry in self.summary.get("passes", [])
            if entry["name"] in SEARCHES
        }
        # When the scan began with each group of addresses it finished, in the addresses' order.
        self._groups = sorted(
            (network.version, int(network.network_address), int(network.broadcast_address), min(began, self.finished))
            for group in self.summary.get("groups") or []
            for began in [parse_time(group["started_at"])]
            if began and group["finished_at"]
            for network in map(ipaddress.ip_network, group["targets"])
        )

    async def read(self, records: AsyncIterator[Dict[str, Any]]) -> None:
        async for record in records:
            if record["type"] == "host":
                await self._store(self._host(record))
            await self.beat()
        await self.store_silent()

    def noted(self) -> Dict[str, Any]:
        return {"timed_out": self.timed_out, "timed_out_total": self.timed_out_total}

    # --- what a record says ---------------------------------------------------------------------------

    def _observed(self, address: Address) -> datetime:
        at = bisect_right(self._groups, (address.version, int(address)), key=lambda group: group[:2]) - 1
        if at >= 0:
            version, _, last, began = self._groups[at]
            if version == address.version and int(address) <= last:
                return began
        return self.observed

    def _host(self, record: Dict[str, Any]) -> _Host:
        address = ipaddress.ip_address(record["address"])
        # Without a route, even what looks done says nothing about the ports that are missing.
        searched = {
            name: entry["port_states"]
            for name, entry in record["passes"].items()
            if name in SEARCHES and record["state"] == "up" and entry["state"] == "done" and not entry.get("degraded")
        }
        answers = {
            (port["protocol"], port["port"]): _Answer(port, {script["id"]: script for script in port["scripts"]})
            for port in record["ports"]
        }
        smb = answers.get(("tcp", 445)) or answers.get(("tcp", 139))
        if smb:
            smb.scripts.update((script["id"], script) for script in record["host_scripts"])
        if len(answers) > MAX_PORTS:
            result = TOO_MANY_PORTS
        elif answers:
            result = ANSWERED
        elif searched:
            result = NO_ANSWER
        else:
            result = record["state"] if record["state"] in (TIMED_OUT, NO_ROUTE) else NO_RESULT
        return _Host(str(address), address, self._observed(address), result, answers, searched)

    def _look(self, host: _Host, before: Mapping[str, Any], states: Mapping[str, Any], own_first: bool) -> Look:
        """``before`` and ``states``: the asset's port states before this scan and with it."""
        version = host.address.version

        def covers(port: Port) -> bool:
            return any(
                (search == UDP) == (port[0] == "udp") and port[1] in self._listed(search, version) and not states[search].get("blocked")
                for search in host.searched
            )

        async def first(port: Port) -> bool:
            transport, number = port
            if not before:
                return own_first
            if transport == "udp" or ALL_PORTS in before:
                return transport == "udp" and UDP not in before
            looked = [search for search in (TOP_PORTS, MUST_NOT_MISS) if search in before and number in self._listed(search, version)]
            return number in await self.history.new_extra_ports() if looked == [MUST_NOT_MISS] else not looked

        return Look(host.observed, self.checked_from(version), host.answers, covers, first, host.result == TOO_MANY_PORTS)

    def _listed(self, search: str, version: int) -> PortSet:
        return self._asked.get((search, version)) or PortSet(None)

    # --- storing it -----------------------------------------------------------------------------------

    async def _store(self, host: _Host) -> None:
        if host.result == TIMED_OUT:
            self.timed_out_total += 1
            if len(self.timed_out) < MAX_TIMED_OUT:
                self.timed_out.append(host.value)
        known = self.changes.known[IP].get(host.value)
        if known is None:
            # Outside the declared ranges only known addresses are scanned.
            if not host.answers or self.scope.address(host.address).scope != IN_SCOPE:
                return
        elif known.scope != IN_SCOPE or (known.gone and not host.answers):
            return
        for (_, number), answer in host.answers.items():
            certificate = details.certificate_of(answer.scripts)
            if certificate:
                self.clues.certificate(certificate, host.value, number)
        await self.changes.store(IP, host.value, partial(self._address, host))

    async def _address(self, host: _Host, asset: Optional[AttackSurfaceAsset]) -> Optional[AttackSurfaceAsset]:
        observed = host.observed
        if asset is None:
            seed = self.scope.seed_of_address(host.address)
            many = len(host.answers)
            step = {"step": "scan", "clue": f"{many} port{'s' if many > 1 else ''} answered"}
            baseline = not await self.history.reached(host.address, seed)
            way = {"seed": seed, "steps": [step]}
            asset = await self.changes.add(IP, host.value, self.scope.address(host.address), way, observed, baseline)
            services: Dict[Port, AttackSurfaceService] = {}
        else:
            if asset.scope != IN_SCOPE:
                return None
            services = await self.changes.services(asset)
            baseline = not asset.port_states and bool(host.answers) and await self.changes.found_as_baseline(asset)
            if host.answers and not self.changes.seen(asset, observed):
                return None
        before = asset.port_states or {}
        states = _port_states(before, host)
        asset.port_states = states or None
        if asset.last_checked_at is None or observed >= asset.last_checked_at:
            asset.last_checked_at, asset.last_check_result = observed, host.result
        if ALL_PORTS in host.searched:
            asset.all_ports_checked_at = max(observed, asset.all_ports_checked_at or observed)
        await self.store_ports(asset, services, self._look(host, before, states, baseline))
        if not host.answers and host.searched and not services and observed > asset.last_seen_at:
            # Nothing says that it's there: no name, no port, and not that it answered on too many to list.
            if not (asset.network or {}).get("names") and not any(entry.get("open") for entry in states.values()):
                await self.changes.missed(asset, observed)
        return asset

    def describe(self, service: AttackSurfaceService, answer: _Answer, observed: datetime) -> Said:
        return details.from_scan(service, answer.port, answer.scripts, observed)

    def scripts(self, answer: _Answer) -> Mapping[str, Dict[str, Any]]:
        return answer.scripts
