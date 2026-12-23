"""Storing a web probe (#1468): what answers over HTTP and TLS when it's asked for by name.

A probe says nothing about whether the name is there, which is a discovery's to tell, and nothing about the
addresses behind it, which have services of their own.
"""

from collections import defaultdict
from datetime import datetime
from functools import partial
from typing import Any
from typing import AsyncIterator
from typing import Dict
from typing import List
from typing import Optional

from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.services import details
from app.attack_surface.services.changes import Port
from app.attack_surface.services.changes import said_at
from app.attack_surface.services.details import Said
from app.attack_surface.services.ingest_ports import Look
from app.attack_surface.services.ingest_ports import PortIngestion
from app.attack_surface.services.scope import IN_SCOPE
from app.attack_surface.services.scope import NAME

#: The entry of ``port_states`` that a probe fills.
WEB = "web"
#: What shows that nothing listens. Every other status that isn't ``ok`` says nothing about the port.
_CLOSED = ("refused", "closed", "timeout")

Records = List[Dict[str, Any]]


class WebProbe(PortIngestion):
    kind = NAME

    async def read(self, records: AsyncIterator[Dict[str, Any]]) -> None:
        found: Dict[str, Dict[Port, Records]] = defaultdict(lambda: defaultdict(list))
        async for record in records:
            if record["type"] in ("web", "tls"):
                found[record["name"]][("tcp", record["port"])].append(record)
            await self.beat()
        for name, ports in found.items():
            known = self.changes.known[NAME].get(name)
            if known is None or known.scope != IN_SCOPE or known.gone:
                continue
            answers = {port: [record for record in said if record["status"] == "ok"] for port, said in ports.items()}
            answers = {port: said for port, said in answers.items() if said}
            for (_, number), said in answers.items():
                certificate = details.certificate_of_probe(said)
                if certificate:
                    self.clues.certificate(certificate, name, number)
            closed = [port for port, said in ports.items() if port not in answers and any(record["status"] in _CLOSED for record in said)]
            await self.beat()
            await self.changes.store(NAME, name, partial(self._name, answers, closed))
        await self.store_silent()

    async def _name(
        self,
        answers: Dict[Port, Records],
        closed: List[Port],
        asset: Optional[AttackSurfaceAsset],
    ) -> Optional[AttackSurfaceAsset]:
        if asset is None or asset.scope != IN_SCOPE or asset.gone_at is not None:
            return None
        observed, services, before = self.observed, await self.changes.services(asset), (asset.port_states or {}).get(WEB)
        own_first = before is None and await self.changes.found_as_baseline(asset)

        async def first(_port: Port) -> bool:
            return own_first

        look = Look(observed, self.checked_from(4) or self.checked_from(6), answers, lambda port: port in answers or port in closed, first)
        if before is None or before["at"] <= said_at(observed):
            counts = {"open": len(answers), "closed": len(closed), "at": said_at(observed)}
            asset.port_states = {**(asset.port_states or {}), WEB: counts}
        await self.store_ports(asset, services, look)
        return asset

    def describe(self, service: AttackSurfaceService, answer: Records, observed: datetime) -> Said:
        return details.from_probe(service, answer, observed)
