"""Telling the fleet's background from what is happening now.

Measured on production: "WAZUH SYSLOG LEVEL ALERT" was 76% of all alerts, and 93% of it was
one Wazuh rule (92920, "a process accessed mstsc.exe"). Who did the accessing is what
separates noise from signal. The actors were OneDrive from a user profile, Sophos File
Scanner (8 hosts), svchost (9), the Wazuh agent itself (10), csrss and explorer (13 each),
msiexec and Sysmon. A credential stealer reading mstsc.exe would trip the same rule, with
an actor nobody else has. Noise is therefore judged per **signature** (detection + actor),
not per detection:

- ``FLEET``: the signature fires on a large share of the customer's assets, on several days;
- ``RECURRING``: it fires on many days, wherever;
- ``TOOLING``: the actor is a security or management agent doing what it does everywhere;
- ``RARE``: few assets and few days, the opposite of background;
- ``NORMAL``: everything else.

Noise is never hidden. A noisy group scores low and creates no co-occurrence or campaign
links (a rule firing all day on a host would otherwise link everything else on that host
that day), but lineage and session links still pull it into an incident.

Prevalence comes from a baseline of repeat groups: in production the trailing weeks, in a
replay the replayed window itself.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass
from enum import Enum
from typing import Dict
from typing import Iterable
from typing import Mapping
from typing import Optional
from typing import Set
from typing import Tuple

from app.correlation.domain.entities import EntityType
from app.correlation.domain.groups import RepeatGroup
from app.correlation.domain.normalize import IpScope
from app.correlation.domain.normalize import ip_scope


class NoiseClass(str, Enum):
    FLEET = "fleet"
    RECURRING = "recurring"
    TOOLING = "tooling"
    NORMAL = "normal"
    RARE = "rare"


NOISY = frozenset({NoiseClass.FLEET, NoiseClass.RECURRING, NoiseClass.TOOLING})

#: Install locations of security and management agents. Matching alone is not enough to
#: call an actor tooling: the signature must also be seen on more than one asset or on
#: several days, so a lone binary dropped into a lookalike folder still stands out.
#: Covers both Windows (``c:\program files\...``) and Linux (``\opt\crowdstrike\...``), since
#: ``normalize_path`` lowercases every actor and renders ``/`` as ``\`` — so Tetragon's Linux
#: agent binaries, the SOCFortress endpoint standard, are recognized the same way Sysmon's are.
SECURITY_TOOL_PATH = re.compile(
    r"^[a-z]:\\(program files( \(x86\))?|programdata)\\(common files\\)?(microsoft\\)?"
    r"(sophos|mcafee|trellix|fireeye|windows defender|windows defender advanced threat protection|microsoft security client|"
    r"crowdstrike|sentinelone|carbonblack|carbon black|confer|cylance|eset|kaspersky lab|symantec|trend micro|bitdefender|"
    r"malwarebytes|huntress|tanium|qualys|rapid7|tenable|ossec-agent|wazuh|velociraptor|splunkuniversalforwarder|nxlog|"
    r"elastic|osquery)(\\|$)"
    r"|^[a-z]:\\windows\\sysmon(64)?\.exe$"
    # Linux (Tetragon/eBPF, auditd) agent install roots and binaries, after normalize_path (`/`->`\`):
    r"|^\\(var\\ossec"
    r"|opt\\(sophos-spl|crowdstrike|microsoft\\mdatp|sentinelone|trellix|mcafee|trend micro|trendmicro|bitdefender|"
    r"elastic-agent|tanium|qualys|rapid7|tenable|carbonblack|osquery|velociraptor|tetragon|cilium|wazuh-agent)"
    r"|usr\\(local\\)?(bin|sbin)\\(velociraptor|osqueryd|falcon-sensor|falconctl|wazuh-[a-z]+|sentinelctl|mdatp|"
    r"tetragon|tetra|filebeat|metricbeat|auditbeat|nessusd|osqueryi))(\\|$)",
)


@dataclass(frozen=True)
class Prevalence:
    assets: int = 0
    days: int = 0
    alerts: int = 0


@dataclass(frozen=True)
class NoisePolicy:
    #: FLEET: at least this many assets, and at least ``fleet_share`` of the customer's
    #: alerting assets, on at least ``fleet_min_days`` days.
    fleet_min_assets: int = 3
    fleet_share: float = 0.2
    fleet_min_days: int = 3
    recurring_days: int = 5
    rare_max_assets: int = 2
    rare_max_days: int = 2
    #: An indicator (hash, domain, public address) on more assets than this, or on more days
    #: than ``rare_max_days``, is common and never links two assets.
    common_indicator_assets: int = 5


Signature = Tuple[str, str, str]  # (customer, detection key, actor)


def signature_of(group: RepeatGroup) -> Signature:
    return (group.customer_code, group.detection.key, group.actor or "")


def group_indicators(group: RepeatGroup) -> Set[str]:
    """What one group shares with others across assets: files, domains, public addresses."""
    indicators = {f"hash:{h}" for h in group.values(EntityType.HASH)}
    indicators |= {f"domain:{d}" for d in group.values(EntityType.DOMAIN)}
    indicators |= {f"ip:{ip}" for ip in group.values(EntityType.IP) if ip_scope(ip) is IpScope.PUBLIC}
    return indicators


class _Tally:
    def __init__(self) -> None:
        self.assets: Dict[tuple, Set[str]] = defaultdict(set)
        self.days: Dict[tuple, Set] = defaultdict(set)
        self.alerts: Dict[tuple, int] = defaultdict(int)

    def add(self, key: tuple, group: RepeatGroup) -> None:
        self.assets[key].add(group.subject)
        self.days[key].update(a.facts.seen_at.date() for a in group.alerts)
        self.alerts[key] += len(group.alerts)

    def get(self, key: tuple) -> Prevalence:
        return Prevalence(len(self.assets.get(key, ())), len(self.days.get(key, ())), self.alerts.get(key, 0))


class NoiseModel:
    def __init__(
        self,
        signatures: _Tally,
        indicators: _Tally,
        alerting_assets: Mapping[str, int],
        policy: NoisePolicy = NoisePolicy(),
    ) -> None:
        self._signatures = signatures
        self._indicators = indicators
        self._alerting_assets = alerting_assets
        self.policy = policy
        self._cache: Dict[Signature, NoiseClass] = {}

    @classmethod
    def from_groups(cls, groups: Iterable[RepeatGroup], policy: NoisePolicy = NoisePolicy()) -> "NoiseModel":
        signatures, indicators = _Tally(), _Tally()
        machines: Dict[str, Set[str]] = defaultdict(set)
        for group in groups:
            signatures.add(signature_of(group), group)
            for indicator in group_indicators(group):
                indicators.add((group.customer_code, indicator), group)
            if group.is_machine:
                machines[group.customer_code].add(group.subject)
        return cls(signatures, indicators, {c: len(a) for c, a in machines.items()}, policy)

    def prevalence(self, group: RepeatGroup) -> Prevalence:
        return self._signatures.get(signature_of(group))

    def classify(self, group: RepeatGroup) -> NoiseClass:
        signature = signature_of(group)
        if signature not in self._cache:
            self._cache[signature] = self._classify(signature, group.actor)
        return self._cache[signature]

    def _classify(self, signature: Signature, actor: Optional[str]) -> NoiseClass:
        p, policy = self._signatures.get(signature), self.policy
        if actor and SECURITY_TOOL_PATH.search(actor) and (p.assets > 1 or p.days >= policy.fleet_min_days):
            return NoiseClass.TOOLING
        fleet = max(policy.fleet_min_assets, math.ceil(policy.fleet_share * self._alerting_assets.get(signature[0], 0)))
        if p.assets >= fleet and p.days >= policy.fleet_min_days:
            return NoiseClass.FLEET
        if p.days >= policy.recurring_days:
            return NoiseClass.RECURRING
        if p.assets <= policy.rare_max_assets and p.days <= policy.rare_max_days:
            return NoiseClass.RARE
        return NoiseClass.NORMAL

    def is_noisy(self, group: RepeatGroup) -> bool:
        return self.classify(group) in NOISY

    def is_noisy_signature(self, customer_code: str, detection_key: str, actor: str) -> bool:
        """The same judgement, before any group exists (``groups.group_repeats`` asks it per alert)."""
        signature = (customer_code, detection_key, actor or "")
        if signature not in self._cache:
            self._cache[signature] = self._classify(signature, actor or None)
        return self._cache[signature] in NOISY

    def indicator_is_rare(self, customer_code: str, indicator: str) -> bool:
        """An indicator rare enough that two assets sharing it are related."""
        p = self._indicators.get((customer_code, indicator))
        return p.assets <= self.policy.common_indicator_assets and p.days <= self.policy.rare_max_days

    def hash_is_common(self, customer_code: str, digest: str) -> bool:
        """A file on many assets (powershell.exe, a fleet-wide agent) says nothing about one asset."""
        return self._indicators.get((customer_code, f"hash:{digest}")).assets > self.policy.common_indicator_assets
