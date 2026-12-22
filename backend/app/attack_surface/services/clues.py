"""The names and addresses a result mentions without anyone having looked them up (#1468): on the
certificates of a port scan or a web probe, and in reverse DNS.

A name in scope is noted on its job (``names_found``), and the next discovery looks it up. Any other that may
be the customer's becomes a candidate: listed, and never sent anything until an admin declares it.

**How something was found is a path**: from the seed, step by step, each step with its clue. A clue
names what it was found on (``via``), whose own path it adds to.
"""

import ipaddress
from datetime import datetime
from typing import Any
from typing import Awaitable
from typing import Callable
from typing import Dict
from typing import List
from typing import Mapping
from typing import Optional
from typing import Tuple

from sqlalchemy import select
from sqlalchemy import update

from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.services.changes import Changes
from app.attack_surface.services.findings import batches
from app.attack_surface.services.history import History
from app.attack_surface.services.scope import CANDIDATE
from app.attack_surface.services.scope import IN_SCOPE
from app.attack_surface.services.scope import IP
from app.attack_surface.services.scope import NAME
from app.attack_surface.services.scope import OUTSIDE_RANGES
from app.attack_surface.services.scope import UNDECLARED_DOMAIN
from app.attack_surface.services.scope import Scope
from app.attack_surface.utils.addresses import is_public
from app.attack_surface.utils.certificates import Certificate
from app.attack_surface.utils.names import checked_seed_domain
from app.attack_surface.utils.names import normalize
from app.attack_surface.utils.platforms import platform_of
from app.customer_knowledge.services.domains import DomainProblem

#: A certificate with more names outside the scope than this is shared: a hosting provider's, say.
MAX_FOREIGN = 20
#: What one job may add of each. A list this long is hardly about the customer.
MAX_NAMES_FOUND = 1000
MAX_CANDIDATES = 1000
MAX_STEPS = 10

Clue = Dict[str, Any]
#: What a path keeps of a clue.
_STEP = ("step", "source", "clue", "sha256")


def _may_be_theirs(name: str) -> bool:
    """Whether a name outside the scope is worth listing: one an admin could declare, and not on a vendor's
    platform."""
    try:
        return checked_seed_domain(name) == name and platform_of([name]) is None
    except DomainProblem:
        return False


class Clues:
    def __init__(self, changes: Changes, history: History, scope: Scope) -> None:
        self.session = changes.session
        self.job: AttackSurfaceScan = changes.job
        self.changes = changes
        self.history = history
        self.scope = scope
        self._names: Dict[str, Clue] = {}
        self._candidates: Dict[Tuple[str, str], Clue] = {}
        self._paths: Dict[str, Dict[str, Any]] = {}

    # --- what a result says ---------------------------------------------------------------------------

    def certificate(self, certificate: Certificate, on: str, port: int) -> None:
        """The names and addresses on a certificate that ``on`` showed."""
        where = f"[{on}]:{port}" if ":" in on else f"{on}:{port}"
        clue = {"via": on, "step": "certificate", "clue": f"named in the certificate on {where}", "sha256": certificate.sha256}
        said = (normalize(text.removeprefix("*.")) for text in (certificate.tls.get("subject") or "", *certificate.names))
        names = [name for name in dict.fromkeys(said) if name and self.scope.allows_name(name)]
        for name in names:
            if self.scope.name(name).scope == IN_SCOPE:
                self._names.setdefault(name, clue)
        foreign = [name for name in names if self.scope.name(name).scope != IN_SCOPE]
        if len(foreign) > MAX_FOREIGN:
            return
        for name in filter(_may_be_theirs, foreign):
            self._candidates.setdefault((NAME, name), clue)
        for text in certificate.addresses:
            try:
                address = ipaddress.ip_address(text)
            except ValueError:
                continue
            outside = address not in self.scope.ranges and self.scope.allows_address(address)
            if outside and is_public(ipaddress.ip_network(address)):
                self._candidates.setdefault((IP, str(address)), clue)

    def reverse(self, address: str, names: List[str]) -> None:
        """What reverse DNS calls an address. Names outside the scope are a provider's as a rule."""
        for name in self.scope.leading(names):
            self._names.setdefault(name, {"via": address, "step": "reverse_dns", "clue": f"reverse DNS names it for {address}"})

    # --- paths ----------------------------------------------------------------------------------------

    async def path(self, clue: Mapping[str, Any]) -> Dict[str, Any]:
        """The way from the seed to what this clue names."""
        via = clue["via"]
        if via not in self._paths:
            query = select(AttackSurfaceAsset.discovery).where(
                AttackSurfaceAsset.customer_code == self.job.customer_code,
                AttackSurfaceAsset.kind.in_((IP, NAME)),
                AttackSurfaceAsset.value == via,
            )
            known = (await self.session.execute(query)).scalars().first()
            self._paths[via] = known or {"seed": self._seed_of(via), "steps": []}
        way = self._paths[via]
        return {"seed": way["seed"], "steps": [*way["steps"], {key: clue[key] for key in _STEP if key in clue}][-MAX_STEPS:]}

    def _seed_of(self, value: str) -> Optional[Dict[str, str]]:
        try:
            return self.scope.seed_of_address(ipaddress.ip_address(value))
        except ValueError:
            return self.scope.seed_of_name(value)

    # --- what becomes of them -------------------------------------------------------------------------

    def names_found(self) -> List[Clue]:
        """The names in scope that aren't assets yet, for the next discovery."""
        known = self.changes.known[NAME]
        return [{"name": name, **clue} for name, clue in self._names.items() if name not in known or known[name].gone]

    async def store_candidates(self, beat: Callable[[], Awaitable[None]], observed: datetime) -> int:
        """Add the new candidates, and note that the known ones were seen again. How many were left out."""
        known = {key: self.changes.known[key[0]].get(key[1]) for key in self._candidates}
        again = [asset.id for asset in known.values() if asset is not None and asset.scope == CANDIDATE]
        for batch in batches(again):
            seen = update(AttackSurfaceAsset).where(
                AttackSurfaceAsset.id.in_(batch),
                AttackSurfaceAsset.scope == CANDIDATE,
                AttackSurfaceAsset.last_seen_at < observed,
            )
            await self.changes.commit(lambda seen=seen: self.session.execute(seen.values(last_seen_at=observed, misses=0, gone_at=None)))
        new = [key for key, asset in known.items() if asset is None]
        for kind, value in new[:MAX_CANDIDATES]:
            await beat()

            async def add(asset: Optional[AttackSurfaceAsset], kind: str = kind, value: str = value) -> Optional[AttackSurfaceAsset]:
                if asset is not None:
                    return None  # another job was faster
                verdict = UNDECLARED_DOMAIN if kind == NAME else OUTSIDE_RANGES
                way = await self.path(self._candidates[(kind, value)])
                return await self.changes.add(kind, value, verdict, way, observed, not await self.history.ran_before())

            await self.changes.store(kind, value, add)
        return max(len(new) - MAX_CANDIDATES, 0)
