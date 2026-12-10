"""The incident -> Talon hand-off payload builder (pure, no I/O)."""

import json

from app.correlation.domain.engine import correlate
from app.correlation.domain.entities import AlertFacts
from app.correlation.domain.fingerprint import incident_fingerprint
from app.correlation.domain.followup import FollowupCandidate
from app.correlation.domain.followup import Priority
from app.correlation.services.followup import FollowupResult
from app.correlation.services.followup import FollowupRun
from app.correlation.services.handoff import HANDOFF_SCHEMA
from app.correlation.services.handoff import build_handoff
from tests.correlation_support import at
from tests.correlation_support import wazuh_event


def _incident_and_score():
    f1 = AlertFacts(
        101,
        "acme",
        "CRED DUMP",
        at(0),
        wazuh_event(technique="T1003", tactics="Credential Access"),
        asset_name="WS-01",
        severity="High",
        search_id="cred-001",
        copilot_alert_id=5001,
    )
    f2 = AlertFacts(
        102,
        "acme",
        "LATERAL RDP",
        at(minutes=10),
        wazuh_event(technique="T1021", tactics="Lateral Movement", rule_id="92000"),
        asset_name="WS-01",
        severity="High",
        search_id="lat-001",
        copilot_alert_id=5002,
    )
    result = correlate([f1, f2], {})
    incident = result.incidents[0]
    return incident, result.scores[incident.id]


def _followup_run(incident_id=0):
    hit = FollowupResult(
        FollowupCandidate(
            "enrichment:cred-001:all-sysmon",
            "All Sysmon on host",
            "data_win_system_eventID:*",
            "authored",
            Priority.ENRICHMENT,
            False,
            "enrichment",
            ("host",),
            "2h",
        ),
        '(data_win_system_eventID:*) AND (agent_name:"ws-01")',
        7,
        [{"_index": "wazuh-alerts", "agent_name": "ws-01"}],
    )
    miss = FollowupResult(
        FollowupCandidate("lat-001", "Lateral RDP", "rule_id:92000", "same analytic story", Priority.STORY, False),
        '(rule_id:92000) AND (agent_name:"ws-01")',
        0,
    )
    return FollowupRun(incident_id, "acme", 'agent_name:"ws-01"', ["cred-001"], [hit, miss])


def test_handoff_carries_identity_narrative_score_mitre_and_alert_ids():
    incident, score = _incident_and_score()
    payload = build_handoff(incident, score, run_id="run-1")
    assert payload["schema"] == HANDOFF_SCHEMA
    assert payload["run_id"] == "run-1"
    assert payload["fingerprint"] == incident_fingerprint(incident)
    assert payload["customer_code"] == "acme"
    assert payload["band"] == score.band.value and payload["score"] == score.score
    assert payload["score_factors"] and {"name", "points", "detail"} <= set(payload["score_factors"][0])
    assert "Credential Access → Lateral Movement" in payload["narrative"]
    assert payload["mitre"]["tactics"] == ["Credential Access", "Lateral Movement"]
    assert payload["copilot_alert_ids"] == [5001, 5002]
    assert payload["followup"] is None  # none supplied
    assert json.loads(json.dumps(payload)) == payload  # JSON-safe


def test_handoff_summarizes_the_followup_hunt_hits_first():
    incident, score = _incident_and_score()
    payload = build_handoff(incident, score, followup=_followup_run(incident.id), run_id="run-2", max_findings=5)
    fu = payload["followup"]
    assert fu["searches_run"] == 2 and fu["searches_with_hits"] == 1
    assert fu["seeds"] == ["cred-001"]
    assert len(fu["top_findings"]) == 1  # only the one with hits
    finding = fu["top_findings"][0]
    assert finding["source"] == "enrichment" and finding["hits"] == 7
    assert finding["sample"]["agent_name"] == "ws-01"
    assert json.loads(json.dumps(payload)) == payload


def test_handoff_without_a_score_is_still_valid():
    incident, _ = _incident_and_score()
    payload = build_handoff(incident)
    assert payload["score"] is None and payload["band"] is None
    assert payload["score_factors"] == []
    assert not payload["headline"].startswith("[")  # no band prefix without a score


def test_top_findings_are_capped_and_ordered_by_hits():
    incident, score = _incident_and_score()
    results = [
        FollowupResult(FollowupCandidate(f"r{i}", f"R{i}", "q", "x", Priority.STORY, False), "q", hits)
        for i, hits in enumerate([3, 50, 0, 9, 1])
    ]
    run = FollowupRun(incident.id, "acme", 'agent_name:"ws-01"', ["cred-001"], results)
    fu = build_handoff(incident, score, followup=run, max_findings=2)["followup"]
    assert fu["searches_with_hits"] == 4  # the 0-hit one excluded
    assert [f["hits"] for f in fu["top_findings"]] == [50, 9]  # highest first, capped at 2
