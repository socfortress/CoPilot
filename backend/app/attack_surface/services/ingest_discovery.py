"""Storing a discovery (#1468): which names there are, where each leads, and what reverse DNS calls the
addresses.

**A name is an asset once it resolves.** Behind a wildcard record every name does, so of the names that only a
public source lists, and only the wildcard answers for, a few are kept for each domain.

**An address is one while something points to it**: a name in scope, or an open port in a declared range. It
goes the way it came, when no name leads to it in two discoveries. Outside the declared ranges, a CDN's, a web
application firewall's or a vendor's address is never one: it isn't the customer's, and it's written down with
the name that leads there.

A discovery looks at names only, so what a scan last saw of an address stays as it is.
"""

import ipaddress
from collections import Counter
from functools import partial
from typing import Any
from typing import AsyncIterator
from typing import Dict
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Set

from sqlalchemy import select

from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.services.changes import OPEN
from app.attack_surface.services.ingestion import MOST_NAMES_FAILED
from app.attack_surface.services.ingestion import WILDCARD_NAMES_LEFT_OUT
from app.attack_surface.services.ingestion import Ingestion
from app.attack_surface.services.scope import DISMISSED
from app.attack_surface.services.scope import IN_SCOPE
from app.attack_surface.services.scope import IP
from app.attack_surface.services.scope import NAME
from app.attack_surface.services.scope import NEVER_SCANNED_EDGES
from app.attack_surface.utils import runs
from app.attack_surface.utils.addresses import AddressSet
from app.attack_surface.utils.platforms import platform_of

#: Names kept for one domain of those only its wildcard record answers for.
WILDCARD_NAMES = 5
#: What is listed of an address's names, and of a name's addresses.
MAX_NAMES = 100
MAX_ANSWERS = 64

RESOLVED = "resolved"
NO_ADDRESS = "no_address"

#: The passive sources that read the certificate transparency logs.
_CERTIFICATE_LOGS = ("crtsh", "crtname")


class Edge(NamedTuple):
    """Whose platform something is on."""

    kind: Optional[str] = None
    provider: Optional[str] = None


#: An address on several counts as the first of these.
_EDGES = ("waf", "cdn", "cloud")


def _edge(said: Optional[Dict[str, Any]]) -> Edge:
    """What cdncheck knows about an address."""
    return next((Edge(kind, said[kind]) for kind in _EDGES if (said or {}).get(kind)), Edge())


class Discovery(Ingestion):
    async def read(self, records: AsyncIterator[Dict[str, Any]]) -> None:
        self.names: Dict[str, Dict[str, Any]] = {}
        self.addresses: Dict[str, Dict[str, Any]] = {}
        self.reverse: Dict[str, List[str]] = {}
        async for record in records:
            if record["type"] == "name":
                self.names[record["name"]] = record
            elif record["type"] == "address" and record["public"]:
                self.addresses[record["address"]] = record
            elif record["type"] == "reverse":
                self.reverse[record["address"]] = record["names"][:MAX_ANSWERS]
                self.clues.reverse(record["address"], record["names"])
            await self.beat()
        await self._store_names()
        await self._store_addresses()

    # --- names ----------------------------------------------------------------------------------------

    async def _store_names(self) -> None:
        known = self.changes.known[NAME]
        # A name this job already stored as lost would have counted before.
        answered = [
            name
            for name in self.names
            if name in known and known[name].scope == IN_SCOPE and not known[name].gone and self._answered_before(known[name])
        ]
        failed = [name for name in answered if not self.names[name]["resolved"]]
        if await self.mostly(MOST_NAMES_FAILED, len(failed), len(answered)):
            for name in failed:
                del self.names[name]  # as if nobody had asked
        await self.session.commit()
        left_out = self._behind_wildcards()
        self._left_out(WILDCARD_NAMES_LEFT_OUT, len(left_out))
        for name, record in self.names.items():
            stored = known.get(name)
            if name in left_out or (not record["resolved"] and (stored is None or stored.gone)):
                continue
            await self.beat()
            await self.changes.store(NAME, name, partial(self._name, record))

    def _answered_before(self, known: Any) -> bool:
        return known.result == RESOLVED or known.stored_by == self.job.id

    def _behind_wildcards(self) -> Set[str]:
        """The new names that say nothing: a public source lists them, and a wildcard record answers for them
        as it would for any other."""
        known = self.changes.known[NAME]
        kept = Counter(name.partition(".")[2] for name, asset in known.items() if asset.network.get("wildcard") and not asset.gone)
        left_out = set()
        for name in sorted(self.names):
            record, domain = self.names[name], name.partition(".")[2]
            if name in known or not record["wildcard"] or record["origins"] != ["subfinder"]:
                continue
            if kept[domain] >= WILDCARD_NAMES:
                left_out.add(name)
            kept[domain] += 1
        return left_out

    async def _name(self, record: Dict[str, Any], asset: Optional[AttackSurfaceAsset]) -> Optional[AttackSurfaceAsset]:
        name, observed = record["name"], self.observed
        if asset is not None and (asset.scope == DISMISSED or (asset.last_checked_at and asset.last_checked_at >= observed)):
            return None
        if not record["resolved"]:
            if asset is None or asset.gone_at is not None:
                return None
            if asset.scope == IN_SCOPE:
                await self.changes.missed(asset, observed)
            asset.last_checked_at, asset.last_check_result = observed, NO_ADDRESS
            return asset
        edge = self._edge_of_name(record)
        columns = {
            "network": {
                **{key: record[key][:MAX_ANSWERS] for key in ("a", "aaaa", "cname")},
                "wildcard": record["wildcard"],
            },
            "edge": edge.kind,
            "edge_provider": edge.provider,
            "last_checked_at": observed,
            # A CNAME alone shows that the name is there, and leads nowhere.
            "last_check_result": RESOLVED if record["a"] or record["aaaa"] else NO_ADDRESS,
        }
        if asset is None:
            seed = self.scope.seed_of_name(name)
            if seed is None:
                return None  # its seed was removed meanwhile
            baseline = not await self.history.looked_up(seed)
            return await self.changes.add(
                NAME,
                name,
                self.scope.name(name),
                await self._way_to(record, seed),
                observed,
                baseline,
                **columns,
            )
        if not self.changes.seen(asset, observed):
            return None
        for column, value in columns.items():
            setattr(asset, column, value)
        return asset

    async def _way_to(self, record: Dict[str, Any], seed: Dict[str, str]) -> Dict[str, Any]:
        """The path to a new name: the seed is the name itself, or a public source listed it, or an earlier
        job came across it."""
        name = record["name"]
        if name == seed["value"]:
            return {"seed": seed, "steps": []}
        sources = sorted(record["sources"], key=lambda source: (source not in _CERTIFICATE_LOGS, source))
        if sources:
            step = "certificate_transparency" if sources[0] in _CERTIFICATE_LOGS else "passive_source"
            return {"seed": seed, "steps": [{"step": step, "source": sources[0], "clue": f"names {name}"}]}
        clue = (await self.history.found_lately()).get(name)
        return await self.clues.path(clue) if clue else {"seed": seed, "steps": []}

    def _edge_of_name(self, record: Dict[str, Any]) -> Edge:
        vendor = platform_of([record["name"], *record["cname"]])
        if vendor:
            return Edge("saas", vendor)
        found = [_edge(self.addresses.get(address, {}).get("edge")) for address in (*record["a"], *record["aaaa"])]
        if not found or not all(edge.kind for edge in found):
            return Edge()
        return min(found, key=lambda edge: _EDGES.index(edge.kind))

    # --- addresses ------------------------------------------------------------------------------------

    async def _store_addresses(self) -> None:
        #: The names that count are assets themselves: they are asked about again, and so can stop leading here.
        self.listed = {name for name, asset in self.changes.known[NAME].items() if not asset.gone}
        self.first_look = await self._names_of_a_first_look()
        self.asked_reverse = AddressSet(map(ipaddress.ip_network, self.job.request.get("reverse", [])))
        known = self.changes.known[IP]
        led_to = {address for address, record in self.addresses.items() if not self.listed.isdisjoint(record["names"])}
        for value in sorted(led_to | {value for value, asset in known.items() if self._concerns(value, asset)}):
            await self.beat()
            await self.changes.store(IP, value, partial(self._address, value))

    async def _names_of_a_first_look(self) -> Set[str]:
        """The names this job added that aren't news."""
        query = (
            select(AttackSurfaceAsset.value)
            .join(AttackSurfaceEvent, AttackSurfaceEvent.asset_id == AttackSurfaceAsset.id)
            .where(
                AttackSurfaceEvent.scan_id == self.job.id,
                AttackSurfaceEvent.kind == "asset_found",
                AttackSurfaceEvent.baseline.is_(True),
                AttackSurfaceAsset.kind == NAME,
            )
        )
        found = set((await self.session.execute(query)).scalars())
        await self.session.commit()
        return found

    def _concerns(self, value: str, known: Any) -> bool:
        """Whether this discovery has something to say about an address: one of its names was looked up, or
        its reverse DNS changed."""
        if known.gone or known.scope == DISMISSED:
            return False
        if any(name in self.names for name in known.network.get("names") or ()):
            return True
        return ipaddress.ip_address(value) in self.asked_reverse and (known.network.get("ptr") or []) != self.reverse.get(value, [])

    async def _address(self, value: str, asset: Optional[AttackSurfaceAsset]) -> Optional[AttackSurfaceAsset]:
        if asset is not None and asset.scope == DISMISSED:
            return None
        address, observed = ipaddress.ip_address(value), self.observed
        stored = (asset.network or {}) if asset is not None else {}
        now = [name for name in self.addresses.get(value, {}).get("names", ()) if name in self.listed]
        # What this job didn't ask about still holds.
        unasked = [name for name in stored.get("names") or [] if name not in self.names]
        names = list(dict.fromkeys([*now, *unasked]))
        edge = self._edge_of_address(value, now, asset if unasked else None)
        declared = address in self.scope.ranges
        somebody_elses = edge.kind in NEVER_SCANNED_EDGES and not declared
        led_to = bool(names) and not somebody_elses
        if asset is None:
            return await self._new_address(value, names, edge) if led_to else None
        if not led_to and asset.gone_at is not None:
            return None
        if led_to:
            if not self.changes.seen(asset, observed):
                return None
        elif not (declared and await self._answers(asset)):
            if asset.scope == IN_SCOPE and observed > asset.last_seen_at:
                await self.changes.missed(asset, observed)
            # Kept, so that the next discovery has a name to ask about.
            names = stored.get("names") or []
        asset.network = {**stored, **self._network(value, names, stored)}
        asset.edge, asset.edge_provider = edge
        return asset

    async def _new_address(self, value: str, names: List[str], edge: Edge) -> Optional[AttackSurfaceAsset]:
        address = ipaddress.ip_address(value)
        verdict = self.scope.address(address, names)
        if verdict.scope != IN_SCOPE:
            return None  # its seed was removed meanwhile
        leading = self.scope.leading(names) or names
        name = min(leading, key=lambda name: (name.count("."), name))
        clue = {"via": name, "step": "dns", "clue": f"{name} resolves to it"}
        way, seed = await self.clues.path(clue), self.scope.seed_of_address(address)
        if seed is not None:
            way = {"seed": seed, "steps": way["steps"][-1:]}
        columns = {"network": self._network(value, names, {}), "edge": edge.kind, "edge_provider": edge.provider}
        return await self.changes.add(IP, value, verdict, way, self.observed, self.first_look.issuperset(leading), **columns)

    def _network(self, value: str, names: List[str], stored: Dict[str, Any]) -> Dict[str, Any]:
        """An address's names, those that lead to it first, with how many there are, and its reverse DNS."""
        leading = set(self.scope.leading(names))
        everything = self.job.request["plan"]["stage"] == runs.DISCOVER and self.job.trigger_type != runs.RECHECK
        total = len(names) if everything else max(len(names), stored.get("names_total") or 0)
        network = {"names": sorted(names, key=lambda name: (name not in leading, name))[:MAX_NAMES], "names_total": total}
        if ipaddress.ip_address(value) in self.asked_reverse:
            network["ptr"] = self.reverse.get(value, [])
        return network

    def _edge_of_address(self, value: str, names: List[str], before: Optional[AttackSurfaceAsset]) -> Edge:
        """``names``: those that lead to it now. ``before``: the asset, while names nobody asked about lead to it
        too."""
        vendors = (platform_of([name, *self.names[name]["cname"]]) for name in names)
        vendor = next((vendor for vendor in vendors if vendor), None)
        if vendor:
            return Edge("saas", vendor)
        if before is not None and (before.edge == "saas" or value not in self.addresses):
            return Edge(before.edge, before.edge_provider)
        return _edge(self.addresses.get(value, {}).get("edge"))

    async def _answers(self, asset: AttackSurfaceAsset) -> bool:
        """Whether the last scans found it open anywhere."""
        services = await self.changes.services(asset)
        if services:
            return any(service.state == OPEN for service in services.values())
        return any(states.get("open") for states in (asset.port_states or {}).values())
