"""GitHub Audit configurations, reports, exclusions and baselines stay within the caller's customers.

A GitHub Audit configuration holds a customer's GitHub token, and its reports, exclusions and baselines
are that customer's audit history. The configuration list was every customer's, and every route keyed by
a config, report or exclusion id served any id to any analyst: read another customer's configuration
and reports, run an audit with its token and read the findings, change its notification webhook, add an
exclusion that hides findings from its audits, or copy its report into a baseline. Pinned here:

- the configuration list holds only the caller's customers, a requested subset intersected, never trusted;
- another customer's config, report or exclusion id reads exactly like a missing one (404), and nothing
  is run, written or changed;
- a configuration is created only for one of the caller's customers;
- the report count covers the same customers as the page;
- a baseline copies only a report of the configuration's own customer;
- the caller's own customers keep working.

Real routers, real in-memory database, real request parsing; only token decoding and user lookup are
replaced (as in test_event_source_tenant_checks), and the GitHub audit itself.

Run with: cd backend && python -m pytest tests/test_github_audit_tenant_scoping.py
"""

import asyncio
import os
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
from sqlmodel import select  # noqa: E402

import app.auth.models.users  # noqa: E402,F401 — registers user/role tables
from app.auth.models.users import UserCustomerAccess  # noqa: E402
from app.auth.utils import AuthHandler  # noqa: E402
from app.db.db_session import get_db  # noqa: E402
from app.db.universal_models import Customers  # noqa: E402
from app.integrations.github_audit.model import GitHubAuditBaseline  # noqa: E402
from app.integrations.github_audit.model import GitHubAuditCheckExclusion  # noqa: E402
from app.integrations.github_audit.model import GitHubAuditConfig  # noqa: E402
from app.integrations.github_audit.model import GitHubAuditReport  # noqa: E402
from app.integrations.github_audit.routes import github_audit as routes  # noqa: E402
from app.integrations.github_audit.schema.github_audit import (  # noqa: E402
    GitHubAuditResponse,
)
from app.integrations.github_audit.schema.github_audit import (  # noqa: E402
    GitHubAuditSummaryResponse,
)

USERS = {
    "admin": SimpleNamespace(id=1, username="admin", role_id=1),
    "ana": SimpleNamespace(id=2, username="ana", role_id=2),
    "rex": SimpleNamespace(id=5, username="rex", role_id=5),
    # An analyst with no customer assigned sees no customer (#1219).
    "nobody": SimpleNamespace(id=6, username="nobody", role_id=2),
}
SCOPES = {"admin": ["admin"], "ana": ["analyst"], "rex": ["responder", "analyst"], "nobody": ["analyst"]}
TOKEN = {"aaa": "ghp_token_of_aaa_1234", "bbb": "ghp_token_of_bbb_5678"}
MISSING = 999

# Ids by customer, as seeded below.
CONFIG = {"aaa": 1, "bbb": 2}
REPORT = {"aaa": 1, "bbb": 2}
EXCLUSION = {"aaa": 1, "bbb": 2}


class Db:
    def __init__(self):
        self.engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.factory = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)

    async def create(self) -> "Db":
        tables = [SQLModel.metadata.tables[name] for name in ("user", "role", "user_customer_access")]
        tables += [
            model.__table__ for model in (Customers, GitHubAuditConfig, GitHubAuditReport, GitHubAuditCheckExclusion, GitHubAuditBaseline)
        ]
        async with self.engine.begin() as conn:
            await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=tables))
        return self


def _full_report(code: str) -> dict:
    return {
        "organization_results": {"checks": [{"check_id": f"org-check-of-{code}", "status": "fail"}]},
        "repository_results": [{"repo_name": f"repo-of-{code}", "checks": [{"check_id": "repo-check", "status": "pass"}]}],
    }


async def _seed(db: Db) -> None:
    async with db.factory() as session:
        for code in ("aaa", "bbb"):
            session.add(Customers(customer_code=code, customer_name=code.upper()))
            session.add(
                GitHubAuditConfig(
                    id=CONFIG[code],
                    customer_code=code,
                    github_token=TOKEN[code],
                    organization=f"org-of-{code}",
                    notification_webhook_url=f"https://hooks.example/{code}",
                ),
            )
        await session.commit()
        for code in ("aaa", "bbb"):
            session.add(
                GitHubAuditReport(
                    id=REPORT[code],
                    config_id=CONFIG[code],
                    customer_code=code,
                    report_name=f"Audit-of-{code}",
                    organization=f"org-of-{code}",
                    status="completed",
                    full_report=_full_report(code),
                ),
            )
            session.add(
                GitHubAuditCheckExclusion(
                    id=EXCLUSION[code],
                    config_id=CONFIG[code],
                    customer_code=code,
                    check_id="repo-check",
                    reason=f"reason of {code}",
                    created_by=code,
                ),
            )
        session.add_all(UserCustomerAccess(user_id=USERS[name].id, customer_code="aaa") for name in ("ana", "rex"))
        await session.commit()


def _app(db: Db) -> FastAPI:
    from app.routers import github_audit

    api = FastAPI()
    api.include_router(github_audit.router, prefix="/api")

    async def _session():
        async with db.factory() as session:
            yield session

    api.dependency_overrides[get_db] = _session
    return api


AUDIT = AsyncMock(return_value=GitHubAuditResponse(success=True, message="audited"))
SUMMARY = AsyncMock(return_value=GitHubAuditSummaryResponse(success=True, message="summarised"))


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
            ), patch.object(routes, "run_github_audit", AUDIT), patch.object(routes, "run_github_audit_summary", SUMMARY):
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    return await scenario(client, db)
        finally:
            await db.engine.dispose()

    AUDIT.reset_mock()
    SUMMARY.reset_mock()
    return asyncio.run(_inner())


def as_user(name):
    return {"Authorization": f"Bearer {name}"}


def detail(response) -> str:
    body = response.json()
    return body.get("detail") or body.get("message") or ""


async def rows(db: Db, model, **where):
    async with db.factory() as session:
        query = select(model)
        for column, value in where.items():
            query = query.where(getattr(model, column) == value)
        return list((await session.execute(query)).scalars().all())


def new_config(code: str) -> dict:
    return {"customer_code": code, "github_token": "ghp_new", "organization": f"new-org-of-{code}"}


EXCLUSION_BODY = {"check_id": "org-check", "reason": "hide it", "created_by": "ana"}
BASELINE_BODY = {"name": "baseline", "created_by": "ana"}


# --- the configuration list ------------------------------------------------------------------------


@pytest.mark.parametrize(("who", "expected"), [("admin", ["aaa", "bbb"]), ("ana", ["aaa"]), ("rex", ["aaa"]), ("nobody", [])])
def test_the_configuration_list_holds_only_the_callers_customers(who, expected):
    async def scenario(client, db):
        response = await client.get("/api/github-audit/config", headers=as_user(who))
        assert response.status_code == 200, response.text
        assert sorted(config["customer_code"] for config in response.json()["configs"]) == expected
        assert TOKEN["bbb"] not in response.text

    call(scenario)


def test_a_requested_customer_is_intersected_with_the_callers_not_trusted():
    async def scenario(client, db):
        other = await client.get("/api/github-audit/config", params={"customer_codes": "bbb"}, headers=as_user("ana"))
        assert other.status_code == 200 and other.json()["configs"] == []
        own = await client.get("/api/github-audit/config", params={"customer_codes": ["aaa", "bbb"]}, headers=as_user("ana"))
        assert [config["customer_code"] for config in own.json()["configs"]] == ["aaa"]
        admin = await client.get("/api/github-audit/config", params={"customer_codes": "bbb"}, headers=as_user("admin"))
        assert [config["customer_code"] for config in admin.json()["configs"]] == ["bbb"]

    call(scenario)


# --- routes keyed by an id --------------------------------------------------------------------------


def id_requests(kind_id: dict) -> list:
    """Every analyst route keyed by a config, report or exclusion id, for the ids in ``kind_id``."""
    config, report, exclusion = kind_id["config"], kind_id["report"], kind_id["exclusion"]
    return [
        ("GET", f"/api/github-audit/config/{config}", None, "Configuration not found"),
        (
            "PUT",
            f"/api/github-audit/config/{config}",
            {"notification_webhook_url": "https://attacker.example/x"},
            "Configuration not found",
        ),
        ("POST", f"/api/github-audit/config/{config}/audit", None, "Configuration not found"),
        ("POST", f"/api/github-audit/config/{config}/audit/summary", None, "Configuration not found"),
        ("POST", f"/api/github-audit/config/{config}/exclusions", EXCLUSION_BODY, "Configuration not found"),
        ("GET", f"/api/github-audit/config/{config}/exclusions", None, "Configuration not found"),
        ("POST", f"/api/github-audit/config/{config}/baselines", BASELINE_BODY, "Configuration not found"),
        ("GET", f"/api/github-audit/config/{config}/baselines", None, "Configuration not found"),
        ("GET", f"/api/github-audit/reports/{report}", None, "Report not found"),
        ("PUT", f"/api/github-audit/exclusions/{exclusion}", {"reason": "changed"}, "Exclusion not found"),
    ]


OTHERS = id_requests({"config": CONFIG["bbb"], "report": REPORT["bbb"], "exclusion": EXCLUSION["bbb"]})
UNKNOWN = id_requests({"config": MISSING, "report": MISSING, "exclusion": MISSING})


@pytest.mark.parametrize("who", ["ana", "rex"])
@pytest.mark.parametrize(("index",), [(i,) for i in range(len(OTHERS))])
def test_another_customers_id_reads_exactly_like_a_missing_one(who, index):
    method, path, body, expected = OTHERS[index]
    unknown_method, unknown_path, unknown_body, _ = UNKNOWN[index]

    async def scenario(client, db):
        other = await client.request(method, path, json=body, headers=as_user(who))
        unknown = await client.request(unknown_method, unknown_path, json=unknown_body, headers=as_user(who))
        assert other.status_code == unknown.status_code == 404, other.text
        assert detail(other) == detail(unknown) == expected
        assert TOKEN["bbb"] not in other.text

    call(scenario)


def test_nothing_of_another_customer_is_run_written_or_changed():
    async def scenario(client, db):
        for method, path, body, _ in OTHERS:
            await client.request(method, path, json=body, headers=as_user("ana"))

        [config] = await rows(db, GitHubAuditConfig, customer_code="bbb")
        assert config.notification_webhook_url == "https://hooks.example/bbb"
        assert config.github_token == TOKEN["bbb"]
        assert [e.reason for e in await rows(db, GitHubAuditCheckExclusion, customer_code="bbb")] == ["reason of bbb"]
        assert await rows(db, GitHubAuditBaseline, customer_code="bbb") == []
        assert len(await rows(db, GitHubAuditReport, customer_code="bbb")) == 1
        assert AUDIT.await_count == 0 and SUMMARY.await_count == 0

    call(scenario)


def test_an_unassigned_analyst_reaches_no_configuration():
    async def scenario(client, db):
        response = await client.get(f"/api/github-audit/config/{CONFIG['aaa']}", headers=as_user("nobody"))
        assert response.status_code == 404

    call(scenario)


def test_an_analyst_still_works_with_their_own_customers_configuration():
    async def scenario(client, db):
        own = CONFIG["aaa"]
        read = await client.get(f"/api/github-audit/config/{own}", headers=as_user("ana"))
        assert read.status_code == 200 and read.json()["config"]["customer_code"] == "aaa"
        # The token is still masked in the answer.
        assert TOKEN["aaa"] not in read.text

        changed = await client.put(
            f"/api/github-audit/config/{own}",
            json={"notification_email": "soc@aaa.example"},
            headers=as_user("ana"),
        )
        assert changed.status_code == 200, changed.text

        audited = await client.post(f"/api/github-audit/config/{own}/audit", headers=as_user("ana"))
        assert audited.status_code == 200, audited.text
        assert AUDIT.await_args.args[0] == TOKEN["aaa"]

        summary = await client.post(f"/api/github-audit/config/{own}/audit/summary", headers=as_user("ana"))
        assert summary.status_code == 200, summary.text

        excluded = await client.post(f"/api/github-audit/config/{own}/exclusions", json=EXCLUSION_BODY, headers=as_user("ana"))
        assert excluded.status_code == 200, excluded.text
        listed = await client.get(f"/api/github-audit/config/{own}/exclusions", headers=as_user("ana"))
        assert len(listed.json()["exclusions"]) == 2

        updated = await client.put(f"/api/github-audit/exclusions/{EXCLUSION['aaa']}", json={"reason": "changed"}, headers=as_user("ana"))
        assert updated.status_code == 200 and updated.json()["exclusion"]["reason"] == "changed"

        report = await client.get(f"/api/github-audit/reports/{REPORT['aaa']}", headers=as_user("ana"))
        assert report.status_code == 200 and report.json()["report"]["customer_code"] == "aaa"

        [config] = await rows(db, GitHubAuditConfig, customer_code="aaa")
        assert config.notification_email == "soc@aaa.example"

    call(scenario)


# --- creating a configuration -----------------------------------------------------------------------


@pytest.mark.parametrize("code", ["bbb", "zzz"])
def test_a_configuration_is_created_only_for_one_of_the_callers_customers(code):
    async def scenario(client, db):
        refused = await client.post("/api/github-audit/config", json=new_config(code), headers=as_user("ana"))
        assert refused.status_code == 403
        assert [c.organization for c in await rows(db, GitHubAuditConfig, customer_code=code)] == (["org-of-bbb"] if code == "bbb" else [])

        created = await client.post("/api/github-audit/config", json=new_config("aaa"), headers=as_user("ana"))
        assert created.status_code == 200, created.text

    call(scenario)


# --- reports ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("who", "total"), [("admin", 2), ("ana", 1), ("nobody", 0)])
def test_the_report_count_covers_the_same_customers_as_the_page(who, total):
    async def scenario(client, db):
        response = await client.get("/api/github-audit/reports", headers=as_user(who))
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total_count"] == total == len(body["reports"])

    call(scenario)


# --- baselines --------------------------------------------------------------------------------------


@pytest.mark.parametrize("who", ["admin", "ana"])
def test_a_baseline_copies_only_a_report_of_the_configurations_own_customer(who):
    async def scenario(client, db):
        crossed = await client.post(
            f"/api/github-audit/config/{CONFIG['aaa']}/baselines",
            json={**BASELINE_BODY, "baseline_report_id": REPORT["bbb"]},
            headers=as_user(who),
        )
        # Even an admin, who sees both: the baseline would carry bbb's findings into aaa's configuration.
        assert crossed.status_code == 404 and detail(crossed) == "Baseline report not found"
        assert await rows(db, GitHubAuditBaseline) == []

        own = await client.post(
            f"/api/github-audit/config/{CONFIG['aaa']}/baselines",
            json={**BASELINE_BODY, "baseline_report_id": REPORT["aaa"]},
            headers=as_user(who),
        )
        assert own.status_code == 200, own.text
        assert own.json()["baseline"]["expected_checks"] == {"org-check-of-aaa": "fail", "repo-check:repo-of-aaa": "pass"}

    call(scenario)
