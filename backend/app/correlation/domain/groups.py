"""Layer 1: the same thing happening again.

A repeat group is one detection, by one actor, on one asset, within a bounded span. This is
where nearly all the reduction is: on the measured stream (13k alerts over 40 days, two
customers) asset + detection + one day turned the alerts into ~880 groups, about 15x.

The group key includes the **actor** (the process that acted), because the noise model
judges (detection, actor) pairs. Without it, a credential stealer touching mstsc.exe on a
host would land in the same group as the all-day Sophos File Scanner hits on that host for
the same rule, and be hidden by them.

A group closes after ``repeat_gap`` without a new alert and never spans more than
``repeat_max_span``. Unbounded "same host" or "within an hour of the last one" chains were
measured too, and produced multi-day groups of hundreds of alerts.
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from datetime import timedelta
from typing import Callable
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import Mapping
from typing import Optional
from typing import Set
from typing import Tuple

from app.correlation.domain.entities import EntityType
from app.correlation.domain.entities import Role
from app.correlation.domain.extract import Detection
from app.correlation.domain.extract import ExtractedAlert
from app.correlation.domain.identity import IdentityGraph
from app.correlation.domain.normalize import IpScope
from app.correlation.domain.normalize import ip_scope
from app.correlation.domain.normalize import is_mergeable_host
from app.correlation.domain.profiles import Family
from app.correlation.domain.profiles import SeedKind
from app.incidents.services.alert_severity import severity_rank

#: Subject kinds that are a machine (as opposed to an account or a bare address).
MACHINE_PREFIXES = ("host:", "edr:", "mac:")


@dataclass(frozen=True)
class GroupPolicy:
    repeat_gap: timedelta = timedelta(hours=8)
    repeat_max_span: timedelta = timedelta(hours=24)
    #: Background signatures (see ``noise``) fold much further: nobody needs a new group
    #: each day for the same scanner touching the same process. Measured on the stream, one
    #: window for everything traded signal for compression (8h/24h kept 121 signal groups at
    #: 6.7x; 72h/7d reached 16.7x but kept 107), while the medium+ incidents barely moved.
    #: Folding only the background keeps both: a rare signature that comes back still opens
    #: a new group, which is what starts the follow-up searches.
    noisy_gap: timedelta = timedelta(hours=72)
    noisy_max_span: timedelta = timedelta(days=7)
    #: How far either side of an alert's day an address sighting still counts.
    ip_slack_days: int = 1


@dataclass
class RepeatGroup:
    id: int
    customer_code: str
    #: The resolved asset (``host:<name>``), or the subject when there is no machine:
    #: ``user:<account>``, ``ip:<address>``, ``none``.
    subject: str
    #: How the subject was found: ``edr`` | ``host`` | ``mac`` | ``ip`` | ``ip_inventory`` |
    #: ``name`` (a host the identity graph does not know) | ``user`` | ``address`` | ``none``.
    subject_via: str
    detection: Detection
    actor: Optional[str]
    alerts: List[ExtractedAlert] = field(default_factory=list)

    @property
    def first_seen(self) -> datetime:
        return self.alerts[0].facts.seen_at

    @property
    def last_seen(self) -> datetime:
        return self.alerts[-1].facts.seen_at

    @property
    def is_machine(self) -> bool:
        return self.subject.startswith(MACHINE_PREFIXES)

    @property
    def families(self) -> FrozenSet[Family]:
        return frozenset(a.family for a in self.alerts if a.family is not Family.UNKNOWN)

    @property
    def tactics(self) -> FrozenSet[str]:
        return frozenset(t for a in self.alerts for t in a.tactics)

    @property
    def techniques(self) -> FrozenSet[str]:
        return frozenset(t for a in self.alerts for t in a.techniques)

    @property
    def severity(self) -> Optional[str]:
        return max((a.severity for a in self.alerts), key=severity_rank, default=None)

    @property
    def seeds(self) -> FrozenSet[SeedKind]:
        return frozenset(a.seed for a in self.alerts if a.seed)

    def values(self, entity_type: EntityType, *roles: Role) -> Set[str]:
        return {v for a in self.alerts for v in a.values(entity_type, *roles)}


def _private_ips(alert: ExtractedAlert, *roles: Role) -> List[str]:
    return [ip for ip in alert.values(EntityType.IP, *roles) if ip_scope(ip) is IpScope.PRIVATE]


def subject_of(alert: ExtractedAlert, identity: IdentityGraph, ip_slack_days: int = 1) -> Tuple[str, str]:
    """The asset an alert is about, and how it was found.

    Strongest key first: the security agent's own id, the host name, the MAC, then the
    address at that time. A host the graph does not know is still the subject, by name
    (``via="name"``): its repeats group, it just merges with no other source. With no
    machine at all, the account (Office 365) or the address (an unresolved network alert)
    is the subject.
    """
    for edr in alert.values(EntityType.EDR_ID, Role.SUBJECT):
        if asset := identity.resolve_edr(edr):
            return asset, "edr"
    hosts = alert.values(EntityType.HOST, Role.SUBJECT)
    for host in hosts:
        if asset := identity.resolve_host(host):
            return asset, "host"
    for mac in alert.values(EntityType.MAC, Role.SUBJECT):
        if asset := identity.resolve_mac(mac):
            return asset, "mac"
    # A network sensor's subject is the internal side of the flow: the source when it is
    # internal (an infected host calling out), else the destination (an attack coming in).
    if alert.family is Family.NETWORK:
        addresses = _private_ips(alert, Role.SOURCE) + _private_ips(alert, Role.DESTINATION)
    else:
        addresses = alert.values(EntityType.IP, Role.SUBJECT)
    for address in addresses:
        resolution = identity.resolve_ip(address, alert.facts.seen_at, ip_slack_days)
        if resolution.asset:
            return resolution.asset, resolution.via
    for host in hosts:
        if is_mergeable_host(host):
            return f"host:{host}", "name"
    users = alert.values(EntityType.USER, Role.SUBJECT)
    if users:
        return f"user:{users[0]}", "user"
    if addresses:
        return f"ip:{addresses[0]}", "address"
    return "none", "none"


def group_repeats(
    alerts: Iterable[ExtractedAlert],
    identities: Mapping[str, IdentityGraph],
    policy: GroupPolicy = GroupPolicy(),
    is_noisy: Optional[Callable[[str, str, str], bool]] = None,
) -> List[RepeatGroup]:
    """Repeat groups, in order of their first alert.

    ``identities`` is keyed by customer code; a customer without one gets an empty graph
    (every subject then resolves by name). ``is_noisy(customer, detection key, actor)``
    picks the signatures folded with the background window; without it every signature
    uses the regular one.
    """
    empty = IdentityGraph.empty()
    groups: List[RepeatGroup] = []
    open_groups: Dict[Tuple[str, str, str, str], RepeatGroup] = {}
    for alert in sorted(alerts, key=lambda a: (a.facts.seen_at, str(a.facts.alert_id))):
        customer = alert.facts.customer_code
        subject, via = subject_of(alert, identities.get(customer, empty), policy.ip_slack_days)
        key = (customer, subject, alert.detection.key, alert.actor or "")
        group = open_groups.get(key)
        at = alert.facts.seen_at
        noisy = bool(is_noisy and is_noisy(customer, alert.detection.key, alert.actor or ""))
        gap, span = (policy.noisy_gap, policy.noisy_max_span) if noisy else (policy.repeat_gap, policy.repeat_max_span)
        if group is None or at - group.last_seen > gap or at - group.first_seen > span:
            group = RepeatGroup(len(groups), customer, subject, via, alert.detection, alert.actor)
            groups.append(group)
            open_groups[key] = group
        group.alerts.append(alert)
    return groups
