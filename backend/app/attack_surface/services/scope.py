"""What of the internet is a customer's to scan (#1468): what its seeds declare, less its exclusions and
the assets a person dismissed.

**An asset is in scope** when a declared range holds its address, a declared name is its name, its name
is at or under a declared domain, or a name in scope leads to its address. Anything else a scan comes
across is a ``candidate``: listed, and never scanned until an admin declares it, which is adding a seed.

**Excluded is not out of scope.** An exclusion, or a dismissal, says never to send it anything: every
job is built from ``allows_name`` and ``allows_address``, and asked again for as long as it runs
(``services/scans.py``). An excluded name leads nowhere either (``leading``), so an address only it
resolves to stays in scope and isn't scanned. An address in a declared range is excluded by its address
alone, whatever names it has.

**The scope follows the seeds.** ``follow_seeds`` runs in the transaction that adds or removes one, and
after every discovery. A person's dismissal is never undone by it.
"""

import asyncio
import ipaddress
from collections import defaultdict
from datetime import datetime
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Tuple

from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceExclusion
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceSeed
from app.attack_surface.services.common import locked_by_id
from app.attack_surface.services.findings import add_events
from app.attack_surface.services.findings import batches
from app.attack_surface.services.findings import resolve_findings
from app.attack_surface.utils.addresses import Address
from app.attack_surface.utils.addresses import AddressSet

IN_SCOPE = "in_scope"
CANDIDATE = "candidate"
DISMISSED = "dismissed"

IP = "ip"
NAME = "dns_domain"

#: Whose platforms' addresses are never port-scanned: they answer for the platform, not the customer.
NEVER_SCANNED_EDGES = ("cdn", "waf", "saas")
#: Assets checked against the seeds before the event loop gets a turn.
ASSETS_PER_TURN = 1000


class Verdict(NamedTuple):
    scope: str
    reason: str
    #: 0 to 100: how sure CoPilot is that it's the customer's.
    confidence: int


DECLARED_RANGE = Verdict(IN_SCOPE, "declared_range", 100)
DECLARED_NAME = Verdict(IN_SCOPE, "declared_name", 100)
DECLARED_DOMAIN = Verdict(IN_SCOPE, "declared_domain", 90)
RESOLVED = Verdict(IN_SCOPE, "resolved", 80)
SEED_REMOVED = Verdict(CANDIDATE, "seed_removed", 50)
UNDECLARED_DOMAIN = Verdict(CANDIDATE, "undeclared_domain", 40)
OUTSIDE_RANGES = Verdict(CANDIDATE, "outside_ranges", 40)
_IN_SCOPE_REASONS = frozenset(verdict.reason for verdict in (DECLARED_RANGE, DECLARED_NAME, DECLARED_DOMAIN, RESOLVED))


class Scope:
    """A customer's scope, from ``(kind, value)`` pairs of its seeds, exclusions and dismissed assets."""

    def __init__(
        self,
        seeds: Iterable[Tuple[str, str]],
        exclusions: Iterable[Tuple[str, str]] = (),
        dismissed: Iterable[Tuple[str, str]] = (),
    ) -> None:
        seeds, exclusions, dismissed = list(seeds), list(exclusions), list(dismissed)
        self.domains = sorted(value for kind, value in seeds if kind == "domain")
        self.hosts = sorted(value for kind, value in seeds if kind == "host")
        self.networks = [ipaddress.ip_network(value) for kind, value in seeds if kind == "range"]
        self.ranges = AddressSet(self.networks)
        self._domains = frozenset(self.domains)
        self._hosts = frozenset(self.hosts)
        self._excluded_names = frozenset(value for kind, value in exclusions if kind == "name")
        self._dismissed_names = frozenset(value for kind, value in dismissed if kind == NAME)
        self.excluded = AddressSet(
            [ipaddress.ip_network(value) for kind, value in exclusions if kind == "range"]
            + [ipaddress.ip_network(value) for kind, value in dismissed if kind == IP],
        )

    @staticmethod
    def _nearest(name: str, names: Iterable[str]) -> Optional[str]:
        """The longest of ``names`` that ``name`` is at or under."""
        while name:
            if name in names:
                return name
            name = name.partition(".")[2]
        return None

    def seed_of_name(self, name: str) -> Optional[Dict[str, str]]:
        """The seed that declares ``name``: the name itself, else the nearest domain over it."""
        if name in self._hosts:
            return {"kind": "host", "value": name}
        domain = self._nearest(name, self._domains)
        return {"kind": "domain", "value": domain} if domain else None

    def seed_of_address(self, address: Address) -> Optional[Dict[str, str]]:
        """The narrowest declared range that holds ``address``."""
        holding = [network for network in self.networks if network.version == address.version and address in network]
        return {"kind": "range", "value": str(max(holding, key=lambda network: network.prefixlen))} if holding else None

    def name(self, name: str) -> Verdict:
        if name in self._hosts:
            return DECLARED_NAME
        return DECLARED_DOMAIN if self._nearest(name, self._domains) else UNDECLARED_DOMAIN

    def address(self, address: Address, names: Iterable[str] = ()) -> Verdict:
        """``names``: those that resolve to it."""
        if address in self.ranges:
            return DECLARED_RANGE
        return RESOLVED if any(self.name(name).scope == IN_SCOPE for name in names) else OUTSIDE_RANGES

    def allows_name(self, name: str) -> bool:
        """Whether CoPilot may ask about ``name`` and look at it over HTTP and TLS."""
        return name not in self._dismissed_names and self._nearest(name, self._excluded_names) is None

    def allows_address(self, address: Address) -> bool:
        """Whether anything may be sent to ``address``."""
        return address not in self.excluded

    def leading(self, names: Iterable[str]) -> List[str]:
        """Those of ``names`` whose addresses may be scanned because they resolve to them."""
        return [name for name in names if self.allows_name(name) and self.name(name).scope == IN_SCOPE]


async def load_scopes(session: AsyncSession, codes: Iterable[str], now: datetime) -> Dict[str, Scope]:
    """These customers' scopes as the database has them."""
    wanted = list(codes)
    seed, exclusion, asset = AttackSurfaceSeed, AttackSurfaceExclusion, AttackSurfaceAsset
    queries = (
        select(seed.customer_code, seed.kind, seed.value).where(seed.customer_code.in_(wanted)),
        select(exclusion.customer_code, exclusion.kind, exclusion.target).where(
            exclusion.customer_code.in_(wanted),
            or_(exclusion.expires_at.is_(None), exclusion.expires_at > now),
        ),
        select(asset.customer_code, asset.kind, asset.value).where(asset.customer_code.in_(wanted), asset.scope == DISMISSED),
    )
    parts: Dict[str, List[List[Tuple[str, str]]]] = {code: [[] for _ in queries] for code in wanted}
    for part, query in enumerate(queries):
        for code, kind, value in (await session.execute(query)).all():
            parts[code][part].append((kind, value))
    return {code: Scope(*found) for code, found in parts.items()}


async def load_scope(session: AsyncSession, code: str, now: datetime) -> Scope:
    return (await load_scopes(session, [code], now))[code]


def verdict_of(scope: Scope, asset: Any) -> Verdict:
    """What the seeds say now about an asset, whatever a person said of it. One they no longer reach is a
    candidate because its seed was removed, unless it was a candidate before. (A dismissal keeps the reason,
    so that this can still tell.)"""
    if asset.kind == IP:
        verdict = scope.address(ipaddress.ip_address(asset.value), (asset.network or {}).get("names") or ())
    else:
        verdict = scope.name(asset.value)
    if verdict.scope == IN_SCOPE:
        return verdict
    return SEED_REMOVED if asset.scope_reason in _IN_SCOPE_REASONS else Verdict(CANDIDATE, asset.scope_reason, asset.confidence)


async def follow_seeds(
    session: AsyncSession,
    code: str,
    now: datetime,
    *,
    actor: Optional[str] = None,
    scan_id: Optional[int] = None,
) -> int:
    """Bring every asset's scope in line with the seeds, in the caller's transaction. How many came into
    scope or left it."""
    scope = await load_scope(session, code, now)
    wanted = (
        AttackSurfaceAsset.id,
        AttackSurfaceAsset.kind,
        AttackSurfaceAsset.value,
        AttackSurfaceAsset.scope,
        AttackSurfaceAsset.scope_reason,
        AttackSurfaceAsset.confidence,
        AttackSurfaceAsset.network,
        AttackSurfaceAsset.gone_at,
    )
    query = select(*wanted).where(AttackSurfaceAsset.customer_code == code, AttackSurfaceAsset.scope != DISMISSED)
    changed = {}
    for n, asset in enumerate((await session.execute(query)).all(), start=1):
        if n % ASSETS_PER_TURN == 0:
            await asyncio.sleep(0)  # a customer's every asset: the event loop gets a turn now and then
        verdict = verdict_of(scope, asset)
        if verdict != (asset.scope, asset.scope_reason, asset.confidence):
            changed[asset.id] = (verdict, asset)
    changes: Dict[Verdict, List[Any]] = defaultdict(list)
    for asset_id in await _locked(session, changed):
        verdict, asset = changed[asset_id]
        changes[verdict].append(asset)
    moved = 0
    for verdict, assets in changes.items():
        for batch in batches(assets):
            moved += await _move(session, code, verdict, batch, now, actor=actor, scan_id=scan_id)
    return moved


async def _locked(session: AsyncSession, ids: Iterable[int]) -> List[int]:
    """Those of these assets that nobody dismissed meanwhile, locked. All of them before any is changed, and in the
    order of their ids: two that follow the seeds at the same time would otherwise wait for each other."""
    locked: List[int] = []
    for batch in batches(sorted(ids)):
        still = select(AttackSurfaceAsset.id).where(AttackSurfaceAsset.scope != DISMISSED)
        locked += (await session.execute(locked_by_id(still, AttackSurfaceAsset, batch))).scalars()
    return locked


async def _move(
    session: AsyncSession,
    code: str,
    verdict: Verdict,
    assets: List[Any],
    now: datetime,
    *,
    actor: Optional[str],
    scan_id: Optional[int],
) -> int:
    await session.execute(
        update(AttackSurfaceAsset)
        .where(AttackSurfaceAsset.id.in_([asset.id for asset in assets]))
        .values(scope=verdict.scope, scope_reason=verdict.reason, confidence=verdict.confidence),
    )
    moved = [asset for asset in assets if asset.scope != verdict.scope]
    await add_events(
        session,
        [
            {
                "customer_code": code,
                "asset_id": asset.id,
                "service_id": None,
                "scan_id": scan_id,
                "kind": "scope_changed",
                "baseline": False,
                "detail": {
                    "before": {"scope": asset.scope, "reason": asset.scope_reason},
                    "after": {"scope": verdict.scope, "reason": verdict.reason},
                },
                "actor_username": actor,
                "observed_at": now,
                "recorded_at": now,
            }
            for asset in moved
            if asset.gone_at is None
        ],
    )
    if moved and verdict.scope != IN_SCOPE:
        await resolve_findings(session, now, AttackSurfaceFinding.asset_id.in_([asset.id for asset in moved]), scan_id=scan_id, actor=actor)
    return len(moved)
