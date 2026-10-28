"""A human-readable summary of an incident, and its ATT&CK coverage — pure, no I/O.

An incident is a set of groups, links and a score with factors. An analyst (and Talon, which
is handed the incident) wants one sentence first: *what* happened, on *which* assets, over
*how long*, *how far* through the kill chain, and seen by *which* sensors. That is what a
Splunk ES "notable event" title or a SOAR summary gives; here it is derived deterministically
from the same objects the rest of the engine produces, so the summary never disagrees with the
score or the stored record.

``mitre_coverage`` turns the incident's tactics and techniques into a kill-chain view: the
tactics in order, the stage span (how many stages it reaches), and whether it has reached
Impact. Pure and matrix-free — it orders by the known ATT&CK tactic sequence
(``followup.TACTIC_ORDER``) and leaves unknown labels at the end rather than reaching for the
STIX matrix (that lives behind the detection-catalog service, which is I/O).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

from app.correlation.domain.followup import TACTIC_ORDER
from app.correlation.domain.followup import canonical_tactic
from app.correlation.domain.linking import Incident
from app.correlation.domain.scoring import IncidentScore

#: Family value -> how it reads in a sentence ("seen by the EDR and Wazuh sensors").
_FAMILY_LABEL = {
    "wazuh": "Wazuh",
    "edr": "the EDR",
    "network": "a network sensor",
    "cloud": "a cloud audit log",
    "email": "email security",
    "identity": "an identity provider",
}


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def humanize_duration(delta: timedelta) -> str:
    """A span to a coarse phrase: seconds, then minutes, then hours, then days."""
    seconds = max(0, int(delta.total_seconds()))
    if seconds < 60:
        return _plural(seconds, "second")
    minutes = seconds // 60
    if minutes < 60:
        return _plural(minutes, "minute")
    hours = minutes // 60
    if hours < 48:
        return _plural(hours, "hour")
    return _plural(hours // 24, "day")


def _tactic_index(tactic: str) -> Optional[int]:
    return TACTIC_ORDER.index(tactic) if tactic in TACTIC_ORDER else None


@dataclass(frozen=True)
class MitreCoverage:
    #: Canonical tactic names, in kill-chain order (unknown labels last, alphabetical).
    tactics: Tuple[str, ...]
    #: Technique ids across the incident's groups, sorted.
    techniques: Tuple[str, ...]
    first_tactic: Optional[str]
    last_tactic: Optional[str]
    #: How many kill-chain stages the known tactics span (last - first + 1); 0 when none known.
    stage_span: int
    reached_impact: bool


def mitre_coverage(incident: Incident) -> MitreCoverage:
    canon: List[str] = []
    seen = set()
    for raw in incident.tactics:
        tactic = canonical_tactic(raw) or str(raw)
        if tactic not in seen:
            seen.add(tactic)
            canon.append(tactic)

    def order_key(tactic: str):
        index = _tactic_index(tactic)
        return (0, index) if index is not None else (1, 0, tactic.lower())

    ordered = tuple(sorted(canon, key=order_key))
    techniques = tuple(sorted({t for group in incident.groups for t in group.techniques}))

    known = [i for i in (_tactic_index(t) for t in ordered) if i is not None]
    first = TACTIC_ORDER[min(known)] if known else None
    last = TACTIC_ORDER[max(known)] if known else None
    stage_span = (max(known) - min(known) + 1) if known else 0
    reached_impact = any(_tactic_index(t) == _tactic_index("Impact") for t in ordered)
    return MitreCoverage(ordered, techniques, first, last, stage_span, reached_impact)


def _subject_label(subject: str) -> str:
    """``host:ws-01`` -> ``ws-01``; a bare value stays as is."""
    return subject.split(":", 1)[1] if ":" in subject else subject


def _join_capped(values: List[str], cap: int, noun: str) -> str:
    """``[a, b]`` -> ``"a and b"``; over ``cap`` -> ``"N assets"``."""
    values = sorted(values)
    if not values:
        return f"no {noun}"
    if len(values) > cap:
        return _plural(len(values), noun)
    if len(values) == 1:
        return values[0]
    return ", ".join(values[:-1]) + f" and {values[-1]}"


def _families_phrase(incident: Incident) -> str:
    labels = sorted({_FAMILY_LABEL.get(f.value, f.value) for f in incident.families})
    if not labels:
        return ""
    joined = labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + f" and {labels[-1]}"
    return f"seen by {joined}"


def incident_headline(incident: Incident, score: Optional[IncidentScore] = None) -> str:
    """A short list-row title: ``[HIGH] 3 detections on ws-01``."""
    subjects = _join_capped([_subject_label(s) for s in incident.subjects], cap=2, noun="asset")
    detections = _plural(len(incident.detections), "detection")
    band = f"[{score.band.value.upper()}] " if score is not None else ""
    return f"{band}{detections} on {subjects}"


def incident_narrative(incident: Incident, score: Optional[IncidentScore] = None) -> str:
    """One deterministic sentence summarising the incident, for an analyst or for Talon."""
    subjects = _join_capped([_subject_label(s) for s in incident.subjects], cap=3, noun="asset")
    duration = humanize_duration(incident.last_seen - incident.first_seen)
    detections = _plural(len(incident.detections), "detection")
    coverage = mitre_coverage(incident)

    clause = f"{detections} on {subjects} over {duration}"
    if coverage.tactics:
        clause += ": " + " → ".join(coverage.tactics)  # A -> B -> C
    families = _families_phrase(incident)
    if families:
        clause += f"; {families}"
    sentence = clause + "."

    prefix = f"[{score.band.value.upper()} {score.score}] " if score is not None else ""
    return prefix + sentence
