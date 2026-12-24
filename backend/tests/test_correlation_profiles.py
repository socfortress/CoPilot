"""Profiles read the entities out of realistic, true-shape source documents (no I/O)."""

from dataclasses import replace
from datetime import timedelta

from app.correlation.domain.engine import correlate
from app.correlation.domain.entities import EntityType
from app.correlation.domain.entities import Role
from app.correlation.domain.extract import extract
from app.correlation.domain.linking import LinkType
from app.correlation.domain.pivot import ENTITY_FIELDS
from app.correlation.domain.profiles import Family
from app.correlation.domain.profiles import SeedKind
from app.correlation.services.ingest import build_alert_facts
from tests.correlation_fixtures import INVOICE_SHA256
from tests.correlation_fixtures import acronis_incident_event
from tests.correlation_fixtures import auditd_execve_event
from tests.correlation_fixtures import facts
from tests.correlation_fixtures import office365_audit_event
from tests.correlation_fixtures import suricata_alert_event
from tests.correlation_fixtures import sysmon_eid1_event
from tests.correlation_fixtures import tetragon_exec_event
from tests.correlation_fixtures import tetragon_kprobe_event
from tests.correlation_fixtures import windows_logon_4624_event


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
    alert = extract(
        facts(office365_audit_event(), title="O365 ADD MEMBER TO ROLE", asset=None, search_id="o365-role-001", severity="Medium"),
    )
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


def test_tetragon_exec_yields_host_binary_process_lineage_and_attack():
    alert = extract(facts(tetragon_exec_event(), title="TETRAGON SHELL DOWNLOAD", asset="k8s-node-1", search_id="tetra-shell-001"))
    assert alert.family is Family.ENDPOINT
    assert "tetragon" in alert.profiles
    assert any("k8s-node-1" in h for h in alert.values(EntityType.HOST))  # from the Wazuh agent
    assert any("bash" in img.lower() for img in alert.values(EntityType.IMAGE))
    assert alert.actor and "bash" in alert.actor.lower()
    # the exec_id is a process-instance id (namespaced), and the parent's is read too
    assert alert.values(EntityType.PROCESS, Role.SUBJECT) == ["tetragon:azhzLW5vZGUtMQ==:118220309478929:3909299"]
    assert alert.values(EntityType.PROCESS, Role.PARENT) == ["tetragon:azhzLW5vZGUtMQ==:118220308000000:3909000"]
    assert alert.tactics == frozenset({"Execution"})
    assert alert.techniques == frozenset({"T1059.004"})


def test_tetragon_exec_id_gives_linux_process_lineage_linking():
    # a child process (B) whose parent exec_id is the parent's (A) exec_id links by lineage
    parent = facts(
        tetragon_exec_event(data_process_exec_process_binary="/usr/bin/bash"),
        title="TETRAGON BASH",
        asset="k8s-node-1",
        search_id="tetra-bash-001",
        alert_id=1,
        copilot_alert_id=1,
    )
    child = facts(
        tetragon_exec_event(
            rule_id="100211",
            data_process_exec_process_binary="/usr/bin/curl",
            data_process_exec_process_exec_id="azhzLW5vZGUtMQ==:118220400000000:3909400",
            data_process_exec_process_parent_exec_id="azhzLW5vZGUtMQ==:118220309478929:3909299",  # == parent's own exec_id
        ),
        title="TETRAGON CURL",
        asset="k8s-node-1",
        search_id="tetra-curl-001",
        alert_id=2,
        copilot_alert_id=2,
    )
    result = correlate([parent, child], {})
    assert len(result.incidents) == 1
    link_types = {link.type for link in result.incidents[0].links}
    assert LinkType.PROCESS_LINEAGE in link_types


def test_tetragon_kprobe_reads_binary_and_exec_id():
    alert = extract(facts(tetragon_kprobe_event(), title="TETRAGON SHADOW READ", asset="k8s-node-1", search_id="tetra-shadow-001"))
    assert alert.family is Family.ENDPOINT
    assert "tetragon" in alert.profiles
    assert any("cat" in img.lower() for img in alert.values(EntityType.IMAGE))
    assert alert.actor and "cat" in alert.actor.lower()
    assert alert.values(EntityType.PROCESS, Role.SUBJECT) == ["tetragon:azhzLW5vZGUtMQ==:118220500000000:3910001"]
    assert alert.tactics == frozenset({"Credential Access"})


def test_windows_4624_logon_yields_target_user_logon_session_and_source_ip():
    alert = extract(facts(windows_logon_4624_event(), title="WINDOWS LOGON", asset="WS-01", search_id="logon-4624-001"))
    assert alert.family is Family.ENDPOINT and "wazuh_windows" in alert.profiles
    assert any("ws-01" in h for h in alert.values(EntityType.HOST))
    assert "jdoe" in alert.values(EntityType.USER, Role.TARGET)
    assert alert.values(EntityType.LOGON, Role.TARGET) == ["0x5b2a1c"]  # the session this logon created
    assert "10.0.0.88" in alert.values(EntityType.IP, Role.SOURCE)  # where the logon came from


def test_a_4624_logon_links_to_a_sysmon_process_in_that_session():
    # the Security log's targetLogonId == a Sysmon process's logonId -> LOGON_SESSION strong link
    logon = facts(
        windows_logon_4624_event(),
        title="WINDOWS LOGON",
        asset="WS-01",
        search_id="logon-4624-001",
        alert_id=1,
        copilot_alert_id=1,
    )
    proc = facts(
        sysmon_eid1_event(data_win_eventdata_logonId="0x5b2a1c"),
        title="SUSPICIOUS POWERSHELL",
        asset="WS-01",
        search_id="susp-ps-001",
        alert_id=2,
        copilot_alert_id=2,
    )
    result = correlate([logon, proc], {})
    assert len(result.incidents) == 1
    assert LinkType.LOGON_SESSION in {link.type for link in result.incidents[0].links}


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


#: What the engine gets: the Graylog event definition's title, not the one CoPilot gives the alert.
ACRONIS_TITLE = "ACRONIS EDR INCIDENT NEW"


def test_an_acronis_incident_yields_its_endpoint_user_hashes_processes_destination_and_attack():
    a = extract(facts(acronis_incident_event(), title=ACRONIS_TITLE, asset="WS-01", search_id=""))

    assert a.family is Family.EDR
    assert "acronis" in a.profiles
    assert a.values(EntityType.HOST, Role.SUBJECT) == ["ws-01"]
    assert a.values(EntityType.IP) == ["10.0.0.5"]
    assert a.values(EntityType.EDR_ID) == ["acronis:3f2b6a10-0000-4000-8000-0000000000c1"]
    assert a.values(EntityType.USER) == ["jdoe"]  # CORP\jdoe -> jdoe
    assert set(a.values(EntityType.HASH)) == {
        f"sha256:{INVOICE_SHA256}",
        "md5:097ce5761c89434367598b34fe32893b",
    }
    assert any("powershell.exe" in image for image in a.values(EntityType.IMAGE, Role.SUBJECT))
    assert any("winword.exe" in image for image in a.values(EntityType.IMAGE, Role.PARENT))
    assert a.values(EntityType.DOMAIN, Role.DESTINATION) == ["malicious.example"]
    assert a.techniques == frozenset({"T1059.001", "T1105"})
    assert a.actor and a.actor.endswith("powershell.exe")
    # The definition's title is every incident's, so the incident's number tells them apart.
    assert a.detection.rule == "103"
    assert a.detection.key == f"{ACRONIS_TITLE}|103"


def test_an_acronis_event_from_a_module_without_evidence_still_yields_its_endpoint():
    event = {
        k: v
        for k, v in acronis_incident_event().items()
        if not k.startswith(("acronis_trigger_", "acronis_sha256s", "acronis_md5s", "acronis_mitre_ids", "acronis_ioc"))
    }
    a = extract(facts(event, title=ACRONIS_TITLE, asset="WS-01", search_id=""))

    assert a.family is Family.EDR
    assert a.values(EntityType.HOST, Role.SUBJECT) == ["ws-01"]
    assert a.values(EntityType.EDR_ID) == ["acronis:3f2b6a10-0000-4000-8000-0000000000c1"]
    assert a.values(EntityType.HASH) == a.values(EntityType.USER) == a.values(EntityType.IMAGE) == []
    assert a.actor is None


def test_an_acronis_incident_or_failed_quarantine_is_a_threat_a_stopped_service_is_not():
    incident = extract(facts(acronis_incident_event(), title=ACRONIS_TITLE, asset="WS-01", search_id=""))

    def alert(kind):
        event = acronis_incident_event(acronis_event_type="alert", acronis_alert_type=kind, message="Acronis alert [CRITICAL]")
        return extract(facts(event, title="ACRONIS PROTECTION COMPROMISED", asset="WS-01", search_id=""))

    assert incident.seed is SeedKind.THREAT
    assert alert("QuarantineFailed").seed is SeedKind.THREAT  # the malware is still there
    assert alert("ProtectionServiceNotWorking").seed is SeedKind.OPS
    result = correlate([facts(acronis_incident_event(), title=ACRONIS_TITLE, asset="WS-01", search_id="", alert_id=1)], {})
    assert "edr_threat" in {f.name for f in result.scores[result.incidents[0].id].factors}


def test_an_acronis_destination_is_a_domain_or_an_ip_address():
    by_ip = extract(
        facts(acronis_incident_event(acronis_trigger_dest_url="198.51.100.7"), title=ACRONIS_TITLE, asset="WS-01", search_id=""),
    )

    assert by_ip.values(EntityType.IP, Role.DESTINATION) == ["198.51.100.7"]
    assert by_ip.values(EntityType.DOMAIN, Role.DESTINATION) == []


def test_follow_up_searches_match_acronis_host_address_and_user_fields():
    assert "acronis_host_name" in ENTITY_FIELDS[EntityType.HOST]
    assert "acronis_host_address" in ENTITY_FIELDS[EntityType.IP]
    assert "acronis_trigger_process_account" in ENTITY_FIELDS[EntityType.USER]


def test_an_acronis_system_account_is_no_user():
    event = acronis_incident_event(acronis_trigger_process_account="NT AUTHORITY\\SYSTEM")
    a = extract(facts(event, title=ACRONIS_TITLE, asset="WS-01", search_id=""))

    assert a.values(EntityType.USER) == []


# --- Acronis alerts as the engine gets them: Graylog's event definition names the alert, not CoPilot ---


def acronis_from_graylog(number, host, when, definition="ACRONIS EDR INCIDENT NEW", **overrides):
    """An Acronis alert's facts from its `gl-events` document, whose `message` is the definition's title,
    and the module's event beneath it."""
    wrapper = {"message": definition, "fields": {"CUSTOMER_CODE": "acme", "COPILOT_ALERT_ID": str(number)}}
    event = acronis_incident_event(
        **{
            "timestamp": when,
            "acronis_incident_short_id": number,
            "acronis_host_name": host,
            "acronis_host_address": f"10.0.0.{number % 250}",
            "acronis_resource_id": f"resource-{host}",
            "acronis_trigger_dest_url": f"site{number}.example",
            "acronis_sha256s": f"{number:064x}",
            "acronis_md5s": f"{number:032x}",
            **overrides,
        },
    )
    return build_alert_facts(wrapper, event, event_id=f"gl-{number}")


def acronis_protection_from_graylog(number, host, when, kind):
    """A protection alert's event: no incident number, no trigger evidence."""
    event = {
        "timestamp": when,
        "integration": "acronis",
        "customer_code": "acme",
        "acronis_event_type": "alert",
        "acronis_alert_type": kind,
        "acronis_host_name": host,
        "message": f"Acronis alert [critical] protection: {kind} on {host}",
    }
    wrapper = {"message": "ACRONIS PROTECTION COMPROMISED", "fields": {"CUSTOMER_CODE": "acme", "COPILOT_ALERT_ID": str(number)}}
    return build_alert_facts(wrapper, event, event_id=f"gl-{number}")


def score_of(result, event_id):
    incident = next(i for i in result.incidents if any(a.facts.alert_id == event_id for g in i.groups for a in g.alerts))
    return incident, result.scores[incident.id]


def test_unrelated_acronis_incidents_are_not_one_campaign():
    facts_ = [
        acronis_from_graylog(101, "WS-01", "2026-12-14 09:00:00.000"),
        acronis_from_graylog(102, "SRV-DB", "2026-12-14 15:00:00.000"),
        acronis_from_graylog(103, "LAPTOP-77", "2026-12-14 22:00:00.000"),
    ]

    assert len(correlate(facts_, {}).incidents) == 3


def test_one_malware_file_on_three_endpoints_is_still_one_acronis_campaign():
    facts_ = [
        acronis_from_graylog(n, host, f"2026-12-14 {hour}:00:00.000", acronis_sha256s=f"{7:064x}")
        for n, host, hour in ((101, "WS-01", "09"), (102, "SRV-DB", "12"), (103, "LAPTOP-77", "15"))
    ]

    assert len(correlate(facts_, {}).incidents) == 1


def test_an_acronis_incident_a_day_is_no_background_and_still_links_to_sysmon():
    facts_ = [acronis_from_graylog(100 + day, f"WS-0{day}", f"2026-12-{10 + day} 09:00:00.000") for day in range(1, 6)]
    sysmon = facts(sysmon_eid1_event(), title="SUSPICIOUS POWERSHELL", asset="WS-05", search_id="susp-ps-001", alert_id="sysmon")
    sysmon = replace(sysmon, seen_at=facts_[-1].seen_at + timedelta(minutes=10))
    result = correlate([*facts_, sysmon], {})

    assert all(score_of(result, f.alert_id)[1].score > 0 for f in facts_)
    assert score_of(result, "gl-105")[0].id == score_of(result, "sysmon")[0].id


def test_a_failed_quarantine_is_not_hidden_by_a_week_of_stopped_protection():
    stopped = [
        acronis_protection_from_graylog(200 + day, f"WS-0{day}", f"2026-12-{10 + day} 09:00:00.000", "ProtectionServiceNotWorking")
        for day in range(1, 6)
    ]
    failed = acronis_protection_from_graylog(299, "WS-05", "2026-12-15 13:00:00.000", "QuarantineFailed")
    result = correlate([*stopped, failed], {})

    assert score_of(result, "gl-299")[1].score > 0


def test_two_acronis_incidents_on_one_endpoint_are_two_detections():
    facts_ = [
        acronis_from_graylog(101, "WS-01", "2026-12-14 09:00:00.000"),
        acronis_from_graylog(102, "WS-01", "2026-12-14 11:00:00.000"),
    ]
    result = correlate(facts_, {})

    assert len({g.detection.key for i in result.incidents for g in i.groups}) == 2
