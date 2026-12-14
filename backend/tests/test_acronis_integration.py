"""Acronis Cyber Protect Cloud: the call to the copilot-acronis-module container and its job.

Pinned here: credentials masked everywhere but on the wire, the `BASE_URL` auth key refused unless
it is an https host (the client secret is sent there), a missing or failing module raising with
something an operator can act on, the window the job asks for, and the job raising when any
customer failed (`last_success` is stamped only when the job returns).

No DB, no network. Run with: cd backend && python -m pytest tests/test_acronis_integration.py
"""
import asyncio
import contextlib
import json
import os
import types
from datetime import datetime
from datetime import timedelta

import httpx
import pytest
from pydantic import ValidationError

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

from app.integrations.modules.schema.acronis import AcronisAuthKeys  # noqa: E402
from app.integrations.modules.schema.acronis import CollectAcronis  # noqa: E402
from app.integrations.modules.schema.acronis import InvokeAcronisResponse  # noqa: E402
from app.integrations.modules.services import acronis as acronis_service  # noqa: E402
from app.schedulers.services import invoke_acronis as invoke_acronis_module  # noqa: E402

SECRETS = ("wazuh-pw-9f3a", "acronis-secret-4c88")
NOW = datetime(2026, 12, 11, 10, 0, 0)


def _payload(time_range="-15m"):
    return CollectAcronis(
        integration="acronis",
        customer_code="acme",
        graylog_host="192.0.2.20",
        graylog_port="12201",
        wazuh_indexer_host="https://192.0.2.30:9200",
        wazuh_indexer_username="admin",
        wazuh_indexer_password=SECRETS[0],
        base_url="https://us5-cloud.acronis.com",
        client_id="client-1",
        client_secret=SECRETS[1],
        time_range=time_range,
    )


# --- payload ---------------------------------------------------------------------------------


def test_rendering_the_payload_does_not_expose_credentials():
    rendered = f"{_payload()}"

    for secret in SECRETS:
        assert secret not in rendered
    assert "acme" in rendered


def test_to_wire_carries_the_real_credentials_and_the_window():
    wire = _payload().to_wire()

    assert wire["wazuh_indexer_password"] == SECRETS[0]
    assert wire["client_secret"] == SECRETS[1]
    assert wire["time_range"] == "-15m"
    assert SECRETS[1] in json.dumps(wire)


@pytest.mark.parametrize(
    "value, expected",
    [
        ("https://us5-cloud.acronis.com", "https://us5-cloud.acronis.com"),
        ("  https://US5-Cloud.Acronis.com/  ", "https://us5-cloud.acronis.com"),
    ],
)
def test_the_base_url_auth_key_is_kept_as_an_https_host(value, expected):
    keys = AcronisAuthKeys(BASE_URL=value, CLIENT_ID="client-1", CLIENT_SECRET=SECRETS[1])

    assert keys.BASE_URL == expected


@pytest.mark.parametrize(
    "value",
    [
        "http://us5-cloud.acronis.com",
        "us5-cloud.acronis.com",
        "https://user:pw@us5-cloud.acronis.com",
        "https://us5-cloud.acronis.com:8443",
        "https://us5-cloud.acronis.com/api/2",
        "https://us5-cloud.acronis.com?x=1",
        "https://us5-cloud.acronis.com#x",
    ],
)
def test_a_base_url_auth_key_that_is_not_an_https_host_is_refused_without_repeating_it(value):
    with pytest.raises(ValidationError) as excinfo:
        AcronisAuthKeys(BASE_URL=value, CLIENT_ID="client-1", CLIENT_SECRET=SECRETS[1])

    (error,) = excinfo.value.errors(include_input=False)
    assert error["loc"] == ("BASE_URL",)
    assert value.strip() not in error["msg"]


def test_the_auth_keys_never_show_the_client_secret():
    keys = AcronisAuthKeys(BASE_URL="https://us5-cloud.acronis.com", CLIENT_ID="client-1", CLIENT_SECRET=SECRETS[1])

    assert SECRETS[1] not in repr(keys)


# --- module transport ------------------------------------------------------------------------


def _fake_httpx(handler):
    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc_info):
            return False

        async def post(self, url, **kwargs):
            return handler(url, **kwargs)

    return types.SimpleNamespace(AsyncClient=_FakeAsyncClient, ConnectError=httpx.ConnectError)


def test_a_run_posts_the_unmasked_body_to_the_module(monkeypatch):
    sent = {}

    def handler(url, **kwargs):
        sent.update(url=url, body=kwargs["json"])
        return httpx.Response(200, request=httpx.Request("POST", url), json={"success": True, "message": "ok", "incidents": 1})

    monkeypatch.setattr(acronis_service, "httpx", _fake_httpx(handler))
    asyncio.run(acronis_service.post_to_copilot_acronis_module(_payload()))

    assert sent["url"] == "http://copilot-acronis-module/collect"
    assert sent["body"]["client_secret"] == SECRETS[1]


def test_an_unreachable_module_says_which_container_to_run(monkeypatch):
    def handler(url, **kwargs):
        raise httpx.ConnectError("[Errno -2] Name or service not known")

    monkeypatch.setattr(acronis_service, "httpx", _fake_httpx(handler))

    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(acronis_service.post_to_copilot_acronis_module(_payload()))

    message = str(excinfo.value)
    assert "ghcr.io/socfortress/copilot-acronis-module" in message
    assert "copilot-acronis-module" in message


def test_a_module_failure_names_what_failed(monkeypatch):
    def handler(url, **kwargs):
        detail = "Alerts: Acronis answered HTTP 403 on /api/alert_manager/v1/alerts"
        return httpx.Response(502, request=httpx.Request("POST", url), json={"detail": detail})

    monkeypatch.setattr(acronis_service, "httpx", _fake_httpx(handler))

    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(acronis_service.post_to_copilot_acronis_module(_payload()))

    assert str(excinfo.value) == "The Acronis module answered HTTP 502: Alerts: Acronis answered HTTP 403 on /api/alert_manager/v1/alerts"


def test_a_module_failure_without_a_readable_detail_still_raises(monkeypatch):
    def handler(url, **kwargs):
        return httpx.Response(500, request=httpx.Request("POST", url), text="<html>Internal Server Error</html>")

    monkeypatch.setattr(acronis_service, "httpx", _fake_httpx(handler))

    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(acronis_service.post_to_copilot_acronis_module(_payload()))

    assert str(excinfo.value) == "The Acronis module answered HTTP 500"


# --- the window ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "last_success, expected",
    [
        (None, "-1440m"),  # never succeeded: the last day
        (NOW - timedelta(minutes=10), "-15m"),  # since the last success, 5 minutes overlap
        (NOW - timedelta(minutes=10, seconds=1), "-16m"),  # whole minutes, rounded up
        (NOW - timedelta(days=3), "-1440m"),  # at most a day
        (NOW + timedelta(minutes=2), "-5m"),  # a clock ahead still reads the overlap
    ],
)
def test_the_job_reads_from_its_last_success_with_an_overlap(last_success, expected):
    assert invoke_acronis_module.collection_time_range(last_success, now=NOW) == expected


# --- scheduled job ---------------------------------------------------------------------------


def _install_fake_db(monkeypatch, customer_codes, last_success=None):
    statements = []

    class _Result:
        def scalars(self):
            return [types.SimpleNamespace(customer_code=code) for code in customer_codes]

    class _Session:
        async def execute(self, stmt):
            statements.append(stmt)
            return _Result()

    @contextlib.asynccontextmanager
    async def _get_db_session():
        yield _Session()

    monkeypatch.setattr(invoke_acronis_module, "get_db_session", _get_db_session)

    async def _metadata(_job_id):
        return types.SimpleNamespace(time_interval=5, last_success=last_success)

    monkeypatch.setattr(invoke_acronis_module, "get_scheduled_job_metadata", _metadata)
    return statements


def test_the_job_collects_only_deployed_acronis_customers(monkeypatch):
    statements = _install_fake_db(monkeypatch, ["acme"])

    async def _collect(_request, _session):
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)
    asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())

    (stmt,) = statements
    compiled = stmt.compile(compile_kwargs={"literal_binds": True})
    assert "integration_service_name = 'Acronis'" in str(compiled)
    assert "deployed" in str(compiled)


def test_the_job_asks_each_customer_for_the_window_since_its_last_success(monkeypatch):
    _install_fake_db(monkeypatch, ["acme", "contoso"], last_success=NOW - timedelta(minutes=10))
    monkeypatch.setattr(invoke_acronis_module, "utcnow", lambda: NOW)
    asked = []

    async def _collect(request, _session):
        asked.append((request.customer_code, request.time_range))
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)
    result = asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())

    assert asked == [("acme", "-15m"), ("contoso", "-15m")]
    assert result.success is True
    assert "2 customer(s)" in result.message


def test_one_customers_failure_does_not_skip_the_others_and_fails_the_run(monkeypatch):
    _install_fake_db(monkeypatch, ["broken", "failing", "healthy"])
    attempted = []

    async def _collect(request, _session):
        attempted.append(request.customer_code)
        if request.customer_code == "broken":
            raise RuntimeError("module unreachable")
        if request.customer_code == "failing":
            return InvokeAcronisResponse(success=False, message="Acronis refused the API client credentials (HTTP 401)")
        return InvokeAcronisResponse(success=True, message="ok")

    monkeypatch.setattr(invoke_acronis_module, "collect_acronis_for_customer", _collect)

    with pytest.raises(RuntimeError) as excinfo:
        asyncio.run(invoke_acronis_module.invoke_acronis_integration_collect())

    assert attempted == ["broken", "failing", "healthy"]
    message = str(excinfo.value)
    assert "2 of 3" in message
    assert "broken: module unreachable" in message
    assert "failing: Acronis refused the API client credentials (HTTP 401)" in message
