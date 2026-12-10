"""A stable incident fingerprint across runs (pure, no I/O)."""

import re

from app.correlation.domain.engine import correlate
from app.correlation.domain.entities import AlertFacts
from app.correlation.domain.fingerprint import incident_fingerprint
from app.correlation.domain.serialize import incident_record
from tests.correlation_support import at
from tests.correlation_support import wazuh_event

_FP = re.compile(r"^corr-[0-9a-f]{16}$")


def _incident(host, s1, s2, *, base_minute, ids, actor=None):
    extra = {"data_win_eventdata_image": actor} if actor else {}
    f1 = AlertFacts(
        ids[0],
        "acme",
        "A",
        at(minutes=base_minute),
        wazuh_event(host=host, **extra),
        asset_name=host,
        severity="High",
        search_id=s1,
        copilot_alert_id=ids[0],
    )
    f2 = AlertFacts(
        ids[1],
        "acme",
        "B",
        at(minutes=base_minute + 10),
        wazuh_event(host=host, rule_id="92000", **extra),
        asset_name=host,
        severity="High",
        search_id=s2,
        copilot_alert_id=ids[1],
    )
    result = correlate([f1, f2], {})
    return max(result.incidents, key=lambda inc: len(inc.groups))


def test_fingerprint_format():
    inc = _incident("WS-01", "s1", "s2", base_minute=0, ids=(1, 2))
    assert _FP.match(incident_fingerprint(inc))


def test_same_shape_in_two_runs_has_the_same_fingerprint():
    # different times and alert ids, same customer+host+detections -> same identity across ticks
    run1 = _incident("WS-01", "cred-001", "lat-001", base_minute=0, ids=(10, 11))
    run2 = _incident("WS-01", "cred-001", "lat-001", base_minute=24 * 60, ids=(20, 21))
    assert incident_fingerprint(run1) == incident_fingerprint(run2)


def test_a_different_asset_or_detection_changes_the_fingerprint():
    base = _incident("WS-01", "cred-001", "lat-001", base_minute=0, ids=(1, 2))
    other_host = _incident("WS-99", "cred-001", "lat-001", base_minute=0, ids=(3, 4))
    other_det = _incident("WS-01", "cred-001", "exfil-001", base_minute=0, ids=(5, 6))
    assert incident_fingerprint(base) != incident_fingerprint(other_host)
    assert incident_fingerprint(base) != incident_fingerprint(other_det)


def test_actor_changes_the_fingerprint_unless_excluded():
    a = _incident("WS-01", "s1", "s2", base_minute=0, ids=(1, 2), actor="C:/Windows/System32/cmd.exe")
    b = _incident("WS-01", "s1", "s2", base_minute=0, ids=(3, 4), actor="C:/Windows/System32/powershell.exe")
    assert incident_fingerprint(a) != incident_fingerprint(b)
    # the same shape ignoring actors is stable
    assert incident_fingerprint(a, include_actors=False) == incident_fingerprint(b, include_actors=False)


def test_the_record_carries_the_fingerprint():
    inc = _incident("WS-01", "s1", "s2", base_minute=0, ids=(1, 2))
    record = incident_record(inc, run_id="r1")
    assert record["fingerprint"] == incident_fingerprint(inc)
    assert _FP.match(record["fingerprint"])
