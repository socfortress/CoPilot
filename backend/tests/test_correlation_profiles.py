"""Profiles read the entities out of realistic, true-shape source documents (no I/O)."""

from app.correlation.domain.engine import correlate
from app.correlation.domain.entities import EntityType
from app.correlation.domain.entities import Role
from app.correlation.domain.extract import extract
from app.correlation.domain.profiles import Family
from tests.correlation_fixtures import auditd_execve_event
from tests.correlation_fixtures import facts
from tests.correlation_fixtures import office365_audit_event
from tests.correlation_fixtures import suricata_alert_event
from tests.correlation_fixtures import sysmon_eid1_event


def test_sysmon_eid1_yields_host_user_process_image_hash_and_attack():
    alert = extract(facts(sysmon_eid1_event(), title="SUSPICIOUS POWERSHELL", asset="WS-01", search_id="ps-enc-001", severity="High"))
    assert alert.family is Family.ENDPOINT
    assert "wazuh_windows" in alert.profiles
    assert any("ws-01" in h for h in alert.values(EntityType.HOST))
    assert "jdoe" in alert.values(EntityType.USER)  # CORP\jdoe -> jdoe
    assert alert.values(EntityType.PROCESS, Role.SUBJECT) == ["a1b2c3d4-0001-0000-0000-000000000001"]
    assert alert.values(EntityType.PROCESS, Role.PARENT) == ["a1b2c3d4-0000-0000-0000-000000000000"]
    assert alert.actor and "powershell" in alert.actor.lower()
    assert any("powershell" in img.lower() for img in alert.values(EntityType.IMAGE))
    assert any(h.startswith("sha256:") for h in alert.values(EntityType.HASH))
    assert alert.values(EntityType.LOGON)  # a real (non-system) logon session was read
    assert alert.tactics == frozenset({"Execution"})
    assert alert.techniques == frozenset({"T1059.001"})


def test_office365_audit_yields_user_and_client_ip_no_host():
    alert = extract(facts(office365_audit_event(), title="O365 ADD MEMBER TO ROLE", asset=None, search_id="o365-role-001", severity="Medium"))
    assert alert.family is Family.CLOUD
    assert "office365" in alert.profiles
    assert "wazuh_agent" not in alert.profiles  # agent 000 (the manager) is excluded
    assert any("jdoe" in u for u in alert.values(EntityType.USER))
    assert "203.0.113.10" in alert.values(EntityType.IP, Role.SOURCE)
    assert alert.values(EntityType.HOST) == []  # a cloud audit event is about an account, not a host
    assert alert.tactics == frozenset({"Persistence"})
    assert alert.techniques == frozenset({"T1098"})


def test_suricata_alert_is_network_suppresses_the_sensor_and_reads_the_signature():
    alert = extract(facts(suricata_alert_event(), title="SURICATA ET MALWARE", asset=None, search_id="suri-ssl-001"))
    assert alert.family is Family.NETWORK
    assert "suricata" in alert.profiles
    assert "wazuh_agent" not in alert.profiles  # the IDS sensor's own agent is suppressed
    assert "10.0.0.50" in alert.values(EntityType.IP, Role.SOURCE)
    assert "198.51.100.20" in alert.values(EntityType.IP, Role.DESTINATION)
    assert "cdn.evil-example.com" in alert.values(EntityType.DOMAIN, Role.DESTINATION)
    assert alert.detection.rule == "2027865"  # data_alert_signature_id


def test_auditd_execve_yields_host_and_exe_as_image_and_actor():
    alert = extract(facts(auditd_execve_event(), title="LINUX PROCESS EXECUTED", asset="web-01", search_id="audit-exec-001"))
    assert alert.family is Family.ENDPOINT
    assert "auditd" in alert.profiles  # the new profile matched
    assert any("web-01" in h for h in alert.values(EntityType.HOST))  # from the Wazuh agent
    images = alert.values(EntityType.IMAGE)
    assert images and any("curl" in img.lower() for img in images)
    assert alert.actor and "curl" in alert.actor.lower()  # exe is the actor the noise model keys on


def test_the_four_realistic_sources_flow_through_the_whole_pipeline():
    # a smoke test: lifelike events of every family correlate without error and all extract an entity
    seeds = [
        facts(sysmon_eid1_event(), title="A", asset="WS-01", search_id="s1", severity="High", alert_id=1, copilot_alert_id=1),
        facts(office365_audit_event(), title="B", asset=None, search_id="s2", severity="Medium", alert_id=2, copilot_alert_id=2),
        facts(suricata_alert_event(), title="C", asset=None, search_id="s3", alert_id=3, copilot_alert_id=3),
        facts(auditd_execve_event(), title="D", asset="web-01", search_id="s4", alert_id=4, copilot_alert_id=4),
    ]
    result = correlate(seeds, {})
    assert len(result.alerts) == 4
    assert all(a.entities for a in result.alerts)  # every realistic event extracted at least one entity
    assert result.incidents  # they group into incidents (distinct subjects -> several)
