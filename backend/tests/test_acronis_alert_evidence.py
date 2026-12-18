"""An Acronis incident's alert carries the evidence of its detections and a hash IoC.

The module puts the trigger detection's evidence and the incident's hashes on the `edr_incident`
event (`acronis_trigger_*`, `acronis_sha256s`, `acronis_ioc`); the `acronis` alert source
names those fields, so CoPilot copies them into the alert's context and takes `acronis_ioc` as its IoC:
a blocked URL's domain, or a hash.
An event from a module before that has none of them and raises the same alert, without an IoC.

No network, no database. Fictitious data only.
Run with: cd backend && python -m pytest tests/test_acronis_alert_evidence.py
"""
import asyncio
import hashlib
import os

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

from app.incidents.schema.db_operations import AlertIocValue  # noqa: E402
from app.incidents.schema.incident_alert import FieldNames  # noqa: E402
from app.incidents.services import incident_alert  # noqa: E402
from app.integrations.acronis.services import alert_source  # noqa: E402

FILE_SHA = hashlib.sha256(b"acme invoice dropper").hexdigest()
PROCESS_SHA = hashlib.sha256(b"acme powershell").hexdigest()
# The IoC field holds a value no other field has, so a pass proves it is the field CoPilot read.
IOC_SHA = hashlib.sha256(b"acme incident ioc").hexdigest()

BASE_EVENT = {
    "integration": "acronis",
    "customer_code": "ACME",
    "acronis_event_type": "edr_incident",
    "acronis_change": "new",
    "acronis_severity": "HIGH",
    "acronis_verdict": "MALICIOUS",
    "acronis_incident_short_id": 103,
    "acronis_incident_link": "https://us5-cloud.acronis.com/mc/app;group=edr/incidents/103",
    "acronis_threat_names": "Trojan.Generic",
    "acronis_detections_count": 2,
    "acronis_host_name": "WS-ACME-01",
    "acronis_event_time": "2026-12-11T09:15:02.123Z",
    "timestamp": "2026-12-11 09:15:10.000",
    "message": "Acronis EDR: new incident #103 [HIGH] MALICIOUS on WS-ACME-01",
}

EVIDENCE = {
    "acronis_trigger_threat_name": "Trojan.Generic",
    "acronis_trigger_mitre_id": "T1059.001",
    "acronis_trigger_process_name": "powershell.exe",
    "acronis_trigger_process_command_line": "powershell.exe -nop -w hidden -enc ZQBjAGgAbwA=",
    "acronis_trigger_process_sha256": PROCESS_SHA,
    "acronis_trigger_parent_process_name": "winword.exe",
    "acronis_trigger_file_name": "invoice.exe",
    "acronis_trigger_file_path": "C:\\Users\\jdoe\\Downloads\\invoice.exe",
    "acronis_trigger_file_sha256": FILE_SHA,
    "acronis_sha256s": f"{FILE_SHA}, {PROCESS_SHA}",
    "acronis_file_names": "invoice.exe",
    "acronis_process_names": "powershell.exe",
    "acronis_mitre_ids": "T1059.001",
    "acronis_trigger_process_signer": "Contoso Code Signing",
    "acronis_trigger_process_signature_valid": "true",
    "acronis_trigger_parent_process_sha256": hashlib.sha256(b"acme winword").hexdigest(),
    "acronis_md5s": hashlib.md5(b"acme invoice dropper").hexdigest(),
    "acronis_ioc": IOC_SHA,
}


def _field_names():
    return FieldNames(
        field_names=list(alert_source.ALERT_FIELDS),
        asset_name=alert_source.ASSET_FIELD,
        timefield_name=alert_source.TIMEFIELD,
        alert_title_name=alert_source.TITLE_FIELD,
        ioc_field_names=[alert_source.IOC_FIELD],
    )


def _build(event, monkeypatch):
    async def _names(syslog_type, session):
        assert syslog_type == "acronis"
        return _field_names()

    monkeypatch.setattr(incident_alert, "get_all_field_names", _names)
    return asyncio.run(incident_alert.build_alert_payload("acronis", "acronis-acme_0", "doc-1", event, session=None))


def test_an_incident_alert_carries_the_trigger_evidence_and_a_hash_ioc(monkeypatch):
    payload = _build({**BASE_EVENT, **EVIDENCE}, monkeypatch)

    for field, value in EVIDENCE.items():
        assert payload.alert_context_payload[field] == value
    assert payload.ioc_payload["ioc_value"] == IOC_SHA
    assert payload.ioc_payload["ioc_type"] == AlertIocValue.HASH
    assert payload.asset_payload == "WS-ACME-01"
    assert payload.alert_title_payload == BASE_EVENT["message"]


def test_an_incident_without_evidence_raises_an_alert_without_ioc(monkeypatch):
    payload = _build(dict(BASE_EVENT), monkeypatch)

    assert payload.ioc_payload is None
    assert payload.alert_title_payload == BASE_EVENT["message"]
    assert not [field for field in payload.alert_context_payload if field.startswith("acronis_trigger_")]


def test_a_blocked_url_alert_has_its_domain_as_ioc(monkeypatch):
    event = {
        **BASE_EVENT,
        "acronis_incident_categories": "URL_BLOCKED",
        "acronis_trigger_dest_url": "malicious.example",
        "acronis_trigger_is_blocked": "true",
        "acronis_trigger_process_sha256": PROCESS_SHA,
        "acronis_sha256s": PROCESS_SHA,
        "acronis_ioc": "malicious.example",
        "message": BASE_EVENT["message"] + ": URL blocked: malicious.example",
    }

    payload = _build(event, monkeypatch)

    assert payload.ioc_payload["ioc_value"] == "malicious.example"
    assert payload.ioc_payload["ioc_type"] == AlertIocValue.DOMAIN
    assert payload.alert_title_payload.endswith(": URL blocked: malicious.example")
    assert payload.alert_context_payload["acronis_trigger_dest_url"] == "malicious.example"


def test_the_ioc_patterns_the_acronis_module_copies_are_unchanged():
    # copilot-acronis-module copies these into services/events.py to pick an IoC CoPilot can type:
    # change both together, or a destination CoPilot can't type becomes the IoC and the alert gets none.
    from app.incidents.services import incident_alert

    assert incident_alert._DOMAIN_PATTERN.pattern == r"^(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}$"
    assert incident_alert._URL_PATTERN.pattern == r"^[a-zA-Z][a-zA-Z0-9+.-]*://\S+$"
