"""Reading scans and what they found (#1468): the real router on a real in-memory database.

Pinned here:
- analysts and responders see their own customers, admins every one, a portal user nothing. A list that names
  another customer is empty of it, and one object of another customer is the same 404 as none;
- a list says what it was asked for: every filter, order and page;
- a list never reads the scripts' output, and a wildcard in a search is a character like any other;
- the change journal shows news, and what a first look found only when asked;
- that copilot-easm can't be asked is an answer, and nobody waits for it with a transaction open.
"""

from datetime import timedelta
from typing import Any
from typing import Dict
from typing import List

import httpx
import pytest
from sqlalchemy import event

from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.routes.inventory import inventory_router
from app.attack_surface.services import notices
from app.attack_surface.services import runner_client
from app.attack_surface.services import scans
from app.attack_surface.services import scope as scopes
from app.attack_surface.services.exposure import RULES
from app.attack_surface.services.findings import dedupe_key
from app.attack_surface.services.inventory import UNKNOWN_RULE
from tests.attack_surface_runner import SCANNER
from tests.attack_surface_runner import VERSION
from tests.attack_surface_scan_support import DAY
from tests.attack_surface_scan_support import HOUR
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import Sky
from tests.attack_surface_scan_support import asset
from tests.attack_surface_scan_support import exclusion
from tests.attack_surface_scan_support import job
from tests.attack_surface_scan_support import name
from tests.attack_surface_scan_support import run_scans
from tests.attack_surface_scan_support import seed
from tests.attack_surface_scan_support import service
from tests.attack_surface_scan_support import settings

LISTS = ("/overview", "/scans", "/assets", "/services", "/findings", "/fixes", "/events")
READS = {("GET", path) for path in ("/runner", *LISTS)} | {
    ("GET", f"/{{customer_code}}/{thing}") for thing in ("scans/{scan_id}", "assets/{asset_id}", "services/{service_id}")
}
DECISION = {"expected_version": 1}
#: What an analyst or a responder does for their own customers.
ACTIONS: Dict[Any, Any] = {
    ("POST", "/{customer_code}/scans/{scan_id}/cancel"): None,
    ("POST", "/{customer_code}/assets/{asset_id}/recheck"): None,
    ("PUT", "/{customer_code}/assets/{asset_id}/triage"): {**DECISION, "status": "investigating", "assignee": None, "note": None},
    ("PUT", "/{customer_code}/assets/{asset_id}/criticality"): {**DECISION, "criticality": "High"},
    ("PUT", "/{customer_code}/assets/{asset_id}/agents"): {**DECISION, "transport": None, "port": None, "agents": []},
}
#: What only an admin does.
ADMIN: Dict[Any, Any] = {
    ("POST", "/{customer_code}/scans"): {"profile": "daily"},
    ("POST", "/{customer_code}/assets/{asset_id}/dismiss"): {**DECISION, "reason": "not theirs"},
    ("POST", "/{customer_code}/assets/{asset_id}/restore"): DECISION,
}

CERT = "ab" * 32


def path_for(template: str, code: str = "ACME", number: int = 1) -> str:
    return template.format(customer_code=code, scan_id=number, asset_id=number, service_id=number)


def finding(asset_id: int, service_id: int, rule: str, severity: str, code: str = "ACME", **more: Any) -> AttackSurfaceFinding:
    seen = {"first_seen_at": NOW - 9 * DAY, "opened_at": NOW - DAY, "last_seen_at": NOW}
    key = dedupe_key(rule, asset_id, "tcp", service_id)
    row = {"asset_id": asset_id, "service_id": service_id, "rule": rule, "severity": severity, "dedupe_key": key}
    return AttackSurfaceFinding(customer_code=code, **{**seen, **row, **more})


def journal(asset_id: int, kind: str, code: str = "ACME", **more: Any) -> AttackSurfaceEvent:
    return AttackSurfaceEvent(customer_code=code, asset_id=asset_id, kind=kind, **{"observed_at": NOW - HOUR, "recorded_at": NOW, **more})


async def stock(sky: Sky) -> Dict[str, int]:
    """Two customers with something of everything. The assets' ids by value."""
    await sky.db.add(settings(), settings("GLOBEX"), seed("domain", "example.com"), seed("range", "192.0.2.0/28"))
    steps = [{"step": "resolve", "clue": "www.example.com leads here"}]
    found = {"seed": {"kind": "domain", "value": "example.com"}, "steps": steps}
    rows = [
        asset("192.0.2.10", criticality="High", last_checked_at=NOW, last_check_result="answered"),
        asset("192.0.2.11", first_seen_at=NOW - DAY),
        asset("198.51.100.20", scopes.RESOLVED, network={"names": ["www.example.com"], "names_total": 1}, discovery=found, edge="cloud"),
        name("www.example.com", "198.51.100.20", criticality="Critical", triage_status="expected", triage_assignee="rita"),
        name("old.example.com", gone_at=NOW - DAY),
        asset("partner.example.net", scopes.UNDECLARED_DOMAIN),
        asset("203.0.113.9", scopes.Verdict("dismissed", "outside_ranges", 40), dismissed_reason="a neighbour's"),
        asset("198.51.100.77", code="GLOBEX", last_checked_at=NOW),
    ]
    for row in rows:
        await sky.db.add(row)
    ids = {row.value: row.id for row in rows}
    known = {"identified_at": NOW - DAY, "method": "probed", "conf": 10}
    tls = {"tls_cert_sha256": CERT, "tls_not_after": NOW + 20 * DAY}
    ports = [
        service(
            ids["192.0.2.10"],
            22,
            name="ssh",
            product="OpenSSH",
            version="9.2p1",
            scripts=[{"id": "ssh-hostkey", "output": "x"}],
            **known,
        ),
        service(ids["192.0.2.10"], 3389, name="ms-wbt-server", first_seen_at=NOW - DAY, **known),
        service(ids["192.0.2.10"], 8080, state="gone", gone_at=NOW - DAY),
        service(ids["192.0.2.11"], 53, transport="udp", name="domain"),
        service(ids["198.51.100.20"], 443, name="http", product="nginx 100%_fast", tunnel="ssl", **tls, **known),
        service(ids["www.example.com"], 443, name="http", **{**tls, "tls_not_after": NOW + 5 * DAY}),
        service(ids["partner.example.net"], 443),
        service(ids["198.51.100.77"], 23, "GLOBEX", name="telnet", **known),
    ]
    for row in ports:
        await sky.db.add(row)
    ssh, rdp, web = ports[0], ports[1], ports[4]
    await sky.db.add(
        finding(ids["192.0.2.10"], rdp.id, "exposed_rdp", "high", evidence={"port": 3389}),
        finding(ids["198.51.100.20"], web.id, "certificate_expiring", "medium"),
        finding(ids["192.0.2.10"], ssh.id, "exposed_vnc", "medium", status="resolved", resolved_at=NOW),
        finding(ids["198.51.100.77"], ports[-1].id, "exposed_telnet", "high", "GLOBEX"),
    )
    return ids


# --- who may ----------------------------------------------------------------------------------------


def test_every_route_is_a_read_an_action_or_an_admin_s():
    routes = {(method, route.path) for route in inventory_router.routes for method in route.methods}
    assert routes == READS | set(ACTIONS) | set(ADMIN)


def test_a_portal_user_reaches_nothing_and_an_action_isn_t_talon_s(monkeypatch):
    async def scenario(sky):
        await stock(sky)
        await sky.db.add(job("scan", "queued"))
        before = await sky.world.written()
        for (method, template), body in {**dict.fromkeys(READS), **ACTIONS, **ADMIN}.items():
            path = path_for(template)
            assert (await sky.world.call(method, path, body, "portal")).status_code == 403, template
            assert (await sky.world.call(method, path, body, None)).status_code == 401, template
            if (method, template) not in READS:
                assert (await sky.world.call(method, path, body, "talon-analyst")).status_code == 403, template
            if (method, template) in ADMIN:
                for who in ("ana", "rita", "demoted"):
                    assert (await sky.world.call(method, path, body, who)).status_code == 403, (template, who)
        assert await sky.world.written() == before and sky.runner.asked == []

    run_scans(scenario, monkeypatch)


def test_soc_users_read_their_own_customers_objects(monkeypatch):
    async def scenario(sky):
        ids = await stock(sky)
        await sky.db.add(job("scan"), job("scan", code="GLOBEX", run_id="theirs"))
        theirs = {"scans/{}": 2, "assets/{}": ids["198.51.100.77"], "services/{}": 8}
        for template, number in theirs.items():
            path = template.format(number)
            for who in ("ana", "rita", "demoted"):
                assert (await sky.world.get(f"/ACME/{template.format(1)}", who)).status_code == 200, (template, who)
                assert (await sky.world.get(f"/GLOBEX/{path}", who)).status_code == 403, (template, who)
            for who in ("admin", "talon-analyst"):
                assert (await sky.world.get(f"/GLOBEX/{path}", who)).status_code == 200, (template, who)
            # Under the wrong customer it doesn't exist, whoever asks.
            for who in ("admin", "ana"):
                missing = await sky.world.get(f"/ACME/{path}", who)
                assert missing.status_code == 404 and missing.json() == (await sky.world.get(f"/ACME/{template.format(999)}", who)).json()
            assert (await sky.world.get(f"/NOBODY/{path}")).json()["message"] == "Customer not found"
        for (method, template), body in {**ACTIONS, **ADMIN}.items():
            if template != "/{customer_code}/scans":
                number = 2 if "scan_id" in template else ids["198.51.100.77"]
                missing = await sky.world.call(method, path_for(template, number=number), body)
                assert missing.status_code == 404, (template, missing.text)
                if (method, template) in ACTIONS:
                    assert (await sky.world.call(method, path_for(template, "GLOBEX", number), body, "ana")).status_code == 403

    run_scans(scenario, monkeypatch)


def customers_in(answer: Dict[str, Any]) -> List[str]:
    listed = next(value for value in answer.values() if isinstance(value, list))
    return sorted({row["customer_code"] for row in listed})


def test_a_list_holds_only_customers_the_caller_may_see(monkeypatch):
    async def scenario(sky):
        ids = await stock(sky)
        await sky.db.add(job("scan"), job("scan", code="GLOBEX", run_id="theirs"))
        await sky.db.add(journal(ids["192.0.2.10"], "asset_found"), journal(ids["198.51.100.77"], "asset_found", "GLOBEX"))
        for path in LISTS:

            async def seen(who: str, *codes: str) -> List[str]:
                asked = "&".join(f"customer_codes={code}" for code in codes)
                return customers_in(await sky.world.ok("GET", f"{path}?{asked}", who=who))

            assert await seen("admin") == ["ACME", "GLOBEX"], path
            assert await seen("admin", "GLOBEX") == ["GLOBEX"], path
            assert await seen("admin", "NOBODY") == [], path
            for who in ("ana", "rita"):
                assert await seen(who) == ["ACME"], path
                assert await seen(who, "GLOBEX") == [], path
                assert await seen(who, "GLOBEX", "ACME") == ["ACME"], path

    run_scans(scenario, monkeypatch)


@pytest.mark.parametrize("path", ["/assets", "/services", "/findings", "/fixes", "/events", "/scans"])
def test_a_parameter_a_list_doesn_t_know_is_refused(path, monkeypatch):
    async def scenario(sky):
        assert (await sky.world.get(f"{path}?severty=high")).status_code == 422
        for wrong in ("limit=0", "limit=201", "limit=x"):
            assert (await sky.world.get(f"{path}?{wrong}")).status_code == 422, wrong
        assert (await sky.world.get(f"{path}?limit=200")).status_code == 200

    run_scans(scenario, monkeypatch)


# --- assets -----------------------------------------------------------------------------------------


async def values(sky: Sky, query: str = "", path: str = "/assets") -> List[str]:
    """The assets a list names, in its order."""
    answer = await sky.world.ok("GET", f"{path}?customer_codes=ACME&{query}")
    listed = next(value for value in answer.values() if isinstance(value, list))
    return [row["value"] if path == "/assets" else row["asset"]["value"] for row in listed]


def test_the_assets_of_a_customer(monkeypatch):
    async def scenario(sky):
        await stock(sky)
        answer = await sky.world.ok("GET", "/assets?customer_codes=ACME", who="ana")
        # What is there and in scope, the worst first: a high finding, a medium one, then the most critical.
        assert [row["value"] for row in answer["assets"]] == ["192.0.2.10", "198.51.100.20", "www.example.com", "192.0.2.11"]
        assert answer["total"] == 4 and answer["message"] == "4 asset(s)"
        first = answer["assets"][0]
        assert (first["open_ports"], first["open_findings"]) == (2, {"critical": 0, "high": 1, "medium": 0, "low": 0, "informational": 0})
        assert (first["criticality"], first["last_checked_at"], first["version"]) == ("High", "2026-12-21T03:00:00Z", 1)
        assert "scripts" not in str(answer) and "misses" not in first

    run_scans(scenario, monkeypatch)


@pytest.mark.parametrize(
    "query, expected",
    [
        ("scope=candidate", ["partner.example.net"]),
        ("scope=dismissed", ["203.0.113.9"]),
        ("scope=candidate&scope=dismissed&sort=value", ["203.0.113.9", "partner.example.net"]),
        ("gone=true", ["old.example.com"]),
        ("kind=dns_domain", ["www.example.com"]),
        ("criticality=high&criticality=Critical", ["192.0.2.10", "www.example.com"]),
        ("criticality=not_set", ["198.51.100.20", "192.0.2.11"]),
        ("criticality=not_set,High", ["192.0.2.10", "198.51.100.20", "192.0.2.11"]),
        ("triage=expected", ["www.example.com"]),
        ("triage=untriaged&triage=investigating&kind=ip", ["192.0.2.10", "198.51.100.20", "192.0.2.11"]),
        ("assignee=rita", ["www.example.com"]),
        ("assignee=ana", []),
        ("q=192.0", ["192.0.2.10", "192.0.2.11"]),
        ("q=%20WWW%20", ["www.example.com"]),
        ("q=%25", []),
        ("q=1_2", []),
        ("sort=value", ["192.0.2.10", "192.0.2.11", "198.51.100.20", "www.example.com"]),
        ("sort=criticality", ["www.example.com", "192.0.2.10", "192.0.2.11", "198.51.100.20"]),
        ("sort=newest", ["192.0.2.11", "www.example.com", "198.51.100.20", "192.0.2.10"]),
    ],
)
def test_assets_are_filtered_and_sorted(query, expected, monkeypatch):
    async def scenario(sky):
        await stock(sky)
        assert await values(sky, query) == expected
        assert (await sky.world.ok("GET", f"/assets?customer_codes=ACME&limit=1&{query}"))["total"] == len(expected)
        # A page at a time gives the same order.
        assert [value for page in range(len(expected)) for value in await values(sky, f"{query}&limit=1&offset={page}")] == expected
        assert await values(sky, f"{query}&offset={len(expected)}") == []

    run_scans(scenario, monkeypatch)


@pytest.mark.parametrize(
    "query",
    ["criticality=urgent", "scope=all", "triage=done", "kind=host", "sort=worst", "offset=-1", f"q={'x' * 201}"],
)
def test_a_filter_that_makes_no_sense_is_a_422(query, monkeypatch):
    async def scenario(sky):
        assert (await sky.world.get(f"/assets?{query}")).status_code == 422

    run_scans(scenario, monkeypatch)


def test_an_asset_says_when_nothing_is_sent_to_it(monkeypatch):
    async def scenario(sky):
        await stock(sky)

        async def excluded() -> List[str]:
            answer = await sky.world.ok("GET", "/assets?scope=in_scope&scope=candidate&scope=dismissed&customer_codes=ACME&sort=value")
            return [row["value"] for row in answer["assets"] if row["excluded"]]

        assert await excluded() == []
        await sky.db.add(exclusion("192.0.2.10/32"), exclusion("partner.example.net"), exclusion("192.0.2.11/32", expires_at=NOW))
        assert await excluded() == ["192.0.2.10", "partner.example.net"]
        # Only www leads to this address, and it may not be asked any more.
        await sky.db.add(exclusion("www.example.com"))
        assert await excluded() == ["192.0.2.10", "198.51.100.20", "partner.example.net", "www.example.com"]
        # Another customer's exclusions say nothing about this one.
        await sky.db.add(exclusion("192.0.2.11/32", "GLOBEX"))
        assert "192.0.2.11" not in await excluded()

    run_scans(scenario, monkeypatch)


def test_an_address_only_a_dismissed_name_leads_to_isn_t_scanned_either(monkeypatch):
    async def scenario(sky):
        ids = await stock(sky)
        www, hosted = ids["www.example.com"], ids["198.51.100.20"]
        dismissed = await sky.world.ok("POST", f"/ACME/assets/{www}/dismiss", {**DECISION, "reason": "moved away"})
        assert dismissed["asset"]["excluded"] is False  # it is dismissed, which says it
        assert (await sky.world.ok("GET", f"/ACME/assets/{hosted}"))["asset"]["excluded"] is True

    run_scans(scenario, monkeypatch)


def test_an_asset_with_everything_known_about_it(monkeypatch):
    async def scenario(sky):
        ids = await stock(sky)
        host, hosted, www = ids["192.0.2.10"], ids["198.51.100.20"], ids["www.example.com"]
        await sky.db.add(
            job("scan", trigger_type="recheck", recheck_asset_id=host, run_id="first", queued_at=NOW - DAY),
            job("scan", "failed", trigger_type="recheck", recheck_asset_id=host, run_id="last", error_code="nmap_failed"),
            job("scan", trigger_type="recheck", recheck_asset_id=hosted, run_id="another's"),
        )
        found = (await sky.world.ok("GET", f"/ACME/assets/{host}", who="ana"))["asset"]
        # Open ports first, and no script's output.
        assert [(row["port"], row["state"]) for row in found["services"]] == [(22, "open"), (3389, "open"), (8080, "gone")]
        assert found["services"][0]["asset"] == {
            "id": host,
            "kind": "ip",
            "value": "192.0.2.10",
            "scope": "in_scope",
            "criticality": "High",
        }
        assert "ssh-hostkey" not in str(found)
        assert [(row["rule"], row["status"], row["port"]) for row in found["findings"]] == [
            ("exposed_rdp", "open", 3389),
            ("exposed_vnc", "resolved", 22),
        ]
        assert found["findings"][0]["title"] == RULES["exposed_rdp"].title and found["findings"][0]["remediation"]
        assert (found["open_ports"], found["open_findings"]["high"]) == (2, 1)
        assert (found["last_recheck"]["run_id"], found["last_recheck"]["error"]) == ("last", scans.ERRORS["nmap_failed"])
        assert found["related"] == []

        # An address leads to its names, and a name to its addresses.
        found = (await sky.world.ok("GET", f"/ACME/assets/{hosted}"))["asset"]
        assert [(row["id"], row["value"]) for row in found["related"]] == [(www, "www.example.com")]
        assert found["discovery"]["steps"][0]["clue"] == "www.example.com leads here"
        assert (found["scope_reason"], found["confidence"], found["edge"]) == ("resolved", 80, "cloud")
        found = (await sky.world.ok("GET", f"/ACME/assets/{www}"))["asset"]
        assert [row["id"] for row in found["related"]] == [hosted]
        assert (found["triage_status"], found["triage_assignee"], found["last_recheck"]) == ("expected", "rita", None)
        found = (await sky.world.ok("GET", f"/ACME/assets/{ids['203.0.113.9']}"))["asset"]
        assert (found["scope"], found["dismissed_reason"]) == ("dismissed", "a neighbour's")

    run_scans(scenario, monkeypatch)


# --- services ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "query, expected",
    [
        ("", [("192.0.2.10", 22), ("192.0.2.11", 53), ("198.51.100.20", 443), ("www.example.com", 443), ("192.0.2.10", 3389)]),
        ("state=gone", [("192.0.2.10", 8080)]),
        ("transport=udp", [("192.0.2.11", 53)]),
        ("port=22&port=3389", [("192.0.2.10", 22), ("192.0.2.10", 3389)]),
        (f"certificate={CERT}", [("198.51.100.20", 443), ("www.example.com", 443)]),
        ("q=openssh", [("192.0.2.10", 22)]),
        ("q=100%25_fast", [("198.51.100.20", 443)]),
        ("q=_", [("198.51.100.20", 443)]),
        ("q=www", [("www.example.com", 443)]),
        ("sort=newest&limit=1", [("192.0.2.10", 3389)]),
        ("sort=certificate&limit=3", [("www.example.com", 443), ("198.51.100.20", 443), ("192.0.2.10", 22)]),
    ],
)
def test_services_are_filtered_and_sorted(query, expected, monkeypatch):
    async def scenario(sky):
        await stock(sky)
        answer = await sky.world.ok("GET", f"/services?customer_codes=ACME&{query}", who="ana")
        # The candidate's port isn't among them: nobody has said it's the customer's.
        assert [(row["asset"]["value"], row["port"]) for row in answer["services"]] == expected
        assert answer["total"] == (5 if "limit" in query else len(expected))

    run_scans(scenario, monkeypatch)


def test_the_ports_of_one_asset_are_listed_by_its_id(monkeypatch):
    async def scenario(sky):
        ids = await stock(sky)
        assert await values(sky, f"asset_id={ids['192.0.2.10']}", "/services") == ["192.0.2.10"] * 2
        assert await values(sky, f"asset_id={ids['198.51.100.77']}", "/services") == []  # another customer's
        assert (await sky.world.get("/services?certificate=AB")).status_code == 422

    run_scans(scenario, monkeypatch)


def test_only_a_port_s_own_page_reads_the_scripts(monkeypatch):
    async def scenario(sky):
        await stock(sky)
        read: List[str] = []
        note = lambda _c, _cur, statement, *_: read.append(statement)  # noqa: E731
        event.listen(sky.db.engine.sync_engine, "before_cursor_execute", note)
        for path in ("/services", "/findings", "/assets", "/ACME/assets/1"):
            await sky.world.ok("GET", path)
        assert read and not any("scripts" in statement for statement in read)
        found = (await sky.world.ok("GET", "/ACME/services/1", who="ana"))["service"]
        assert found["scripts"] == [{"id": "ssh-hostkey", "output": "x"}]
        assert (found["asset"]["value"], found["product"], found["identified_at"]) == ("192.0.2.10", "OpenSSH", "2026-12-20T03:00:00Z")

    run_scans(scenario, monkeypatch)


# --- findings ---------------------------------------------------------------------------------------


def test_findings_come_worst_first_with_what_to_do(monkeypatch):
    async def scenario(sky):
        ids = await stock(sky)
        await sky.db.add(finding(ids["www.example.com"], 6, "certificate_weak", "medium", opened_at=NOW - 2 * DAY))
        answer = await sky.world.ok("GET", "/findings", who="ana")
        # Of the same severity, the more critical asset's.
        assert [(row["rule"], row["asset"]["value"]) for row in answer["findings"]] == [
            ("exposed_rdp", "192.0.2.10"),
            ("certificate_weak", "www.example.com"),
            ("certificate_expiring", "198.51.100.20"),
        ]
        first = answer["findings"][0]
        assert (first["transport"], first["port"], first["evidence"]) == ("tcp", 3389, {"port": 3389})
        assert (first["title"], first["remediation"]) == RULES["exposed_rdp"][:2]

        # What there is to filter by doesn't depend on what is picked.
        for query in ("", "?severity=high", "?rule=certificate_weak&severity=low"):
            counted = await sky.world.ok("GET", f"/findings{query}", who="ana")
            assert counted["severities"] == {"critical": 0, "high": 1, "medium": 2, "low": 0, "informational": 0}
            assert {entry["rule"]: entry["count"] for entry in counted["rules"]} == {
                "exposed_rdp": 1,
                "certificate_weak": 1,
                "certificate_expiring": 1,
            }
        assert await values(sky, "severity=medium", "/findings") == ["www.example.com", "198.51.100.20"]
        assert await values(sky, "severity=medium&severity=high&limit=1&offset=2", "/findings") == ["198.51.100.20"]
        assert await values(sky, "rule=exposed_rdp&rule=certificate_weak", "/findings") == ["192.0.2.10", "www.example.com"]
        assert await values(sky, "status=resolved", "/findings") == ["192.0.2.10"]
        assert await values(sky, "q=EXAMPLE", "/findings") == ["www.example.com"]
        assert await values(sky, f"asset_id={ids['198.51.100.20']}", "/findings") == ["198.51.100.20"]
        assert (await sky.world.ok("GET", "/findings?severity=high", who="ana"))["total"] == 1
        await sky.world.refused(422, UNKNOWN_RULE, "GET", "/findings?rule=exposed_rdp&rule=nonsense")

    run_scans(scenario, monkeypatch)


# --- the journal ------------------------------------------------------------------------------------


def test_the_journal_shows_news_and_pages_through_it(monkeypatch):
    async def scenario(sky):
        ids = await stock(sky)
        host, web = ids["192.0.2.10"], ids["198.51.100.20"]
        for row in (
            journal(host, "asset_found", baseline=True, recorded_at=NOW - 3 * DAY),
            journal(host, "service_found", service_id=2, detail={"port": 3389}, recorded_at=NOW - DAY),
            journal(host, "finding_opened", service_id=2, detail={"rule": "exposed_rdp", "severity": "high"}, recorded_at=NOW - DAY),
            journal(web, "criticality_changed", actor_username="ana"),
            # Stored later, by a clock that was behind.
            journal(web, "asset_gone", recorded_at=NOW - 2 * DAY),
        ):
            await sky.db.add(row)

        answer = await sky.world.ok("GET", "/events", who="ana")
        assert [(row["id"], row["kind"]) for row in answer["events"]] == [
            (4, "criticality_changed"),
            (3, "finding_opened"),
            (2, "service_found"),
            (5, "asset_gone"),
        ]
        assert answer["more"] is False
        changed, opened = answer["events"][:2]
        assert (changed["actor_username"], changed["title"], changed["asset"]["value"]) == ("ana", None, "198.51.100.20")
        assert (opened["title"], opened["detail"]["severity"], opened["service_id"]) == (RULES["exposed_rdp"].title, "high", 2)
        # Its port is its service's, which the finding doesn't name itself; an event about no port names none.
        assert [(row["transport"], row["port"]) for row in answer["events"]] == [(None, None), ("tcp", 3389), ("tcp", 3389), (None, None)]

        # A page ends anywhere, and the next one goes on from there.
        pages, before = [], ""
        for _ in range(3):
            page = await sky.world.ok("GET", f"/events?limit=2{before}", who="ana")
            pages.append(([row["id"] for row in page["events"]], page["more"]))
            before = f"&before={pages[-1][0][-1]}" if pages[-1][0] else before
        assert pages == [([4, 3], True), ([2, 5], False), ([], False)]

        async def listed(query: str) -> List[int]:
            return [row["id"] for row in (await sky.world.ok("GET", f"/events?{query}", who="ana"))["events"]]

        assert await listed("baseline=true") == [4, 3, 2, 5, 1]
        assert await listed("kind=service_found&kind=asset_gone") == [2, 5]
        assert await listed(f"asset_id={web}") == [4, 5]
        assert await listed("before=999") == []
        # Another customer's event is no place to go on from.
        await sky.db.add(journal(ids["198.51.100.77"], "asset_found", "GLOBEX"))
        assert await listed("before=6") == []

    run_scans(scenario, monkeypatch)


# --- scans ------------------------------------------------------------------------------------------


def test_scans_are_listed_as_runs_with_their_jobs(monkeypatch):
    async def scenario(sky):
        await stock(sky)
        summary = {
            "warnings": [
                {"code": "most_ports_silent", "count": 2},
                {"code": "tls_pass_failed_timeout", "count": 3},
                {"code": "from_later", "count": 1},
            ],
            "changes": {"news": {"service_found": 1}, "baseline": {}},
        }
        for row in (
            job("discover", run_id="one", queued_at=NOW - 2 * DAY, status_changed_at=NOW - 2 * DAY),
            job("scan", "failed", run_id="one", error_code="nmap_failed", status_changed_at=NOW - DAY),
            job("discover", run_id="two", trigger_type="manual", requested_by_username="admin"),
            # A re-check that began and ended between the other run's jobs.
            job("scan", run_id="three", trigger_type="recheck", recheck_asset_id=1, requested_by_username="ana"),
            job("scan", "running", run_id="two", summary=summary, progress={"step": "services", "percent": 40.0}, trigger_type="manual"),
        ):
            await sky.db.add(row)
        answer = await sky.world.ok("GET", "/scans", who="ana")
        assert [(run["run_id"], run["id"], run["outcome"], [job["id"] for job in run["jobs"]]) for run in answer["runs"]] == [
            ("three", 4, "done", [4]),
            ("two", 3, "active", [3, 5]),
            ("one", 1, "failed", [1, 2]),
        ]
        check, manual, failed = answer["runs"]
        assert (check["trigger_type"], check["recheck_asset_id"], check["requested_by_username"]) == ("recheck", 1, "ana")
        assert (manual["ended_at"], manual["requested_by_username"], manual["profile"]) == (None, "admin", "daily")
        assert failed["ended_at"] == "2026-12-20T03:00:00Z"
        running = manual["jobs"][1]
        assert (running["ended_at"], failed["jobs"][1]["ended_at"]) == (None, "2026-12-20T03:00:00Z")
        assert (running["stage"], running["status"], running["stopping"], running["progress"]["step"]) == (
            "scan",
            "running",
            False,
            "services",
        )
        assert running["changes"] == summary["changes"]
        assert [(notice["code"], notice["count"], notice["text"]) for notice in running["warnings"]] == [
            ("most_ports_silent", 2, notices.WARNINGS["most_ports_silent"]),
            (
                "tls_pass_failed_timeout",
                3,
                "Some servers' encryption couldn't be looked at. The job ran past its time limit and was stopped.",
            ),
            ("from_later", 1, None),
        ]
        assert (failed["jobs"][1]["error_code"], failed["jobs"][1]["error"]) == ("nmap_failed", "Nmap stopped with an error.")

        async def page(query: str) -> Any:
            found = await sky.world.ok("GET", f"/scans?{query}", who="ana")
            return [run["run_id"] for run in found["runs"]], found["more"]

        assert await page("limit=1") == (["three"], True)
        assert await page("limit=1&before=4") == (["two"], True)
        assert await page("limit=2&before=3") == (["one"], False)
        assert await page("before=1") == ([], False)

    run_scans(scenario, monkeypatch)


def test_a_job_shows_what_was_asked_and_not_how_it_was_planned(monkeypatch):
    async def scenario(sky):
        sent = {"kind": "scan", "targets": ["192.0.2.0/28"], "options": {"max_rate": 150}}
        kept = {"counts": {"up": 2}, "names_found": ["vpn.example.com"]}
        await sky.db.add(settings(), job("scan", sent=sent, summary=kept, runner_version="0.2.0", nmap_version="7.993", plan={"then": []}))
        cancelled = {"started_at": NOW - HOUR, "status_changed_at": NOW - HOUR / 2}
        await sky.db.add(job("scan", "running", error_code="switched_off"), job("scan", "cancelled", error_code="cancelled", **cancelled))
        found = (await sky.world.ok("GET", "/ACME/scans/1", who="ana"))["scan"]
        assert (found["request"], found["summary"], found["runner_version"], found["nmap_version"]) == (sent, kept, "0.2.0", "7.993")
        assert "runner_job_id" not in found and "result_object_key" not in found
        stopping = (await sky.world.ok("GET", "/ACME/scans/2"))["scan"]
        assert (stopping["stopping"], stopping["error"], stopping["ended_at"]) == (True, "External scanning was switched off.", None)
        stopped = (await sky.world.ok("GET", "/ACME/scans/3"))["scan"]
        assert (stopped["stopping"], stopped["error"]) == (False, "The job was cancelled.")
        # The runner never finished it, and still it ended.
        assert (stopped["finished_at"], stopped["ended_at"]) == (None, "2026-12-21T02:30:00Z")

    run_scans(scenario, monkeypatch)


def test_every_warning_a_job_can_carry_has_words():
    own = {code for code in vars(notices.ingestion).values() if isinstance(code, str) and code in notices.WARNINGS}
    assert own == {"most_names_failed", "most_ports_silent", "names_left_out", "candidates_left_out", "wildcard_names_left_out"}
    for code in runner_client.JOB_ERRORS:
        for kind in ("services", "tls"):
            assert runner_client.JOB_ERRORS[code] in notices.in_words(f"{kind}_pass_failed_{code}")
    assert notices.in_words("tls_pass_failed_from_later") is None and notices.in_words("services_pass_failed_") is None


# --- the overview -----------------------------------------------------------------------------------


def test_the_overview_has_every_customer_in_a_line(monkeypatch):
    async def scenario(sky):
        ids = await stock(sky)
        host, theirs = ids["192.0.2.10"], ids["198.51.100.77"]
        await sky.db.add(
            journal(host, "service_found"),
            journal(host, "asset_found", baseline=True),
            journal(host, "service_gone", recorded_at=NOW - 8 * DAY),
            journal(theirs, "asset_found", "GLOBEX"),
        )
        for row in (
            job("scan", run_id="older", queued_at=NOW - 2 * DAY),
            job("scan", "failed", run_id="last", queued_at=NOW - DAY, error_code="nmap_failed"),
            job("scan", run_id="check", trigger_type="recheck", recheck_asset_id=host),
            job("discover", run_id="tonight"),
            job("scan", "running", run_id="tonight"),
        ):
            await sky.db.add(row)
        answer = await sky.world.ok("GET", "/overview")
        assert answer["changes_days"] == 7
        acme, globex = answer["customers"]
        last = acme.pop("last_scan")
        assert (last["run_id"], last["status"], last["error"]) == ("last", "failed", "Nmap stopped with an error.")
        assert last["ended_at"] == "2026-12-21T02:50:00Z"
        assert acme == {
            "customer_code": "ACME",
            "customer_name": "Acme Corp",
            "set_up": True,
            "blocked_by": [],
            "scanning": True,
            "next_window_at": "2026-12-22T01:00:00Z",
            "timezone": "UTC",
            "addresses": 3,
            "names": 1,
            "open_ports": 5,
            "ports_matched": 0,
            "ports_suggested": 0,
            "exposed_agents": 0,
            "vulnerable_ports": {"critical": 0, "high": 0, "medium": 0, "low": 0, "unrated": 0},
            "open_findings": {"critical": 0, "high": 1, "medium": 1, "low": 0, "informational": 0},
            "candidates": 1,
            "changes": 1,
        }
        assert (globex["addresses"], globex["open_ports"], globex["last_scan"], globex["scanning"]) == (1, 1, None, False)

    run_scans(scenario, monkeypatch)


def test_the_overview_says_why_a_customer_isn_t_scanned(monkeypatch):
    async def scenario(sky):
        await sky.db.add(settings(enabled=False, acknowledged_text_version=None))

        async def lines() -> Dict[str, Any]:
            answer = await sky.world.ok("GET", "/overview")
            return {row["customer_code"]: (row["set_up"], row["blocked_by"], row["next_window_at"]) for row in answer["customers"]}

        assert await lines() == {"ACME": (True, ["customer_off"], None), "GLOBEX": (False, ["customer_off"], None)}
        await sky.world.ok("PUT", "/global", {"scanning_enabled": False})
        assert (await lines())["ACME"] == (True, ["customer_off", "deployment_off"], None)

    run_scans(scenario, monkeypatch)


def test_the_next_window_is_that_of_the_scans_a_customer_has(monkeypatch):
    async def scenario(sky):
        await sky.db.add(settings(daily_enabled=False), settings("GLOBEX", daily_enabled=False, weekly_enabled=False))
        weekly, none = (await sky.world.ok("GET", "/overview"))["customers"]
        assert (weekly["next_window_at"], none["next_window_at"], none["blocked_by"]) == ("2026-12-25T22:00:00Z", None, [])

    run_scans(scenario, monkeypatch)


def test_the_next_window_names_the_time_zone_it_is_set_in(monkeypatch):
    async def scenario(sky):
        new_york = {**settings().windows, "timezone": "America/New_York"}
        await sky.db.add(settings(windows=new_york))

        async def lines() -> Dict[str, Any]:
            answer = await sky.world.ok("GET", "/overview")
            return {row["customer_code"]: (row["next_window_at"], row["timezone"]) for row in answer["customers"]}

        # 01:00 there. A customer nobody has set up has neither.
        assert await lines() == {"ACME": ("2026-12-21T06:00:00Z", "America/New_York"), "GLOBEX": (None, None)}

    run_scans(scenario, monkeypatch)


# --- the runner -------------------------------------------------------------------------------------


def test_the_runner_says_whether_it_can_take_scans(monkeypatch):
    async def scenario(sky):
        answer = await sky.world.ok("GET", "/runner", who="ana")
        assert (answer["message"], answer["problem"]) == ("copilot-easm can take scans", None)
        assert answer["runner"] == {
            "runner_version": VERSION,
            "nmap_version": "7.993",
            "running": 0,
            "max_concurrent": 2,
            "packet_budget": 300,
            "process_rate": 150,
            "public_addresses": [SCANNER],
            "warnings": [],
        }

        sky.runner.schema = "copilot-easm.result.v2"
        answer = await sky.world.ok("GET", "/runner")
        assert answer["message"] == answer["problem"] == runner_client.REASONS["wrong_schema"] and answer["runner"]["running"] == 0

        sky.runner.down = True
        answer = await sky.world.ok("GET", "/runner")
        assert (answer["problem"], answer["runner"]) == ("CoPilot couldn't reach copilot-easm.", None)

        # Its refusal of CoPilot's token must not read as the end of the caller's session.
        sky.runner.down, sky.runner.instead = False, lambda _request: httpx.Response(401, json={"detail": "no", "code": "unauthorized"})
        answer = await sky.world.ok("GET", "/runner")
        assert answer["problem"] == runner_client.REASONS["token_rejected"]

        monkeypatch.delenv(runner_client.TOKEN_ENV)
        asked = len(sky.runner.asked)
        answer = await sky.world.ok("GET", "/runner")
        assert (answer["problem"], len(sky.runner.asked)) == (runner_client.REASONS["not_configured"], asked)

    run_scans(scenario, monkeypatch)


def test_the_runner_s_own_warnings_are_put_in_words(monkeypatch):
    async def scenario(sky):
        def answering(request: httpx.Request) -> httpx.Response:
            health = sky.runner._health()
            return httpx.Response(200, json={**health, "warnings": ["nmap_untested_version", "from_later"]})

        sky.runner.instead = answering
        found = (await sky.world.ok("GET", "/runner"))["runner"]["warnings"]
        assert [(notice["code"], notice["text"]) for notice in found] == [
            ("nmap_untested_version", runner_client.HEALTH_WARNINGS["nmap_untested_version"]),
            ("from_later", None),
        ]

    run_scans(scenario, monkeypatch)


def test_a_customer_with_a_long_history_is_read_from_its_newest_jobs(monkeypatch):
    """The overview takes one job of each customer, however many there are."""

    async def scenario(sky):
        await sky.db.add(settings(), settings("GLOBEX"))
        old = [job("scan", run_id=f"r{n}", queued_at=NOW - timedelta(days=30 - n)) for n in range(30)]
        await sky.db.add(*old)
        read: List[int] = []

        def loaded(target: AttackSurfaceScan, _context: Any) -> None:
            read.append(target.id)

        event.listen(AttackSurfaceScan, "load", loaded)
        try:
            line = (await sky.world.ok("GET", "/overview"))["customers"][0]
        finally:
            event.remove(AttackSurfaceScan, "load", loaded)
        assert line["last_scan"]["id"] == 30 and read == [30]

    run_scans(scenario, monkeypatch)
