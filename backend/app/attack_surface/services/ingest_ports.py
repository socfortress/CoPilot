"""Storing what a look at an asset's ports gave (#1468), a port scan's or a web probe's.

What answered is stored asset by asset, as it is read. What didn't answer comes after the last of them: only
the whole result shows whether so much is silent that something on this side is the likelier reason
(``Ingestion.mostly``).
"""

from datetime import datetime
from functools import partial
from typing import Any
from typing import Awaitable
from typing import Callable
from typing import Dict
from typing import List
from typing import Mapping
from typing import NamedTuple
from typing import Optional

from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.services.changes import OPEN
from app.attack_surface.services.changes import Port
from app.attack_surface.services.details import Said
from app.attack_surface.services.ingestion import MOST_PORTS_SILENT
from app.attack_surface.services.ingestion import Ingestion
from app.attack_surface.services.scope import IN_SCOPE
from app.attack_surface.services.scope import IP


class Look(NamedTuple):
    """One look at an asset's ports."""

    observed: datetime
    checked_from: Optional[str]
    #: What each port that answered gave, for ``describe``.
    answers: Mapping[Port, Any]
    #: Whether the look would have seen a port, had it been open.
    covers: Callable[[Port], bool]
    #: Whether nobody had looked at a port before, so that finding it open isn't news.
    first: Callable[[Port], Awaitable[bool]]
    #: So many ports answered that they aren't told apart: those already listed are followed, no other.
    listed_only: bool = False


class _Silent(NamedTuple):
    observed: datetime
    checked_from: Optional[str]
    ids: List[int]


class PortIngestion(Ingestion):
    #: Of what the ports are: addresses or names.
    kind = IP

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        # By asset, so that one stored twice counts once.
        self._expected: Dict[str, int] = {}
        self._silent: Dict[str, _Silent] = {}

    def describe(self, service: AttackSurfaceService, answer: Any, observed: datetime) -> Said:
        """Bring a service up to date with what its port gave."""
        raise NotImplementedError

    def scripts(self, answer: Any) -> Mapping[str, Dict[str, Any]]:
        """The scripts that ran for a port, by id."""
        return {}

    async def store_ports(self, asset: AttackSurfaceAsset, services: Mapping[Port, AttackSurfaceService], look: Look) -> None:
        """Store what answered. ``services``: the asset's, as they were before."""
        self.count(asset.value, services, look)
        findings = await self.changes.findings(asset) if services else {}
        unknown = [] if look.listed_only else [port for port in look.answers if port not in services]
        added = {port: self.changes.new_service(asset, port, look.observed, look.checked_from) for port in unknown}
        if added:
            await self.session.flush()
        for port, answer in look.answers.items():
            service = added.get(port) or services.get(port)
            if service is None:
                continue
            if port not in added and not self.changes.service_seen(asset, service, look.observed, look.checked_from):
                continue
            said = self.describe(service, answer, look.observed)
            baseline = port in added and await look.first(port)
            if port in added:
                about = {"port": service.port, "transport": service.transport, "name": service.name, "product": service.product}
                self.changes.event(asset, "service_found", look.observed, service, baseline, **about)
            elif said.changed:
                self.changes.event(asset, "service_changed", look.observed, service, **said.changed)
            await self.changes.review(
                service,
                findings,
                self.scripts(answer),
                look.observed,
                identified=said.identified,
                baseline=baseline,
            )

    def count(self, value: str, services: Mapping[Port, Any], look: Look) -> None:
        """Note which of an asset's open ports should have answered, and which of them didn't."""
        if look.listed_only:
            return
        covered = {
            port: service
            for port, service in services.items()
            if service.state == OPEN and service.last_seen_at <= look.observed and look.covers(port)
        }
        silent = [service.id for port, service in covered.items() if port not in look.answers]
        self._expected[value] = len(covered)
        self._silent[value] = _Silent(look.observed, look.checked_from, silent)

    async def store_silent(self) -> None:
        """Count the misses. After the last record."""
        silent = {value: missed for value, missed in self._silent.items() if missed.ids}
        ignored = await self.mostly(MOST_PORTS_SILENT, sum(len(missed.ids) for missed in silent.values()), sum(self._expected.values()))
        await self.session.commit()
        if ignored:
            return
        for value, missed in silent.items():
            await self.beat()
            await self.changes.store(self.kind, value, partial(self._missed, missed))

    async def _missed(self, missed: _Silent, asset: Optional[AttackSurfaceAsset]) -> Optional[AttackSurfaceAsset]:
        if asset is None or asset.scope != IN_SCOPE or asset.gone_at is not None:
            return None
        services = await self.changes.services(asset)
        ended = [
            service
            for service in services.values()
            if service.id in missed.ids and self.changes.service_missed(asset, service, missed.observed, missed.checked_from)
        ]
        await self.changes.end_findings_of(ended, missed.observed)
        nothing_left = not any(service.state == OPEN for service in services.values())
        # What a name leads to is there as long as the name does, and a name as long as it resolves.
        if ended and nothing_left and asset.kind == IP and not (asset.network or {}).get("names"):
            await self.changes.gone(asset, missed.observed)
        return asset
