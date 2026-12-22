"""What a customer's earlier jobs looked at (#1468), to tell news from a first look: what the first job that
looks somewhere finds there isn't news, however much of it there is.

Only other runs' jobs that had a result count, and no re-check, which looks at a single asset. Each
question is asked once per job and only when something new turns up, which on most nights is never.
"""

import ipaddress
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Set

from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.models.attack_surface import AttackSurfaceSeed
from app.attack_surface.services.planning import FOUND_DAYS
from app.attack_surface.services.planning import finished_groups
from app.attack_surface.utils import runs
from app.attack_surface.utils.addresses import Address
from app.attack_surface.utils.addresses import AddressSet

#: A scan's profile -> those whose scans would have seen what it sees.
_SEES_AS_MUCH = {
    runs.SAMPLE: (runs.SAMPLE, runs.DAILY, runs.WEEKLY),
    runs.DAILY: (runs.SAMPLE, runs.DAILY, runs.WEEKLY),
    runs.WEEKLY: (runs.WEEKLY,),
    runs.UDP: (runs.UDP,),
}
#: Earlier scans read to find one that got to an address. Past that many, one of them did.
_SCANS_READ = 60
#: Jobs closer together than this belong to the same night.
_A_NIGHT = timedelta(hours=12)


class History:
    def __init__(self, session: AsyncSession, job: AttackSurfaceScan) -> None:
        self.session = session
        self.job = job
        self._known: Dict[Any, Any] = {}

    def _earlier(self, *columns: Any, kind: str, profiles: Optional[Any] = None) -> Any:
        """Other runs' jobs of a kind, the last first."""
        query = select(*columns).where(
            AttackSurfaceScan.customer_code == self.job.customer_code,
            AttackSurfaceScan.kind == kind,
            AttackSurfaceScan.run_id != self.job.run_id,
            AttackSurfaceScan.trigger_type != runs.RECHECK,
            AttackSurfaceScan.status.in_(runs.WITH_RESULT),
        )
        if profiles:
            query = query.where(AttackSurfaceScan.profile.in_(profiles))
        return query.order_by(AttackSurfaceScan.id.desc())

    async def _declared_at(self, seed: Dict[str, str]) -> datetime:
        query = select(AttackSurfaceSeed.created_at).where(
            AttackSurfaceSeed.customer_code == self.job.customer_code,
            AttackSurfaceSeed.kind == seed["kind"],
            AttackSurfaceSeed.value == seed["value"],
        )
        return (await self.session.execute(query)).scalar_one_or_none() or datetime.min

    async def looked_up(self, seed: Dict[str, str]) -> bool:
        """Whether names were looked up since this seed was declared, and for a domain, searched for. The
        sample's own search doesn't count: a public source that failed that night often answers the next."""
        key = ("looked_up", seed["kind"], seed["value"])
        if key not in self._known:
            query = self._earlier(AttackSurfaceScan.id, kind=runs.KINDS[runs.DISCOVER]).where(
                AttackSurfaceScan.profile != runs.SAMPLE,
                AttackSurfaceScan.queued_at >= await self._declared_at(seed),
            )
            if seed["kind"] == "domain":
                query = query.where(func.json_extract(AttackSurfaceScan.request, "$.domains").is_not(None))
            self._known[key] = (await self.session.execute(query.limit(1))).first() is not None
        return self._known[key]

    async def reached(self, address: Address, seed: Dict[str, str]) -> bool:
        """Whether an earlier scan got to this address since its range was declared."""
        if "scans" not in self._known:
            query = self._earlier(
                AttackSurfaceScan.id,
                AttackSurfaceScan.queued_at,
                kind=runs.KINDS[runs.SCAN],
                profiles=_SEES_AS_MUCH[self.job.profile],
            )
            self._known["scans"] = (await self.session.execute(query.limit(_SCANS_READ))).all()
        key = ("declared_at", seed["value"])
        if key not in self._known:
            self._known[key] = await self._declared_at(seed)
        scans = self._known["scans"]
        for scan in scans:
            if scan.queued_at < self._known[key]:
                return False
            looked_at = await self._looked_at(scan.id)
            if looked_at is None or address in looked_at:
                return True
        return len(scans) == _SCANS_READ

    async def _looked_at(self, scan_id: int) -> Optional[AddressSet]:
        """The addresses a scan got to, or None when that isn't known any more."""
        key = ("scan", scan_id)
        if key not in self._known:
            query = select(AttackSurfaceScan.request, AttackSurfaceScan.summary).where(AttackSurfaceScan.id == scan_id)
            request, summary = (await self.session.execute(query)).one()
            looked_at = finished_groups(summary)
            if looked_at is None and isinstance(request.get("targets"), list) and not request.get("exclude"):
                looked_at = AddressSet(map(ipaddress.ip_network, request["targets"]))
            self._known[key] = looked_at
        return self._known[key]

    async def new_extra_ports(self) -> Set[int]:
        """The extra ports the daily scan before this one wasn't asked about yet."""
        if "extra_ports" not in self._known:
            asked = self.job.request.get("extra_ports") or []
            query = self._earlier(AttackSurfaceScan.request["extra_ports"], kind=runs.KINDS[runs.SCAN], profiles=(runs.SAMPLE, runs.DAILY))
            last = (await self.session.execute(query.limit(1))).first()
            before = (last[0] or []) if last else asked
            # A long list is only a number once its job has ended.
            self._known["extra_ports"] = set(asked) - set(before) if isinstance(before, list) else set()
        return self._known["extra_ports"]

    async def ran_before(self) -> bool:
        """Whether a job like this one had a result before: of the same profile for a scan, of any but the
        sample for the others."""
        if "ran_before" not in self._known:
            scan = self.job.kind == runs.KINDS[runs.SCAN]
            query = self._earlier(AttackSurfaceScan.id, kind=self.job.kind, profiles=(self.job.profile,) if scan else None)
            if not scan:
                query = query.where(AttackSurfaceScan.profile != runs.SAMPLE)
            self._known["ran_before"] = (await self.session.execute(query.limit(1))).first() is not None
        return self._known["ran_before"]

    async def nights(self, code: str) -> int:
        """For how many nights in a row jobs like this one have noted ``code``, with this one. A weekend's runs
        are one night."""
        stage = self.job.request["plan"]["stage"]
        query = self._earlier(
            AttackSurfaceScan.request[("plan", "stage")].label("stage"),
            AttackSurfaceScan.summary["warnings"].label("warnings"),
            AttackSurfaceScan.queued_at,
            kind=self.job.kind,
            profiles=(self.job.profile,),
        )
        # A run has at most two jobs of a kind.
        for job in (await self.session.execute(query.limit(4))).all():
            if job.stage == stage:
                before = next((warning["count"] for warning in job.warnings or [] if warning["code"] == code), 0)
                return max(before, 1) if self.job.queued_at - job.queued_at < _A_NIGHT else before + 1
        return 1

    async def found_lately(self) -> Dict[str, Dict[str, Any]]:
        """The names jobs came across, this run's too, and how: the entries of ``names_found``."""
        if "names" not in self._known:
            query = select(AttackSurfaceScan.summary["names_found"]).where(
                AttackSurfaceScan.customer_code == self.job.customer_code,
                AttackSurfaceScan.status.in_(runs.WITH_RESULT),
                AttackSurfaceScan.queued_at >= self.job.queued_at - timedelta(days=FOUND_DAYS),
            )
            found: Dict[str, Dict[str, Any]] = {}
            lists: List[Any] = list((await self.session.execute(query.order_by(AttackSurfaceScan.id))).scalars())
            for entry in (entry for entries in lists for entry in entries or []):
                found.setdefault(entry["name"], entry)
            self._known["names"] = found
        return self._known["names"]
