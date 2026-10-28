"""Incident narrative + ATT&CK coverage (pure, no I/O)."""

from datetime import timedelta

from app.correlation.domain.engine import correlate
from app.correlation.domain.entities import AlertFacts
from app.correlation.domain.narrative import humanize_duration
from app.correlation.domain.narrative import incident_headline
from app.correlation.domain.narrative import incident_narrative
from app.correlation.domain.narrative import mitre_coverage
from app.correlation.domain.scoring import score_incident
from tests.correlation_support import at
from tests.correlation_support import wazuh_event


def _incident(*specs):
    """specs: (search_id, tactics, technique, copilot_id, minute) -> the many-group incident."""
    facts = []
    for i, (sid, tac, tech, cid, minute) in enumerate(specs):
        facts.append(
            AlertFacts(
                900 + i,
                "acme",
                sid.upper(),
                at(minutes=minute),
                wazuh_event(tactics=tac, technique=tech, rule_id=str(92000 + i)),
                asset_name="WS-01",
                severity="High",
                search_id=sid,
                copilot_alert_id=cid,
            ),
        )
    result = correlate(facts, {})
    return max(result.incidents, key=lambda inc: len(inc.groups)), result


# --- duration ---------------------------------------------------------------

def test_humanize_duration_steps_through_units():
    assert humanize_duration(timedelta(seconds=5)) == "5 seconds"
    assert humanize_duration(timedelta(seconds=1)) == "1 second"
    assert humanize_duration(timedelta(minutes=20)) == "20 minutes"
    assert humanize_duration(timedelta(hours=3)) == "3 hours"
    assert humanize_duration(timedelta(days=2)) == "2 days"
    assert humanize_duration(timedelta(seconds=-10)) == "0 seconds"  # never negative


# --- MITRE coverage ---------------------------------------------------------

def test_mitre_coverage_orders_tactics_by_kill_chain_and_spans_stages():
    inc, _ = _incident(("cred-001", "Credential Access", "T1003", 5001, 0), ("lat-001", "Lateral Movement", "T1021", 5002, 20))
    cov = mitre_coverage(inc)
    assert cov.tactics == ("Credential Access", "Lateral Movement")  # kill-chain order
    assert cov.first_tactic == "Credential Access" and cov.last_tactic == "Lateral Movement"
    assert cov.stage_span == 3  # Credential Access(7) .. Lateral Movement(9)
    assert cov.reached_impact is False
    assert cov.techniques == ("T1003", "T1021")


def test_mitre_coverage_flags_impact_and_puts_unknown_tactics_last():
    inc, _ = _incident(("exfil-001", "Impact", "T1486", 6001, 0), ("weird-001", "Bogus Tactic", "T1059", 6002, 15))
    cov = mitre_coverage(inc)
    assert cov.reached_impact is True
    assert cov.tactics[-1] == "Bogus Tactic"  # unknown label sorts after known tactics
    assert cov.first_tactic == "Impact" and cov.last_tactic == "Impact"
    assert cov.stage_span == 1  # only one *known* tactic


def test_mitre_coverage_is_empty_without_tactics():
    f = AlertFacts(700, "acme", "NO TACTIC", at(0), wazuh_event(tactics="", technique=""), asset_name="WS-01", search_id="x-001")
    inc = correlate([f], {}).incidents[0]
    cov = mitre_coverage(inc)
    assert cov.tactics == () and cov.techniques == ()
    assert cov.first_tactic is None and cov.stage_span == 0 and cov.reached_impact is False


# --- narrative + headline ---------------------------------------------------

def test_incident_narrative_reads_as_one_sentence():
    inc, result = _incident(("cred-001", "Credential Access", "T1003", 5001, 0), ("lat-001", "Lateral Movement", "T1021", 5002, 20))
    score = result.scores[inc.id]
    text = incident_narrative(inc, score)
    assert text.startswith(f"[{score.band.value.upper()} {score.score}] ")
    assert "2 detections on ws-01 over 20 minutes" in text
    assert "Credential Access → Lateral Movement" in text
    assert text.endswith(".")


def test_incident_narrative_without_a_score_has_no_prefix():
    inc, _ = _incident(("cred-001", "Credential Access", "T1003", 5001, 0))
    text = incident_narrative(inc)
    assert not text.startswith("[")
    assert "1 detection on ws-01" in text


def test_incident_headline_is_short_and_banded():
    inc, result = _incident(("cred-001", "Credential Access", "T1003", 5001, 0), ("lat-001", "Lateral Movement", "T1021", 5002, 20))
    score = result.scores[inc.id]
    head = incident_headline(inc, score)
    assert head == f"[{score.band.value.upper()}] 2 detections on ws-01"
