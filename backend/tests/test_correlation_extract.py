"""Reading an alert: entities, detection, ATT&CK tactics and actor, one profile per source shape (no I/O)."""

from app.correlation.domain.entities import AlertFacts
from app.correlation.domain.entities import EntityType
from app.correlation.domain.entities import Role
from app.correlation.domain.extract import extract
from app.correlation.domain.profiles import Family
from app.correlation.domain.profiles import SeedKind
from tests.correlation_support import BASE
from tests.correlation_support import alert
from tests.correlation_support import office365_event
from tests.correlation_support import wazuh_event

GUID = "{11111111-2222-3333-4444-555555555555}"


def test_a_sysmon_process_access_event():
    event = wazuh_event(
        tactics="Credential Access, Defense Evasion",
        technique="T1003, T1055",
        data_win_system_eventID="10",
        data_win_eventdata_sourceImage="C:\\\\Program Files\\\\Sophos\\\\Scanner.exe",
        data_win_eventdata_sourceProcessGUID=GUID,
        data_win_eventdata_targetImage="C:\\Windows\\System32\\mstsc.exe",
        data_win_eventdata_targetProcessGUID="{99999999-2222-3333-4444-555555555555}",
    )
    a = extract(alert(event, title="WAZUH SYSLOG LEVEL ALERT"))

    assert set(a.profiles) == {"wazuh_windows", "wazuh_agent", "wazuh_rule"}
    assert a.family is Family.ENDPOINT
    assert a.values(EntityType.HOST, Role.SUBJECT) == ["ws-01"]  # asset, agent and computer name agree once normalized
    assert a.values(EntityType.EDR_ID) == ["wazuh:017"]
    assert a.values(EntityType.PROCESS, Role.SUBJECT) == ["11111111-2222-3333-4444-555555555555"]
    assert a.values(EntityType.PROCESS, Role.TARGET) == ["99999999-2222-3333-4444-555555555555"]
    assert a.actor == "c:\\program files\\sophos\\scanner.exe"
    assert a.tactics == {"Credential Access", "Defense Evasion"}  # Graylog's comma-flattened list is split
    assert a.techniques == {"T1003", "T1055"}
    assert a.severity == "Critical"  # rule level 12


def test_a_catch_all_title_is_told_apart_by_its_rule_but_a_copilot_search_is_not():
    catch_all = extract(alert(wazuh_event(rule_id="92920"), title="WAZUH SYSLOG LEVEL ALERT"))
    search = extract(alert(wazuh_event(rule_id="700070"), title="LINUX - SUDOERS - TMP - FILE - CREATION"))
    assert catch_all.detection.key == "WAZUH SYSLOG LEVEL ALERT|92920"
    assert search.detection.key == "LINUX - SUDOERS - TMP - FILE - CREATION"
    assert search.detection.rule == "700070"  # kept as detail


def test_a_copilot_search_is_identified_by_its_rule_id_whatever_its_title():
    renamed = AlertFacts(1, "acme", "testing for copilot alerts", BASE, wazuh_event(), search_id="rdp-file-created-001")
    original = AlertFacts(
        2,
        "acme",
        ".RDP - FILE - CREATED - BY - UNCOMMON - APPLICATION",
        BASE,
        wazuh_event(),
        search_id="rdp-file-created-001",
    )
    assert extract(renamed).detection.key == extract(original).detection.key == "search:rdp-file-created-001"
    assert extract(renamed).detection.title == "testing for copilot alerts"  # kept for display


def test_the_nested_wazuh_shape_is_read_too():
    event = {
        "agent": {"id": "017", "name": "WS-01", "ip": "10.0.0.5"},
        "rule": {"id": "92920", "level": 12},
        "data": {"win": {"system": {"eventID": "1"}, "eventdata": {"user": "CORP\\jdoe", "processGuid": GUID}}},
    }
    a = extract(AlertFacts(1, "acme", "X", BASE, event, asset_name=None))
    assert a.values(EntityType.HOST) == ["ws-01"]
    assert a.values(EntityType.USER) == ["jdoe"]
    assert a.values(EntityType.PROCESS) == ["11111111-2222-3333-4444-555555555555"]


def test_office365_through_the_manager_is_about_the_user_not_the_manager():
    a = extract(alert(office365_event(data_office365_Recipients="a@corp.example, b@corp.example"), title="M365 - INBOX - RULE - CREATED"))
    assert a.family is Family.CLOUD
    assert "wazuh_agent" not in a.profiles  # agent 000 is the manager
    assert a.values(EntityType.HOST) == []
    assert a.values(EntityType.USER, Role.SUBJECT) == ["jdoe@corp.example"]
    assert sorted(a.values(EntityType.USER, Role.TARGET)) == ["a@corp.example", "b@corp.example"]


def test_a_network_sensor_is_not_the_asset():
    event = {"agent_id": "021", "agent_name": "ids-sensor", "rule_id": "86601", "data_src_ip": "10.0.0.5", "data_dest_ip": "203.0.113.7"}
    a = extract(AlertFacts(1, "acme", "SURICATA ALERT", BASE, event, asset_name=None))
    assert a.family is Family.NETWORK
    assert a.values(EntityType.HOST) == []  # the Wazuh agent is the sensor, suppressed
    assert a.values(EntityType.IP, Role.SOURCE) == ["10.0.0.5"]
    assert a.values(EntityType.IP, Role.DESTINATION) == ["203.0.113.7"]


def test_edr_streams_separate_detections_from_housekeeping():
    def sophos(kind):
        event = {"sophos_endpoint_name": "WS-01", "sophos_endpoint_id": "AbC-1", "event_type": kind}
        return extract(AlertFacts(1, "acme", "SOPHOS", BASE, event, asset_name=None))

    assert sophos("Event::Endpoint::CoreDetection").seed is SeedKind.THREAT
    assert sophos("Event::Endpoint::WebControlViolation").seed is SeedKind.POLICY
    assert sophos("Event::Endpoint::UpdateSuccess").seed is SeedKind.OPS
    assert sophos("Event::Endpoint::CoreDetection").values(EntityType.EDR_ID) == ["sophos:abc-1"]

    trellix = {"MachineName": "WS-01", "AgentGUID": "{AA-BB}", "RawMACAddress": "00-1A-2B-3C-4D-5E", "ThreatCategory": "hip.bo"}
    t = extract(AlertFacts(1, "acme", "TRELLIX", BASE, trellix, asset_name=None))
    assert t.seed is SeedKind.THREAT
    assert t.values(EntityType.MAC) == ["00:1a:2b:3c:4d:5e"]
    assert t.values(EntityType.EDR_ID) == ["trellix:aa-bb"]
    trellix["ThreatCategory"] = "ops.update.end"
    assert extract(AlertFacts(1, "acme", "TRELLIX", BASE, trellix, asset_name=None)).seed is SeedKind.OPS


def test_system_logon_sessions_and_empty_values_are_not_keys():
    event = wazuh_event(
        data_win_eventdata_subjectLogonId="0x3e7",  # SYSTEM: every service runs in it
        data_win_eventdata_targetLogonId="0x2e8a1b2",
        data_win_eventdata_processGuid="{00000000-0000-0000-0000-000000000000}",
        data_win_eventdata_user="-",
        data_win_eventdata_hashes="SHA256=" + "a" * 64 + ",IMPHASH=" + "b" * 32,
    )
    a = extract(alert(event))
    assert a.values(EntityType.LOGON) == ["0x2e8a1b2"]
    assert a.values(EntityType.PROCESS) == []
    assert a.values(EntityType.USER) == []
    assert a.values(EntityType.HASH) == ["sha256:" + "a" * 64]
