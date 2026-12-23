"""The change rules (#1468): what a job's result does to the stored assets, services and findings, and what
the journal says of it. ``ingest.py`` reads the result and decides what was seen and what was missed.

**One transaction per asset**, with everything that belongs to it, under a lock on its row: a person's
change waits a moment, and is never overwritten. Each begins by locking the job's own row, shared: every
event names it, and a customer's deletion begins there too (``offboarding.py``). The other way round, the
two would wait for each other.

**Storing a result twice changes nothing.** A backend can stop in the middle, and the job is then stored
from the start again. What was seen is seen again, and what was missed counts once per job
(``last_scan_id``, on assets and services).

**Older results never undo newer ones.** A weekly scan takes hours, and a nightly one can begin and end
meanwhile. So what a job saw counts as of when it began with those addresses, by the runner's clock, and not
as of when it is stored: what a later job saw stays. (Not what it missed. A port that closed while a weekly
scan ran can take one look more to be gone.)

**Gone after two misses, and 36 hours.** A weekend's runs look again within hours, and an outage of one night
isn't news. Only when someone has it checked do two looks do. A port goes with its findings, and an asset with
its ports when nothing is left of it. One that comes back is the same row, with the date it was first seen.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Awaitable
from typing import Callable
from typing import Dict
from typing import List
from typing import Mapping
from typing import Optional
from typing import Tuple
from typing import Union

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.services.common import naive_now
from app.attack_surface.services.findings import Seen
from app.attack_surface.services.findings import add_events
from app.attack_surface.services.findings import resolve_findings
from app.attack_surface.services.findings import review_service
from app.attack_surface.services.scope import IP
from app.attack_surface.services.scope import NAME
from app.attack_surface.services.scope import Verdict
from app.attack_surface.utils import runs
from app.db.lock_wait import is_lock_conflict

GONE_AFTER = 2
#: Since it was last seen.
UNSEEN = timedelta(hours=36)
OPEN = "open"
GONE = "gone"

#: How often a transaction that another one got in the way of is tried.
_TRIES = 3

#: A port of an asset: ``tcp`` or ``udp``, and its number.
Port = Tuple[str, int]
Findings = Dict[int, Dict[str, AttackSurfaceFinding]]


@dataclass
class Known:
    """What is known of an asset without reading its row."""

    id: int
    scope: str
    gone: bool
    #: The last job that stored it.
    stored_by: Optional[int]
    result: Optional[str]
    network: Dict[str, Any]


class Abandoned(Exception):
    """The job isn't this ingest's to store any more: it was ended or taken over, or its customer deleted."""


def said_at(moment: datetime) -> str:
    """A time inside a JSON column."""
    return f"{moment.isoformat()}Z"


class Changes:
    def __init__(self, session: AsyncSession, job: AttackSurfaceScan) -> None:
        self.session = session
        self.job = job
        #: The customer's assets by kind and value.
        self.known: Dict[str, Dict[str, Known]] = {IP: {}, NAME: {}}
        self._events: List[Dict[str, Any]] = []

    # --- transactions ---------------------------------------------------------------------------------

    async def load(self, *where: Any) -> None:
        """Read what is known of the customer's assets."""
        columns = (
            AttackSurfaceAsset.id,
            AttackSurfaceAsset.kind,
            AttackSurfaceAsset.value,
            AttackSurfaceAsset.scope,
            AttackSurfaceAsset.gone_at,
            AttackSurfaceAsset.last_scan_id,
            AttackSurfaceAsset.last_check_result,
            AttackSurfaceAsset.network,
        )
        query = select(*columns).where(AttackSurfaceAsset.customer_code == self.job.customer_code, *where)
        for row in (await self.session.execute(query)).all():
            self._note(row)

    def _note(self, asset: Any) -> None:
        known = Known(asset.id, asset.scope, asset.gone_at is not None, asset.last_scan_id, asset.last_check_result, asset.network or {})
        self.known[asset.kind][asset.value] = known

    async def _still_ours(self) -> None:
        own = select(AttackSurfaceScan.status).where(AttackSurfaceScan.id == self.job.id)
        if (await self.session.execute(own.with_for_update(read=True))).scalar_one_or_none() != runs.INGESTING:
            raise Abandoned

    async def commit(self, work: Callable[[], Awaitable[Any]], again: Optional[Callable[[], Awaitable[Any]]] = None) -> Any:
        """``work`` as one transaction, tried again when another one got in its way, after ``again``."""
        for left in reversed(range(_TRIES)):
            self._events.clear()
            try:
                await self._still_ours()
                answer = await work()
                await self._write_events()
                await self.session.commit()
                return answer
            except DBAPIError as e:
                await self.session.rollback()
                if not left or not (isinstance(e, IntegrityError) or is_lock_conflict(e)):
                    raise
            finally:
                self.session.expunge_all()
            if again is not None:
                await again()
                await self.session.commit()

    async def store(self, kind: str, value: str, change: Callable[[Optional[AttackSurfaceAsset]], Awaitable[Any]]) -> None:
        """Run ``change`` on an asset, or on None while there isn't one, and commit. It answers the asset, a
        new one too, or None to leave it as it is."""

        async def work() -> Optional[AttackSurfaceAsset]:
            known = self.known[kind].get(value)
            row = select(AttackSurfaceAsset).where(AttackSurfaceAsset.id == known.id).with_for_update() if known else None
            asset = await change((await self.session.execute(row)).scalar_one_or_none() if known else None)
            if asset is not None:
                asset.last_scan_id = self.job.id
            return asset

        # Another job may have added it. Read in a transaction of its own: what is read after the lock would
        # otherwise be as old as this.
        its = (AttackSurfaceAsset.kind == kind, AttackSurfaceAsset.value == value)
        asset = await self.commit(work, again=lambda: self.load(*its))
        if asset is not None:
            self._note(asset)

    # --- the journal ----------------------------------------------------------------------------------

    def event(
        self,
        asset: AttackSurfaceAsset,
        kind: str,
        observed: datetime,
        service: Optional[AttackSurfaceService] = None,
        baseline: bool = False,
        **detail: Any,
    ) -> None:
        said = {name: value for name, value in detail.items() if value is not None}
        self._events.append(
            {
                "customer_code": self.job.customer_code,
                "asset_id": asset.id,
                "service_id": service.id if service is not None else None,
                "scan_id": self.job.id,
                "kind": kind,
                "baseline": baseline,
                "detail": said or None,
                "actor_username": None,
                "observed_at": observed,
                "recorded_at": naive_now(),
            },
        )

    async def _write_events(self) -> None:
        await add_events(self.session, self._events)
        self._events.clear()

    async def found_as_baseline(self, asset: AttackSurfaceAsset) -> bool:
        """Whether the asset itself was a first look's find. One too old to tell was."""
        found = select(AttackSurfaceEvent.baseline).where(
            AttackSurfaceEvent.asset_id == asset.id,
            AttackSurfaceEvent.kind == "asset_found",
        )
        first = (await self.session.execute(found.order_by(AttackSurfaceEvent.id).limit(1))).scalar_one_or_none()
        return True if first is None else first

    # --- assets ---------------------------------------------------------------------------------------

    async def add(
        self,
        kind: str,
        value: str,
        verdict: Verdict,
        discovery: Dict[str, Any],
        observed: datetime,
        baseline: bool,
        **columns: Any,
    ) -> AttackSurfaceAsset:
        asset = AttackSurfaceAsset(
            customer_code=self.job.customer_code,
            kind=kind,
            value=value,
            scope=verdict.scope,
            scope_reason=verdict.reason,
            confidence=verdict.confidence,
            discovery=discovery,
            first_seen_at=observed,
            last_seen_at=observed,
            last_scan_id=self.job.id,
            **columns,
        )
        self.session.add(asset)
        await self.session.flush()
        self.event(asset, "asset_found", observed, baseline=baseline, scope=verdict.scope, reason=verdict.reason)
        return asset

    def seen(self, asset: AttackSurfaceAsset, observed: datetime) -> bool:
        """The asset is there. False when it has gone since."""
        if asset.gone_at is not None:
            if observed <= asset.gone_at:
                return False
            self.event(asset, "asset_found", observed, returned=True, gone_at=said_at(asset.gone_at))
            asset.gone_at = None
        asset.last_seen_at = max(asset.last_seen_at, observed)
        asset.misses = 0
        return True

    async def missed(self, asset: AttackSurfaceAsset, observed: datetime) -> None:
        """Nothing shows any more that the asset is there."""
        if asset.last_scan_id == self.job.id:
            return
        asset.misses += 1
        if self._has_gone(asset, observed):
            await self.gone(asset, observed)

    def _has_gone(self, missed: Union[AttackSurfaceAsset, AttackSurfaceService], observed: datetime) -> bool:
        long_ago = observed - missed.last_seen_at >= UNSEEN or self.job.trigger_type == runs.RECHECK
        return missed.misses >= GONE_AFTER and long_ago

    async def gone(self, asset: AttackSurfaceAsset, observed: datetime) -> None:
        left = [service for service in (await self.services(asset)).values() if service.state == OPEN]
        for service in left:
            service.state, service.gone_at = GONE, observed
        asset.gone_at = observed
        self.event(asset, "asset_gone", observed, services=len(left))
        await self._resolve(observed, AttackSurfaceFinding.asset_id == asset.id)

    # --- ports ----------------------------------------------------------------------------------------

    async def services(self, asset: AttackSurfaceAsset) -> Dict[Port, AttackSurfaceService]:
        query = select(AttackSurfaceService).where(AttackSurfaceService.asset_id == asset.id)
        # The scripts' output is long, and replaced without being read. Nothing is flushed for a read of
        # rows that didn't change: the asset would be written twice.
        with self.session.no_autoflush:
            rows = (await self.session.execute(query.options(defer(AttackSurfaceService.scripts)))).scalars()
        return {(row.transport, row.port): row for row in rows}

    async def findings(self, asset: AttackSurfaceAsset) -> Findings:
        """The findings of an asset's ports, by port and rule."""
        query = select(AttackSurfaceFinding).where(AttackSurfaceFinding.asset_id == asset.id)
        found: Findings = defaultdict(dict)
        with self.session.no_autoflush:
            for finding in (await self.session.execute(query)).scalars():
                found[finding.service_id][finding.rule] = finding
        return found

    def new_service(self, asset: AttackSurfaceAsset, port: Port, observed: datetime, checked_from: Optional[str]) -> AttackSurfaceService:
        """A port seen for the first time. Flush before anything names its id."""
        service = AttackSurfaceService(
            asset_id=asset.id,
            customer_code=asset.customer_code,
            transport=port[0],
            port=port[1],
            state=OPEN,
            first_seen_at=observed,
            last_seen_at=observed,
            checked_from=checked_from,
            last_scan_id=self.job.id,
        )
        self.session.add(service)
        return service

    def service_seen(
        self,
        asset: AttackSurfaceAsset,
        service: AttackSurfaceService,
        observed: datetime,
        checked_from: Optional[str],
    ) -> bool:
        """The port answers. False when something newer is stored."""
        if service.state == GONE:
            if observed <= service.gone_at:
                return False
            back = {"port": service.port, "transport": service.transport, "returned": True, "gone_at": said_at(service.gone_at)}
            self.event(asset, "service_found", observed, service, **back)
            service.state, service.gone_at = OPEN, None
        elif observed < service.last_seen_at:
            return False
        service.last_seen_at, service.misses, service.checked_from, service.last_scan_id = observed, 0, checked_from, self.job.id
        return True

    def service_missed(
        self,
        asset: AttackSurfaceAsset,
        service: AttackSurfaceService,
        observed: datetime,
        checked_from: Optional[str],
    ) -> bool:
        """The port didn't answer a look that would have seen it. Whether it is gone now. It counts only when
        the look before came from the same address: another one may be let in where this one isn't."""
        if service.state != OPEN or service.last_scan_id == self.job.id or observed <= service.last_seen_at:
            return False
        if service.checked_from == checked_from:
            service.misses += 1
        service.checked_from, service.last_scan_id = checked_from, self.job.id
        if not self._has_gone(service, observed):
            return False
        service.state, service.gone_at = GONE, observed
        about = {"port": service.port, "transport": service.transport, "last_seen_at": said_at(service.last_seen_at)}
        self.event(asset, "service_gone", observed, service, **about)
        return True

    async def end_findings_of(self, services: List[AttackSurfaceService], observed: datetime) -> None:
        """These ports are gone, so nothing is wrong with them any more."""
        if services:
            await self._resolve(observed, AttackSurfaceFinding.service_id.in_([service.id for service in services]))

    async def _resolve(self, observed: datetime, *where: Any) -> None:
        # First what happened, then what it ended.
        await self._write_events()
        await resolve_findings(self.session, naive_now(), *where, observed=observed, scan_id=self.job.id)

    async def review(
        self,
        service: AttackSurfaceService,
        findings: Findings,
        scripts: Mapping[str, Dict[str, Any]],
        observed: datetime,
        *,
        identified: bool,
        baseline: bool,
    ) -> None:
        """What the exposure rules say about an open port."""
        stored = findings.get(service.id, {})
        seen = Seen(observed, naive_now())
        await review_service(self.session, service, stored, scripts, seen, scan_id=self.job.id, identified=identified, baseline=baseline)
