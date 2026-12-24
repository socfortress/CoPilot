"""Acronis Deploy and alerts: the Graylog index set and stream, the `acronis` alert source and the
two monitoring alerts.

Pinned here: the index set is the customer's own (`acronis-<code>`, lowercase, as Graylog wants),
the stream takes exactly the module's events for that customer, the alert source names the fields
the module ships, and each monitoring alert is titled as the route's duplicate check derives it and
goes to the default Graylog, where the Event Shipper input is.

No network, no database. Run with: cd backend && python -m pytest tests/test_acronis_provision.py
"""
import asyncio
import json
import os
import types
from datetime import datetime
from unittest.mock import AsyncMock

import pytest

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

from app.correlation.domain.extract import is_catch_all  # noqa: E402
from app.integrations.acronis.services import alert_source  # noqa: E402
from app.integrations.acronis.services import provision  # noqa: E402
from app.integrations.monitoring_alert.routes import provision as alert_route  # noqa: E402
from app.integrations.monitoring_alert.routes.provision import (  # noqa: E402
    PINNED_TO_DEFAULT_GRAYLOG,
)
from app.integrations.monitoring_alert.routes.provision import (  # noqa: E402
    PROVISION_FUNCTIONS,
)
from app.integrations.monitoring_alert.schema.provision import (  # noqa: E402
    AvailableMonitoringAlerts,
)
from app.integrations.monitoring_alert.schema.provision import (  # noqa: E402
    ProvisionMonitoringAlertRequest,
)
from app.integrations.monitoring_alert.services import provision as alert_service  # noqa: E402


def _customer(monkeypatch, name="Acme Corp"):
    async def get_customer(customer_code, session):
        return types.SimpleNamespace(customer=types.SimpleNamespace(customer_name=name))

    monkeypatch.setattr(provision, "get_customer", get_customer)
    monkeypatch.setattr(provision, "output_shard_number_to_be_set_based_on_nodes", AsyncMock(return_value=3))


# ── Graylog ────────────────────────────────────────────────────────────────


def test_the_index_names_are_the_customers_own_and_lowercase():
    assert provision.index_prefix("ACME") == "acronis-acme"
    # Graylog names the indices <prefix>_<n>: `acronis-acme*` would also read customer `acme2`.
    assert provision.index_pattern("ACME") == "acronis-acme_*"


def test_the_index_set_keeps_a_month_of_daily_indices(monkeypatch):
    _customer(monkeypatch)

    index_set = asyncio.run(provision.build_index_set_config("ACME", session=None))

    assert index_set.title == "Acme Corp - ACRONIS"
    assert index_set.index_prefix == "acronis-acme"
    assert index_set.rotation_strategy.rotation_period == "P1D"
    assert index_set.retention_strategy.max_number_of_indices == 30
    assert index_set.replicas == 0
    assert index_set.shards == 3


def test_the_stream_takes_the_modules_events_for_that_customer_only(monkeypatch):
    _customer(monkeypatch)

    stream = asyncio.run(provision.build_event_stream_config("ACME", "index-set-1", session=None))

    assert stream.title == "Acme Corp - ACRONIS"
    assert stream.index_set_id == "index-set-1"
    assert stream.matching_type == "AND"
    assert stream.remove_matches_from_default_stream is True
    assert {(r.field, r.type, r.inverted, r.value) for r in stream.rules} == {
        ("integration", 1, False, "acronis"),
        ("customer_code", 1, False, "ACME"),
    }


# ── the 'acronis' alert source ─────────────────────────────────────────────


def test_the_alert_source_names_the_fields_the_module_ships(monkeypatch):
    added = []

    def rec(kind):
        async def _add(source, name, session):
            added.append((kind, source, name))

        return _add

    for kind in ("field", "asset", "timefield", "alert_title", "ioc"):
        monkeypatch.setattr(alert_source, f"add_{kind}_name", rec(kind))

    class _Session:
        async def __aenter__(self):
            self.commit = AsyncMock()
            return self

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(alert_source, "get_db_session", lambda: _Session())
    asyncio.run(alert_source.ensure_acronis_alert_source())

    assert {source for _, source, _ in added} == {"acronis"}
    assert [n for k, _, n in added if k == "asset"] == ["acronis_host_name"]
    assert [n for k, _, n in added if k == "timefield"] == ["timestamp"]
    assert [n for k, _, n in added if k == "alert_title"] == ["message"]
    fields = {n for k, _, n in added if k == "field"}
    assert {"acronis_event_type", "acronis_severity", "acronis_verdict", "acronis_incident_link", "acronis_alert_type"} <= fields
    # The incident's evidence from its detections, and the hash CoPilot takes as its IoC.
    assert {
        "acronis_trigger_process_command_line",
        "acronis_trigger_file_sha256",
        "acronis_trigger_process_signer",
        "acronis_trigger_parent_process_sha256",
        "acronis_sha256s",
        "acronis_md5s",
        "acronis_ioc",
    } <= fields
    assert [n for k, _, n in added if k == "ioc"] == ["acronis_ioc"]
    # Never GELF's `source`: it is the module's container, not the endpoint.
    assert "source" not in fields


# ── monitoring alerts ──────────────────────────────────────────────────────

ALERTS = {
    "ACRONIS_EDR_INCIDENT_NEW": "integration:acronis AND acronis_event_type:edr_incident AND acronis_change:new",
    "ACRONIS_PROTECTION_COMPROMISED": (
        "integration:acronis AND acronis_event_type:alert AND acronis_change:new "
        "AND acronis_alert_type:(ProtectionServiceNotWorking OR QuarantineFailed)"
    ),
}


@pytest.mark.parametrize("name", sorted(ALERTS))
def test_each_alert_is_offered_and_pinned_to_the_default_graylog(name):
    assert name in AvailableMonitoringAlerts.__members__
    assert name in PROVISION_FUNCTIONS
    assert name in PINNED_TO_DEFAULT_GRAYLOG


@pytest.mark.parametrize("name", sorted(ALERTS))
def test_each_alert_is_a_per_event_definition_titled_as_the_route_checks(monkeypatch, name):
    created = []
    monkeypatch.setattr(alert_service, "provision_alert_definition", AsyncMock(side_effect=lambda model: created.append(model)))
    monkeypatch.setattr(alert_service, "ensure_acronis_alert_source", AsyncMock())

    asyncio.run(PROVISION_FUNCTIONS[name](ProvisionMonitoringAlertRequest(alert_name=name, search_within_last=60, execute_every=60)))

    (definition,) = created
    assert definition.title == name.replace("_", " ")
    # The correlation engine gets this title, the same for every incident: it must look beneath it.
    assert is_catch_all(definition.title)
    assert definition.config.query == ALERTS[name]
    assert definition.config.search_within_ms == 60_000
    assert definition.config.execute_every_ms == 60_000
    templates = {key: spec.providers[0].template for key, spec in definition.field_spec.items()}
    assert templates == {
        "ALERT_ID": "${source._id}",
        "CUSTOMER_CODE": "${source.customer_code}",
        "ALERT_SOURCE": "ACRONIS",
        "COPILOT_ALERT_ID": "NONE",
    }
    alert_service.ensure_acronis_alert_source.assert_awaited_once()


def test_the_route_module_offers_what_the_catalog_lists():
    # Guards a name typed differently in the enum and the dispatch table.
    assert set(ALERTS) <= set(alert_route.PROVISION_FUNCTIONS)


# --- the Grafana dashboard ----------------------------------------------------------------------------


def test_the_dashboard_request_accepts_the_acronis_dashboard():
    from app.connectors.grafana.schema.dashboards import AcronisDashboard
    from app.connectors.grafana.schema.dashboards import DashboardProvisionRequest

    request = DashboardProvisionRequest(dashboards=[dashboard.name for dashboard in AcronisDashboard], organizationId=2, folderId=3)

    assert request.dashboards == ["ACRONIS_SUMMARY"]


def test_the_dashboard_service_loads_the_acronis_dashboard(monkeypatch):
    from app.connectors.grafana.schema.dashboards import DashboardProvisionRequest
    from app.connectors.grafana.services import dashboards

    sent = []

    async def update_dashboard(dashboard_json, organization_id, folder_id):
        sent.append((dashboard_json, organization_id, folder_id))
        return {"id": 1, "uid": "acronis-summary", "url": "/d/acronis-summary", "status": "success", "version": 1, "slug": "acronis"}

    monkeypatch.setattr(dashboards, "update_dashboard", update_dashboard)
    request = DashboardProvisionRequest(dashboards=["ACRONIS_SUMMARY"], organizationId=2, folderId=3, datasourceUid="acronis-ds")

    response = asyncio.run(dashboards.provision_dashboards(request))

    assert response.success is True
    ((dashboard_json, organization_id, folder_id),) = sent
    assert (organization_id, folder_id) == (2, 3)
    assert dashboard_json["title"] == "ACRONIS - _SUMMARY"
    assert "acronis-ds" in str(dashboard_json)


def test_the_acronis_dashboards_links_take_the_grafana_address_given(monkeypatch):
    from app.connectors.grafana.schema.dashboards import DashboardProvisionRequest
    from app.connectors.grafana.services import dashboards

    sent = []

    async def update_dashboard(dashboard_json, organization_id, folder_id):
        sent.append(dashboard_json)
        return {"id": 1, "uid": "acronis-summary", "url": "/d/acronis-summary", "status": "success", "version": 1, "slug": "acronis"}

    monkeypatch.setattr(dashboards, "update_dashboard", update_dashboard)
    request = DashboardProvisionRequest(
        dashboards=["ACRONIS_SUMMARY"],
        organizationId=2,
        folderId=3,
        datasourceUid="acronis-ds",
        grafana_url="https://grafana.example.com",
    )

    asyncio.run(dashboards.provision_dashboards(request))

    (dashboard_json,) = sent
    assert "https://grafana.example.com/explore" in json.dumps(dashboard_json)
    assert "grafana.company.local" not in json.dumps(dashboard_json)


# --- Deploy rolls back what it created when a step fails -------------------------------------------


class _Session:
    def __init__(self, fail_execute=False):
        self.calls = []
        self.fail_execute = fail_execute

    async def execute(self, statement):
        self.calls.append("execute")
        if self.fail_execute:
            raise RuntimeError("Lost connection to MySQL server during query")

    async def commit(self):
        self.calls.append("commit")

    async def rollback(self):
        self.calls.append("rollback")


class _Deploy:
    """Every external step of provision_acronis replaced by a recorder; `fail` names the one that raises."""

    def __init__(self, monkeypatch, fail=None, undo_fails=()):
        self.done = []
        self.undone = []
        self.scheduled = 0
        self.fail = fail
        self.undo_fails = set(undo_fails)
        self.dashboards_ok = True
        self.meta_ok = True

        self.error = None  # what the failing step raises, else an HTTPException(502)

        def step(name, value):
            async def run(*args, **kwargs):
                if self.fail == name:
                    from fastapi import HTTPException

                    raise self.error or HTTPException(status_code=502, detail=f"{name} went wrong")
                self.done.append(name)
                return value() if callable(value) else value

            return run

        def undo(name):
            async def run(*args, **kwargs):
                self.undone.append((name, args, kwargs))
                if name in self.undo_fails:
                    raise RuntimeError(f"cannot remove {name}")

            return run

        ns = types.SimpleNamespace
        monkeypatch.setattr(provision, "create_index_set", step("index_set", ns(data=ns(id="is-1"))))
        monkeypatch.setattr(provision, "create_event_stream", step("stream", ns(data=ns(stream_id="st-1"))))
        monkeypatch.setattr(provision, "start_stream", step("start_stream", None))
        monkeypatch.setattr(provision, "_grafana_org_id", step("org", 7))
        monkeypatch.setattr(provision, "create_grafana_datasource", step("datasource", ns(datasource=ns(uid="ds-1"))))
        monkeypatch.setattr(provision, "create_grafana_folder", step("folder", ns(id=42)))
        monkeypatch.setattr(provision, "provision_dashboards", step("dashboards", lambda: ns(success=self.dashboards_ok)))
        monkeypatch.setattr(provision, "ensure_acronis_alert_source", step("alert_source", None))
        monkeypatch.setattr(provision, "create_integration_meta", step("meta", lambda: ns(success=self.meta_ok)))
        self.grafana_url = None  # the deployment's Grafana address, from the customer provisioning defaults

        async def grafana_url(column_name, session):
            assert column_name == "grafana_url"
            return self.grafana_url

        monkeypatch.setattr(provision, "get_customer_default_settings_attribute", grafana_url, raising=False)
        monkeypatch.setattr(provision, "delete_index_by_id", undo("index_set"))
        monkeypatch.setattr(provision, "delete_stream", undo("stream"))
        monkeypatch.setattr(provision, "delete_grafana_datasource", undo("datasource"))
        monkeypatch.setattr(provision, "delete_folder", undo("folder"))
        monkeypatch.setattr(provision, "_delete_integration_meta", undo("meta"))
        self.forgotten = []

        async def start_over(session, customer_code, deployed_at):
            self.forgotten.append((customer_code, deployed_at))
            session.calls.append("forget")

        monkeypatch.setattr(provision, "start_over", start_over, raising=False)
        monkeypatch.setattr(provision, "utcnow", lambda: datetime(2026, 12, 11, 10, 0, 0), raising=False)

    async def schedule(self):
        if self.fail == "schedule":
            raise RuntimeError("scheduler unavailable")
        self.scheduled += 1

    def run(self, session):
        request = provision.ProvisionAcronisRequest(customer_code="ACME")
        return asyncio.run(provision.provision_acronis(request, session, schedule=self.schedule))

    def undone_names(self):
        return [name for name, _, _ in self.undone]


def _refused(deploy, session):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as refused:
        deploy.run(session)
    return refused.value


def test_a_successful_deploy_schedules_the_collection_and_undoes_nothing(monkeypatch):
    deploy = _Deploy(monkeypatch)
    session = _Session()

    response = deploy.run(session)

    assert response.success is True
    assert deploy.scheduled == 1
    assert deploy.undone == []
    assert session.calls == ["forget", "execute", "commit"]


def test_a_deploy_starts_the_customers_collection_over_from_the_last_day(monkeypatch):
    # The index set is new: a cursor left from an earlier deployment would skip what the old index held.
    deploy = _Deploy(monkeypatch)
    session = _Session()

    deploy.run(session)

    assert deploy.forgotten == [("ACME", datetime(2026, 12, 11, 10, 0, 0))]  # its first read is reported past a day
    assert session.calls.index("forget") < session.calls.index("commit")  # in the Deploy's own transaction


def test_a_deploy_that_fails_after_starting_the_customer_over_keeps_its_cursor(monkeypatch):
    # The cursor is started over in the Deploy's own transaction: marking it deployed fails, and both
    # are rolled back.
    deploy = _Deploy(monkeypatch)
    session = _Session(fail_execute=True)

    error = _refused(deploy, session)

    assert session.calls[:2] == ["forget", "execute"]
    assert "commit" not in session.calls and "rollback" in session.calls
    assert error.detail.startswith("Acronis deployment failed while marking the integration deployed.")


def test_a_failed_deploy_keeps_the_cursor(monkeypatch):
    deploy = _Deploy(monkeypatch, fail="schedule")
    session = _Session()

    _refused(deploy, session)

    assert "commit" not in session.calls  # whatever ran was rolled back
    assert "rollback" in session.calls


def test_a_failed_step_removes_what_the_deploy_created_newest_first(monkeypatch):
    deploy = _Deploy(monkeypatch, fail="dashboards")
    session = _Session()

    error = _refused(deploy, session)

    assert deploy.undone == [
        ("folder", (7, 42), {}),
        ("datasource", (), {"organization_id": 7, "datasource_uid": "ds-1"}),
        ("stream", (), {"stream_id": "st-1"}),
        ("index_set", (), {"index_id": "is-1"}),
    ]
    assert error.status_code == 502
    assert error.detail == (
        "Acronis deployment failed while provisioning the Grafana dashboards. Everything it had created for this customer was removed."
    )
    assert deploy.scheduled == 0
    assert "execute" not in session.calls  # never marked deployed
    assert "rollback" in session.calls


def test_a_failure_before_anything_was_created_undoes_nothing(monkeypatch):
    deploy = _Deploy(monkeypatch, fail="index_set")

    error = _refused(deploy, _Session())

    assert deploy.undone == []
    assert error.detail == "Acronis deployment failed while creating the Graylog index set. Nothing was created."


def test_a_dashboard_grafana_did_not_take_fails_the_deploy(monkeypatch):
    deploy = _Deploy(monkeypatch)
    deploy.dashboards_ok = False

    error = _refused(deploy, _Session())

    assert deploy.undone_names() == ["folder", "datasource", "stream", "index_set"]
    assert error.detail == (
        "Acronis deployment failed while provisioning the Grafana dashboards. Everything it had created for this customer was removed."
    )
    assert deploy.scheduled == 0


def test_metadata_that_was_not_stored_fails_the_deploy(monkeypatch):
    deploy = _Deploy(monkeypatch)
    deploy.meta_ok = False

    error = _refused(deploy, _Session())

    # Nothing was stored, so there is no row to remove.
    assert deploy.undone_names() == ["folder", "datasource", "stream", "index_set"]
    assert error.detail == (
        "Acronis deployment failed while storing the integration's metadata. Everything it had created for this customer was removed."
    )
    assert deploy.scheduled == 0


def test_a_failure_after_the_metadata_was_stored_removes_it_too(monkeypatch):
    deploy = _Deploy(monkeypatch, fail="schedule")

    error = _refused(deploy, _Session())

    assert deploy.undone_names() == ["meta", "folder", "datasource", "stream", "index_set"]
    assert deploy.undone[0][1][0] == "ACME"
    assert error.status_code == 502
    assert (
        error.detail
        == "Acronis deployment failed while scheduling the collection. Everything it had created for this customer was removed."
    )


def test_grafana_refusing_coPilots_credentials_never_reads_as_the_analysts_session_ending(monkeypatch):
    # The frontend signs the analyst out on a 401 from CoPilot's API (frontend/src/api/session-expiry.ts).
    from grafana_client.client import GrafanaUnauthorizedError

    deploy = _Deploy(monkeypatch, fail="datasource")
    deploy.error = GrafanaUnauthorizedError("invalid API key")

    error = _refused(deploy, _Session())

    assert error.status_code == 502
    assert error.detail == (
        "Acronis deployment failed while creating the Grafana datasource: Grafana refused CoPilot's credentials. "
        "Everything it had created for this customer was removed."
    )
    assert deploy.undone_names() == ["stream", "index_set"]


def test_grafana_forbidding_coPilot_is_said_too(monkeypatch):
    from grafana_client.client import GrafanaClientError

    deploy = _Deploy(monkeypatch, fail="folder")
    deploy.error = GrafanaClientError(403, None, "Client Error 403: Permission denied")

    error = _refused(deploy, _Session())

    assert error.status_code == 502
    assert error.detail.startswith("Acronis deployment failed while creating the Grafana folder: Grafana refused CoPilot's credentials.")


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.parametrize("step", ["index_set", "stream", "start_stream", "datasource", "folder", "dashboards"])
def test_no_401_or_403_from_a_step_is_passed_on_or_blamed_on_a_service(monkeypatch, step, status):
    # Only Grafana's own refusal says who refused: the Graylog and Grafana helpers answer their
    # failures as a 500, so a 401 or 403 here is someone else's.
    from fastapi import HTTPException

    deploy = _Deploy(monkeypatch, fail=step)
    deploy.error = HTTPException(status_code=status, detail="refused upstream")

    error = _refused(deploy, _Session())

    assert error.status_code == 502
    assert "refused" not in error.detail


def test_the_indexer_refusing_coPilot_is_not_blamed_on_grafana(monkeypatch):
    # The datasource step reads the indexer's version: its refusal carries a 401 too.
    from elasticsearch7.exceptions import AuthenticationException

    deploy = _Deploy(monkeypatch, fail="datasource")
    deploy.error = AuthenticationException(401, "security_exception", {"error": "unable to authenticate"})

    error = _refused(deploy, _Session())

    assert error.status_code == 502
    assert error.detail == (
        "Acronis deployment failed while creating the Grafana datasource. Everything it had created for this customer was removed."
    )


def test_coPilots_own_refusals_keep_their_status(monkeypatch):
    from fastapi import HTTPException

    deploy = _Deploy(monkeypatch, fail="org")
    deploy.error = HTTPException(status_code=404, detail="Customer meta with customer_code ACME not found")

    error = _refused(deploy, _Session())

    assert error.status_code == 404
    assert error.detail == "Acronis deployment failed while reading the customer's Grafana organization. Nothing was created."


def test_a_customer_without_a_grafana_organization_is_refused_before_anything_is_created(monkeypatch):
    # Read first: a customer that was never provisioned leaves nothing to roll back.
    from fastapi import HTTPException

    deploy = _Deploy(monkeypatch, fail="org")
    deploy.error = HTTPException(status_code=404, detail="Customer meta with customer_code ACME not found")

    _refused(deploy, _Session())

    assert deploy.done == []
    assert deploy.undone == []


@pytest.mark.parametrize(
    "fail, error",
    [
        ("index_set", "HTTPException"),
        ("stream", "HTTPException"),
        ("datasource", "GrafanaClientError"),
        ("dashboards", "RuntimeError"),
        ("meta", "OperationalError"),
    ],
)
def test_what_graylog_grafana_or_the_database_said_stays_in_the_log(monkeypatch, fail, error):
    # Their texts can name internal hosts, ports and SQL; the browser is told which step failed.
    from fastapi import HTTPException
    from grafana_client.client import GrafanaClientError
    from loguru import logger
    from sqlalchemy.exc import OperationalError

    upstream = "Failed to send POST request to https://graylog.internal.example:9000/api/streams with error: boom"
    deploy = _Deploy(monkeypatch, fail=fail)
    deploy.error = {
        "HTTPException": HTTPException(status_code=500, detail=upstream),
        "GrafanaClientError": GrafanaClientError(500, None, upstream),
        "RuntimeError": RuntimeError(upstream),
        "OperationalError": OperationalError("SELECT secret_column FROM customers", {}, Exception(upstream)),
    }[error]
    logged = []
    sink = logger.add(lambda message: logged.append(str(message)), level="ERROR")
    try:
        detail = _refused(deploy, _Session()).detail
    finally:
        logger.remove(sink)

    assert detail.startswith("Acronis deployment failed while ")
    assert "graylog.internal.example" not in detail and "SELECT" not in detail and "boom" not in detail
    assert any("graylog.internal.example" in line for line in logged)


def test_an_undo_that_fails_is_reported_and_the_others_still_run(monkeypatch):
    deploy = _Deploy(monkeypatch, fail="dashboards", undo_fails={"stream"})

    error = _refused(deploy, _Session())

    assert deploy.undone_names() == ["folder", "datasource", "stream", "index_set"]
    assert error.detail == (
        "Acronis deployment failed while provisioning the Grafana dashboards. Everything else it had created for this "
        "customer was removed; these could not be and must be deleted by hand: Graylog stream st-1."
    )


def test_the_route_creates_the_collection_job_inside_the_deploy(monkeypatch):
    from app.integrations.acronis.routes import provision as route

    seen = {}
    added = []

    async def provision_acronis(request, session, schedule):
        seen["request"] = request
        await schedule()
        return provision.ProvisionAcronisResponse(success=True, message="ok")

    async def add_scheduler_jobs(request):
        added.append(request)

    monkeypatch.setattr(route, "provision_acronis", provision_acronis)
    monkeypatch.setattr(route, "add_scheduler_jobs", add_scheduler_jobs)
    monkeypatch.setattr(route, "get_scheduler_instance", AsyncMock(return_value=types.SimpleNamespace(get_job=lambda job_id: None)))
    monkeypatch.setattr(route.customer_access_handler, "enforce_customer_access", AsyncMock())
    monkeypatch.setattr(route, "get_customer_integration_response", AsyncMock())
    monkeypatch.setattr(route, "find_customer_integration", AsyncMock(return_value=object()))

    request = provision.ProvisionAcronisRequest(customer_code="ACME", time_interval=10)
    response = asyncio.run(route.provision_acronis_route(request, current_user=object(), session=object()))

    assert response.success is True
    assert seen["request"] is request
    ((job,),) = [(a,) for a in added]
    assert (job.function_name, job.job_id, job.time_interval) == (
        "invoke_acronis_integration_collect",
        "invoke_acronis_integration_collect",
        10,
    )


def _integrations(*names):
    from app.integrations.schema import CustomerIntegrationsResponse

    return CustomerIntegrationsResponse.model_construct(
        available_integrations=[
            types.SimpleNamespace(
                instance_name=None,
                integration_subscriptions=[types.SimpleNamespace(integration_service=types.SimpleNamespace(service_name=name))],
            )
            for name in names
        ],
    )


def test_deploy_is_refused_for_a_customer_without_an_acronis_integration(monkeypatch):
    # Another integration is enough to pass the customer's lookup; without this check Deploy would
    # create everything and mark nothing deployed, and a real Deploy would then meet the index set.
    from fastapi import HTTPException

    from app.integrations.acronis.routes import provision as route

    deployed = AsyncMock()
    monkeypatch.setattr(route, "provision_acronis", deployed)
    monkeypatch.setattr(route.customer_access_handler, "enforce_customer_access", AsyncMock())
    monkeypatch.setattr(route, "get_customer_integration_response", AsyncMock(return_value=_integrations("Office365")))

    with pytest.raises(HTTPException) as refused:
        asyncio.run(
            route.provision_acronis_route(provision.ProvisionAcronisRequest(customer_code="ACME"), current_user=object(), session=object()),
        )

    assert refused.value.status_code == 404
    assert refused.value.detail == "The customer has no Acronis integration."
    deployed.assert_not_called()


def test_deploy_goes_ahead_for_a_customer_with_an_acronis_integration(monkeypatch):
    from app.integrations.acronis.routes import provision as route

    deployed = AsyncMock(return_value=provision.ProvisionAcronisResponse(success=True, message="ok"))
    monkeypatch.setattr(route, "provision_acronis", deployed)
    monkeypatch.setattr(route.customer_access_handler, "enforce_customer_access", AsyncMock())
    monkeypatch.setattr(route, "get_customer_integration_response", AsyncMock(return_value=_integrations("Office365", "Acronis")))

    asyncio.run(
        route.provision_acronis_route(provision.ProvisionAcronisRequest(customer_code="ACME"), current_user=object(), session=object()),
    )

    deployed.assert_called_once()


def test_a_later_deploy_leaves_the_collection_jobs_interval_and_state_alone(monkeypatch):
    # One job collects every customer: a Deploy for one customer must not reschedule it for all of
    # them, nor start it again after an admin paused it (the job is admin-only in the Scheduler).
    from app.integrations.acronis.routes import provision as route

    asked = []
    added = []

    async def provision_acronis(request, session, schedule):
        await schedule()
        return provision.ProvisionAcronisResponse(success=True, message="ok")

    async def add_scheduler_jobs(request):
        added.append(request)

    def get_job(job_id):
        asked.append(job_id)
        return object()

    monkeypatch.setattr(route, "provision_acronis", provision_acronis)
    monkeypatch.setattr(route, "add_scheduler_jobs", add_scheduler_jobs)
    monkeypatch.setattr(route, "get_scheduler_instance", AsyncMock(return_value=types.SimpleNamespace(get_job=get_job)))
    monkeypatch.setattr(route.customer_access_handler, "enforce_customer_access", AsyncMock())
    monkeypatch.setattr(route, "get_customer_integration_response", AsyncMock())
    monkeypatch.setattr(route, "find_customer_integration", AsyncMock(return_value=object()))

    request = provision.ProvisionAcronisRequest(customer_code="ACME", time_interval=1)
    asyncio.run(route.provision_acronis_route(request, current_user=object(), session=object()))

    assert asked == ["invoke_acronis_integration_collect"]
    assert added == []


@pytest.mark.parametrize("minutes", [1, 5, 60])
def test_the_collection_runs_at_least_every_hour(minutes):
    assert provision.ProvisionAcronisRequest(customer_code="ACME", time_interval=minutes).time_interval == minutes


@pytest.mark.parametrize("minutes", [0, 61, 1440])
def test_an_interval_longer_than_an_hour_is_refused(minutes):
    # One collection reads at most a day: an interval near it leaves no room for a run that fails.
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        provision.ProvisionAcronisRequest(customer_code="ACME", time_interval=minutes)


def test_the_talon_service_account_may_not_deploy():
    # Deploy creates Graylog and Grafana objects and starts collecting with the customer's credentials.
    from app.connectors.talon.services.talon_service_account import (
        refuse_talon_service_account_dependency,
    )
    from app.integrations.acronis.routes import provision as route

    (deploy,) = [r for r in route.integration_acronis_provision_scheduler_router.routes if r.path == "/provision"]
    assert refuse_talon_service_account_dependency in [d.dependency for d in deploy.dependencies]


@pytest.mark.parametrize(
    "configured, expected",
    [
        ("https://grafana.example.com", "https://grafana.example.com"),
        ("https://grafana.example.com/", "https://grafana.example.com"),
        (None, "https://grafana.company.local"),  # not set: the links are left as the dashboard has them
        ("", "https://grafana.company.local"),
    ],
)
def test_the_dashboards_links_go_to_the_deployments_grafana(monkeypatch, configured, expected):
    # The summary dashboard's "explore" link names https://grafana.company.local, as every dashboard
    # does; provision_dashboards puts the deployment's Grafana in its place, as Office365's Deploy has it.
    deploy = _Deploy(monkeypatch)
    deploy.grafana_url = configured
    requests = []

    async def provision_dashboards(request):
        requests.append(request)
        return types.SimpleNamespace(success=True)

    monkeypatch.setattr(provision, "provision_dashboards", provision_dashboards)

    deploy.run(_Session())

    ((request,),) = [(r,) for r in requests]
    assert request.grafana_url == expected
