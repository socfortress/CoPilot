"""Which identifiers name the same machine, for one customer.

About half the endpoints the EDRs report have no Wazuh agent (125 of 252 Sophos endpoints
and 17 of 32 Trellix machines on the two customers measured), and the ones that do are not
always spelled the same. By name alone 59% of Sophos events and 36% of Trellix events
resolved to a Wazuh agent; adding the MAC and the IP raised that to 77% and 45%. So an
asset is a set of identifiers, merged on the ones that name one device:

- **Strong keys merge**: a normalized host name (unless generic), a security agent's own id
  (Wazuh agent, Sophos endpoint, Trellix AgentGUID) and a MAC (unless shared, random, or
  seen with more than one host name). One record carrying several of them (a Trellix event
  with MachineName + AgentGUID + MAC) says they are the same device.
- **An IP never merges.** Addresses move: 13 of 56 agents changed address within a week on
  one customer, and neither customer logs DHCP anywhere (no DHCP server events, no dhcpd
  lines). An IP therefore resolves to an asset only *at a time*, from the days that
  address was seen with that asset, and only when exactly one asset had it then.

Build one graph per customer with ``IdentityBuilder``; ``IdentityGraph`` is immutable.
"""

from __future__ import annotations

from collections import Counter
from collections import defaultdict
from dataclasses import dataclass
from dataclasses import field
from datetime import date
from datetime import datetime
from datetime import timedelta
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple

from app.correlation.domain import normalize as n

HOST = "host"
EDR = "edr"
MAC = "mac"

Key = Tuple[str, str]  # (kind, normalized value)


@dataclass(frozen=True)
class Resolution:
    asset: Optional[str]
    #: How it was resolved: ``host`` | ``edr`` | ``mac`` | ``ip`` | ``ip_inventory``, or why
    #: not: ``ambiguous`` (several assets had the address then) | ``unresolved``.
    via: str
    detail: str = ""


class _UnionFind:
    def __init__(self) -> None:
        self.parent: Dict[Key, Key] = {}

    def add(self, key: Key) -> None:
        self.parent.setdefault(key, key)

    def find(self, key: Key) -> Key:
        root = key
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[key] != root:
            self.parent[key], key = root, self.parent[key]
        return root

    def union(self, a: Key, b: Key) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # Deterministic representative regardless of insertion order.
            low, high = sorted((ra, rb))
            self.parent[high] = low


@dataclass
class IdentityBuilder:
    """Collects observations; ``build()`` turns them into an ``IdentityGraph``.

    Values are normalized here, so callers pass them as the sources wrote them.
    """

    _records: List[Tuple[Key, ...]] = field(default_factory=list)
    _sightings: List[Tuple[str, Tuple[Key, ...], Optional[date]]] = field(default_factory=list)
    _mac_hosts: Dict[Tuple[str, str], Set[str]] = field(default_factory=lambda: defaultdict(set))

    def _keys(self, source: str, hosts: Iterable, edr_ids: Iterable, macs: Iterable) -> Tuple[Key, ...]:
        keys = []
        normalized_hosts = [h for h in (n.normalize_host(v) for v in hosts) if n.is_mergeable_host(h)]
        keys += [(HOST, h) for h in normalized_hosts]
        keys += [(EDR, str(e).strip().lower()) for e in edr_ids if e and str(e).strip()]
        for raw in macs:
            mac = n.normalize_mac(raw)
            if n.is_mergeable_mac(mac):
                keys.append((MAC, mac))
                self._mac_hosts[(mac, source)].update(normalized_hosts)
        return tuple(dict.fromkeys(keys))

    def device(self, *, source: str, hosts: Iterable = (), edr_ids: Iterable = (), macs: Iterable = ()) -> None:
        """One record naming one device several ways (``edr_ids`` already namespaced: ``sophos:<id>``)."""
        keys = self._keys(source, hosts, edr_ids, macs)
        if keys:
            self._records.append(keys)

    def sighting(
        self,
        ip,
        *,
        source: str,
        day: Optional[date],
        hosts: Iterable = (),
        edr_ids: Iterable = (),
        macs: Iterable = (),
    ) -> None:
        """The device had this address on that day (``day=None``: a current-state snapshot, time unknown)."""
        address = n.normalize_ip(ip)
        keys = self._keys(source, hosts, edr_ids, macs)
        if address and keys:
            self._records.append(keys)
            self._sightings.append((address, keys, day))

    def build(self) -> "IdentityGraph":
        # A MAC one source reports with two different host names is a shared adapter (or a
        # dock passed between laptops), and stays a key of nothing. Across sources two names
        # are expected -- that is the naming difference a MAC is there to bridge.
        shared = {mac for (mac, _source), hosts in self._mac_hosts.items() if len(hosts) > 1}
        uf = _UnionFind()
        for keys in self._records:
            usable = [k for k in keys if not (k[0] == MAC and k[1] in shared)]
            for key in usable:
                uf.add(key)
            for other in usable[1:]:
                uf.union(usable[0], other)
        members: Dict[Key, List[Key]] = defaultdict(list)
        for key in uf.parent:
            members[uf.find(key)].append(key)
        asset_of = {key: _asset_id(group) for group in members.values() for key in group}

        dated: Dict[str, Dict[date, Set[str]]] = defaultdict(lambda: defaultdict(set))
        undated: Dict[str, Set[str]] = defaultdict(set)
        for address, keys, day in self._sightings:
            assets = {asset_of[k] for k in keys if k in asset_of}
            for asset in assets:
                if day is None:
                    undated[address].add(asset)
                else:
                    dated[address][day].add(asset)
        labels = {asset: _label(group) for group in members.values() for asset in [_asset_id(group)]}
        return IdentityGraph(asset_of, {k: dict(v) for k, v in dated.items()}, dict(undated), labels, frozenset(shared))


def _asset_id(group: List[Key]) -> str:
    """A stable id for a merged device: its smallest host key, else its smallest other key."""
    hosts = sorted(v for k, v in group if k == HOST)
    if hosts:
        return f"{HOST}:{hosts[0]}"
    kind, value = min(group)
    return f"{kind}:{value}"


def _label(group: List[Key]) -> str:
    hosts = sorted(v for k, v in group if k == HOST)
    return hosts[0] if hosts else min(group)[1]


@dataclass(frozen=True)
class IdentityGraph:
    _asset_of: Dict[Key, str]
    _dated: Dict[str, Dict[date, Set[str]]]
    _undated: Dict[str, Set[str]]
    _labels: Dict[str, str]
    shared_macs: frozenset

    @classmethod
    def empty(cls) -> "IdentityGraph":
        return IdentityBuilder().build()

    @property
    def assets(self) -> Set[str]:
        return set(self._asset_of.values())

    def label(self, asset: str) -> str:
        return self._labels.get(asset, asset.split(":", 1)[-1])

    def keys_of(self, asset: str) -> List[Key]:
        return sorted(k for k, a in self._asset_of.items() if a == asset)

    def resolve_host(self, name: Optional[str]) -> Optional[str]:
        """The asset a normalized host name belongs to (None for a generic or unknown name)."""
        return self._asset_of.get((HOST, name)) if n.is_mergeable_host(name) else None

    def resolve_edr(self, edr_id: Optional[str]) -> Optional[str]:
        return self._asset_of.get((EDR, edr_id)) if edr_id else None

    def resolve_mac(self, mac: Optional[str]) -> Optional[str]:
        return self._asset_of.get((MAC, mac)) if mac else None

    def resolve_ip(self, ip: Optional[str], at: datetime, slack_days: int = 1) -> Resolution:
        """The asset that had this address around ``at``, if exactly one did."""
        if not ip:
            return Resolution(None, "unresolved")
        days = self._dated.get(ip, {})
        around = {asset for offset in range(-slack_days, slack_days + 1) for asset in days.get(at.date() + timedelta(days=offset), ())}
        if len(around) == 1:
            return Resolution(next(iter(around)), "ip")
        if len(around) > 1:
            return Resolution(None, "ambiguous", f"{len(around)} assets had {ip} around {at.date()}")
        snapshot = self._undated.get(ip, set())
        if len(snapshot) == 1 and not days:
            return Resolution(next(iter(snapshot)), "ip_inventory")
        if len(snapshot) > 1:
            return Resolution(None, "ambiguous", f"{len(snapshot)} assets list {ip}")
        return Resolution(None, "unresolved")

    def stats(self) -> Dict[str, int]:
        kinds = Counter(kind for kind, _ in self._asset_of)
        return {
            "assets": len(self.assets),
            **{f"{kind}_keys": count for kind, count in kinds.items()},
            "shared_macs": len(self.shared_macs),
        }
