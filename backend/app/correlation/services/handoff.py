"""The context the correlation engine hands to Talon for one incident.

The engine's job is to decide *what* is worth investigating and assemble the context; Talon is
the AI analyst that investigates it. This builds that hand-off: a compact, bounded, deterministic
payload for one incident — its identity and continuity key, a human headline and narrative, the
score with its factors, the ATT&CK coverage, the CoPilot alert ids to open, and the findings of
the follow-up hunt run around it. It is what CoPilot would attach when it calls Talon's
``/investigate`` (the engine never calls Talon itself — a guardrail — it only prepares this).

Pure: it reads the incident, its score and (optionally) its follow-up run, and returns a
JSON-safe dict. Bounded: only the follow-up searches that found something, highest first, capped.
"""

from __future__ import annotations

from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from app.correlation.domain.fingerprint import incident_fingerprint
from app.correlation.domain.linking import Incident
from app.correlation.domain.narrative import incident_headline
from app.correlation.domain.narrative import incident_narrative
from app.correlation.domain.narrative import mitre_coverage
from app.correlation.domain.scoring import IncidentScore
from app.correlation.domain.serialize import incident_copilot_alert_ids
from app.correlation.services.followup import FollowupRun

HANDOFF_SCHEMA = "correlation.handoff.v1"


def _iso(value) -> str:
    return value.replace(microsecond=0).isoformat()


def _followup_summary(run: Optional[FollowupRun], cap: int) -> Optional[Dict[str, Any]]:
    if run is None:
        return None
    hits = sorted((r for r in run.results if r.hits > 0), key=lambda r: -r.hits)
    return {
        "scope": run.scope,
        "seeds": list(run.seeds),
        "searches_run": len(run.results),
        "searches_with_hits": len(hits),
        "top_findings": [
            {
                "name": r.candidate.name,
                "source": r.candidate.source,
                "reason": r.candidate.reason,
                "query": r.query,
                "hits": r.hits,
                "sample": r.samples[0] if r.samples else None,
            }
            for r in hits[:cap]
        ],
    }


def build_handoff(
    incident: Incident,
    score: Optional[IncidentScore] = None,
    *,
    followup: Optional[FollowupRun] = None,
    run_id: Optional[str] = None,
    max_findings: int = 10,
) -> Dict[str, Any]:
    """The Talon hand-off payload for one incident (JSON-safe, bounded, deterministic)."""
    coverage = mitre_coverage(incident)
    factors: List[Dict[str, Any]] = [{"name": f.name, "points": f.points, "detail": f.detail} for f in (score.factors if score else ())]
    return {
        "schema": HANDOFF_SCHEMA,
        "run_id": run_id,
        "fingerprint": incident_fingerprint(incident),
        "incident_id": incident.id,
        "customer_code": incident.customer_code,
        "headline": incident_headline(incident, score),
        "narrative": incident_narrative(incident, score),
        "score": score.score if score else None,
        "band": score.band.value if score else None,
        "score_factors": factors,
        "first_seen": _iso(incident.first_seen),
        "last_seen": _iso(incident.last_seen),
        "alert_count": incident.alert_count,
        "subjects": sorted(incident.subjects),
        "detections": sorted(incident.detections),
        "copilot_alert_ids": incident_copilot_alert_ids(incident),
        "mitre": {
            "tactics": list(coverage.tactics),
            "techniques": list(coverage.techniques),
            "first_tactic": coverage.first_tactic,
            "last_tactic": coverage.last_tactic,
            "stage_span": coverage.stage_span,
            "reached_impact": coverage.reached_impact,
        },
        "followup": _followup_summary(followup, max_findings),
    }
