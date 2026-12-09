"""Bitdefender (GravityZone) provisioning and push settings.

GravityZone is an ``httpx.MockTransport`` behind ``gravityzone_client``; every Graylog and Grafana
step of provisioning is a recorder; the routes run for real on an in-memory SQLite database, with
token decoding and user lookup replaced (as in test_healthcheck_unhealthy_delete). Nothing leaves
the process.

Pinned here:
- provisioning starts the Graylog stream the content pack leaves paused, never asks GravityZone (its
  push settings point at a connector that can't run before the operator starts it), and says which
  compose file to start and where GravityZone must reach;
- what GravityZone is sent (the connector's URL and Basic credentials, the API key as the Basic
  user), how its answers are read (result true, a JSON-RPC error, 401/403/5xx, unreadable), a slow
  GravityZone and a lost connection told apart, TLS verification on, no secret in any message;
- the push-settings route: the customer's tenancy, deployed first, the Talon service account
  refused, a GravityZone failure a 502 (never a 401/403), audited either way (unknown when
  GravityZone may still have saved the settings);
- stored auth keys GravityZone can't use are a 400 naming the field, never echoing a value.

Run with: cd backend && python -m pytest tests/test_bitdefender_provisioning.py
"""

import asyncio
import base64
import inspect
import json
import os
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from pydantic import ValidationError  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

import app.auth.models.users  # noqa: E402,F401 — registers user/role tables
import app.connectors.talon.models.talon_v2  # noqa: E402,F401 — the service account's settings row
import app.db.universal_models  # noqa: E402,F401 — registers customers
from app.auth.models.users import UserCustomerAccess  # noqa: E402
from app.auth.utils import AuthHandler  # noqa: E402
from app.db.db_session import get_db  # noqa: E402
from app.integrations.bitdefender.routes import provision as routes  # noqa: E402
from app.integrations.bitdefender.schema.provision import (  # noqa: E402
    BitdefenderCustomerDetails,
)
from app.integrations.bitdefender.schema.provision import (  # noqa: E402
    ProvisionBitdefenderAuthKeys,
)
from app.integrations.bitdefender.schema.provision import (  # noqa: E402
    ProvisionBitdefenderResponse,
)
from app.integrations.bitdefender.services import provision as service  # noqa: E402
from app.integrations.models.customer_integration_settings import (  # noqa: E402
    CustomerIntegrations,
)
from app.integrations.models.customer_integration_settings import (  # noqa: E402
    IntegrationAuthKeys,
)
from app.integrations.models.customer_integration_settings import (  # noqa: E402
    IntegrationService,
)
from app.integrations.models.customer_integration_settings import (  # noqa: E402
    IntegrationSubscription,
)

API_KEY = "gz-api-key-0123456789abcdef"
PASSWORD = "receiver-password-s3cret"
KEYS = {
    "API_KEY": API_KEY,
    "BASIC_AUTH_USERNAME": "bitdefender",
    "BASIC_AUTH_PASSWORD": PASSWORD,
    "WEBSERVER_HOSTNAME": "firehose.example.com",
    "WEBSERVER_PORT": "3200",
    "GRAYLOG_PORT": "10514",
}
RECEIVER = "https://firehose.example.com:3200/api"


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


RECEIVER_AUTH = f"Basic {b64('bitdefender:' + PASSWORD)}"
SECRETS = (API_KEY, PASSWORD, b64("bitdefender:" + PASSWORD), b64(API_KEY + ":"))


def keys(**overrides) -> ProvisionBitdefenderAuthKeys:
    return ProvisionBitdefenderAuthKeys(**{**KEYS, **overrides})


def assert_no_secret(text: str) -> None:
    for secret in SECRETS:
        assert secret not in text


# ── the stored auth keys ────────────────────────────────────────────────────────────────────────


def test_ports_and_the_host_name_are_read_as_written_less_spaces():
    parsed = keys(WEBSERVER_HOSTNAME=" firehose.example.com ", WEBSERVER_PORT=" 03200", GRAYLOG_PORT="514 ")
    assert (parsed.WEBSERVER_HOSTNAME, parsed.WEBSERVER_PORT, parsed.GRAYLOG_PORT) == ("firehose.example.com", "3200", "514")
    assert keys(WEBSERVER_HOSTNAME="203.0.113.19").WEBSERVER_HOSTNAME == "203.0.113.19"


@pytest.mark.parametrize(
    "hostname",
    ["https://firehose.example.com", "firehose.example.com:3200", "firehose.example.com/api", "", "fire hose.example.com", ".example.com"],
)
def test_a_host_name_with_a_scheme_port_or_path_is_refused(hostname):
    with pytest.raises(ValidationError, match="WEBSERVER_HOSTNAME"):
        keys(WEBSERVER_HOSTNAME=hostname)


@pytest.mark.parametrize("port", ["0", "65536", "-1", "", "abc", "55 57", "٥٥٥٧"])
@pytest.mark.parametrize("field", ["WEBSERVER_PORT", "GRAYLOG_PORT"])
def test_a_port_outside_1_to_65535_is_refused(field, port):
    with pytest.raises(ValidationError, match=field):
        keys(**{field: port})


# ── what GravityZone is sent ────────────────────────────────────────────────────────────────────


def test_the_push_settings_point_gravityzone_at_the_connector():
    request = service.build_push_settings_request(keys())

    assert request["method"] == "setPushEventSettings"
    assert request["jsonrpc"] == "2.0"
    params = request["params"]
    assert params["status"] == 1
    assert params["serviceType"] == "cef"
    assert params["serviceSettings"] == {
        "url": RECEIVER,
        "requireValidSslCertificate": False,
        "authorization": RECEIVER_AUTH,
    }
    assert params["subscribeToEventTypes"] == {event_type: True for event_type in service.PUSH_EVENT_TYPES}
    assert {"av", "new-incident", "ransomware-mitigation", "uninstall"} <= set(params["subscribeToEventTypes"])


def test_the_connector_and_gravityzone_share_one_credential():
    # config.json's authentication_string and GravityZone's authorization must be the same string,
    # or the connector refuses every event GravityZone pushes.
    from_config = asyncio.run(service.base64_auth_header_generator("bitdefender", PASSWORD))
    assert from_config == service.basic_auth_header("bitdefender", PASSWORD) == RECEIVER_AUTH


class GravityZone:
    """A GravityZone that answers with ``answer(request)``, recording every request."""

    def __init__(self, answer):
        self.answer = answer
        self.requests = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answer(request)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler), timeout=5)


def saved(request):
    return httpx.Response(200, json={"id": "1", "jsonrpc": "2.0", "result": True})


def jsonrpc_error(message, details=None, status=200):
    def answer(request):
        error = {"code": -32602, "message": message}
        if details is not None:
            error["data"] = {"details": details}
        return httpx.Response(status, json={"id": "1", "jsonrpc": "2.0", "error": error})

    return answer


def raising(make_error):
    def answer(request):
        raise make_error(request)

    return answer


def push(monkeypatch, answer) -> GravityZone:
    gravityzone = GravityZone(answer)
    monkeypatch.setattr(service, "gravityzone_client", gravityzone.client)
    asyncio.run(service.push_settings_to_gravityzone(keys()))
    return gravityzone


def push_error(monkeypatch, answer) -> service.GravityZoneError:
    with pytest.raises(service.GravityZoneError) as caught:
        push(monkeypatch, answer)
    assert_no_secret(caught.value.message)
    return caught.value


def test_gravityzone_gets_the_settings_with_the_api_key_as_the_basic_user(monkeypatch):
    gravityzone = push(monkeypatch, saved)

    [request] = gravityzone.requests
    assert request.method == "POST"
    assert str(request.url) == service.GRAVITYZONE_PUSH_URL == "https://cloud.gravityzone.bitdefender.com/api/v1.0/jsonrpc/push"
    assert request.headers["authorization"] == f"Basic {b64(API_KEY + ':')}"
    assert json.loads(request.content) == service.build_push_settings_request(keys())


def test_an_unreachable_connector_is_gravityzones_reason_and_what_to_check(monkeypatch):
    error = push_error(monkeypatch, jsonrpc_error("Invalid params", "The web server with this URL must support TLS 1.2, at least"))

    assert error.kind == "refused"
    assert not error.outcome_unknown
    assert "Invalid params: The web server with this URL must support TLS 1.2, at least" in error.message
    assert RECEIVER in error.message
    assert "GravityZone's IP addresses" in error.message


def test_any_other_jsonrpc_error_is_relayed(monkeypatch):
    error = push_error(monkeypatch, jsonrpc_error("Server error"))
    assert error.kind == "refused"
    assert error.message == "GravityZone refused the push settings: Server error."


def test_a_rejected_api_key_says_so(monkeypatch):
    error = push_error(monkeypatch, lambda request: httpx.Response(401, text="Unauthorized"))
    assert error.kind == "rejected_key"
    assert "API key" in error.message


def test_a_key_without_the_push_api_says_so(monkeypatch):
    error = push_error(monkeypatch, lambda request: httpx.Response(403, json={"error": {"message": "Forbidden"}}))
    assert error.kind == "forbidden"
    assert "Event Push Service API" in error.message


def test_a_server_error_names_its_status(monkeypatch):
    error = push_error(monkeypatch, lambda request: httpx.Response(503, text="<html>maintenance</html>"))
    assert error.kind == "refused"
    assert error.message == "GravityZone answered HTTP 503."


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="<html>not json</html>"),
        httpx.Response(200, json=["not", "an", "object"]),
        httpx.Response(200, json={"id": "1", "jsonrpc": "2.0", "result": False}),
        httpx.Response(200, json={"id": "1", "jsonrpc": "2.0"}),
    ],
)
def test_an_unreadable_or_unconfirmed_answer_is_no_success(monkeypatch, response):
    error = push_error(monkeypatch, lambda request: response)
    assert error.kind == "bad_answer"


def test_a_slow_gravityzone_is_a_timeout_after_which_it_may_still_save(monkeypatch):
    error = push_error(monkeypatch, raising(lambda request: httpx.ReadTimeout("timed out", request=request)))

    assert error.kind == "timeout"
    assert error.outcome_unknown
    assert "within 40 seconds" in error.message
    assert RECEIVER in error.message
    assert "sending them again is safe" in error.message


def test_no_connection_to_gravityzone_says_so(monkeypatch):
    error = push_error(
        monkeypatch,
        raising(lambda request: httpx.ConnectError("[Errno 8] nodename nor servname provided", request=request)),
    )
    assert error.kind == "unreachable"
    assert "cloud.gravityzone.bitdefender.com" in error.message
    assert "nodename nor servname provided" in error.message

    error = push_error(monkeypatch, raising(lambda request: httpx.ConnectTimeout("timed out", request=request)))
    assert error.kind == "unreachable"
    assert "within 10 seconds" in error.message


def test_a_certificate_gravityzone_cant_prove_is_refused_not_ignored(monkeypatch):
    error = push_error(
        monkeypatch,
        raising(lambda request: httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed", request=request)),
    )
    assert error.kind == "tls"
    assert "CA" in error.message


def test_a_connection_lost_after_sending_may_have_saved(monkeypatch):
    error = push_error(monkeypatch, raising(lambda request: httpx.RemoteProtocolError("Server disconnected", request=request)))
    assert error.kind == "connection_lost"
    assert error.outcome_unknown


def test_no_secret_reaches_a_message_and_gravityzones_text_is_one_bounded_line(monkeypatch):
    details = f"bad key {API_KEY} for {RECEIVER_AUTH} ({PASSWORD})\n\x1b[31m" + "x" * 5000
    error = push_error(monkeypatch, jsonrpc_error("Invalid params", details))

    assert "[redacted]" in error.message
    assert "\n" not in error.message
    assert "\x1b" not in error.message
    assert len(error.message) < 1000


def test_tls_verification_is_never_switched_off_and_no_redirect_is_followed():
    assert "verify=False" not in inspect.getsource(service)

    client = service.gravityzone_client()
    try:
        assert client.follow_redirects is False
        assert client.timeout.connect == service.GRAVITYZONE_CONNECT_SECONDS
        assert client.timeout.read == service.GRAVITYZONE_READ_SECONDS
    finally:
        asyncio.run(client.aclose())


def test_the_wait_ends_before_the_frontends_nginx_gives_up():
    # /api has nginx's default 60 s proxy_read_timeout: a longer wait would answer 504 before
    # GravityZone's reason reached the operator.
    assert service.GRAVITYZONE_CONNECT_SECONDS + service.GRAVITYZONE_READ_SECONDS < 60


# ── provisioning ────────────────────────────────────────────────────────────────────────────────

DEPLOY_STEPS = (
    "validate_grafana_organization_id",
    "provision_content_pack",
    "get_stream_and_index_ids",
    "create_customer_network_connector_meta",
    "assign_stream_to_index",
    "start_stream",
    "create_grafana_datasource",
    "create_grafana_folder",
    "get_customer_meta",
    "provision_dashboards",
    "insert_into_customer_network_connectors_meta_table",
    "create_customer_directory_if_needed",
    "load_and_replace_docker_compose",
    "save_uploaded_file",
    "load_and_replace_config_json",
    "update_customer_integration_table",
)


def stream_started(stream_id):
    return SimpleNamespace(success=True, message=f"Successfully started stream {stream_id}")


def graylog_refuses(stream_id):
    raise HTTPException(status_code=500, detail=f"Failed to send POST request to /api/streams/{stream_id}/resume")


def deploy(monkeypatch, start=stream_started):
    """Provision with every Graylog and Grafana step recorded; GravityZone must not be called."""
    calls = []
    results = {
        "validate_grafana_organization_id": "2",
        "get_stream_and_index_ids": ("stream-1", "index-1", "pack-stream", "pack-input"),
        "create_customer_network_connector_meta": SimpleNamespace(grafana_datasource_uid=None, grafana_dashboard_folder_id=None),
        "create_grafana_datasource": SimpleNamespace(datasource=SimpleNamespace(uid="datasource-1")),
        "create_grafana_folder": SimpleNamespace(id=33, uid="folder-1"),
        "get_customer_meta": SimpleNamespace(customer_meta=SimpleNamespace(customer_meta_grafana_org_id="2")),
        "load_and_replace_docker_compose": "services: {}",
    }

    def recorder(name):
        async def step(*args, **kwargs):
            calls.append((name, kwargs))
            if name == "start_stream":
                return start(kwargs["stream_id"])
            return results.get(name)

        return step

    for name in DEPLOY_STEPS:
        monkeypatch.setattr(service, name, recorder(name))

    def no_gravityzone():
        raise AssertionError("provisioning must never call GravityZone")

    monkeypatch.setattr(service, "gravityzone_client", no_gravityzone)

    details = BitdefenderCustomerDetails(
        customer_name="Acme Corp",
        customer_code="acme",
        protocal_type="Tcp",
        syslog_port=10514,
        hot_data_retention=30,
        index_replicas=0,
    )
    response = asyncio.run(service.provision_bitdefender(details, keys(), session=None))
    return response, calls


def test_provisioning_starts_the_routed_stream_and_leaves_gravityzone_for_later(monkeypatch):
    response, calls = deploy(monkeypatch)
    names = [name for name, _ in calls]

    assert names.index("assign_stream_to_index") < names.index("start_stream")
    assert dict(calls)["start_stream"] == {"stream_id": "stream-1"}
    assert names[-1] == "update_customer_integration_table"

    assert response.success is True
    assert response.warnings == []
    assert response.compose_file == "/opt/CoPilot/data/data/Acme_Corp/Acme_Corp_bitdefender_docker-compose.yml"
    assert response.receiver_url == RECEIVER
    assert "push settings" in response.message


@pytest.mark.parametrize("start", [graylog_refuses, lambda stream_id: SimpleNamespace(success=False, message="no")])
def test_a_stream_graylog_wont_start_is_a_warning_not_a_failed_deploy(monkeypatch, start):
    response, calls = deploy(monkeypatch, start=start)

    assert response.success is True
    [warning] = response.warnings
    assert '"Acme_Corp - BITDEFENDER LOGS AND EVENTS"' in warning
    assert "Start it in Graylog" in warning
    # The rest of the deploy still happened, the integration marked deployed included.
    assert calls[-1][0] == "update_customer_integration_table"


# ── the routes ──────────────────────────────────────────────────────────────────────────────────

USERS = {
    "admin": SimpleNamespace(id=1, username="admin", role_id=1),
    "ana": SimpleNamespace(id=2, username="ana", role_id=2),  # ACME's analyst
    "bob": SimpleNamespace(id=3, username="bob", role_id=2),  # OTHER's analyst
    "talon-analyst": SimpleNamespace(id=7, username="talon-analyst", role_id=2),
}
SCOPES = {"admin": ["admin"], "ana": ["analyst"], "bob": ["analyst"], "talon-analyst": ["analyst"]}
TABLES = (
    "user",
    "role",
    "customers",
    "user_customer_access",
    "talon_connector_settings",
    "integration_services",
    "customer_integrations",
    "integration_subscriptions",
    "integration_auth_keys",
)
BAD_PORT = "port-xyz-123"
PUSH = "/bitdefender/push-settings"
PROVISION = "/bitdefender/provision"


class Db:
    def __init__(self):
        self.engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.factory = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)

    async def create(self) -> "Db":
        tables = [SQLModel.metadata.tables[name] for name in TABLES]
        async with self.engine.begin() as conn:
            await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=tables))
        return self

    def session(self) -> AsyncSession:
        return self.factory()


async def seed(db: Db) -> None:
    async with db.session() as session:
        session.add_all(
            [
                UserCustomerAccess(user_id=2, customer_code="ACME"),
                UserCustomerAccess(user_id=3, customer_code="OTHER"),
                UserCustomerAccess(user_id=7, customer_code="ACME"),
            ],
        )
        bitdefender = IntegrationService(service_name="BitDefender", auth_type="API_KEY")
        session.add(bitdefender)
        await session.flush()
        for code, deployed, overrides in (("ACME", True, {}), ("NEW", False, {}), ("BADKEYS", True, {"WEBSERVER_PORT": BAD_PORT})):
            integration = CustomerIntegrations(
                customer_code=code,
                customer_name=f"{code} Corp",
                integration_service_id=bitdefender.id,
                integration_service_name="BitDefender",
                deployed=deployed,
            )
            session.add(integration)
            await session.flush()
            subscription = IntegrationSubscription(customer_id=integration.id, integration_service_id=bitdefender.id)
            session.add(subscription)
            await session.flush()
            session.add_all(
                [
                    IntegrationAuthKeys(subscription_id=subscription.id, auth_key_name=name, auth_value=value)
                    for name, value in {**KEYS, **overrides}.items()
                ],
            )
        await session.commit()


def app_for(db: Db) -> FastAPI:
    api = FastAPI()
    api.include_router(routes.integration_bitdefender_router, prefix="/bitdefender")

    async def _session():
        async with db.session() as session:
            yield session

    api.dependency_overrides[get_db] = _session
    return api


def call(monkeypatch, user, path=PUSH, body=None, answer=saved):
    """One request as ``user``; returns the response and the GravityZone that was (or wasn't) asked."""
    gravityzone = GravityZone(answer)
    monkeypatch.setattr(service, "gravityzone_client", gravityzone.client)

    async def _inner():
        db = await Db().create()
        try:
            await seed(db)

            async def resolve_user(self, request, username):
                return USERS.get(username)

            with patch.object(AuthHandler, "decode_token", lambda self, token: (token, SCOPES.get(token, []))), patch.object(
                AuthHandler,
                "_resolve_user",
                resolve_user,
            ):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_for(db)), base_url="http://test") as client:
                    return await client.post(path, json=body or {"customer_code": "ACME"}, headers={"Authorization": f"Bearer {user}"})
        finally:
            await db.engine.dispose()

    return asyncio.run(_inner()), gravityzone


def audit_text(row) -> str:
    return json.dumps({"details": row.details, "new_value": row.new_value, "old_value": row.old_value})


@pytest.mark.parametrize("user", ["admin", "ana"])
def test_the_push_settings_are_sent_and_audited(monkeypatch, audit_rows, user):
    response, gravityzone = call(monkeypatch, user)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["success"] is True
    assert body["receiver_url"] == RECEIVER
    assert RECEIVER in body["message"]
    assert len(gravityzone.requests) == 1

    [row] = audit_rows
    assert row.action == "bitdefender.push_settings"
    assert row.result == "success"
    assert row.actor_username == user
    assert row.customer_code == "ACME"
    assert row.entity_type == "customer_integration"
    assert row.new_value == {"receiver_url": RECEIVER}
    assert_no_secret(audit_text(row))
    assert_no_secret(response.text)


def test_an_analyst_of_another_customer_is_refused_before_gravityzone_is_asked(monkeypatch, audit_rows):
    response, gravityzone = call(monkeypatch, "bob")

    assert response.status_code == 403
    assert gravityzone.requests == []
    assert audit_rows == []


def test_the_talon_service_account_may_not_act_with_the_customers_gravityzone_key(monkeypatch, audit_rows):
    response, gravityzone = call(monkeypatch, "talon-analyst")

    assert response.status_code == 403
    assert gravityzone.requests == []


def test_an_integration_not_deployed_yet_is_a_409(monkeypatch):
    response, gravityzone = call(monkeypatch, "admin", body={"customer_code": "NEW"})

    assert response.status_code == 409
    assert "Deploy the Bitdefender integration first" in response.json()["detail"]
    assert gravityzone.requests == []


def test_a_customer_without_the_integration_is_a_404(monkeypatch):
    response, gravityzone = call(monkeypatch, "admin", body={"customer_code": "NOBODY"})

    assert response.status_code == 404
    assert gravityzone.requests == []


def test_stored_keys_gravityzone_cant_use_are_a_400_naming_the_field_not_the_value(monkeypatch):
    response, gravityzone = call(monkeypatch, "admin", body={"customer_code": "BADKEYS"})

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "WEBSERVER_PORT" in detail
    assert BAD_PORT not in detail
    assert gravityzone.requests == []


def test_gravityzone_rejecting_the_key_is_a_502_never_a_401(monkeypatch, audit_rows):
    response, _ = call(monkeypatch, "admin", answer=lambda request: httpx.Response(401, text="Unauthorized"))

    # A 401 from CoPilot's own API would log the analyst out.
    assert response.status_code == 502
    assert "API key" in response.json()["detail"]
    [row] = audit_rows
    assert row.result == "failure"
    assert "API key" in row.details


def test_gravityzone_refusing_the_settings_is_a_502_with_its_reason(monkeypatch, audit_rows):
    answer = jsonrpc_error("Invalid params", "The web server with this URL must support TLS 1.2, at least")
    response, _ = call(monkeypatch, "admin", answer=answer)

    assert response.status_code == 502
    assert "must support TLS 1.2" in response.json()["detail"]
    assert audit_rows[0].result == "failure"


def test_a_slow_gravityzone_is_audited_as_unknown(monkeypatch, audit_rows):
    response, _ = call(monkeypatch, "admin", answer=raising(lambda request: httpx.ReadTimeout("timed out", request=request)))

    assert response.status_code == 502
    assert "within 40 seconds" in response.json()["detail"]
    [row] = audit_rows
    assert row.result == "unknown"


def test_provisioning_checks_the_customer_too(monkeypatch):
    async def provision_must_not_run(**kwargs):
        raise AssertionError("an analyst of another customer must not provision ACME")

    monkeypatch.setattr(routes, "provision_bitdefender", provision_must_not_run)
    response, _ = call(monkeypatch, "bob", path=PROVISION)

    assert response.status_code == 403


def test_provisioning_gets_the_customer_and_its_validated_keys(monkeypatch):
    seen = {}

    async def provision(*, customer_details, keys, session):
        seen.update(details=customer_details, keys=keys)
        return ProvisionBitdefenderResponse(success=True, message="provisioned", compose_file="/x", receiver_url=RECEIVER)

    monkeypatch.setattr(routes, "provision_bitdefender", provision)
    response, gravityzone = call(monkeypatch, "ana", path=PROVISION)

    assert response.status_code == 200, response.text
    assert response.json()["receiver_url"] == RECEIVER
    assert seen["details"].customer_name == "ACME Corp"
    assert seen["details"].syslog_port == 10514
    assert seen["keys"].WEBSERVER_HOSTNAME == "firehose.example.com"
    assert gravityzone.requests == []
