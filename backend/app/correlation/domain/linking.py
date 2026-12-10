"""Layers 2-4: linking repeat groups, and assembling the links into bounded incidents.

- **Strong links**: the same process (or a process and its parent), the same logon
  session, or the same uncommon file, on one asset. Exact keys, so no time window is
  needed. They exist on few alerts, though (about 10% of the measured stream), because
  most detections are not process telemetry.
- **Co-occurrence**: different detections on one subject whose *onsets* fall within
  ``window`` of each other, ``cross_source`` when two sensor families saw them (an EDR and
  Wazuh, a firewall and Wazuh); one non-shared account on two assets is the weaker
  ``user_window``. Onsets, not repeats, and never from a noisy group: one rule firing all
  day would otherwise link everything else on that host that day.
- **Campaigns**: one non-noisy signature, or one rare file, domain or public address, on
  several assets within ``campaign_window``. Same-rule-on-many-hosts is usually the
  opposite of a campaign: of the 120 (customer, rule, day) groups that reached 3+ hosts in
  the measured stream, nearly all were the fleet's noisiest rules, which is why the noise
  model gates this layer.

Links join groups strongest first, and a link is refused when the incident it would form
spans more than its cap. That cap is what keeps a chain of individually reasonable links
from becoming a week-long incident.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from datetime import timedelta
from enum import Enum
from enum import IntEnum
from typing import Callable
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import Sequence
from typing import Set
from typing import Tuple

from app.correlation.domain.entities import EntityType
from app.correlation.domain.entities import Role
from app.correlation.domain.groups import RepeatGroup
from app.correlation.domain.noise import NoiseModel
from app.correlation.domain.noise import group_indicators
from app.correlation.domain.normalize import AliasStrength
from app.correlation.domain.normalize import is_shared_account
from app.correlation.domain.normalize import user_aliases
from app.correlation.domain.profiles import Family


class LinkType(str, Enum):
    PROCESS_LINEAGE = "process_lineage"
    LOGON_SESSION = "logon_session"
    SHARED_FILE = "shared_file"
    CROSS_SOURCE = "cross_source"
    ASSET_WINDOW = "asset_window"
    USER_WINDOW = "user_window"
    CAMPAIGN = "campaign"


class Strength(IntEnum):
    WEAK = 1
    MEDIUM = 2
    STRONG = 3


LINK_STRENGTH = {
    LinkType.PROCESS_LINEAGE: Strength.STRONG,
    LinkType.LOGON_SESSION: Strength.STRONG,
    LinkType.SHARED_FILE: Strength.STRONG,
    LinkType.CROSS_SOURCE: Strength.MEDIUM,
    LinkType.ASSET_WINDOW: Strength.MEDIUM,
    LinkType.CAMPAIGN: Strength.MEDIUM,
    LinkType.USER_WINDOW: Strength.WEAK,
}


@dataclass(frozen=True)
class LinkPolicy:
    window: timedelta = timedelta(hours=1)
    campaign_window: timedelta = timedelta(hours=24)
    max_incident_span: timedelta = timedelta(hours=24)
    #: Lineage and sessions are exact, so they may stretch an incident further.
    strong_incident_span: timedelta = timedelta(hours=72)
    #: Weak links (one account on two assets) are reported; they join incidents only when on.
    join_weak: bool = False


@dataclass(frozen=True)
class Link:
    a: int  # group ids, a < b
    b: int
    type: LinkType
    key: str  # what they share: a GUID, a session, a digest, an account, a signature
    at: datetime  # when the second of the two appeared

    @property
    def strength(self) -> Strength:
        return LINK_STRENGTH[self.type]


@dataclass
class Incident:
    id: int
    customer_code: str
    groups: List[RepeatGroup]
    links: List[Link] = field(default_factory=list)

    @property
    def first_seen(self) -> datetime:
        return min(g.first_seen for g in self.groups)

    @property
    def last_seen(self) -> datetime:
        return max(g.last_seen for g in self.groups)

    @property
    def alert_count(self) -> int:
        return sum(len(g.alerts) for g in self.groups)

    @property
    def subjects(self) -> FrozenSet[str]:
        return frozenset(g.subject for g in self.groups)

    @property
    def detections(self) -> FrozenSet[str]:
        return frozenset(g.detection.key for g in self.groups)

    @property
    def families(self) -> FrozenSet[Family]:
        return frozenset(f for g in self.groups for f in g.families)

    @property
    def tactics(self) -> FrozenSet[str]:
        return frozenset(t for g in self.groups for t in g.tactics)


def _link(links: List[Link], first: RepeatGroup, second: RepeatGroup, link_type: LinkType, key: str) -> None:
    if first.id == second.id:
        return
    a, b = sorted((first, second), key=lambda g: g.id)
    links.append(Link(a.id, b.id, link_type, key, max(a.first_seen, b.first_seen)))


def _different_things(first: RepeatGroup, second: RepeatGroup) -> bool:
    """Two groups of one signature sharing a process are one thing that went on longer.

    A long-lived process keeps its GUID for days, so on the measured stream lineage linked
    each day's group of a noisy signature to the next one, rebuilding the multi-day
    background incidents the repeat span is there to cut. A strong link means something
    when two *different* detections share the process, session or file.
    """
    return first.detection.key != second.detection.key


def _by(groups: Iterable[RepeatGroup], key: Callable[[RepeatGroup], Iterable]) -> Dict[tuple, List[RepeatGroup]]:
    index: Dict[tuple, List[RepeatGroup]] = defaultdict(list)
    for group in groups:
        for value in key(group):
            index[value].append(group)
    return index


def _star(links: List[Link], index: Dict[tuple, List[RepeatGroup]], link_type: LinkType) -> None:
    """Link every group sharing a key to the first one that had it (one link per member, not
    per pair), skipping members of the same detection as that first one."""
    for key, members in index.items():
        members = sorted(members, key=lambda g: (g.first_seen, g.id))
        anchors: Dict[str, RepeatGroup] = {}
        for member in members:
            anchors.setdefault(member.detection.key, member)
        first, *others = anchors.values()
        for anchor in others:
            _link(links, first, anchor, link_type, str(key[-1]))


def strong_links(groups: Sequence[RepeatGroup], noise: NoiseModel) -> List[Link]:
    links: List[Link] = []
    machines = [g for g in groups if g.is_machine]
    # A process GUID names one process instance. A group links to the groups whose *own*
    # process is its process or its parent; siblings (two children of one explorer.exe,
    # every service under services.exe) are not linked through the parent they share.
    by_process = _by(machines, lambda g: [(g.customer_code, g.subject, guid) for guid in g.values(EntityType.PROCESS, Role.SUBJECT)])
    for group in machines:
        own = group.values(EntityType.PROCESS, Role.SUBJECT) | group.values(EntityType.PROCESS, Role.PARENT)
        for guid in own:
            for other in by_process.get((group.customer_code, group.subject, guid), ()):
                if _different_things(group, other):
                    _link(links, group, other, LinkType.PROCESS_LINEAGE, guid)
    _star(
        links,
        _by(machines, lambda g: [(g.customer_code, g.subject, logon) for logon in g.values(EntityType.LOGON)]),
        LinkType.LOGON_SESSION,
    )
    _star(
        links,
        _by(
            machines,
            lambda g: [(g.customer_code, g.subject, h) for h in g.values(EntityType.HASH) if not noise.hash_is_common(g.customer_code, h)],
        ),
        LinkType.SHARED_FILE,
    )
    return links


def _windowed(
    links: List[Link],
    members: List[RepeatGroup],
    window: timedelta,
    link_type: Callable[[RepeatGroup, RepeatGroup], LinkType],
    key: str,
) -> None:
    members = sorted(members, key=lambda g: (g.first_seen, g.id))
    for i, first in enumerate(members):
        for second in members[i + 1 :]:
            if second.first_seen - first.first_seen > window:
                break
            chosen = link_type(first, second)
            if chosen is not None:
                _link(links, first, second, chosen, key)


def co_occurrence_links(groups: Sequence[RepeatGroup], noise: NoiseModel, policy: LinkPolicy) -> List[Link]:
    links: List[Link] = []
    quiet = [g for g in groups if g.subject != "none" and not noise.is_noisy(g)]

    def by_subject(first: RepeatGroup, second: RepeatGroup):
        if first.detection.key == second.detection.key:
            return None
        if first.families and second.families and first.families.isdisjoint(second.families):
            return LinkType.CROSS_SOURCE
        return LinkType.ASSET_WINDOW

    for (customer, subject), members in _by(quiet, lambda g: [(g.customer_code, g.subject)]).items():
        _windowed(links, members, policy.window, by_subject, subject)

    def accounts(group: RepeatGroup) -> Set[str]:
        users = group.values(EntityType.USER, Role.SUBJECT) | group.values(EntityType.USER, Role.TARGET)
        return {
            alias
            for user in users
            for alias, strength in user_aliases(user)
            if strength is AliasStrength.STRONG and not is_shared_account(alias)
        }

    def across_assets(first: RepeatGroup, second: RepeatGroup):
        return LinkType.USER_WINDOW if first.subject != second.subject and first.is_machine and second.is_machine else None

    for (customer, account), members in _by(quiet, lambda g: [(g.customer_code, a) for a in accounts(g)]).items():
        _windowed(links, members, policy.window, across_assets, account)
    return links


def campaign_links(groups: Sequence[RepeatGroup], noise: NoiseModel, policy: LinkPolicy) -> List[Link]:
    links: List[Link] = []
    quiet = [g for g in groups if g.is_machine and not noise.is_noisy(g)]

    def other_asset(first: RepeatGroup, second: RepeatGroup):
        return LinkType.CAMPAIGN if first.subject != second.subject else None

    signature = _by(quiet, lambda g: [(g.customer_code, g.detection.key, g.actor or "")])
    for (customer, detection, actor), members in signature.items():
        _windowed(links, members, policy.campaign_window, other_asset, f"{detection} by {actor or 'unknown actor'}")
    indicators = _by(quiet, lambda g: [(g.customer_code, i) for i in group_indicators(g) if noise.indicator_is_rare(g.customer_code, i)])
    for (customer, indicator), members in indicators.items():
        _windowed(links, members, policy.campaign_window, other_asset, indicator)
    return links


def assemble(groups: Sequence[RepeatGroup], links: Iterable[Link], policy: LinkPolicy) -> Tuple[List[Incident], List[Link]]:
    """Incidents from groups and links, and the links refused by the span cap.

    Strongest links first, then earliest, so the same input always gives the same incidents.
    """
    by_id = {g.id: g for g in groups}
    parent = {g.id: g.id for g in groups}
    span = {g.id: (g.first_seen, g.last_seen) for g in groups}
    applied: Dict[int, List[Link]] = defaultdict(list)
    refused: List[Link] = []

    def find(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for link in sorted(set(links), key=lambda lk: (-lk.strength, lk.at, lk.type.value, lk.a, lk.b)):
        if link.strength is Strength.WEAK and not policy.join_weak:
            refused.append(link)
            continue
        ra, rb = find(link.a), find(link.b)
        if ra == rb:
            applied[ra].append(link)
            continue
        first = min(span[ra][0], span[rb][0])
        last = max(span[ra][1], span[rb][1])
        cap = policy.strong_incident_span if link.strength is Strength.STRONG else policy.max_incident_span
        if last - first > cap:
            refused.append(link)
            continue
        low, high = sorted((ra, rb))
        parent[high] = low
        span[low] = (first, last)
        applied[low].extend(applied.pop(high, []))
        applied[low].append(link)

    members: Dict[int, List[RepeatGroup]] = defaultdict(list)
    for group_id, group in by_id.items():
        members[find(group_id)].append(group)
    ordered = sorted(members.items(), key=lambda item: (min(g.first_seen for g in item[1]), item[0]))
    incidents = [
        Incident(number, groups_[0].customer_code, sorted(groups_, key=lambda g: (g.first_seen, g.id)), applied.get(root, []))
        for number, (root, groups_) in enumerate(ordered)
    ]
    return incidents, refused
