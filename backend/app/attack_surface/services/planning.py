"""What each job of a run asks the runner for (#1468), worked out when the job is handed over: from the
scope as it is then, the time that is left and the rate the runner allows.

**DNS is asked first, every time.** An address outside the declared ranges is scanned only while a name in
scope leads to it, and names move: so it is scanned only when this run's own discovery found one that
does. A run whose discovery failed scans the declared ranges and nothing else.

**What a port scan takes** (``utils/targets.py``): the addresses names lead to, then the hosts known in the
declared ranges, the longest unchecked first, then the ranges' silent addresses, as many as the time that
is left allows. The weekly run looks at all 65,535 ports, which takes one host about twenty minutes at the
default rate, so it goes in jobs of a few hours: the hosts that waited longest, then a quarter of the
silent addresses each week. Addresses of a CDN, a WAF or a vendor's platform are never scanned, in a
declared range either.

**A web probe asks by name**, and connects only to the public addresses this run found for it.
"""

import ipaddress
import math
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Set
from typing import Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.models.attack_surface import AttackSurfaceSettings
from app.attack_surface.services.scope import IN_SCOPE
from app.attack_surface.services.scope import IP
from app.attack_surface.services.scope import NAME
from app.attack_surface.services.scope import NEVER_SCANNED_EDGES
from app.attack_surface.services.scope import load_scope
from app.attack_surface.utils import jobs
from app.attack_surface.utils import runs
from app.attack_surface.utils import targets
from app.attack_surface.utils.addresses import Address
from app.attack_surface.utils.addresses import AddressSet
from app.attack_surface.utils.addresses import Span
from app.attack_surface.utils.addresses import is_public
from app.attack_surface.utils.addresses import merged
from app.attack_surface.utils.addresses import networks_of
from app.attack_surface.utils.addresses import spans_of
from app.attack_surface.utils.addresses import without

SAMPLE_HOSTS = 32
SAMPLE_NAMES = 32
SAMPLE_RATE = 50

#: Packets a silent address takes: every port is asked twice. UDP's is an estimate, since its few ports
#: are asked by scripts and version probes too.
TCP_PORTS = 1032
ALL_PORTS = 65535
UDP_PACKETS = 2000
#: How much of the rate a scan makes use of, with hosts that time out and passes that wait for the last one.
EFFICIENCY = 0.7

#: A job is started only while at least this much time is left.
MIN_SECONDS = 600
#: The longest a discovery or a web probe may take.
LOOKUP_SECONDS = 7200
#: What a weekly scan is given to do. A scan that is stopped keeps only the groups of hosts it finished,
#: so one of a whole weekend could lose a lot.
WEEKLY_SECONDS = 6 * 3600
#: The weeks it takes to look at every silent address of the declared ranges on all ports.
SWEEP_WEEKS = 4
#: How long a name that a certificate or reverse DNS gave is asked for, when it never resolved.
FOUND_DAYS = 8

_ASSET = (
    AttackSurfaceAsset.id,
    AttackSurfaceAsset.kind,
    AttackSurfaceAsset.value,
    AttackSurfaceAsset.scope,
    AttackSurfaceAsset.edge,
    AttackSurfaceAsset.network,
    AttackSurfaceAsset.last_checked_at,
    AttackSurfaceAsset.all_ports_checked_at,
)
_JOB = (
    AttackSurfaceScan.kind,
    AttackSurfaceScan.status,
    AttackSurfaceScan.request,
    AttackSurfaceScan.summary,
    AttackSurfaceScan.queued_at,
    AttackSurfaceScan.started_at,
)


class OutOfTime(Exception):
    """Too little of the window is left to start a job."""


class Planned(NamedTuple):
    #: What the runner is sent.
    body: Dict[str, Any]
    #: What CoPilot keeps beside it, for the jobs after this one.
    notes: Dict[str, Any]


async def no_longer_allowed(session: AsyncSession, job: AttackSurfaceScan, now: datetime) -> bool:
    """Whether a job under way was sent something that may not be sent anything any more: a seed was
    removed since, or something was excluded or dismissed."""
    scope, sent = await load_scope(session, job.customer_code, now), job.request
    if job.kind != runs.KINDS[runs.SCAN]:
        probed = sent.get("targets", [])
        names = [*sent.get("domains", []), *sent.get("names", []), *(target["name"] for target in probed)]
        addresses = [ipaddress.ip_address(address) for target in probed for address in target["addresses"]]
        return len(scope.leading(names)) < len(names) or not all(map(scope.allows_address, addresses))
    targets_sent, left_out = ([ipaddress.ip_network(text) for text in sent.get(key, [])] for key in ("targets", "exclude"))
    outside: List[str] = []
    for version in (4, 6):
        going = without(spans_of(targets_sent, version), spans_of(left_out, version))
        if targets.within(going, scope.excluded.spans[version]):
            return True
        outside += networks_of(without(going, scope.ranges.spans[version]), version)
    networks = [ipaddress.ip_network(text) for text in outside]
    if not networks:
        return False
    if sum(network.num_addresses for network in networks) > jobs.MAX_SCAN_TARGETS:
        return True  # a range that was declared: names never lead to as many
    # Outside the declared ranges, a name in scope has to lead to each of them.
    values = [str(address) for network in networks for address in network]
    query = select(AttackSurfaceAsset.network).where(
        AttackSurfaceAsset.customer_code == job.customer_code,
        AttackSurfaceAsset.kind == IP,
        AttackSurfaceAsset.scope == IN_SCOPE,
        AttackSurfaceAsset.value.in_(values),
    )
    led_to = [(network or {}).get("names") or [] for network in (await session.execute(query)).scalars()]
    return sum(bool(scope.leading(names)) for names in led_to) < len(values)


def names_found(summaries: Iterable[Optional[Dict[str, Any]]]) -> List[str]:
    """The names jobs came across and didn't look up."""
    return list(dict.fromkeys(entry["name"] for summary in summaries for entry in (summary or {}).get("names_found") or []))


def finished_groups(summary: Optional[Dict[str, Any]]) -> Optional[AddressSet]:
    """The addresses a scan got to the end of, or None when its runner didn't say."""
    groups = (summary or {}).get("groups")
    if groups is None:
        return None
    return AddressSet(ipaddress.ip_network(text) for group in groups if group["finished_at"] for text in group["targets"])


def _in_turns(items: List[Any], size: int, day: int) -> List[Any]:
    """``size`` of the items, others every day."""
    if len(items) <= size:
        return items
    start = day * size % len(items)
    return (items[start:] + items[:start])[:size]


def _waited(checked_at: Optional[datetime]) -> datetime:
    """For an order by who has waited longest, those never checked first."""
    return checked_at or datetime.min


class Planner:
    """Works out one job. ``rate`` is what one job of the runner's may send a second, ``deadline`` when the
    run has to be over."""

    def __init__(
        self,
        session: AsyncSession,
        settings: AttackSurfaceSettings,
        job: AttackSurfaceScan,
        now: datetime,
        *,
        rate: int,
        deadline: datetime,
    ) -> None:
        self.session = session
        self.settings = settings
        self.job = job
        self.now = now
        self.rate = min(rate, settings.max_rate or rate)
        self.seconds = int((deadline - now).total_seconds())
        self.day = now.toordinal()

    async def plan(self) -> Optional[Planned]:
        """The job, or None when there is nothing for it to do. Raises ``OutOfTime``."""
        if self.seconds < MIN_SECONDS:
            raise OutOfTime
        self.scope = await load_scope(self.session, self.job.customer_code, self.now)
        self.run = await self._jobs(AttackSurfaceScan.run_id == self.job.run_id, AttackSurfaceScan.id != self.job.id)
        stages = {runs.DISCOVER: self._discover, runs.SCAN: self._scan, runs.NAMES: self._found_names, runs.PROBE: self._probe}
        return await stages[self.job.request["plan"]["stage"]]()

    # --- what is known --------------------------------------------------------------------------------

    async def _jobs(self, *where: Any) -> List[Any]:
        query = select(*_JOB).where(AttackSurfaceScan.customer_code == self.job.customer_code, *where)
        return list((await self.session.execute(query.order_by(AttackSurfaceScan.id))).all())

    async def _known(self, kind: str) -> List[Any]:
        """The customer's assets of a kind that are in scope and still there."""
        query = select(*_ASSET).where(
            AttackSurfaceAsset.customer_code == self.job.customer_code,
            AttackSurfaceAsset.kind == kind,
            AttackSurfaceAsset.scope == IN_SCOPE,
            AttackSurfaceAsset.gone_at.is_(None),
        )
        return list((await self.session.execute(query.order_by(AttackSurfaceAsset.id))).all())

    async def _rechecked(self) -> Optional[Any]:
        """The asset someone asked to check again. It may be one that is gone."""
        query = select(*_ASSET).where(AttackSurfaceAsset.id == self.job.recheck_asset_id, AttackSurfaceAsset.scope == IN_SCOPE)
        return (await self.session.execute(query)).one_or_none()

    def _may_ask(self, names: Iterable[str]) -> List[str]:
        return self.scope.leading(dict.fromkeys(names))

    async def _resolved_now(self, *stages: str) -> Dict[str, List[str]]:
        """The names in scope that this run's discoveries looked up, with the addresses each led to."""
        started = [
            job.started_at
            for job in self.run
            if job.status in runs.WITH_RESULT and job.started_at and job.request["plan"]["stage"] in (stages or (runs.DISCOVER, runs.NAMES))
        ]
        if not started:
            return {}
        query = select(AttackSurfaceAsset.value, AttackSurfaceAsset.network).where(
            AttackSurfaceAsset.customer_code == self.job.customer_code,
            AttackSurfaceAsset.kind == NAME,
            AttackSurfaceAsset.last_check_result == "resolved",
            AttackSurfaceAsset.last_checked_at >= min(started),
        )
        found = {row.value: [*row.network["a"], *row.network["aaaa"]] for row in (await self.session.execute(query)).all()}
        return {name: found[name] for name in self._may_ask(found)}

    async def _found_lately(self) -> List[str]:
        """The names other runs came across."""
        since = self.now - timedelta(days=FOUND_DAYS)
        others = await self._jobs(AttackSurfaceScan.queued_at >= since, AttackSurfaceScan.run_id != self.job.run_id)
        return names_found(job.summary for job in others)

    # --- names ----------------------------------------------------------------------------------------

    def _lookup(self, **asked: Any) -> Planned:
        return Planned(jobs.discover_job(**asked, timeout_seconds=min(self.seconds, LOOKUP_SECONDS)), {})

    async def _discover(self) -> Optional[Planned]:
        if self.job.recheck_asset_id:
            names = await self._names_of_asset()
            return self._lookup(names=names) if names else None
        known = sorted(await self._known(NAME), key=lambda row: _waited(row.last_checked_at))
        names = [*self.scope.domains, *self.scope.hosts, *(row.value for row in known)]
        asked: Dict[str, Any] = {}
        # A customer without daily runs has its domains searched by the others.
        if self.job.profile in (runs.SAMPLE, runs.DAILY) or not self.settings.daily_enabled:
            names += await self._found_lately()
            asked["domains"] = _in_turns(self._may_ask(self.scope.domains), jobs.MAX_DOMAINS, self.day)
            asked["reverse"] = await self._reverse()
        asked["names"] = self._may_ask(names)[: jobs.MAX_NAMES]
        return self._lookup(**asked) if any(asked.values()) else None

    async def _names_of_asset(self) -> List[str]:
        """For a re-check: the name itself, or the names an address outside the declared ranges depends on."""
        asset = await self._rechecked()
        if asset is None:
            return []
        if asset.kind == NAME:
            return self._may_ask([asset.value])
        if asset.edge in NEVER_SCANNED_EDGES or ipaddress.ip_address(asset.value) in self.scope.ranges:
            return []
        return self._may_ask((asset.network or {}).get("names") or [])

    async def _reverse(self) -> List[str]:
        """The addresses to ask reverse DNS about: the known hosts, and the declared ranges in turns."""
        known = [ipaddress.ip_address(row.value) for row in await self._known(IP)]
        holes, silent = self._silent(known, ())
        total = targets.size(silent)
        found = targets.choose(
            [address for address in known if self.scope.allows_address(address)],
            silent,
            holes,
            room=jobs.MAX_REVERSE_ADDRESSES,
            start=targets.nth(silent, self.day * jobs.MAX_REVERSE_ADDRESSES % total) if total else 0,
        )
        if found is None:
            return []
        chosen = [ipaddress.ip_network(text) for text in found.targets]
        kept = without(spans_of(chosen, 4), spans_of(map(ipaddress.ip_network, found.exclude), 4))
        return networks_of(kept, 4) + [str(network) for network in chosen if network.version == 6]

    async def _found_names(self) -> Optional[Planned]:
        """The names this run came across, unless other runs did too: a discovery asks about those."""
        found = self._may_ask(names_found(job.summary for job in self.run))
        if not found:
            return None
        asked = {*await self._found_lately(), *(row.value for row in await self._known(NAME))}
        names = [name for name in found if name not in asked]
        return self._lookup(names=names[: jobs.MAX_NAMES]) if names else None

    async def _probe(self) -> Optional[Planned]:
        # The first weekly run of a window looks at every name, those after it at what they found.
        again = self.job.profile == runs.WEEKLY and await self._this_window()
        resolved = await self._resolved_now(*((runs.NAMES,) if again else ()))
        if self.job.recheck_asset_id:
            wanted = await self._names_of_asset()
            resolved = {name: addresses for name, addresses in resolved.items() if name in wanted}
        found: List[Tuple[str, List[str]]] = []
        for name in sorted(resolved, key=lambda name: (name.count("."), name)):
            usable = [address for address in resolved[name] if self._may_reach(address)]
            if usable:
                found.append((name, usable[: jobs.MAX_PROBE_ADDRESSES]))
        if not found:
            return None
        sample = self.job.profile == runs.SAMPLE
        chosen = found[:SAMPLE_NAMES] if sample else _in_turns(found, jobs.MAX_PROBE_TARGETS, self.day)
        return Planned(jobs.probe_job(chosen, timeout_seconds=min(self.seconds, LOOKUP_SECONDS)), {})

    def _may_reach(self, address: str) -> bool:
        return is_public(ipaddress.ip_network(address)) and self.scope.allows_address(ipaddress.ip_address(address))

    # --- addresses ------------------------------------------------------------------------------------

    def _silent(self, known: Iterable[Address], never: Iterable[Address]) -> Tuple[List[Span], List[Span]]:
        """The declared IPv4 addresses that may not be scanned, and those nothing is known about."""

        def spans(addresses: Iterable[Address]) -> List[Span]:
            return merged((int(address), int(address)) for address in addresses if address.version == 4)

        declared = self.scope.ranges.spans[4]
        holes = targets.within(declared, merged([*self.scope.excluded.spans[4], *spans(never)]))
        return holes, without(without(declared, holes), spans(known))

    def _room(self) -> int:
        """How many hosts the time that is left is enough for."""
        profile, seconds = self.job.profile, self.seconds
        packets = 2 * (TCP_PORTS + len(self.settings.extra_ports))
        if profile == runs.SAMPLE:
            return SAMPLE_HOSTS
        if profile == runs.WEEKLY:
            packets, seconds = 2 * ALL_PORTS, min(seconds, WEEKLY_SECONDS)
        elif profile == runs.UDP:
            packets = UDP_PACKETS
        return max(int(self.rate * seconds * EFFICIENCY / packets), 1)

    async def _scan(self) -> Optional[Planned]:
        led_to = {address for addresses in (await self._resolved_now()).values() for address in addresses}

        def open_to(address: Address, row: Any) -> bool:
            return row.edge not in NEVER_SCANNED_EDGES and self._may_scan(address, led_to)

        if self.job.recheck_asset_id:
            return await self._scan_one(open_to)
        known = {ipaddress.ip_address(row.value): row for row in await self._known(IP)}
        holes, silent = self._silent(known, [address for address, row in known.items() if row.edge in NEVER_SCANNED_EDGES])
        hosts = {address: row for address, row in known.items() if open_to(address, row)}
        if self.job.profile == runs.WEEKLY:
            return await self._scan_all_ports(hosts, silent, holes)
        order = sorted(hosts, key=lambda address: (address in self.scope.ranges, _waited(hosts[address].last_checked_at)))
        # A declared IPv6 address is scanned even when nothing answered there before: no sweep would find it.
        single = [network.network_address for network in self.scope.networks if network.version == 6 and network.prefixlen == 128]
        order += [address for address in single if address not in known and self._may_scan(address, led_to)]
        udp = self.job.profile == runs.UDP
        start = 0 if udp else await self._resume(silent)
        found = targets.choose(order, silent, holes, room=self._room(), sweep_room=0 if udp else None, start=start)
        return self._scan_of(found) if found else None

    def _may_scan(self, address: Address, led_to: Set[str]) -> bool:
        """By the seeds as they are now, whatever the asset's row says."""
        return self.scope.allows_address(address) and (address in self.scope.ranges or str(address) in led_to)

    async def _scan_one(self, open_to: Any) -> Optional[Planned]:
        """A re-check: the usual ports, and those known to be open."""
        asset = await self._rechecked()
        if asset is None or asset.kind != IP or not open_to(ipaddress.ip_address(asset.value), asset):
            return None
        query = select(AttackSurfaceService.port).where(
            AttackSurfaceService.asset_id == asset.id,
            AttackSurfaceService.transport == "tcp",
            AttackSurfaceService.state == "open",
        )
        ports = dict.fromkeys([*(await self.session.execute(query)).scalars(), *self.settings.extra_ports])
        found = targets.choose([ipaddress.ip_address(asset.value)], [], [], room=1)
        return self._scan_of(found, extra_ports=list(ports)[: jobs.MAX_EXTRA_PORTS])

    async def _scan_all_ports(self, hosts: Dict[Address, Any], silent: List[Span], holes: List[Span]) -> Optional[Planned]:
        # Someone who starts one wants it now, whatever this weekend's runs have looked at.
        earlier = await self._this_window() if self.job.trigger_type == runs.SCHEDULE else []
        covered: Set[int] = set()
        for job in earlier:
            looked_at = finished_groups(job.summary)
            if looked_at is None:
                sent = job.request["targets"]
                looked_at = AddressSet(map(ipaddress.ip_network, sent if isinstance(sent, list) else ()))
            covered.update(number for first, last in looked_at.spans[4] for number in range(first, last + 1))
        since = min((job.queued_at for job in earlier), default=self.now)

        def waiting(address: Address) -> bool:
            looked_at = address.version == 4 and int(address) in covered
            return not looked_at and _waited(hosts[address].all_ports_checked_at) < since

        order = sorted(filter(waiting, hosts), key=lambda address: _waited(hosts[address].all_ports_checked_at))
        swept = sum(job.request["plan"].get("sweep", {}).get("count", 0) for job in earlier)
        share = max(math.ceil(targets.size(silent) / SWEEP_WEEKS) - swept, 0)
        found = targets.choose(order, silent, holes, room=self._room(), sweep_room=share, start=await self._resume(silent))
        if found is None:
            return None
        taken = found.sweep.count if found.sweep else 0
        return self._scan_of(found, more=len(order) > found.hosts - taken or share > taken)

    async def _this_window(self) -> List[Any]:
        """The other runs' scans of this profile since its window opened."""
        hours = self.settings.windows[runs.window_kind(self.job.profile)]["hours"]
        return await self._jobs(
            AttackSurfaceScan.run_id != self.job.run_id,
            AttackSurfaceScan.kind == runs.SCAN,
            AttackSurfaceScan.profile == self.job.profile,
            AttackSurfaceScan.trigger_type != runs.RECHECK,
            AttackSurfaceScan.status.in_(runs.WITH_RESULT),
            AttackSurfaceScan.queued_at >= self.now - timedelta(hours=hours),
        )

    async def _resume(self, silent: List[Span]) -> int:
        """Where the last sweep of this profile left off."""
        query = select(*_JOB).where(
            AttackSurfaceScan.customer_code == self.job.customer_code,
            AttackSurfaceScan.kind == runs.SCAN,
            AttackSurfaceScan.profile == self.job.profile,
            AttackSurfaceScan.trigger_type != runs.RECHECK,
            AttackSurfaceScan.status.in_(runs.WITH_RESULT),
        )
        for job in (await self.session.execute(query.order_by(AttackSurfaceScan.id.desc()).limit(10))).all():
            sweep = job.request["plan"].get("sweep")
            if sweep:
                stopped = job.status == runs.PARTIAL
                return targets.resume(sweep, silent, (finished_groups(job.summary) or AddressSet()).spans[4] if stopped else None)
        return 0

    def _scan_of(self, found: targets.Targets, *, extra_ports: Optional[List[int]] = None, more: Optional[bool] = None) -> Planned:
        profile, max_rate = self.job.profile, self.settings.max_rate
        ports = self.settings.extra_ports if extra_ports is None else extra_ports
        if profile == runs.SAMPLE:
            profile, max_rate = runs.DAILY, min(SAMPLE_RATE, max_rate or SAMPLE_RATE)
        body = jobs.scan_job(
            profile,
            found.targets,
            found.exclude,
            ports if profile == runs.DAILY else (),
            timeout_seconds=min(self.seconds, jobs.SCAN_TIMEOUT[1]),
            max_rate=max_rate,
            ssl_enum_ciphers=self.settings.ssl_enum_ciphers and profile != runs.UDP,
        )
        notes = {"hosts": found.hosts, "sweep": found.sweep.noted() if found.sweep else None, "more": more}
        return Planned(body, {name: value for name, value in notes.items() if value is not None})
