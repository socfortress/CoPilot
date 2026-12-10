"""How much an incident deserves attention, and why: a deterministic score with its factors.

Severity alone cannot rank this stream: Wazuh levels 12-15 all map to Critical
(``severity_from_rule_level``), and 83% of the measured alert originals were level 12 or
14. What separates incidents is everything severity does not see: how many *different*
detections agree, whether separate sensor families saw it, whether it moves through ATT&CK
tactics (85% of the originals carried a technique), whether the signature is rare for this
customer, and whether it is only the fleet's background.

Every point comes with a factor naming it, so the analyst (and Talon, which is handed the
incident) sees why a score is what it is.
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from enum import Enum
from typing import Dict
from typing import FrozenSet
from typing import List
from typing import Tuple

from app.correlation.domain.followup import canonical_tactic
from app.correlation.domain.linking import Incident
from app.correlation.domain.linking import LinkType
from app.correlation.domain.linking import Strength
from app.correlation.domain.noise import NoiseClass
from app.correlation.domain.noise import NoiseModel
from app.correlation.domain.profiles import Family
from app.correlation.domain.profiles import SeedKind
from app.incidents.services.alert_severity import severity_rank


class Band(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass(frozen=True)
class ScorePolicy:
    severity_points: Dict[str, int] = field(
        default_factory=lambda: {"Critical": 30, "High": 24, "Medium": 16, "Low": 8, "Informational": 2},
    )
    #: A source that gives no severity (most non-Wazuh sources): neither punished nor trusted.
    unknown_severity: int = 16
    per_extra_detection: int = 8
    max_detections: int = 24
    per_extra_tactic: int = 10
    max_tactics: int = 30
    #: Reaching the damaging end of the kill chain is worth a bounded boost on its own — a
    #: ransomware Impact or a data-Exfiltration detection should float up even with no
    #: progression breadth (one detection), which the tactic-*count* bonus above would miss.
    late_stage: int = 12
    late_tactics: Tuple[str, ...] = ("Exfiltration", "Impact")
    per_extra_family: int = 12
    max_families: int = 24
    strong_link: int = 8
    rare: int = 10
    campaign: int = 10
    campaign_full_assets: int = 3
    edr_threat: int = 8
    critical_asset: int = 10
    all_noise: int = -30
    all_tooling: int = -20
    #: Lower bounds, highest first.
    bands: Tuple[Tuple[int, Band], ...] = ((70, Band.CRITICAL), (50, Band.HIGH), (30, Band.MEDIUM))


@dataclass(frozen=True)
class ScoreFactor:
    name: str
    points: int
    detail: str


@dataclass(frozen=True)
class IncidentScore:
    score: int
    band: Band
    factors: Tuple[ScoreFactor, ...]


def score_incident(
    incident: Incident,
    noise: NoiseModel,
    critical_assets: FrozenSet[str] = frozenset(),
    policy: ScorePolicy = ScorePolicy(),
) -> IncidentScore:
    factors: List[ScoreFactor] = []
    severity = max((g.severity for g in incident.groups), key=severity_rank, default=None)
    points = policy.severity_points.get(severity, policy.unknown_severity) if severity else policy.unknown_severity
    factors.append(ScoreFactor("severity", points, f"most severe alert: {severity or 'not given by the source'}"))

    detections = len(incident.detections)
    if detections > 1:
        bonus = min(policy.max_detections, policy.per_extra_detection * (detections - 1))
        factors.append(ScoreFactor("detections", bonus, f"{detections} different detections"))
    # Progression is tactics *different detections* add. One Wazuh rule is often mapped to
    # two tactics at once ("Defense Evasion, Privilege Escalation"); that is one step, not two.
    tactics = sorted(incident.tactics)
    added = len(tactics) - max((len(g.tactics) for g in incident.groups), default=0)
    if added > 0:
        bonus = min(policy.max_tactics, policy.per_extra_tactic * added)
        factors.append(ScoreFactor("tactics", bonus, f"ATT&CK tactics across detections: {', '.join(tactics)}"))
    # Reaching a late kill-chain stage (Exfiltration/Impact) is its own signal, not progression
    # breadth: one Impact detection (ransomware fired) warrants the boost on its own.
    late = sorted({c for t in incident.tactics for c in (canonical_tactic(t),) if c in policy.late_tactics})
    if late:
        factors.append(ScoreFactor("late_stage", policy.late_stage, f"reached a late kill-chain stage: {', '.join(late)}"))
    families = sorted(f.value for f in incident.families)
    if len(families) > 1:
        bonus = min(policy.max_families, policy.per_extra_family * (len(families) - 1))
        factors.append(ScoreFactor("sources", bonus, f"seen by {' and '.join(families)} sensors"))
    strong = sorted({link.type.value for link in incident.links if link.strength is Strength.STRONG})
    if strong:
        factors.append(ScoreFactor("strong_link", policy.strong_link, f"linked by {', '.join(strong)}"))
    # Two assets is weak evidence of spread (one AD change logged on two domain controllers
    # looks exactly like it); three or more is the pattern a campaign leaves.
    if any(link.type is LinkType.CAMPAIGN for link in incident.links):
        assets = len(incident.subjects)
        bonus = policy.campaign if assets >= policy.campaign_full_assets else policy.campaign // 2
        factors.append(ScoreFactor("campaign", bonus, f"the same activity on {assets} assets"))

    classes = [noise.classify(g) for g in incident.groups]
    if NoiseClass.RARE in classes:
        factors.append(ScoreFactor("rare", policy.rare, "a detection this customer rarely sees"))
    if any(SeedKind.THREAT in g.seeds and Family.EDR in g.families for g in incident.groups):
        factors.append(ScoreFactor("edr_threat", policy.edr_threat, "an endpoint security product reported a threat"))
    if critical_assets & incident.subjects:
        factors.append(ScoreFactor("critical_asset", policy.critical_asset, "involves an asset flagged critical"))
    if classes and all(c is NoiseClass.TOOLING for c in classes):
        factors.append(ScoreFactor("tooling", policy.all_tooling, "a security or management agent doing what it does on other hosts"))
    elif classes and all(c in (NoiseClass.FLEET, NoiseClass.RECURRING, NoiseClass.TOOLING) for c in classes):
        factors.append(ScoreFactor("background", policy.all_noise, "the fleet's background: this signature fires on many assets or days"))

    score = max(0, min(100, sum(f.points for f in factors)))
    band = next((b for floor, b in policy.bands if score >= floor), Band.LOW)
    return IncidentScore(score, band, tuple(factors))
