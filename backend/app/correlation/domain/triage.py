"""The analyst worklist for a correlation run: incidents ranked by urgency — pure, no I/O.

A run produces many incidents; an analyst works them most-urgent first. This turns a
``Correlation`` into that ordered queue — the SIEM "Incident Review" view — sorted by score
band, then score, then oldest-first (an older incident of equal score has waited longer), then
incident id for a stable tie-break. Each row is a compact, JSON-safe summary (identity,
headline, band/score, subjects, span) — the full incident is fetched on click.

Pure and deterministic: it reads the incidents and their scores and returns plain dicts.
"""

from __future__ import annotations

from typing import Any
from typing import Dict
from typing import List

from app.correlation.domain.engine import Correlation
from app.correlation.domain.fingerprint import incident_fingerprint
from app.correlation.domain.narrative import incident_headline
from app.correlation.domain.scoring import Band

#: Highest first. A band an older scorer did not set sorts last.
_BAND_RANK: Dict[str, int] = {Band.CRITICAL.value: 3, Band.HIGH.value: 2, Band.MEDIUM.value: 1, Band.LOW.value: 0}


def _iso(value) -> str:
    return value.replace(microsecond=0).isoformat()


def triage_queue(correlation: Correlation) -> List[Dict[str, Any]]:
    """The run's incidents as a worklist, most urgent first (band, then score, then oldest)."""
    rows: List[Dict[str, Any]] = []
    for incident in correlation.incidents:
        score = correlation.scores.get(incident.id)
        band = score.band.value if score else None
        rows.append(
            {
                "fingerprint": incident_fingerprint(incident),
                "incident_id": incident.id,
                "customer_code": incident.customer_code,
                "band": band,
                "score": score.score if score else None,
                "headline": incident_headline(incident, score),
                "subjects": sorted(incident.subjects),
                "detection_count": len(incident.detections),
                "alert_count": incident.alert_count,
                "first_seen": _iso(incident.first_seen),
                "last_seen": _iso(incident.last_seen),
            },
        )
    rows.sort(key=lambda r: (-_BAND_RANK.get(r["band"], -1), -(r["score"] or 0), r["first_seen"], r["incident_id"]))
    return rows
