"""The Talon service account, the files CoPilot stores and its file analysis (talon-analyst plan
AP-6f; SPEC D107 b; ``talon_service_account.refuse_talon_service_account_files``).

talon-analyst reads what a collection found as rows, through Velociraptor. It never needs the files
CoPilot stores in MinIO, or CoPilot's file analysis, so their routes refuse its service account.

The harness is ``test_talon_actions``' (real routers, a real in-memory database), with the agent data
store, incidents and file analysis routers added, ``test_talon_collect_start``'s ``talon-analyst``
(the service account) and ``svc`` (both analysts assigned to ACME), and a counter in place of the
MinIO client every route here would open.

Pinned here:
- every route of the agent data store and of file analysis, every case data store and case report
  template route, the case reports rendered from a stored template and the customer reports' stored
  PDF carry a refusal right after their scope check, so nothing is read first; nothing else in their
  routers carries one (the alert and ``ai_trigger`` routes talon-analyst uses included);
- the service account is refused (403, ``FILES_REFUSED``) on routes of each group, by its name or the
  configured one, whatever its role, and no MinIO client is opened;
- an ordinary analyst and an admin are not refused: the routes answer as before;
- ``/file-analysis/velociraptor/enumerate`` and ``/submit`` keep the collection refusal and its text;
- who the refusal holds (the recorded id, the configured name, ``talon-analyst`` in any case), and
  its log line.

Run with: cd backend && python -m pytest tests/test_talon_service_account_files.py
"""

import asyncio
import os
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402
from loguru import logger  # noqa: E402
from sqlalchemy import update  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

import app.data_store.data_store_operations as data_store_operations  # noqa: E402
import tests.test_talon_actions as harness  # noqa: E402
from app.connectors.talon.models.talon_v2 import TalonConnectorSettings  # noqa: E402
from app.connectors.talon.services import talon_service_account  # noqa: E402
from app.connectors.talon.services.talon_service_account import (  # noqa: E402
    FILES_REFUSED,
)
from app.data_store import data_store_routes  # noqa: E402
from app.db.universal_models import AgentDataStore  # noqa: E402
from app.db.universal_models import IncidentManagementCustomerReport  # noqa: E402
from app.file_analysis import routes as file_analysis_routes  # noqa: E402
from app.file_analysis.services import state_store  # noqa: E402
from app.incidents.routes import customer_report as customer_report_routes  # noqa: E402
from app.incidents.routes import db_operations as db_operations_routes  # noqa: E402
from app.incidents.routes import incident_report as incident_report_routes  # noqa: E402
from tests.test_talon_actions import ACME  # noqa: E402
from tests.test_talon_actions import HOST  # noqa: E402
from tests.test_talon_actions import VID  # noqa: E402
from tests.test_talon_actions import as_user  # noqa: E402
from tests.test_talon_collect_start import SERVICE  # noqa: E402
from tests.test_talon_collect_start import service_users  # noqa: E402

FILES = talon_service_account.refuse_talon_service_account_files_dependency
STARTS = talon_service_account.refuse_talon_service_account_dependency
REFUSALS = {FILES, STARTS}


# ── every route, structurally ─────────────────────────────────────────────────


def route_dependencies(router):
    """(method, path) → the route's own dependencies, in order, for every route of ``router``."""
    return {
        (method, route.path): [d.dependency for d in route.dependencies]
        for route in router.routes
        if isinstance(route, APIRoute)
        for method in route.methods
    }


def refused_first(dependencies, refusal):
    """The scope check, then ``refusal``: nothing runs, or reads, before the refusal."""
    return len(dependencies) >= 2 and getattr(dependencies[0], "__name__", None) == "_require_any_scope" and dependencies[1] is refusal


def unrefused(routes, keys, refusal=FILES):
    """Of ``keys``, the routes without ``refusal`` right after their scope check."""
    return sorted(key for key in keys if not refused_first(routes[key], refusal))


def refusing(routes, keys):
    """Of ``keys``, the routes that carry either refusal."""
    return sorted(key for key in keys if REFUSALS & set(routes[key]))


AGENT_DATA_STORE = {
    ("POST", "/upload"),
    ("GET", "/agent/{agent_id}/artifacts"),
    ("GET", "/agent/{agent_id}/artifacts/{artifact_id}"),
    ("GET", "/agent/{agent_id}/artifacts/{artifact_id}/download"),
    ("DELETE", "/agent/{agent_id}/artifacts/{artifact_id}"),
}
CASE_DATA_STORE = {
    ("GET", "/case/data-store"),
    ("GET", "/case/data-store/{case_id}"),
    ("GET", "/case/data-store/download/{case_id}/{file_name}"),
    ("POST", "/case/data-store/upload"),
    ("DELETE", "/case/data-store/{case_id}/{file_name}"),
}
CASE_REPORT_TEMPLATES = {
    ("GET", "/case-report-template"),
    ("GET", "/case-report-template/do-default-template-exists"),
    ("POST", "/case-report-template/default-template"),
    ("GET", "/case-report-template/download/{file_name}"),
    ("POST", "/case-report-template/upload"),
    ("DELETE", "/case-report-template/{file_name}"),
}
#: What talon-analyst uses in ``db_operations``: its admin bootstrap, and the alert routes CoPilot runs
#: under a person's token when that person approves a Talon action.
TALON_ANALYST_USES = {
    ("GET", "/ai_trigger/{customer_code}"),
    ("PUT", "/ai_trigger"),
    ("PUT", "/alert/status"),
    ("PUT", "/alert/assigned-to"),
    ("POST", "/alert/comment"),
}
#: The case reports rendered from a stored template, and the customer reports' stored PDF.
RENDERED_FROM_A_TEMPLATE = {("POST", "/generate-report-docx"), ("POST", "/generate-report-pdf")}
CUSTOMER_REPORT_FILES = {("POST", "/generate/background"), ("GET", "/{report_id}/download"), ("DELETE", "/{report_id}")}
#: The file analysis routes that start a Velociraptor collection keep that refusal, and its text.
STARTS_A_COLLECTION = {("POST", "/velociraptor/enumerate"), ("POST", "/submit")}


def _stored_files(path):
    return any(path == prefix or path.startswith(f"{prefix}/") for prefix in ("/case/data-store", "/case-report-template"))


def test_every_agent_data_store_route_refuses_the_service_account():
    routes = route_dependencies(data_store_routes.agent_data_store_router)
    assert AGENT_DATA_STORE <= set(routes)
    assert unrefused(routes, routes) == []


def test_every_case_data_store_and_report_template_route_refuses_the_service_account_and_only_those():
    routes = route_dependencies(db_operations_routes.incidents_db_operations_router)
    stored = {key for key in routes if _stored_files(key[1])}
    assert CASE_DATA_STORE | CASE_REPORT_TEMPLATES <= stored
    assert unrefused(routes, stored) == []
    # The rest of the router is unchanged, what talon-analyst uses included.
    assert TALON_ANALYST_USES <= set(routes)
    assert refusing(routes, set(routes) - stored) == []


@pytest.mark.parametrize(
    "router, refused",
    [
        (incident_report_routes.incidents_report_router, RENDERED_FROM_A_TEMPLATE),
        (customer_report_routes.customer_reports_router, CUSTOMER_REPORT_FILES),
    ],
    ids=["case reports", "customer reports"],
)
def test_the_report_routes_that_read_or_write_a_stored_file_refuse_the_service_account(router, refused):
    routes = route_dependencies(router)
    assert refused <= set(routes)
    assert unrefused(routes, refused) == []
    # The CSV exports, the report list, its status and the visibility switch read or change rows only.
    assert refusing(routes, set(routes) - refused) == []


def test_every_file_analysis_route_refuses_the_service_account():
    routes = route_dependencies(file_analysis_routes.file_analysis_router)
    assert STARTS_A_COLLECTION | {("POST", "/upload"), ("GET", "/job/{job_id}"), ("GET", "/history")} <= set(routes)
    assert unrefused(routes, STARTS_A_COLLECTION, refusal=STARTS) == []
    assert unrefused(routes, set(routes) - STARTS_A_COLLECTION) == []


# ── through the routes ────────────────────────────────────────────────────────


class _Db(harness._Db):
    """The harness's tables, plus the agent data store's and the customer reports'."""

    async def create(self):
        await super().create()
        tables = [AgentDataStore.__table__, IncidentManagementCustomerReport.__table__]
        async with self.engine.begin() as conn:
            await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=tables))
        return self


_HARNESS_APP = harness._app


def _app(db):
    """The harness's app (CoPilot's error shape, the in-memory database) and the routers under test."""
    from app.routers import data_store
    from app.routers import file_analysis
    from app.routers import incidents

    app = _HARNESS_APP(db)
    for module in (data_store, incidents, file_analysis):
        app.include_router(module.router)
    return app


class Minio:
    """Every MinIO client the routes here would open (``data_store_operations``, file analysis'
    ``state_store``): counted, and never a real one."""

    def __init__(self):
        self.opened = 0

    async def create_session(self):
        self.opened += 1
        raise RuntimeError("no MinIO in these tests")


def call(scenario, *, service_username=None, service_as_admin=False):
    """Run ``scenario(client, ctx)``; ``ctx.minio`` counts the MinIO clients opened.
    ``service_username`` is the configured name; ``service_as_admin`` gives the service account an
    admin's token and role."""
    minio = Minio()

    async def run(client, ctx):
        ctx.minio = minio
        if service_username is not None:
            async with ctx.db.session() as session:
                await session.execute(
                    update(TalonConnectorSettings)
                    .where(TalonConnectorSettings.connector_name == "Talon")
                    .values(collect_service_username=service_username),
                )
                await session.commit()
        return await scenario(client, ctx)

    with ExitStack() as stack:
        stack.enter_context(service_users())
        if service_as_admin:
            stack.enter_context(patch.dict(harness.SCOPES, {SERVICE: ["admin"]}))
            stack.enter_context(patch.dict(harness.USERS, {SERVICE: (20, 1, [])}))
        stack.enter_context(patch.object(harness, "_Db", _Db))
        stack.enter_context(patch.object(harness, "_app", _app))
        stack.enter_context(patch.object(data_store_operations, "create_session", minio.create_session))
        stack.enter_context(patch.object(state_store, "create_session", minio.create_session))
        return harness.call(run)


def upload(name="note.txt", content=b"hello", content_type="text/plain"):
    return {"files": {"file": (name, content, content_type)}}


#: Routes of each group, as an analyst calls them: list, read, download, upload, delete.
REPRESENTATIVE = [
    ("GET", "/agent_data_store/agent/021/artifacts", {}),
    ("GET", "/agent_data_store/agent/021/artifacts/1/download", {}),
    ("POST", "/agent_data_store/upload", {"data": {"bucket_name": "velociraptor-artifacts", "object_name": "021/F.1/x.zip"}, **upload()}),
    ("GET", "/incidents/db_operations/case/data-store", {}),
    ("GET", "/incidents/db_operations/case/data-store/download/1/note.txt", {}),
    ("POST", "/incidents/db_operations/case/data-store/upload", {"params": {"case_id": 1}, **upload()}),
    ("DELETE", "/incidents/db_operations/case/data-store/1/note.txt", {}),
    ("GET", "/incidents/db_operations/case-report-template/download/report.html", {}),
    ("POST", "/incidents/db_operations/case-report-template/upload", upload("report.html", b"<p>{{ case.name }}</p>", "text/html")),
    ("POST", "/incidents/report/generate-report-pdf", {"json": {"case_id": 1, "template_name": "report.html"}}),
    ("GET", "/incidents/customer_reports/1/download", {}),
    ("DELETE", "/incidents/customer_reports/1", {}),
    ("GET", "/file-analysis/history", {"params": {"customer_code": ACME}}),
    ("GET", "/file-analysis/job/0123abcd", {}),
    ("POST", "/file-analysis/upload", {"data": {"customer_code": ACME}, **upload()}),
]


@pytest.mark.parametrize("name", [SERVICE, "svc"])
def test_the_service_account_is_refused_on_each_group_and_no_minio_client_is_opened(name):
    # `svc` is the configured name; `talon-analyst` is held either way.
    async def scenario(client, ctx):
        answers = []
        for method, path, kwargs in REPRESENTATIVE:
            response = await client.request(method, path, headers=as_user(name), **kwargs)
            answers.append((method, path, response.status_code, response.json()))
        return answers, ctx.minio.opened

    answers, opened = call(scenario, service_username="svc")
    refused = (403, {"success": False, "message": FILES_REFUSED})
    assert [answer for answer in answers if answer[2:] != refused] == []
    assert opened == 0


def test_the_service_account_is_refused_whatever_its_role_and_an_admin_is_not():
    path = "/agent_data_store/agent/021/artifacts/1"  # deleting a stored file is an admin's

    async def scenario(client, ctx):
        refused = await client.delete(path, headers=as_user(SERVICE))
        admin = await client.delete(path, headers=as_user("admin"))
        return refused, admin, ctx.minio.opened

    refused, admin, opened = call(scenario, service_as_admin=True)
    assert refused.status_code == 403 and refused.json()["message"] == FILES_REFUSED
    # The admin reaches the route, which finds no such file.
    assert admin.status_code == 404 and admin.json()["message"] == "Artifact 1 not found for agent 021"
    assert opened == 0


def test_an_ordinary_analyst_is_not_refused():
    stored = {
        "bucket_name": "velociraptor-artifacts",
        "object_key": "021/F.1/x.zip",
        "file_name": "note.txt",
        "file_size": 5,
        "file_hash": "0" * 64,
        "content_type": "text/plain",
    }

    async def scenario(client, ctx):
        store = AsyncMock(return_value=stored)
        with ExitStack() as stack:
            stack.enter_context(patch.object(data_store_routes, "upload_file_to_datastore", store))
            stack.enter_context(
                patch.object(db_operations_routes, "list_case_report_template_data_store_files", AsyncMock(return_value=["report.html"])),
            )
            stack.enter_context(patch.object(state_store, "list_history", AsyncMock(return_value=[])))
            h = as_user("ana")
            answers = {
                "agent data store": await client.get("/agent_data_store/agent/021/artifacts", headers=h),
                "agent data store upload": await client.post(
                    "/agent_data_store/upload",
                    data={"bucket_name": "velociraptor-artifacts", "object_name": "021/F.1/x.zip"},
                    headers=h,
                    **upload(),
                ),
                "case data store": await client.get("/incidents/db_operations/case/data-store", headers=h),
                "report templates": await client.get("/incidents/db_operations/case-report-template", headers=h),
                "customer report": await client.get("/incidents/customer_reports/1/download", headers=h),
                "file analysis": await client.get("/file-analysis/history", params={"customer_code": ACME}, headers=h),
            }
        return {what: (response.status_code, response.json()) for what, response in answers.items()}, store.await_count

    answers, stores = call(scenario)
    assert {what: status for what, (status, _) in answers.items()} == {
        "agent data store": 200,
        "agent data store upload": 200,
        "case data store": 200,
        "report templates": 200,
        "customer report": 404,
        "file analysis": 200,
    }
    assert answers["agent data store"][1]["data"] == [] and stores == 1
    assert answers["report templates"][1]["case_report_template_data_store"] == ["report.html"]
    # The route's own answer: there is no such report.
    assert answers["customer report"][1]["message"] == "Report with ID 1 not found"


def test_enumerate_and_submit_keep_the_collection_refusal_and_its_text():
    async def scenario(client, ctx):
        h = as_user(SERVICE)
        listed = await client.post(
            "/file-analysis/velociraptor/enumerate",
            json={"customer_code": ACME, "client_id": VID, "target_path": "C:\\Windows\\Temp\\*"},
            headers=h,
        )
        submitted = await client.post(
            "/file-analysis/submit",
            json={"source": "host_path", "customer_code": ACME, "hostname": HOST, "target_path": "C:\\Windows\\Temp\\x.txt"},
            headers=h,
        )
        return listed, submitted, ctx.minio.opened

    listed, submitted, opened = call(scenario)
    for response in (listed, submitted):
        assert response.status_code == 403 and response.json()["message"] == talon_service_account.REFUSED
    assert opened == 0


@pytest.mark.parametrize(
    "user, refused",
    [
        (SimpleNamespace(id=20, username="talon-analyst", role_id=2), True),
        (SimpleNamespace(id=30, username="Talon-Analyst", role_id=1), True),  # any case, any role
        (SimpleNamespace(id=21, username="svc", role_id=2), True),  # the configured name
        (SimpleNamespace(id=22, username="renamed", role_id=2), True),  # the recorded id, after a rename
        (SimpleNamespace(id=2, username="ana", role_id=2), False),
        (SimpleNamespace(id=1, username="admin", role_id=1), False),
    ],
    ids=["by name", "any case and role", "configured name", "recorded id", "an analyst", "an admin"],
)
def test_who_the_refusal_holds_and_its_log_line(user, refused):
    row = TalonConnectorSettings(connector_name="Talon", collect_service_username="svc", collect_service_user_id=22)
    lines = []

    async def refuse():
        try:
            await talon_service_account.refuse_talon_service_account_files(user, session=None)
        except HTTPException as e:
            return e.status_code, e.detail
        return None

    sink = logger.add(lambda message: lines.append(str(message)), level="WARNING")
    try:
        with patch.object(talon_service_account, "settings_row", AsyncMock(return_value=row)):
            outcome = asyncio.run(refuse())
    finally:
        logger.remove(sink)
    assert outcome == ((403, FILES_REFUSED) if refused else None)
    logged = [line for line in lines if "Refused the Talon service account" in line]
    assert len(logged) == (1 if refused else 0)
    assert all("on a route for stored files or file analysis" in line for line in logged)
