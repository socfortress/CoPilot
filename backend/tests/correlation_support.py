"""Builders for the correlation engine's unit tests: events in the flat shape the SOCFortress
pipelines produce (Graylog's naming, lists flattened to comma-separated strings)."""

import itertools
from datetime import datetime
from datetime import timedelta

from app.correlation.domain.entities import AlertFacts

BASE = datetime(2026, 10, 1, 9, 0, 0)

_ids = itertools.count(1)


def at(minutes: float = 0, hours: float = 0, days: float = 0) -> datetime:
    return BASE + timedelta(minutes=minutes, hours=hours, days=days)


def wazuh_event(
    host: str = "WS-01",
    agent_id: str = "017",
    ip: str = "10.0.0.5",
    rule_id: str = "92920",
    level: int = 12,
    tactics: str = "Credential Access",
    technique: str = "T1003",
    **fields,
) -> dict:
    """A Wazuh agent event decoded from the Windows event log (Sysmon or Security)."""
    event = {
        "agent_id": agent_id,
        "agent_name": host,
        "agent_ip": ip,
        "rule_id": rule_id,
        "rule_level": str(level),
        "rule_mitre_tactic": tactics,
        "rule_mitre_id": technique,
        "data_win_system_eventID": "1",
        "data_win_system_channel": "Microsoft-Windows-Sysmon/Operational",
        "data_win_system_computer": f"{host}.corp.example",
    }
    event.update(fields)
    return event


def office365_event(user: str = "jdoe@corp.example", rule_id: str = "91539", **fields) -> dict:
    """An Office 365 audit event, collected by the Wazuh manager (agent 000)."""
    event = {
        "agent_id": "000",
        "agent_name": "wazuh-manager",
        "rule_id": rule_id,
        "rule_level": "8",
        "data_office365_UserId": user,
        "data_office365_Operation": "Set-MsolUser",
        "data_office365_OrganizationId": "00000000-0000-0000-0000-00000000aaaa",
    }
    event.update(fields)
    return event


def alert(event: dict, title: str = "SUSPICIOUS - THING", when: datetime = BASE, customer: str = "acme", asset=...) -> AlertFacts:
    """An alert as CoPilot hands it over; ``asset`` defaults to the event's agent name, as ingest picks it."""
    if asset is ...:
        asset = event.get("agent_name") if event.get("agent_id") != "000" else None
    return AlertFacts(next(_ids), customer, title, when, event, asset_name=asset)
