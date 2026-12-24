"""What becomes of an external scan's news (#1468): who gets it, and what a channel makes of it. The dispatch loop, the
routes and the outbox are real, on the harness of ``test_talon_ops_notifications.py``; the webhook is a recorder.

What is news, and when it is told, is in ``test_attack_surface_news.py``.
"""

import asyncio
import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from typing import Dict
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.attack_surface.services.exposure import RULES
from app.db.universal_models import NotificationDispatchLog
from app.notifications.schema.events import EntityType
from app.notifications.schema.events import NotificationEvent
from app.notifications.schema.notifications import ATTACK_SURFACE_TRIGGERS
from app.notifications.schema.notifications import DISPATCH_TRIGGERS
from app.notifications.schema.notifications import INTERNAL_ONLY_ROUTE_TRIGGERS
from app.notifications.schema.notifications import INTERNAL_TRIGGERS
from app.notifications.schema.notifications import NotificationRouteCreate
from app.notifications.schema.notifications import NotificationTrigger
from app.notifications.services import notifications as svc
from app.notifications.services.event_builders import attack_surface_exposures_event
from app.notifications.services.event_builders import attack_surface_sample_event
from app.notifications.services.event_builders import attack_surface_services_event
from app.notifications.services.payload_v1 import SCHEMA_V1
from app.notifications.services.payload_v1 import v1_envelope
from app.notifications.services.templates import sample_event
from tests.test_talon_ops_notifications import HOOK
from tests.test_talon_ops_notifications import OpsTalon
from tests.test_talon_ops_notifications import run

REPO = Path(__file__).resolve().parents[2]
SERVICES, EXPOSURES = "attack_surface_new_services", "attack_surface_new_exposures"
BOTH = pytest.mark.parametrize("trigger", [SERVICES, EXPOSURES])
PAGE = "https://copilot.example.com/attack-surface?customer=ACME"
SCAN = {"customer_code": "ACME", "run_id": "r1", "scan_id": 7, "profile": "daily", "started": "schedule", "started_by": None}


@pytest.fixture(autouse=True)
def copilots_own_address(monkeypatch):
    monkeypatch.setenv("COPILOT_URL", "https://copilot.example.com")


def sample(trigger: str) -> NotificationEvent:
    return attack_surface_sample_event(NotificationTrigger(trigger))


def place(asset: str = "192.0.2.10", port: int = 3389, returned: bool = False) -> Dict[str, Any]:
    kind = "ip" if asset[0].isdigit() else "dns_domain"
    where = {"asset": asset, "asset_kind": kind, "asset_id": 4, "service_id": 9, "port": port, "transport": "tcp"}
    return {**where, "returned": returned, "seen_at": "2026-12-24T01:10:00Z"}


def service(name: Any = "ms-wbt-server", **more: Any) -> Dict[str, Any]:
    return {**place(**more), "name": name}


def exposure(rule: str = "exposed_rdp", severity: str = "High", identified: bool = True, **more: Any) -> Dict[str, Any]:
    words = {"rule": rule, "title": RULES[rule].title, "remediation": RULES[rule].remediation}
    return {**place(**more), **words, "severity": severity, "identified": identified}


# --- who gets it -----------------------------------------------------------------------------------------


@BOTH
def test_a_customers_own_channel_never_gets_it(trigger, tmp_path, monkeypatch):
    assert ATTACK_SURFACE_TRIGGERS == {SERVICES, EXPOSURES}
    assert ATTACK_SURFACE_TRIGGERS <= INTERNAL_TRIGGERS & INTERNAL_ONLY_ROUTE_TRIGGERS & DISPATCH_TRIGGERS
    route = NotificationRouteCreate(name="ACME", trigger=trigger, channel="webhook", config={"url": HOOK}, min_severity="Informational")
    with pytest.raises(HTTPException) as refused:
        asyncio.run(svc.create_route("ACME", route, "admin", AsyncMock()))
    assert refused.value.status_code == 400 and "internal routes only" in refused.value.detail

    async def scenario(h):
        # Nor when such a route is there all the same.
        await h.add_route("ACME's channel", scope="customer", customer_code="ACME", trigger=trigger)
        response = await h.dispatch(sample(trigger))
        assert (response.routes_matched, h.webhooks) == (0, [])

    run(tmp_path, monkeypatch, OpsTalon([]), scenario)


def test_a_route_gets_what_is_severe_enough_for_it(tmp_path, monkeypatch):
    async def scenario(h):
        for trigger in (SERVICES, EXPOSURES):
            for severity in ("Medium", "High"):
                await h.add_route(f"{trigger} from {severity}", scope="internal", trigger=trigger, min_severity=severity)
        low = attack_surface_exposures_event(SCAN, [exposure("certificate_expiring", "Low")], severities={"Low": 1}, asset_count=1)
        events = (sample(SERVICES), sample(EXPOSURES), low)
        # A new service is Medium, and exposures are as severe as the worst of them.
        assert [event.severity.value for event in events] == ["Medium", "High", "Low"]
        assert [(await h.dispatch(event)).dispatched for event in events] == [1, 2, 0]
        async with h.sessions() as session:
            logged = (await session.execute(select(NotificationDispatchLog))).scalars().all()
        about = {(row.customer_code, row.entity_type, row.entity_id, row.alert_id) for row in logged if row.status == "sent"}
        assert about == {("ACME", EntityType.ATTACK_SURFACE_SCAN, 318, None)}

    run(tmp_path, monkeypatch, OpsTalon([]), scenario)


# --- what a program gets ---------------------------------------------------------------------------------


@BOTH
def test_a_webhook_gets_the_block_and_never_an_ai_report(trigger, tmp_path, monkeypatch):
    event = sample(trigger)

    async def scenario(h):
        config = {"url": HOOK, "method": "POST", "headers": None, "include_full_report": True}
        await h.add_route("SOC", scope="internal", trigger=trigger, config=config)
        await h.dispatch(event)
        return h.webhooks[0]["structured_payload"]

    payload = run(tmp_path, monkeypatch, OpsTalon([]), scenario)
    assert payload["attack_surface"] == event.context["attack_surface"]
    assert payload["schema"] == SCHEMA_V1 and payload["ai_report"] is None and "report_markdown" not in payload
    # The older keys keep their names: `alert_id` holds the scan's id, and `report_url` the page.
    assert (payload["customer_code"], payload["alert_id"], payload["alert_name"]) == ("ACME", 318, None)
    tab = "changes" if trigger == SERVICES else "exposures"
    assert payload["report_url"] == payload["attack_surface"]["page_url"] == f"{PAGE}&tab={tab}"
    envelope = v1_envelope(event, None)
    assert envelope["ai_report"] is None and envelope["attack_surface"] == event.context["attack_surface"]


def test_every_field_is_there_in_both():
    services, exposures = (sample(trigger).context["attack_surface"] for trigger in (SERVICES, EXPOSURES))
    assert list(services) == list(exposures)
    assert (services["exposures"], exposures["services"]) == ([], [])
    shared = ["asset", "asset_kind", "asset_id", "service_id", "port", "transport"]
    assert {tuple(entry) for entry in services["services"]} == {(*shared, "name", "returned", "seen_at")}
    words = ("rule", "title", "severity", "remediation", "identified", "returned", "seen_at")
    assert {tuple(entry) for entry in exposures["exposures"]} == {(*shared, *words)}


def test_the_documented_example_is_the_real_shape():
    doc = (REPO / "docs/user/notifications.md").read_text()
    section = doc[doc.index("### The `attack_surface` block") :]
    start = section.index("```json\n") + len("```json\n")
    example = json.loads(section[start : section.index("\n```", start)])
    event = sample(EXPOSURES)
    assert example["attack_surface"] == event.context["attack_surface"]
    assert list(example["attack_surface"]) == list(event.context["attack_surface"])
    shown = {"severity": event.severity.value, "summary": event.summary, "report_url": event.link_url, "alert_id": event.entity_id}
    assert {key: example[key] for key in shown} == shown
    assert example["schema"] == SCHEMA_V1 and example["ai_report"] is None
    # Every field has a row of its own in the tables above the example.
    rows = [row.split(" | ")[0] for row in section[:start].splitlines() if row.startswith("| `")]
    named = [name.strip("`") for row in rows for name in row.removeprefix("| ").split(", ")]
    block, service = event.context["attack_surface"], sample(SERVICES).context["attack_surface"]["services"][0]
    fields = {f"attack_surface.{name}" for name in block} | set(service) | set(block["exposures"][0])
    assert sorted(named) == sorted(fields)


def test_the_template_editor_lists_only_what_the_block_has():
    editor = (REPO / "frontend/src/components/notifications/templateVariables.ts").read_text()
    listed = set(re.findall(r'"context\.attack_surface\.(\w+)"', editor))
    assert listed and listed <= set(sample(SERVICES).context["attack_surface"])


# --- what a person reads ---------------------------------------------------------------------------------


def test_the_default_body_of_new_services():
    assert (
        svc._format_default_body(sample(SERVICES))
        == f"""*2 new services* — nothing answered there when a scan last looked

Customer: `ACME`
Found by: the daily scan

- `203.0.113.10`: 3389/tcp (ms-wbt-server)
- `shop.example.com`: 443/tcp (https, open again)

Open in CoPilot: {PAGE}&tab=changes"""
    )


def test_the_default_body_of_new_exposures():
    assert (
        svc._format_default_body(sample(EXPOSURES))
        == f"""*2 new exposures* — highest severity: *High*

Customer: `ACME`
Found by: the daily scan

*High* — Remote Desktop is open to the internet
- `203.0.113.10`: 3389/tcp

What to do: {RULES['exposed_rdp'].remediation}

*Medium* — {RULES['certificate_expired'].title}
- `shop.example.com`: 443/tcp

What to do: {RULES['certificate_expired'].remediation}

Open in CoPilot: {PAGE}&tab=exposures"""
    )


def test_what_belongs_together_is_listed_together():
    services = [service("ssh", port=22), service(None, port=8080, returned=True), service("http", asset="www.example.com", port=80)]
    body = svc._format_default_body(attack_surface_services_event(SCAN, services, count=3, asset_count=2))
    assert "\n- `192.0.2.10`: 22/tcp (ssh), 8080/tcp (open again)\n- `www.example.com`: 80/tcp (http)\n" in body
    exposures = [
        exposure(asset="192.0.2.10"),
        exposure(asset="192.0.2.11", returned=True),
        # The same rule, where only the port's number speaks for it.
        exposure(asset="192.0.2.12", severity="Medium", identified=False),
    ]
    event = attack_surface_exposures_event(SCAN, exposures, severities={"High": 2, "Medium": 1}, asset_count=3)
    body = svc._format_default_body(event)
    assert body.count("What to do:") == 2
    title = RULES["exposed_rdp"].title
    assert f"*High* — {title}\n- `192.0.2.10`: 3389/tcp\n- `192.0.2.11`: 3389/tcp (open again)\n\nWhat to do" in body
    assert f"*Medium* — {title}\n- `192.0.2.12`: 3389/tcp (only the port's number says so)\n\nWhat to do" in body


@pytest.mark.parametrize(
    "scan, found_by",
    [
        ({}, "The daily scan"),
        ({"profile": "sample"}, "The first sample"),
        ({"profile": "weekly"}, "The weekly scan"),
        ({"profile": "udp"}, "The UDP scan"),
        ({"profile": "udp", "started": "manual", "started_by": "Ana.B"}, "The UDP scan Ana.B started"),
        ({"started": "recheck", "started_by": "ana"}, "The check ana asked for"),
        ({"started": "recheck"}, "The check someone asked for"),
    ],
)
def test_one_thing_is_told_in_one_sentence(scan, found_by):
    one = {"count": 1, "asset_count": 1}
    event = attack_surface_services_event({**SCAN, **scan}, [service()], **one)
    assert event.subject == "Attack surface: port 3389/tcp is now open on 192.0.2.10 (ACME)"
    assert event.summary == f"{found_by} found port 3389/tcp open on 192.0.2.10."
    assert svc._format_default_body(event).startswith("*New service* — nothing answered there when a scan last looked\n")
    event = attack_surface_exposures_event({**SCAN, **scan}, [exposure()], severities={"High": 1}, asset_count=1)
    assert event.subject == "Attack surface: Remote Desktop is open to the internet on 192.0.2.10 (ACME)"
    assert event.summary == f"{found_by} found a new exposure on 192.0.2.10, port 3389/tcp: Remote Desktop is open to the internet."
    assert svc._format_default_body(event).startswith("*New exposure* — severity: *High*\n")
    assert event.link_url == f"{PAGE}&tab=exposures&asset=4"


def test_a_customers_code_is_quoted_in_the_link():
    event = attack_surface_services_event({**SCAN, "customer_code": "A&B/C"}, [service(), service(port=22)], count=2, asset_count=2)
    assert event.link_url == "https://copilot.example.com/attack-surface?customer=A%26B%2FC&tab=changes"


# --- the route form and the template editor --------------------------------------------------------------


@BOTH
def test_a_test_send_and_a_preview_show_what_a_real_one_would(trigger):
    test = svc._sample_event_for(SimpleNamespace(id=3, name="SOC", trigger=trigger, customer_code=None, created_by="lead"))
    preview = sample_event(trigger, None)
    assert test.context["attack_surface"] == preview.context["attack_surface"] == sample(trigger).context["attack_surface"]
    assert (test.entity_type, test.assignee_username) == (preview.entity_type, preview.assignee_username) == ("attack_surface_scan", None)
    assert (preview.trigger.value, preview.dedupe_key, preview.subject) == (trigger, "preview", sample(trigger).subject)
    assert test.dedupe_key.startswith("test:3:")


@BOTH
def test_a_template_reads_the_block(trigger, monkeypatch):
    monkeypatch.setattr(svc, "_branding_context", AsyncMock(return_value={}))
    source = (
        "{{ context.attack_surface.count }} by {{ context.attack_surface.found_by }}:"
        "{% for found in context.attack_surface.services + context.attack_surface.exposures %}"
        " {{ found.asset }}:{{ found.port }}{% endfor %} {{report}}"
    )
    route = SimpleNamespace(id=5, format_template=source, scope="internal", channel="webhook", template_id=None)
    message, error = asyncio.run(svc._render_body(route, sample(trigger), AsyncMock()))
    assert error is None
    assert message.body.startswith("2 by the daily scan: 203.0.113.10:3389 shop.example.com:443 ")
