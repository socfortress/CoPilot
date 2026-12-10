"""The ranked triage worklist for a run (pure, no I/O)."""

from app.correlation.domain.engine import correlate
from app.correlation.domain.scoring import Band
from app.correlation.domain.triage import rank_summaries
from app.correlation.domain.triage import triage_queue
from tests.correlation_support import alert
from tests.correlation_support import wazuh_event

_RANK = {Band.CRITICAL.value: 3, Band.HIGH.value: 2, Band.MEDIUM.value: 1, Band.LOW.value: 0}


def _three_incidents():
    # three distinct hosts + detections -> three separate incidents of differing urgency
    rows = [
        alert(wazuh_event(host="SRV-A", agent_id="1", tactics="Impact", technique="T1486", level=14), title="RANSOMWARE FILE ENCRYPTION"),
        alert(wazuh_event(host="SRV-B", agent_id="2", tactics="Execution", technique="T1059", level=5), title="BENIGN SCRIPT"),
        alert(wazuh_event(host="SRV-C", agent_id="3", tactics="Discovery", technique="T1087", level=8), title="HOST RECON"),
    ]
    return correlate(rows, {})


def test_triage_queue_has_one_row_per_incident_ranked_by_urgency():
    result = _three_incidents()
    queue = triage_queue(result)
    assert len(queue) == len(result.incidents) == 3
    # ordered by (band, score) non-increasing
    keys = [(_RANK.get(r["band"], -1), r["score"]) for r in queue]
    assert keys == sorted(keys, reverse=True)
    # the most urgent (highest score) is first
    assert queue[0]["score"] == max(r["score"] for r in queue)


def test_triage_rows_carry_identity_and_headline():
    queue = triage_queue(_three_incidents())
    top = queue[0]
    assert top["fingerprint"].startswith("corr-")
    assert {
        "incident_id",
        "customer_code",
        "band",
        "score",
        "headline",
        "subjects",
        "detection_count",
        "alert_count",
        "first_seen",
        "last_seen",
    } <= set(top)
    assert top["headline"].startswith("[")  # banded headline


def test_triage_queue_is_deterministic():
    result = _three_incidents()
    assert triage_queue(result) == triage_queue(result)


def test_equal_urgency_breaks_ties_oldest_first():
    # two identical-shape incidents on different hosts, the second seen later
    from tests.correlation_support import at

    # distinct titles so they don't collapse into one campaign incident, but equal urgency
    rows = [
        alert(wazuh_event(host="H1", agent_id="1", tactics="Discovery", technique="T1087", level=8), title="RECON ALPHA", when=at(0)),
        alert(wazuh_event(host="H2", agent_id="2", tactics="Discovery", technique="T1087", level=8), title="RECON BETA", when=at(hours=2)),
    ]
    queue = triage_queue(correlate(rows, {}))
    assert len(queue) == 2
    # same band + score -> the earlier first_seen comes first
    assert queue[0]["score"] == queue[1]["score"] and queue[0]["band"] == queue[1]["band"]
    assert queue[0]["first_seen"] <= queue[1]["first_seen"]


def test_rank_summaries_orders_stored_rows_and_does_not_mutate():
    rows = [
        {"incident_id": 0, "band": "low", "score": 10, "first_seen": "2026-10-01T09:00:00"},
        {"incident_id": 1, "band": "critical", "score": 80, "first_seen": "2026-10-01T10:00:00"},
        {"incident_id": 2, "band": "high", "score": 55, "first_seen": "2026-10-01T08:00:00"},
        {"incident_id": 3, "band": "high", "score": 55, "first_seen": "2026-10-01T07:00:00"},
    ]
    ranked = rank_summaries(rows)
    assert [r["incident_id"] for r in ranked] == [1, 3, 2, 0]  # critical, then high oldest-first, then low
    assert [r["incident_id"] for r in rows] == [0, 1, 2, 3]  # input unchanged


def test_rank_summaries_tolerates_missing_band_or_score():
    rows = [{"incident_id": 0, "score": 5, "first_seen": "x"}, {"incident_id": 1, "band": "high", "score": 50, "first_seen": "y"}]
    assert [r["incident_id"] for r in rank_summaries(rows)] == [1, 0]
