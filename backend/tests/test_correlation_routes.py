"""The correlation read API, tested in isolation — no MinIO, no DB, no network.

The router is mounted on a bare app; the store dependency is an in-memory object store, and the
scope + tenant guards are overridden by identity. A structural test asserts every tenant route
actually carries both guards, so bypassing them here never hides a missing guard.
"""

import asyncio

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.correlation.domain.engine import correlate
from app.correlation.domain.entities import AlertFacts
from app.correlation.routes.correlation import _scope_read
from app.correlation.routes.correlation import correlation_router
from app.correlation.routes.correlation import get_corpus
from app.correlation.routes.correlation import get_store
from app.correlation.services.followup import build_corpus
from app.correlation.services.persistence import CorrelationStore
from app.correlation.services.persistence import InMemoryObjectStore
from app.middleware.customer_access import verify_customer_code_access
from tests.correlation_support import at
from tests.correlation_support import wazuh_event


def _two_alert_correlation():
    f1 = AlertFacts(
        101,
        "acme",
        "CRED DUMP",
        at(0),
        wazuh_event(technique="T1003", tactics="Credential Access"),
        asset_name="WS-01",
        severity="High",
        search_id="cred-dump-001",
        copilot_alert_id=5001,
    )
    f2 = AlertFacts(
        102,
        "acme",
        "LATERAL RDP",
        at(minutes=10),
        wazuh_event(technique="T1021", tactics="Lateral Movement", rule_id="92000"),
        asset_name="WS-01",
        severity="High",
        search_id="lateral-rdp-001",
        copilot_alert_id=5002,
    )
    return correlate([f1, f2], {})


def _client_over(mem: InMemoryObjectStore) -> TestClient:
    app = FastAPI()
    app.include_router(correlation_router, prefix="/correlation")
    app.dependency_overrides[_scope_read] = lambda: None
    app.dependency_overrides[verify_customer_code_access] = lambda customer_code: customer_code
    app.dependency_overrides[get_store] = lambda: CorrelationStore(mem)
    return TestClient(app)


def _seeded():
    mem = InMemoryObjectStore()
    asyncio.run(CorrelationStore(mem).save_run(_two_alert_correlation(), run_id="run-1"))
    return mem


def test_list_runs_returns_the_manifest():
    client = _client_over(_seeded())
    resp = client.get("/correlation/acme/runs")
    assert resp.status_code == 200
    runs = resp.json()
    assert len(runs) == 1
    assert runs[0]["run_id"] == "run-1" and runs[0]["incident_count"] >= 1


def test_get_run_manifest_and_404():
    client = _client_over(_seeded())
    assert client.get("/correlation/acme/runs/run-1").status_code == 200
    missing = client.get("/correlation/acme/runs/nope")
    assert missing.status_code == 404 and missing.json()["detail"] == "correlation run not found"


def test_list_incidents_are_light_summaries():
    client = _client_over(_seeded())
    resp = client.get("/correlation/acme/runs/run-1/incidents")
    assert resp.status_code == 200
    rows = resp.json()
    assert rows and all("groups" not in r for r in rows)  # summaries, not full records
    assert rows[0]["incident_id"] == 0
    assert rows[0]["copilot_alert_ids"] == [5001, 5002]


def test_get_incident_full_record_and_404():
    client = _client_over(_seeded())
    detail = client.get("/correlation/acme/runs/run-1/incidents/0")
    assert detail.status_code == 200
    record = detail.json()
    assert record["customer_code"] == "acme"
    assert "groups" in record and "links" in record and "score" in record
    assert record["copilot_alert_ids"] == [5001, 5002]
    assert client.get("/correlation/acme/runs/run-1/incidents/999").status_code == 404


def test_triage_endpoint_returns_the_worklist():
    client = _client_over(_seeded())
    resp = client.get("/correlation/acme/runs/run-1/triage")
    assert resp.status_code == 200
    rows = resp.json()
    assert rows and rows[0]["incident_id"] == 0
    assert "groups" not in rows[0]  # light summaries, ranked


def test_coverage_endpoint_summarizes_the_corpus():
    app = FastAPI()
    app.include_router(correlation_router, prefix="/correlation")
    app.dependency_overrides[_scope_read] = lambda: None
    corpus = build_corpus(
        [
            {
                "id": "r1",
                "name": "R1",
                "graylog": {"query": "data_win_system_eventID:1"},
                "tags": {},
                "correlation": {"enrichment_searches": [{"name": "s", "query": "q", "pivot_on": ["host"]}]},
            },
            {
                "id": "r2",
                "name": "R2",
                "graylog": {"query": "data_win_system_eventID:1"},
                "tags": {},
                "correlation": {"related_rules": [{"id": "r1"}]},
            },
        ],
        lambda ids: [],
    )
    app.dependency_overrides[get_corpus] = lambda: corpus
    resp = TestClient(app).get("/correlation/coverage")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_rules"] == 2
    assert data["with_enrichment_searches"] == 1 and data["with_related_rules"] == 1
    assert data["pivot_counts"] == {"host": 1}


def test_every_tenant_route_is_scope_and_tenant_guarded():
    # structural guarantee: the guards the test overrides are really wired on every route.
    for route in correlation_router.routes:
        if "{customer_code}" not in getattr(route, "path", ""):
            continue
        deps = [d.call for d in route.dependant.dependencies]
        assert verify_customer_code_access in deps, f"{route.path} missing tenant check"
        assert _scope_read in deps, f"{route.path} missing scope check"


def test_the_alert_lookup_finds_the_incident_and_says_whether_the_engine_runs_here(monkeypatch):
    client = _client_over(_seeded())
    monkeypatch.delenv("CORRELATION_ENGINE_ENABLED", raising=False)
    monkeypatch.delenv("CORRELATION_ENGINE_WINDOW_DAYS", raising=False)
    found = client.get("/correlation/acme/alert/5002")
    assert found.status_code == 200
    body = found.json()
    assert body["found"] is True and body["run_id"] == "run-1" and body["incident"]["copilot_alert_ids"] == [5001, 5002]
    assert (body["engine_enabled"], body["window_days"], body["interval_minutes"]) == (False, 7, 60)

    monkeypatch.setenv("CORRELATION_ENGINE_ENABLED", "true")
    monkeypatch.setenv("CORRELATION_ENGINE_WINDOW_DAYS", "14")
    assert client.get("/correlation/acme/alert/9999").json() == {
        "found": False,
        "run_id": None,
        "incident": None,
        "engine_enabled": True,
        "window_days": 14,
        "interval_minutes": 60,
    }


def test_a_runs_manifest_carries_its_alert_id_range():
    client = _client_over(_seeded())
    run = client.get("/correlation/acme/runs/run-1").json()
    assert (run["alert_count"], run["alert_id_min"], run["alert_id_max"]) == (2, 5001, 5002)
