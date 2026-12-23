"""Reading one alert: its entities, what fired, its ATT&CK tactics, its actor.

Everything the later layers compare is computed here, once per alert, from the source
profiles the event matches. Values are normalized on the way in, so a value that cannot be
normalized (a host field holding an IP, a hash field holding a file name) is dropped rather
than carried as a key nothing else will ever equal.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from typing import Callable
from typing import Dict
from typing import FrozenSet
from typing import Iterable
from typing import List
from typing import Optional
from typing import Sequence
from typing import Tuple

from app.correlation.domain import normalize as n
from app.correlation.domain.entities import AlertFacts
from app.correlation.domain.entities import Entity
from app.correlation.domain.entities import EntityType
from app.correlation.domain.entities import Role
from app.correlation.domain.profiles import BUILTIN_PROFILES
from app.correlation.domain.profiles import Family
from app.correlation.domain.profiles import SeedKind
from app.correlation.domain.profiles import SourceProfile
from app.correlation.domain.profiles import lookup
from app.correlation.domain.profiles import matches
from app.correlation.domain.profiles import values_of
from app.incidents.services.alert_severity import normalize_severity
from app.incidents.services.notification_enrichment import extract_rule_level
from app.incidents.services.notification_enrichment import severity_from_rule_level

_GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
#: Tetragon's process exec_id: base64(node) ":" <timestamp> ":" <pid>. The Linux analogue of
#: a Sysmon process GUID — unique per process execution — so it serves PROCESS lineage linking.
#: base64's alphabet has no colon, so the only two colons are the separators.
_TETRAGON_EXEC_ID = re.compile(r"^[A-Za-z0-9+/=]+:\d+:\d+$")
_TECHNIQUE = re.compile(r"^T\d{4}(\.\d{3})?$")

#: Logon sessions every process of the machine's own accounts runs in: SYSTEM (0x3e7),
#: LOCAL SERVICE (0x3e5), NETWORK SERVICE (0x3e4). Linking on them would join everything
#: the operating system does.
_SYSTEM_LOGONS = frozenset({0x0, 0x3E4, 0x3E5, 0x3E7})


#: Graylog event definitions that cover many detections rather than one. "WAZUH SYSLOG LEVEL
#: ALERT" was 76% of the measured alerts and covered 12 different Wazuh rules; Acronis's two raise
#: every incident, and every kind of protection failure, under one title each.
CATCH_ALL_TITLE = re.compile(r"\bLEVEL ALERT\b|^ACRONIS (EDR INCIDENT NEW|PROTECTION COMPROMISED)$", re.IGNORECASE)


def is_catch_all(title: str) -> bool:
    return bool(CATCH_ALL_TITLE.search(title))


@dataclass(frozen=True)
class Detection:
    """What fired: the alert's title, and the rule beneath it when the source names one.

    Only a catch-all title is told apart by its rule (``by_rule``). A CoPilot Search is one
    detection however many Wazuh rules decoded the events it matched: one sudoers edit
    fired "LINUX - SUDOERS - TMP - FILE - CREATION" under four rule ids in the same second,
    and counting those as four detections made one action look like an attack chain.
    """

    title: str
    rule: str = ""
    by_rule: bool = False
    #: The CoPilot Search behind it, when known: then it *is* the detection's identity.
    search: str = ""

    @property
    def key(self) -> str:
        if self.search:
            return f"search:{self.search}"
        return f"{self.title}|{self.rule}" if self.by_rule and self.rule else self.title


@dataclass(frozen=True)
class ExtractedAlert:
    facts: AlertFacts
    profiles: Tuple[str, ...]
    family: Family
    detection: Detection
    entities: Tuple[Entity, ...]
    tactics: FrozenSet[str]
    techniques: FrozenSet[str]
    #: The process that acted, normalized (``normalize.normalize_path``), when the source says.
    actor: Optional[str]
    #: For sources that mix detections and housekeeping; None when the source has no rule.
    seed: Optional[SeedKind]
    severity: Optional[str]

    def values(self, entity_type: EntityType, *roles: Role) -> List[str]:
        """The entity values of one type, optionally only in the given roles, in reading order."""
        return [e.value for e in self.entities if e.type is entity_type and (not roles or e.role in roles)]


def _guid(value: Any) -> Optional[str]:
    text = str(value).strip().strip("{}").lower()
    return text if _GUID.match(text) and set(text) != {"0", "-"} else None


def _process_id(value: Any) -> Optional[str]:
    """A process-instance id: a Sysmon/Windows GUID, or a Tetragon exec_id (Linux).

    The Tetragon id keeps its case and is namespaced ``tetragon:<id>`` so it can never collide
    with a GUID and reads clearly in an incident. Anything else is not a process id.
    """
    guid = _guid(value)
    if guid:
        return guid
    text = str(value).strip()
    return f"tetragon:{text}" if _TETRAGON_EXEC_ID.match(text) else None


def _logon(value: Any) -> Optional[str]:
    text = str(value).strip().lower()
    try:
        number = int(text, 16) if text.startswith("0x") else int(text)
    except ValueError:
        return None
    return None if number in _SYSTEM_LOGONS else hex(number)


def normalized_values(entity_type: EntityType, raw: Any, namespace: Optional[str] = None) -> List[str]:
    """The normalized form(s) of one raw value; empty when it is not a valid value of that type."""
    if entity_type is EntityType.HASH:
        return [f"{kind}:{digest}" for kind, digest in n.normalize_hashes(raw)]
    if entity_type is EntityType.EDR_ID:
        text = str(raw).strip().strip("{}").lower()
        return [f"{namespace}:{text}" if namespace else text] if text else []
    normalizer = {
        EntityType.HOST: n.normalize_host,
        EntityType.IP: n.normalize_ip,
        EntityType.MAC: n.normalize_mac,
        EntityType.USER: n.normalize_user,
        EntityType.DOMAIN: n.normalize_domain,
        EntityType.IMAGE: n.normalize_path,
        EntityType.PROCESS: _process_id,
        EntityType.LOGON: _logon,
    }[entity_type]
    value = normalizer(raw)
    return [value] if value else []


def _first(event, profiles: Sequence[SourceProfile], attribute: str, split: bool = False) -> Optional[str]:
    for profile in profiles:
        for field in getattr(profile, attribute):
            for value in values_of(event, field, split):
                return str(value).strip()
    return None


def _union(event, profiles: Iterable[SourceProfile], attribute: str) -> List[str]:
    return [str(value).strip() for profile in profiles for field in getattr(profile, attribute) for value in values_of(event, field, True)]


def _seed(event, profiles: Sequence[SourceProfile]) -> Optional[SeedKind]:
    for profile in profiles:
        if not profile.seed:
            continue
        text = next((str(lookup(event, field)) for field in profile.seed.fields if lookup(event, field) is not None), "")
        if re.search(profile.seed.threat, text, re.IGNORECASE):
            return SeedKind.THREAT
        if profile.seed.policy and re.search(profile.seed.policy, text, re.IGNORECASE):
            return SeedKind.POLICY
        return SeedKind.OPS
    return None


def extract(
    facts: AlertFacts,
    profiles: Sequence[SourceProfile] = BUILTIN_PROFILES,
    by_rule: Callable[[str], bool] = is_catch_all,
) -> ExtractedAlert:
    """``by_rule`` says which titles are told apart by their rule (see ``Detection``)."""
    event = facts.event
    title = " ".join(facts.title.split())
    matched = [p for p in profiles if matches(p, event)]
    suppressed = {name for p in matched for name in p.suppresses}
    active = sorted((p for p in matched if p.name not in suppressed), key=lambda p: -p.priority)

    entities: Dict[Tuple[EntityType, str, Role], Entity] = {}

    def add(entity_type: EntityType, raw: Any, role: Role, field: str, namespace: Optional[str] = None) -> None:
        for value in normalized_values(entity_type, raw, namespace):
            entities.setdefault((entity_type, value, role), Entity(entity_type, value, role, field))

    # The asset CoPilot picked at ingest comes first: it is what the analyst sees on the alert.
    if facts.asset_name:
        add(EntityType.HOST, facts.asset_name, Role.SUBJECT, "asset_name")
    for profile in active:
        for rule in profile.fields:
            for raw in values_of(event, rule.field, rule.split):
                add(rule.type, raw, rule.role, rule.field, rule.namespace)

    techniques = {t.upper() for t in _union(event, active, "technique_fields")}
    actor = next(
        (path for p in active for field in p.actor_fields for raw in values_of(event, field) if (path := n.normalize_path(raw))),
        None,
    )
    return ExtractedAlert(
        facts=facts,
        profiles=tuple(p.name for p in active),
        family=next((p.family for p in active if p.family is not Family.UNKNOWN), Family.UNKNOWN),
        detection=Detection(
            title=title,
            rule=_first(event, active, "detection_fields") or "",
            by_rule=by_rule(title),
            search=(facts.search_id or "").strip(),
        ),
        entities=tuple(entities.values()),
        tactics=frozenset(t for t in _union(event, active, "tactic_fields") if t),
        techniques=frozenset(t for t in techniques if _TECHNIQUE.match(t)),
        actor=actor,
        seed=_seed(event, active),
        severity=normalize_severity(facts.severity) or severity_from_rule_level(extract_rule_level(dict(event))),
    )
