"""The Graylog-event -> AlertFacts adapter, and timestamp parsing (no I/O)."""

import calendar
from datetime import datetime

from app.correlation.domain.extract import extract
from app.correlation.services.ingest import build_alert_facts
from app.correlation.services.ingest import copilot_alert_id
from app.correlation.services.ingest import is_processed_alert
from app.correlation.services.ingest import parse_timestamp


def gl_event(copilot_id="1651", rule_id="rdp-file-created-001", customer="00001", message=".RDP - FILE - CREATED"):
    return {
        "message": message,
        "timestamp": "2026-10-28 10:07:44.000",
        "origin_context": "urn:graylog:message:es:new-wazuh_104:abc123",
        "fields": {
            "ALERT_ID": "abc123",
            "ALERT_SOURCE": "WINDOWS_SYSMON",
            "CUSTOMER_CODE": customer,
            "RULE_ID": rule_id,
            "COPILOT_ALERT_ID": copilot_id,
        },
    }


ORIGINAL = {
    "timestamp": "2026-10-28 10:07:40.500",
    "agent_id": "104",
    "agent_name": "WS-01",
    "agent_ip": "10.0.0.5",
    "agent_labels_customer": "00001",
    "rule_id": "92020",
    "rule_level": "12",
    "syslog_type": "wazuh",
    "data_win_system_eventID": "11",
    "data_win_eventdata_image": "C:\\Windows\\System32\\mstsc.exe",
    "_index": "new-wazuh_104",
}


def test_the_search_id_and_copilot_alert_id_come_from_the_graylog_wrapper():
    facts = build_alert_facts(gl_event(), ORIGINAL, event_id="gl-1")
    assert facts.search_id == "rdp-file-created-001"  # RULE_ID -> which CoPilot Search fired
    assert facts.copilot_alert_id == 1651  # which CoPilot alert it became
    assert facts.customer_code == "00001"
    assert facts.asset_name == "WS-01"
    assert facts.source == "wazuh"
    assert facts.alert_id == "gl-1"
    # the original log is the event the domain reads its entities from
    assert facts.event["data_win_eventdata_image"].endswith("mstsc.exe")
    assert facts.seen_at == datetime(2026, 10, 28, 10, 7, 40, 500000)  # the original's time, not the wrapper's


def test_two_occurrences_merged_into_one_copilot_alert_share_a_detection_and_an_alert_id():
    a = extract(build_alert_facts(gl_event(copilot_id="1651"), {**ORIGINAL, "agent_name": "WS-01"}, event_id="gl-a"))
    b = extract(build_alert_facts(gl_event(copilot_id="1651"), {**ORIGINAL, "agent_name": "WS-02", "agent_id": "105"}, event_id="gl-b"))
    assert a.detection.key == b.detection.key == "search:rdp-file-created-001"
    assert a.facts.copilot_alert_id == b.facts.copilot_alert_id == 1651
    assert a.facts.alert_id != b.facts.alert_id  # but each occurrence stays distinct


def test_a_still_queued_or_skipped_event_is_not_an_alert():
    assert not is_processed_alert(gl_event(copilot_id="NONE"))
    assert not is_processed_alert(gl_event(copilot_id="SKIPPED_AGGREGATION"))
    assert is_processed_alert(gl_event(copilot_id="1651"))
    assert copilot_alert_id({"COPILOT_ALERT_ID": "NONE"}) is None
    assert copilot_alert_id({"COPILOT_ALERT_ID": "77"}) == 77


def test_a_manager_collected_event_has_no_asset():
    facts = build_alert_facts(gl_event(customer="00001"), {**ORIGINAL, "agent_id": "000", "agent_name": "wazuh-manager"}, event_id="gl-1")
    assert facts.asset_name is None  # agent 000 is the manager, not the asset


def test_the_thin_wrapper_is_enough_when_the_original_aged_out():
    facts = build_alert_facts(gl_event(), None, event_id="gl-1")
    assert facts.customer_code == "00001"
    assert facts.search_id == "rdp-file-created-001"
    assert facts.copilot_alert_id == 1651
    assert facts.asset_name is None
    assert facts.seen_at == datetime(2026, 10, 28, 10, 7, 44)  # falls back to the wrapper's time


def test_timestamp_parsing_variants():
    ref = datetime(2026, 10, 28, 10, 7, 44)
    assert parse_timestamp("2026-10-28 10:07:44") == ref
    assert parse_timestamp("2026-10-28T10:07:44.000Z") == ref
    assert parse_timestamp("2026-10-28T10:07:44.000+00:00") == ref
    assert parse_timestamp(calendar.timegm(ref.timetuple()) * 1000) == ref  # epoch ms
    assert parse_timestamp(None) is None
    assert parse_timestamp("not a time") is None
