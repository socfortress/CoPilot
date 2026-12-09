"""Each customer's custom detection rules, repo token and data stay within the caller's customers.

CoPilot Searches loads the shared catalog's rules and every customer's custom rules (each customer's own
GitHub repo) into one cache, and served them all to every analyst and portal user: another customer's
private rules, raw YAML and queries included, in lists, look-ups, counts, the MITRE matrix and the
Detections Catalog. Four routes also took a customer from the body without checking it: `/backtest`
answered with sample events from that customer's Graylog stream, `/publish` committed with its stored
write token, `/custom-repos/test` used its stored token, and `/custom-repos` listed every customer's repo.
Pinned here:

- a caller sees the catalog's rules and the custom rules of its own customers (an admin every customer's,
  an unassigned analyst the catalog only); another customer's custom rule reads exactly like a missing
  one, everywhere a rule is read, listed, counted or used;
- `/backtest`, `/publish` and `/custom-repos/test` refuse another customer before anything is run;
- `/custom-repos` lists only the caller's customers' repos;
- a publish that collides with another customer's rule id names nothing of that rule.

Real router, real in-memory database, real request parsing; only token decoding and user lookup are
replaced (as in test_event_source_tenant_checks). The caches are seeded in memory and no connection
leaves the process.

Run with: cd backend && python -m pytest tests/test_copilot_searches_tenant_scoping.py
"""

import asyncio
import os
import socket
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

import app.auth.models.users  # noqa: E402,F401 — registers user/role tables
from app.auth.models.users import UserCustomerAccess  # noqa: E402
from app.auth.utils import AuthHandler  # noqa: E402
from app.db.db_session import get_db  # noqa: E402
from app.db.universal_models import Customers  # noqa: E402
from app.integrations.copilot_searches.routes import copilot_searches as routes  # noqa: E402
from app.integrations.copilot_searches.services import publish as publish_service  # noqa: E402
from app.integrations.copilot_searches.services.copilot_searches import (  # noqa: E402
    rule_visible,
)
from app.integrations.copilot_searches.services.copilot_searches import (  # noqa: E402
    rules_cache,
)
from app.integrations.copilot_searches.services.mitre_coverage import (  # noqa: E402
    mitre_matrix,
)
from app.integrations.copilot_searches.services.wazuh_rules_cache import (  # noqa: E402
    wazuh_rules_cache,
)

USERS = {
    "admin": SimpleNamespace(id=1, username="admin", role_id=1),
    "ana": SimpleNamespace(id=2, username="ana", role_id=2),
    "rex": SimpleNamespace(id=5, username="rex", role_id=5),
    "portal": SimpleNamespace(id=4, username="portal", role_id=4),
    # An analyst with no customer assigned sees no customer (#1219), but still the catalog.
    "nobody": SimpleNamespace(id=6, username="nobody", role_id=2),
}
SCOPES = {"admin": ["admin"], "ana": ["analyst"], "rex": ["responder", "analyst"], "portal": ["customer_user"], "nobody": ["analyst"]}

BBB_MARKER = "secret-query-of-bbb"


def _rule(rule_id, name, *, provenance="catalog", owner=None, story, technique, query):
    return {
        "id": rule_id,
        "name": name,
        "description": f"{name} description",
        "status": "production",
        "response": {"severity": "high"},
        "tags": {"mitre_attack_id": [technique], "analytic_story": [story], "product": ["Windows"], "cve": ["CVE-2024-0001"]},
        "data_source": ["Sysmon"],
        "graylog": {"query": query},
        "_file_path": f"detections/eid_01_process_creation/{rule_id}.yaml",
        "_raw_yaml": f"name: {name}\ngraylog:\n  query: {query}\n",
        "_category": "eid_01_process_creation",
        "_platform": "windows",
        "_has_graylog": True,
        "_provenance": provenance,
        "_owner_customer_code": owner,
    }


RULES = {
    "cat-1": _rule("cat-1", "Shared Catalog Rule", story="Shared Story", technique="T1059", query="catalog-query"),
    "aaa-1": _rule(
        "aaa-1",
        "Private Rule Of Aaa",
        provenance="custom",
        owner="aaa",
        story="Aaa Story",
        technique="T1003",
        query="query-of-aaa",
    ),
    "bbb-1": _rule(
        "bbb-1",
        "Private Rule Of Bbb",
        provenance="custom",
        owner="bbb",
        story="Bbb Story",
        technique="T1110",
        query=BBB_MARKER,
    ),
}
VISIBLE = {
    "admin": {"cat-1", "aaa-1", "bbb-1"},
    "ana": {"cat-1", "aaa-1"},
    "rex": {"cat-1", "aaa-1"},
    "portal": {"cat-1", "aaa-1"},
    "nobody": {"cat-1"},
}

TACTICS = [
    {"id": "TA0002", "name": "Execution", "short_name": "execution", "url": "https://attack.mitre.org/"},
    {"id": "TA0006", "name": "Credential Access", "short_name": "credential-access", "url": "https://attack.mitre.org/"},
]
TECHNIQUES = {
    "T1059": {
        "name": "Command and Scripting Interpreter",
        "url": "https://attack.mitre.org/",
        "is_subtechnique": False,
        "tactic_short_names": ["execution"],
    },
    "T1003": {
        "name": "OS Credential Dumping",
        "url": "https://attack.mitre.org/",
        "is_subtechnique": False,
        "tactic_short_names": ["credential-access"],
    },
    "T1110": {
        "name": "Brute Force",
        "url": "https://attack.mitre.org/",
        "is_subtechnique": False,
        "tactic_short_names": ["credential-access"],
    },
}


@pytest.fixture(autouse=True)
def seeded_caches(monkeypatch):
    """The rules, MITRE and Wazuh caches loaded and fresh, so nothing is fetched."""
    now = datetime.utcnow()
    monkeypatch.setattr(rules_cache, "_rules", dict(RULES))
    monkeypatch.setattr(rules_cache, "_rules_by_name", {rules_cache._normalize_name(r["name"]): rid for rid, r in RULES.items()})
    monkeypatch.setattr(rules_cache, "_last_refresh", now)
    monkeypatch.setattr(mitre_matrix, "_tactics", TACTICS)
    monkeypatch.setattr(mitre_matrix, "_techniques", TECHNIQUES)
    monkeypatch.setattr(mitre_matrix, "_last_refresh", now)
    monkeypatch.setattr(wazuh_rules_cache, "_rules", {})
    monkeypatch.setattr(wazuh_rules_cache, "_last_refresh", now)


@pytest.fixture(autouse=True)
def no_connection_leaves_the_process(monkeypatch):
    def refuse(*args, **kwargs):
        raise ConnectionRefusedError("no network in this test")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


class Db:
    def __init__(self):
        self.engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.factory = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)

    async def create(self) -> "Db":
        tables = [SQLModel.metadata.tables[name] for name in ("user", "role", "user_customer_access")] + [Customers.__table__]
        async with self.engine.begin() as conn:
            await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=tables))
        return self


async def _seed(db: Db) -> None:
    async with db.factory() as session:
        session.add_all([Customers(customer_code="aaa", customer_name="A"), Customers(customer_code="bbb", customer_name="B")])
        await session.commit()
        session.add_all(UserCustomerAccess(user_id=USERS[name].id, customer_code="aaa") for name in ("ana", "rex", "portal"))
        await session.commit()


def _app(db: Db) -> FastAPI:
    from app.routers import copilot_searches

    api = FastAPI()
    api.include_router(copilot_searches.router, prefix="/api")

    async def _session():
        async with db.factory() as session:
            yield session

    api.dependency_overrides[get_db] = _session
    return api


def call(scenario):
    async def _inner():
        db = await Db().create()
        try:
            await _seed(db)
            transport = httpx.ASGITransport(app=_app(db))

            async def resolve_user(self, request, username):
                return USERS.get(username)

            with patch.object(AuthHandler, "decode_token", lambda self, token: (token, SCOPES.get(token, []))), patch.object(
                AuthHandler,
                "_resolve_user",
                resolve_user,
            ):
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    return await scenario(client, db)
        finally:
            await db.engine.dispose()

    return asyncio.run(_inner())


def as_user(name):
    return {"Authorization": f"Bearer {name}"}


def detail(response) -> str:
    body = response.json()
    return body.get("detail") or body.get("message") or ""


def rule_ids(rules) -> set:
    return {rule["id"] for rule in rules}


# --- which rules a caller sees ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("owners", "expected"),
    [(None, {"cat-1", "aaa-1", "bbb-1"}), (frozenset({"aaa"}), {"cat-1", "aaa-1"}), (frozenset(), {"cat-1"})],
)
def test_a_caller_sees_the_catalog_and_its_own_customers_custom_rules(owners, expected):
    assert {rid for rid, rule in RULES.items() if rule_visible(rule, owners)} == expected


def test_a_custom_rule_without_an_owner_is_shown_to_no_scoped_caller():
    orphan = {"id": "x", "_provenance": "custom", "_owner_customer_code": None}
    assert not rule_visible(orphan, frozenset({"aaa"}))
    assert rule_visible(orphan, None)


LISTS = ["/api/copilot_searches", "/api/copilot_searches/windows", "/api/copilot_searches/cve"]


@pytest.mark.parametrize("path", LISTS)
@pytest.mark.parametrize("who", sorted(VISIBLE))
def test_a_rule_list_holds_the_catalog_and_the_callers_custom_rules(path, who):
    async def scenario(client, db):
        response = await client.get(path, headers=as_user(who))
        assert response.status_code == 200, response.text
        body = response.json()
        assert rule_ids(body["rules"]) == VISIBLE[who]
        assert body["total"] == len(VISIBLE[who])
        if who != "admin":
            assert BBB_MARKER not in response.text and "Bbb" not in response.text

    call(scenario)


@pytest.mark.parametrize("who", ["ana", "rex", "portal", "nobody"])
def test_another_customers_rule_reads_exactly_like_a_missing_one(who):
    async def scenario(client, db):
        other = await client.get("/api/copilot_searches/id/bbb-1", headers=as_user(who))
        missing = await client.get("/api/copilot_searches/id/no-such-rule", headers=as_user(who))
        assert other.status_code == missing.status_code == 404
        assert detail(other) == detail(missing).replace("no-such-rule", "bbb-1")

        by_name = await client.get("/api/copilot_searches/name/Private Rule Of Bbb", headers=as_user(who))
        assert by_name.status_code == 404

        # A fuzzy match never lands on another customer's rule.
        fuzzy = await client.get("/api/copilot_searches/name/private_rule_of", headers=as_user(who))
        if who == "nobody":
            assert fuzzy.status_code == 404
        else:
            assert fuzzy.status_code == 200 and fuzzy.json()["rule"]["id"] == "aaa-1"

        by_ids = await client.post("/api/copilot_searches/by-ids", json={"ids": ["cat-1", "aaa-1", "bbb-1"]}, headers=as_user(who))
        assert rule_ids(by_ids.json()["rules"]) == VISIBLE[who]
        assert "bbb-1" in by_ids.json()["missing"]

    call(scenario)


def test_an_admin_and_the_rules_owner_still_read_a_custom_rule():
    async def scenario(client, db):
        admin = await client.get("/api/copilot_searches/id/bbb-1", headers=as_user("admin"))
        assert admin.status_code == 200 and admin.json()["rule"]["raw_yaml"].count(BBB_MARKER) == 1
        owner = await client.get("/api/copilot_searches/id/aaa-1", headers=as_user("ana"))
        assert owner.status_code == 200 and owner.json()["rule"]["owner_customer_code"] == "aaa"

    call(scenario)


@pytest.mark.parametrize("who", sorted(VISIBLE))
def test_counts_cover_only_the_rules_the_caller_sees(who):
    async def scenario(client, db):
        stats = (await client.get("/api/copilot_searches/stats", headers=as_user(who))).json()
        assert stats["total_rules"] == len(VISIBLE[who])
        assert ("T1110" in stats["by_mitre_tactic"]) is (who == "admin")

        categories = (await client.get("/api/copilot_searches/categories", headers=as_user(who))).json()["categories"]
        assert sum(c["count"] for c in categories) == len(VISIBLE[who])

        catalog = (await client.get("/api/copilot_searches/catalog/stats", headers=as_user(who))).json()
        assert catalog["detection_count"] == len(VISIBLE[who])

    call(scenario)


@pytest.mark.parametrize("who", sorted(VISIBLE))
def test_the_mitre_views_count_only_the_rules_the_caller_sees(who):
    async def scenario(client, db):
        by_technique = await client.get("/api/copilot_searches/mitre/T1110", headers=as_user(who))
        assert rule_ids(by_technique.json()["rules"]) == ({"bbb-1"} if who == "admin" else set())

        coverage = await client.get("/api/copilot_searches/mitre/coverage", headers=as_user(who))
        assert coverage.status_code == 200, coverage.text
        assert set(coverage.json()["rules_index"]) == VISIBLE[who]

    call(scenario)


@pytest.mark.parametrize("who", sorted(VISIBLE))
def test_the_detections_catalog_shows_only_the_rules_the_caller_sees(who):
    async def scenario(client, db):
        stories = (await client.get("/api/copilot_searches/catalog/stories", headers=as_user(who))).json()["stories"]
        names = {story["name"] for story in stories}
        assert ("Bbb Story" in names) is (who == "admin")
        assert ("Aaa Story" in names) is ("aaa-1" in VISIBLE[who])

        bbb_story = await client.get("/api/copilot_searches/catalog/stories/Bbb Story", headers=as_user(who))
        assert bbb_story.status_code == (200 if who == "admin" else 404)

        # T1110 is covered only by bbb's rule: a gap to everyone who can't see it.
        gaps = (await client.get("/api/copilot_searches/catalog/coverage-gaps", headers=as_user(who))).json()
        assert ("T1110" in {g["technique_id"] for g in gaps["gaps"]}) is (who != "admin")
        gap = await client.get("/api/copilot_searches/catalog/coverage-gaps/T1110", headers=as_user(who))
        assert gap.status_code == (404 if who == "admin" else 200)

    call(scenario)


# --- using a rule ----------------------------------------------------------------------------------


@pytest.mark.parametrize("who", ["ana", "rex"])
def test_another_customers_rule_cannot_be_used(who):
    no_graylog = AsyncMock(return_value=SimpleNamespace(success=False, model_dump=lambda: {}))
    provision = AsyncMock()
    scope = AsyncMock(return_value={"match_none": {}})

    async def scenario(client, db):
        graylog = await client.post("/api/copilot_searches/graylog", json={"rule_id": "bbb-1"}, headers=as_user(who))
        assert graylog.status_code == 400 and "not found" in detail(graylog) and BBB_MARKER not in graylog.text

        executed = await client.post(
            "/api/copilot_searches/execute",
            json={"rule_id": "bbb-1", "index_pattern": "wazuh-*", "parameters": {}},
            headers=as_user(who),
        )
        assert executed.status_code == 400 and "not found" in detail(executed)

        single = await client.post("/api/copilot_searches/provision/graylog", json={"rule_id": "bbb-1"}, headers=as_user(who))
        assert single.status_code == 404

        bulk = await client.post("/api/copilot_searches/provision/graylog/bulk", json={"rule_ids": ["bbb-1"]}, headers=as_user(who))
        assert [r["status"] for r in bulk.json()["results"]] == ["failed"]
        assert bulk.json()["results"][0]["reason"] == "Rule not found"

        check = await client.post("/api/copilot_searches/provision/graylog/check", json={"ids": ["bbb-1", "cat-1"]}, headers=as_user(who))
        assert set(check.json()["provisioned"]) == {"cat-1"}

        assert provision.await_count == 0

    with patch.object(routes, "get_all_event_definitions", no_graylog), patch.object(
        routes,
        "provision_graylog_alert_from_rule",
        provision,
    ), patch.object(routes, "customer_filter", scope):
        call(scenario)


def test_an_analyst_still_uses_their_own_customers_rule():
    async def scenario(client, db):
        graylog = await client.post("/api/copilot_searches/graylog", json={"rule_id": "aaa-1"}, headers=as_user("ana"))
        assert graylog.status_code == 200 and graylog.json()["graylog_query"] == "query-of-aaa"

    call(scenario)


# --- routes that take a customer -------------------------------------------------------------------


@pytest.mark.parametrize("who", ["ana", "rex"])
def test_a_route_that_takes_a_customer_refuses_another_one(who):
    backtest = AsyncMock(return_value={"success": True, "message": "ran"})
    publish = AsyncMock(return_value={"success": True, "message": "published"})
    stored = AsyncMock(return_value={"customer_code": "bbb", "repo": "bbb/rules", "token": "ghp_stored_of_bbb"})
    fetch = AsyncMock(return_value={"ok": True, "rules_found": 1, "error": None})

    async def scenario(client, db):
        requests = [
            ("/api/copilot_searches/backtest", {"yaml": "graylog:\n  query: '*'\n", "customer_code": "bbb"}),
            ("/api/copilot_searches/publish", {"yaml": "name: x\n", "customer_code": "bbb"}),
            ("/api/copilot_searches/custom-repos/test", {"repo": "attacker/repo", "customer_code": "bbb"}),
        ]
        for path, body in requests:
            response = await client.post(path, json=body, headers=as_user(who))
            assert response.status_code == 403, (path, response.text)
            assert detail(response) == "Access denied to customer bbb"
        assert backtest.await_count == publish.await_count == stored.await_count == fetch.await_count == 0

        # The caller's own customer, and a test with a token of the caller's own, still work.
        own = await client.post(
            "/api/copilot_searches/backtest",
            json={"yaml": "graylog:\n  query: '*'\n", "customer_code": "aaa"},
            headers=as_user(who),
        )
        assert own.status_code == 200, own.text
        assert backtest.await_args.kwargs["customer_code"] == "aaa"
        tokened = await client.post(
            "/api/copilot_searches/custom-repos/test",
            json={"repo": "own/repo", "token": "ghp_typed_in"},
            headers=as_user(who),
        )
        assert tokened.status_code == 200 and fetch.await_args.args[2] == "ghp_typed_in"

    with patch.object(routes, "run_backtest", backtest), patch.object(routes, "publish_rule", publish), patch.object(
        routes.custom_repos_svc,
        "get_custom_repo",
        stored,
    ), patch.object(routes.custom_repos_svc, "test_repo_fetch", fetch):
        call(scenario)


@pytest.mark.parametrize(("who", "expected"), [("admin", ["aaa", "bbb"]), ("ana", ["aaa"]), ("nobody", [])])
def test_the_custom_repo_list_holds_only_the_callers_customers(who, expected):
    repos = [
        {"customer_code": "aaa", "repo": "aaa/rules", "branch": "main", "token": "ghp_a", "enabled": True},
        {"customer_code": "bbb", "repo": "bbb/rules", "branch": "main", "token": "ghp_b", "enabled": True},
    ]

    async def scenario(client, db):
        response = await client.get("/api/copilot_searches/custom-repos", headers=as_user(who))
        assert response.status_code == 200, response.text
        assert [repo["customer_code"] for repo in response.json()["repos"]] == expected
        assert "ghp_" not in response.text

    with patch.object(routes.custom_repos_svc, "list_custom_repos", AsyncMock(return_value=repos)):
        call(scenario)


# --- publish ---------------------------------------------------------------------------------------


class _Cache:
    def __init__(self, existing):
        self._existing = existing

    async def ensure_loaded(self):
        pass

    def get_rule_by_id(self, _rule_id):
        return self._existing


def test_a_publish_colliding_with_another_customers_rule_names_nothing_of_it(monkeypatch):
    existing = {
        "id": "11111111-1111-1111-1111-111111111111",
        "name": "Private Rule Of Bbb",
        "_provenance": "custom",
        "_file_path": "detections/custom/bbb-secret.yaml",
        "_owner_customer_code": "bbb",
    }

    async def repo(_code):
        return {"customer_code": "aaa", "repo": "aaa/rules", "branch": "main", "token": "ghp_x", "enabled": True}

    monkeypatch.setattr(publish_service, "get_custom_repo", repo)
    monkeypatch.setattr(publish_service, "lint_result", lambda _y: {"valid": True, "error_count": 0, "findings": []})
    monkeypatch.setattr(publish_service, "rules_cache", _Cache(existing))
    rule = 'name: Mine\nid: 11111111-1111-1111-1111-111111111111\nversion: 1\nschema_version: "1.0"\ngraylog:\n  query: a:1\n'

    result = asyncio.run(publish_service.publish_rule(rule, "aaa"))
    assert not result["success"]
    assert result["error"] == "Rule id 11111111-1111-1111-1111-111111111111 is already in use. Give this rule a new UUID."
    for leaked in ("bbb", "Private Rule Of Bbb", "bbb-secret.yaml"):
        assert leaked not in result["error"]
