"""Customer integrations and their credentials stay within the caller's customers (GHSA-5pm9-cx3w-r93c).

``GET /integrations/customer_integrations`` returned every customer's integrations, auth keys
included, to any analyst, while the per-customer route beside it checked the customer. Only the AWS
secret was masked, so an analyst assigned to one customer read another's Office365 client secret.
The same router and its network-connector mirror took the customer from the request body on create,
delete and metadata writes without checking it, and the provisioning and collection routes used any
named customer's stored credentials. Pinned here:

- the lists hold only the caller's customers (an admin's all, an unassigned analyst's none);
- every auth key value is write-only unless it names something (``READABLE_AUTH_KEYS``), for an admin
  too, and the placeholder sent back keeps the stored secret;
- the auth-key lookup searches only the caller's customers and refuses a write-only key, while alert
  ingest's call still searches every customer;
- create, delete and metadata writes, provisioning and collection refuse another customer's code
  before anything is read or written, and still work for the caller's own customers;
- no credential reaches a log line.

Real routers, real in-memory database, real request parsing; only token decoding and user lookup are
replaced (as in test_event_source_tenant_checks). No connection leaves the process.

Run with: cd backend && python -m pytest tests/test_integration_tenant_scoping.py
"""

import asyncio
import enum
import importlib
import inspect
import os
import pkgutil
import re
import socket
import typing
from pathlib import Path
from types import NoneType
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi import APIRouter  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from fastapi import params as fastapi_params  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402
from loguru import logger  # noqa: E402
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
from app.db.universal_models import CustomersMeta  # noqa: E402
from app.integrations import routes as integration_routes  # noqa: E402
from app.integrations import schema as integration_schema  # noqa: E402
from app.integrations.models.customer_integration_settings import (  # noqa: E402
    AvailableIntegrations,
)
from app.integrations.models.customer_integration_settings import (  # noqa: E402
    AvailableIntegrationsAuthKeys,
)
from app.integrations.models.customer_integration_settings import (  # noqa: E402
    CustomerIntegrations,
)
from app.integrations.models.customer_integration_settings import (  # noqa: E402
    CustomerIntegrationsMeta,
)
from app.integrations.models.customer_integration_settings import (  # noqa: E402
    IntegrationAuthKeys,
)
from app.integrations.models.customer_integration_settings import (  # noqa: E402
    IntegrationConfig,
)
from app.integrations.models.customer_integration_settings import (  # noqa: E402
    IntegrationService,
)
from app.integrations.models.customer_integration_settings import (  # noqa: E402
    IntegrationSubscription,
)
from app.network_connectors.models.network_connectors import (  # noqa: E402
    AvailableNetworkConnectors,
)
from app.network_connectors.models.network_connectors import (  # noqa: E402
    AvailableNetworkConnectorsKeys,
)
from app.network_connectors.models.network_connectors import (  # noqa: E402
    CustomerNetworkConnectors,
)
from app.network_connectors.models.network_connectors import (  # noqa: E402
    CustomerNetworkConnectorsMeta,
)
from app.network_connectors.models.network_connectors import (  # noqa: E402
    NetworkConnectorsConfig,
)
from app.network_connectors.models.network_connectors import (  # noqa: E402
    NetworkConnectorsKeys,
)
from app.network_connectors.models.network_connectors import (  # noqa: E402
    NetworkConnectorsService,
)
from app.network_connectors.models.network_connectors import (  # noqa: E402
    NetworkConnectorsSubscription,
)

USERS = {
    "admin": SimpleNamespace(id=1, username="admin", role_id=1),
    "ana": SimpleNamespace(id=2, username="ana", role_id=2),
    "rex": SimpleNamespace(id=5, username="rex", role_id=5),
    # An analyst with no customer assigned sees no customer (#1219).
    "nobody": SimpleNamespace(id=6, username="nobody", role_id=2),
    # An analyst assigned two of the three customers.
    "mia": SimpleNamespace(id=7, username="mia", role_id=2),
}
SCOPES = {"admin": ["admin"], "ana": ["analyst"], "rex": ["responder", "analyst"], "nobody": ["analyst"], "mia": ["analyst"]}

SECRET = {"aaa": "secret-of-aaa", "bbb": "secret-of-bbb", "ccc": "secret-of-ccc"}
TENANT = {"aaa": "tenant-of-aaa", "bbb": "tenant-of-bbb", "ccc": "tenant-of-ccc"}
HUNTRESS_SECRET = "huntress-secret-typed-in"
ROTATED_SECRET = "rotated-secret-of-aaa"
MASK = integration_schema.REDACTED_AUTH_VALUE

MODELS = (
    Customers,
    CustomersMeta,
    AvailableIntegrations,
    AvailableIntegrationsAuthKeys,
    CustomerIntegrations,
    IntegrationService,
    IntegrationSubscription,
    IntegrationConfig,
    IntegrationAuthKeys,
    CustomerIntegrationsMeta,
    AvailableNetworkConnectors,
    AvailableNetworkConnectorsKeys,
    CustomerNetworkConnectors,
    NetworkConnectorsService,
    NetworkConnectorsSubscription,
    NetworkConnectorsConfig,
    NetworkConnectorsKeys,
    CustomerNetworkConnectorsMeta,
)

# The modules this advisory covers: the integration settings and network connector routers, and the
# routes that read a named customer's stored integration credentials to provision or collect.
IN_SCOPE_MODULES = (
    "app.integrations.routes",
    "app.integrations.acronis.routes",
    "app.network_connectors.routes",
    "app.integrations.carbonblack.routes",
    "app.integrations.cato.routes",
    "app.integrations.crowdstrike.routes",
    "app.integrations.darktrace.routes",
    "app.integrations.defender_for_endpoint.routes",
    "app.integrations.duo.routes",
    "app.integrations.huntress.routes",
    "app.integrations.mimecast.routes",
    "app.integrations.office365.routes",
    "app.integrations.sap_siem.routes",
    "app.integrations.socfortress_mdr.routes",
    "app.integrations.aws.routes",
    "app.integrations.bitdefender.routes",
    "app.integrations.modules.routes",
    "app.stack_provisioning.graylog.routes",
)
ROUTERS = (
    "integrations",
    "acronis",
    "network_connectors",
    "huntress",
    "office365",
    "mimecast",
    "modules",
    "stack_provisioning",
    "cato",
    "duo",
    "sap_siem",
    "darktrace",
    "carbonblack",
    "crowdstrike",
    "defenderforendpoint",
    "socfortress_mdr",
    "aws",
    "bitdefender",
)


@pytest.fixture(autouse=True)
def no_connection_leaves_the_process(monkeypatch):
    """A route that got past its check would reach Graylog, Wazuh or a vendor: refuse every connection."""

    def refuse(*args, **kwargs):
        raise ConnectionRefusedError("no network in this test")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


class Db:
    def __init__(self):
        self.engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.factory = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)

    async def create(self) -> "Db":
        # talon_connector_settings: routes that refuse the Talon service account read it.
        tables = [SQLModel.metadata.tables[name] for name in ("user", "role", "user_customer_access", "talon_connector_settings")]
        tables += [model.__table__ for model in MODELS]
        async with self.engine.begin() as conn:
            await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=tables))
        return self


async def _add_integration(session, code: str, name: str, keys: dict) -> None:
    service = IntegrationService(service_name=name, auth_type="Wazuh")
    session.add(service)
    await session.flush()
    integration = CustomerIntegrations(
        customer_code=code,
        customer_name=code.upper(),
        integration_service_id=service.id,
        integration_service_name=name,
    )
    session.add(integration)
    await session.flush()
    for key, value in keys.items():
        subscription = IntegrationSubscription(customer_id=integration.id, integration_service_id=service.id)
        session.add(subscription)
        await session.flush()
        session.add(IntegrationAuthKeys(subscription_id=subscription.id, auth_key_name=key, auth_value=value))


async def _add_network_connector(session, code: str, port: str) -> None:
    service = NetworkConnectorsService(service_name="Fortinet", auth_type="Wazuh")
    session.add(service)
    await session.flush()
    connector = CustomerNetworkConnectors(
        customer_code=code,
        customer_name=code.upper(),
        network_connector_service_id=service.id,
        network_connector_service_name="Fortinet",
    )
    session.add(connector)
    await session.flush()
    subscription = NetworkConnectorsSubscription(customer_id=connector.id, network_connectors_service_id=service.id)
    session.add(subscription)
    await session.flush()
    session.add(NetworkConnectorsKeys(subscription_id=subscription.id, auth_key_name="SYSLOG_PORT", auth_value=port))
    session.add(
        CustomerNetworkConnectorsMeta(
            customer_code=code,
            network_connector_name="Fortinet",
            graylog_index_id=f"net-idx-{code}",
            graylog_stream_id=f"net-stream-{code}",
            graylog_pipeline_id="p",
            graylog_content_pack_input_id="i",
            graylog_content_pack_stream_id="s",
            grafana_org_id="1",
            grafana_dashboard_folder_id="2",
            grafana_datasource_uid="ds",
        ),
    )


async def _seed(db: Db) -> None:
    async with db.factory() as session:
        catalogue = {
            "Office365": ("TENANT_ID", "CLIENT_ID", "CLIENT_SECRET", "API_TYPE"),
            "Huntress": ("API_KEY", "API_SECRET"),
        }
        for name, keys in catalogue.items():
            available = AvailableIntegrations(integration_name=name, description=name, integration_details=name)
            session.add(available)
            await session.flush()
            session.add_all(
                AvailableIntegrationsAuthKeys(integration_id=available.id, integration_name=name, auth_key_name=key) for key in keys
            )
        fortinet = AvailableNetworkConnectors(network_connector_name="Fortinet", description="", network_connector_details="")
        session.add(fortinet)
        await session.flush()
        session.add(
            AvailableNetworkConnectorsKeys(
                network_connector_id=fortinet.id,
                network_connector_name="Fortinet",
                auth_key_name="SYSLOG_PORT",
            ),
        )
        for index, code in enumerate(("aaa", "bbb", "ccc")):
            session.add(Customers(customer_code=code, customer_name=code.upper()))
            session.add(
                CustomersMeta(
                    customer_code=code,
                    customer_name=code.upper(),
                    customer_meta_graylog_index=f"idx-{code}",
                    customer_meta_graylog_stream=f"stream-{code}",
                    customer_meta_grafana_org_id="1",
                    customer_meta_wazuh_group=code,
                ),
            )
            await _add_integration(
                session,
                code,
                "Office365",
                {"TENANT_ID": TENANT[code], "CLIENT_ID": f"app-of-{code}", "CLIENT_SECRET": SECRET[code], "API_TYPE": "Enterprise"},
            )
            session.add(
                CustomerIntegrationsMeta(
                    customer_code=code,
                    integration_name="Office365",
                    graylog_index_id=f"o365-idx-{code}",
                    graylog_stream_id=f"o365-stream-{code}",
                    grafana_org_id="1",
                    grafana_dashboard_folder_id="2",
                ),
            )
            await _add_network_connector(session, code, port=f"551{index}")
        # ana and rex are assigned aaa, mia aaa and bbb. No analyst has ccc: only the admin sees it.
        session.add_all(UserCustomerAccess(user_id=USERS[name].id, customer_code="aaa") for name in ("ana", "rex"))
        session.add_all(UserCustomerAccess(user_id=USERS["mia"].id, customer_code=code) for code in ("aaa", "bbb"))
        await session.commit()


def _app(db: Db) -> FastAPI:
    api = FastAPI()
    for name in ROUTERS:
        api.include_router(importlib.import_module(f"app.routers.{name}").router, prefix="/api")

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


def auth_values(integrations) -> dict:
    """``{customer_code: {auth_key_name: auth_value}}`` from a list response."""
    return {
        ci["customer_code"]: {
            key["auth_key_name"]: key["auth_value"] for sub in ci["integration_subscriptions"] for key in sub["integration_auth_keys"]
        }
        for ci in integrations
    }


async def stored_keys(db: Db, code: str, name: str = "Office365") -> dict:
    async with db.factory() as session:
        rows = await session.execute(
            select(IntegrationAuthKeys.auth_key_name, IntegrationAuthKeys.auth_value)
            .join(IntegrationSubscription, IntegrationSubscription.id == IntegrationAuthKeys.subscription_id)
            .join(CustomerIntegrations, CustomerIntegrations.id == IntegrationSubscription.customer_id)
            .where(CustomerIntegrations.customer_code == code, CustomerIntegrations.integration_service_name == name),
        )
        return dict(rows.all())


async def integration_meta(db: Db, code: str) -> list:
    async with db.factory() as session:
        return list(
            (await session.execute(select(CustomerIntegrationsMeta).where(CustomerIntegrationsMeta.customer_code == code))).scalars(),
        )


def huntress_for(code: str) -> dict:
    return {
        "customer_code": code,
        "customer_name": code.upper(),
        "integration_name": "Huntress",
        "integration_config": {"auth_type": "Wazuh", "config_key": "endpoint", "config_value": "not applicable"},
        "integration_auth_keys": [
            {"auth_key_name": "API_KEY", "auth_value": "huntress-key"},
            {"auth_key_name": "API_SECRET", "auth_value": HUNTRESS_SECRET},
        ],
    }


def meta_for(code: str, index_id: str = "o365-idx-new") -> dict:
    return {
        "customer_code": code,
        "integration_name": "Office365",
        "instance_name": "second",
        "graylog_index_id": index_id,
        "graylog_stream_id": "stream",
        "grafana_org_id": "1",
        "grafana_dashboard_folder_id": "2",
    }


# --- the lists -------------------------------------------------------------------------------------

LISTS = (
    "/api/integrations/customer_integrations",
    "/api/integrations/customer_integrations_meta",
    "/api/network_connectors/customer_network_connectors",
    "/api/network_connectors/customer_network_connectors_meta",
)
LIST_KEYS = {
    "/api/integrations/customer_integrations": "available_integrations",
    "/api/integrations/customer_integrations_meta": "customer_integrations_meta",
    "/api/network_connectors/customer_network_connectors": "available_network_connectors",
    "/api/network_connectors/customer_network_connectors_meta": "customer_network_connectors_meta",
}


@pytest.mark.parametrize("path", LISTS)
@pytest.mark.parametrize(
    ("who", "expected"),
    [("admin", ["aaa", "bbb", "ccc"]), ("ana", ["aaa"]), ("rex", ["aaa"]), ("mia", ["aaa", "bbb"]), ("nobody", [])],
)
def test_a_list_holds_only_the_callers_customers(path, who, expected):
    async def scenario(client, db):
        response = await client.get(path, headers=as_user(who))
        assert response.status_code == 200, response.text
        assert sorted(row["customer_code"] for row in response.json()[LIST_KEYS[path]]) == expected

    call(scenario)


def test_the_reported_request_no_longer_returns_another_customers_secret():
    async def scenario(client, db):
        response = await client.get("/api/integrations/customer_integrations", headers=as_user("ana"))
        assert response.status_code == 200
        assert SECRET["bbb"] not in response.text
        assert TENANT["bbb"] not in response.text
        assert list(auth_values(response.json()["available_integrations"])) == ["aaa"]

    call(scenario)


@pytest.mark.parametrize("who", ["admin", "ana"])
def test_a_secret_is_returned_masked_even_to_an_admin(who):
    async def scenario(client, db):
        for path in ("/api/integrations/customer_integrations", "/api/integrations/customer_integrations/aaa"):
            response = await client.get(path, headers=as_user(who))
            assert response.status_code == 200, response.text
            assert not any(secret in response.text for secret in SECRET.values())
            values = auth_values(response.json()["available_integrations"])["aaa"]
            assert values["CLIENT_SECRET"] == MASK
            # What names the tenant and the application is still shown.
            assert values["TENANT_ID"] == TENANT["aaa"]
            assert values["CLIENT_ID"] == "app-of-aaa"
        # The database keeps the real value.
        assert (await stored_keys(db, "aaa"))["CLIENT_SECRET"] == SECRET["aaa"]

    call(scenario)


def test_another_customers_integrations_are_still_refused_by_code():
    async def scenario(client, db):
        response = await client.get("/api/integrations/customer_integrations/bbb", headers=as_user("ana"))
        assert response.status_code == 403

    call(scenario)


def test_an_analyst_with_several_customers_reads_each_of_them_and_no_other():
    async def scenario(client, db):
        listed = await client.get("/api/integrations/customer_integrations", headers=as_user("mia"))
        assert listed.status_code == 200, listed.text
        values = auth_values(listed.json()["available_integrations"])
        assert sorted(values) == ["aaa", "bbb"]
        assert [keys["CLIENT_SECRET"] for keys in values.values()] == [MASK, MASK]
        assert SECRET["ccc"] not in listed.text and TENANT["ccc"] not in listed.text

        assert (await client.get("/api/integrations/customer_integrations/bbb", headers=as_user("mia"))).status_code == 200
        assert (await client.get("/api/integrations/customer_integrations/ccc", headers=as_user("mia"))).status_code == 403

        second = await client.get(lookup("TENANT_ID", TENANT["bbb"]), headers=as_user("mia"))
        assert second.status_code == 200 and second.json()["customer_code"] == "bbb"
        assert (await client.get(lookup("TENANT_ID", TENANT["ccc"]), headers=as_user("mia"))).status_code == 404

    call(scenario)


# --- the auth key lookup ---------------------------------------------------------------------------


def lookup(key: str, value: str) -> str:
    return f"/api/integrations/integration_customer/Office365/{key}/{value}"


def test_the_auth_key_lookup_searches_only_the_callers_customers():
    async def scenario(client, db):
        own = await client.get(lookup("TENANT_ID", TENANT["aaa"]), headers=as_user("ana"))
        assert own.status_code == 200 and own.json()["customer_code"] == "aaa"

        other = await client.get(lookup("TENANT_ID", TENANT["bbb"]), headers=as_user("ana"))
        unknown = await client.get(lookup("TENANT_ID", "tenant-nobody-has"), headers=as_user("ana"))
        assert other.status_code == unknown.status_code == 404
        # Another customer's tenant reads exactly like one nobody has.
        assert detail(other) == detail(unknown).replace("tenant-nobody-has", TENANT["bbb"])

        unassigned = await client.get(lookup("TENANT_ID", TENANT["aaa"]), headers=as_user("nobody"))
        assert unassigned.status_code == 404

        admin = await client.get(lookup("TENANT_ID", TENANT["bbb"]), headers=as_user("admin"))
        assert admin.status_code == 200 and admin.json()["customer_code"] == "bbb"

    call(scenario)


@pytest.mark.parametrize("who", ["admin", "ana"])
@pytest.mark.parametrize("value", [SECRET["aaa"], "a-wrong-guess"])
def test_the_auth_key_lookup_cannot_test_guesses_of_a_secret(who, value):
    async def scenario(client, db):
        response = await client.get(lookup("CLIENT_SECRET", value), headers=as_user(who))
        # The same answer whether the guess is right or wrong.
        assert response.status_code == 400
        assert detail(response) == "CLIENT_SECRET is a write-only auth key and cannot be looked up."

    call(scenario)


def test_alert_ingest_still_resolves_any_customers_tenant():
    """`incident_alert` routes an Office365 alert by its tenant, with no user, across every customer."""

    async def scenario(client, db):
        async with db.factory() as session:
            found = await integration_routes.get_customer_by_auth_key(
                integration_name="Office365",
                auth_key_name="TENANT_ID",
                auth_key_value=TENANT["bbb"],
                session=session,
            )
        assert found.customer_code == "bbb"

    call(scenario)


# --- writes named in the body -----------------------------------------------------------------------


@pytest.mark.parametrize("who", ["ana", "rex"])
def test_another_customers_integration_cannot_be_created_changed_or_deleted(who):
    async def scenario(client, db):
        created = await client.post("/api/integrations/create_integration", json=huntress_for("bbb"), headers=as_user(who))
        assert created.status_code == 403, created.text
        assert await stored_keys(db, "bbb", "Huntress") == {}

        meta = await client.post("/api/integrations/create_integration_meta", json=meta_for("bbb"), headers=as_user(who))
        assert meta.status_code == 403, meta.text

        repointed = await client.put(
            "/api/integrations/update_meta_auto",
            json={"customer_code": "bbb", "integration_name": "Office365", "graylog_index_id": "o365-idx-aaa"},
            headers=as_user(who),
        )
        assert repointed.status_code == 403, repointed.text
        assert [m.graylog_index_id for m in await integration_meta(db, "bbb")] == ["o365-idx-bbb"]

        deleted = await client.request(
            "DELETE",
            "/api/integrations/delete_integration",
            json={"customer_code": "bbb", "integration_name": "Office365"},
            headers=as_user(who),
        )
        assert deleted.status_code == 403, deleted.text
        assert (await stored_keys(db, "bbb"))["CLIENT_SECRET"] == SECRET["bbb"]

    call(scenario)


def test_an_unassigned_analyst_writes_no_integration():
    async def scenario(client, db):
        created = await client.post("/api/integrations/create_integration", json=huntress_for("aaa"), headers=as_user("nobody"))
        assert created.status_code == 403
        assert await stored_keys(db, "aaa", "Huntress") == {}

    call(scenario)


def test_a_refused_create_says_nothing_about_another_customer():
    """The check runs before validation, so naming an unknown customer and another's read alike."""

    async def scenario(client, db):
        other = await client.post("/api/integrations/create_integration", json=huntress_for("bbb"), headers=as_user("ana"))
        unknown = await client.post("/api/integrations/create_integration", json=huntress_for("zzz"), headers=as_user("ana"))
        assert other.status_code == unknown.status_code == 403

    call(scenario)


def test_an_analyst_still_manages_their_own_customers_integrations():
    async def scenario(client, db):
        created = await client.post("/api/integrations/create_integration", json=huntress_for("aaa"), headers=as_user("ana"))
        assert created.status_code == 200, created.text
        assert (await stored_keys(db, "aaa", "Huntress"))["API_SECRET"] == HUNTRESS_SECRET

        listed = await client.get("/api/integrations/customer_integrations", headers=as_user("ana"))
        huntress = [ci for ci in listed.json()["available_integrations"] if ci["integration_service_name"] == "Huntress"]
        assert auth_values(huntress)["aaa"] == {"API_KEY": MASK, "API_SECRET": MASK}

        repaired = await client.put(
            "/api/integrations/update_meta_auto",
            json={"customer_code": "aaa", "integration_name": "Office365", "graylog_index_id": "o365-idx-repaired"},
            headers=as_user("ana"),
        )
        assert repaired.status_code == 200 and repaired.json()["success"], repaired.text
        assert [m.graylog_index_id for m in await integration_meta(db, "aaa")] == ["o365-idx-repaired"]

        deleted = await client.request(
            "DELETE",
            "/api/integrations/delete_integration",
            json={"customer_code": "aaa", "integration_name": "Huntress"},
            headers=as_user("ana"),
        )
        assert deleted.status_code == 200, deleted.text
        assert await stored_keys(db, "aaa", "Huntress") == {}

    call(scenario)


def test_an_analyst_with_several_customers_writes_to_each_of_them_and_no_other():
    async def scenario(client, db):
        for code in ("aaa", "bbb"):
            created = await client.post("/api/integrations/create_integration", json=huntress_for(code), headers=as_user("mia"))
            assert created.status_code == 200, (code, created.text)
            assert (await stored_keys(db, code, "Huntress"))["API_SECRET"] == HUNTRESS_SECRET

        refused = await client.post("/api/integrations/create_integration", json=huntress_for("ccc"), headers=as_user("mia"))
        assert refused.status_code == 403, refused.text
        assert detail(refused) == "Access denied to customer ccc"
        assert await stored_keys(db, "ccc", "Huntress") == {}

    call(scenario)


def test_the_placeholder_sent_back_keeps_the_stored_secret():
    async def scenario(client, db):
        def update(secret):
            return client.put(
                "/api/integrations/update_integration/aaa",
                json={
                    "integration_name": "Office365",
                    "integration_auth_keys": [
                        {"auth_key_name": "TENANT_ID", "auth_value": "tenant-of-aaa-moved"},
                        {"auth_key_name": "CLIENT_SECRET", "auth_value": secret},
                    ],
                },
                headers=as_user("ana"),
            )

        for unchanged in (MASK, ""):
            response = await update(unchanged)
            assert response.status_code == 200, response.text
            stored = await stored_keys(db, "aaa")
            assert stored["CLIENT_SECRET"] == SECRET["aaa"]
            assert stored["TENANT_ID"] == "tenant-of-aaa-moved"

        rotated = await update(ROTATED_SECRET)
        assert rotated.status_code == 200, rotated.text
        assert (await stored_keys(db, "aaa"))["CLIENT_SECRET"] == ROTATED_SECRET

    call(scenario)


# --- network connectors ------------------------------------------------------------------------------


async def network_connectors(db: Db, code: str) -> tuple:
    async with db.factory() as session:
        connectors = (
            await session.execute(select(CustomerNetworkConnectors).where(CustomerNetworkConnectors.customer_code == code))
        ).scalars()
        metas = (
            await session.execute(select(CustomerNetworkConnectorsMeta).where(CustomerNetworkConnectorsMeta.customer_code == code))
        ).scalars()
        return len(list(connectors)), len(list(metas))


def test_another_customers_network_connector_cannot_be_created_or_deleted():
    async def scenario(client, db):
        connector = {
            "customer_code": "bbb",
            "customer_name": "BBB",
            "network_connector_name": "Fortinet",
            "network_connector_config": {"auth_type": "Wazuh", "config_key": "endpoint", "config_value": "x"},
            "network_connector_auth_keys": [{"auth_key_name": "SYSLOG_PORT", "auth_value": "5599"}],
        }
        meta = {
            "customer_code": "bbb",
            "network_connector_name": "Fortinet",
            "graylog_index_id": "i",
            "graylog_stream_id": "s",
            "grafana_org_id": "1",
            "grafana_dashboard_folder_id": "2",
        }
        refused = [
            await client.post("/api/network_connectors/create_network_connector", json=connector, headers=as_user("ana")),
            await client.post("/api/network_connectors/create_network_connector_meta", json=meta, headers=as_user("ana")),
            await client.request(
                "DELETE",
                "/api/network_connectors/delete_network_connector",
                json={"customer_code": "bbb", "network_connector_name": "Fortinet"},
                headers=as_user("ana"),
            ),
            await client.request("DELETE", "/api/network_connectors/delete_network_connector_meta", json=meta, headers=as_user("ana")),
        ]
        assert [response.status_code for response in refused] == [403, 403, 403, 403]
        assert await network_connectors(db, "bbb") == (1, 1)

    call(scenario)


def test_an_analyst_still_removes_their_own_customers_network_connector():
    async def scenario(client, db):
        deleted = await client.request(
            "DELETE",
            "/api/network_connectors/delete_network_connector",
            json={"customer_code": "aaa", "network_connector_name": "Fortinet"},
            headers=as_user("ana"),
        )
        assert deleted.status_code == 200, deleted.text
        assert (await network_connectors(db, "aaa"))[0] == 0

    call(scenario)


# --- provisioning and collection ---------------------------------------------------------------------


def _routes():
    import copilot

    return [route for route in copilot.app.routes if isinstance(route, APIRoute)]


def _in_scope(route: APIRoute) -> bool:
    return route.endpoint.__module__.startswith(IN_SCOPE_MODULES)


def _body_model(route: APIRoute):
    for param in route.dependant.body_params:
        model = getattr(param, "type_", None) or param.field_info.annotation
        if hasattr(model, "model_fields"):
            return model
    return None


def _sample(field_or_annotation):
    """A value the field accepts: its first example, else one built from its type."""
    examples = getattr(field_or_annotation, "examples", None)
    if examples:
        return examples[0]
    annotation = getattr(field_or_annotation, "annotation", field_or_annotation)
    origin = typing.get_origin(annotation)
    if origin in (list, typing.List):
        return []
    if origin in (dict, typing.Dict):
        return {}
    if origin is typing.Union:
        return _sample(next(arg for arg in typing.get_args(annotation) if arg is not NoneType))
    if isinstance(annotation, type) and issubclass(annotation, enum.Enum):
        return next(iter(annotation)).value
    if isinstance(annotation, type) and hasattr(annotation, "model_fields"):
        return {name: _sample(field) for name, field in annotation.model_fields.items() if field.is_required()}
    return {str: "x", int: 1, float: 1.0, bool: False}.get(annotation, "x")


def _example_body(model, customer_code: str) -> dict:
    """The smallest body the route's schema accepts, naming ``customer_code``."""
    body = _sample(model)
    body["customer_code"] = customer_code
    return body


BODY_ROUTES = sorted(
    (route.path, sorted(route.methods)[0])
    for route in _routes()
    if _in_scope(route) and (model := _body_model(route)) is not None and "customer_code" in model.model_fields
)


def test_the_body_routes_are_all_found():
    # A guard on the discovery below: the provisioning and collection routes are all there.
    paths = {path for path, _ in BODY_ROUTES}
    for path in (
        "/api/huntress/provision",
        "/api/office365/provision",
        "/api/mimecast/ttp/urls",
        "/api/integrations/modules/huntress",
        "/api/acronis/provision",
        "/api/integrations/modules/acronis",
        "/api/stack_provisioning/graylog/provision/sonicwall",
        "/api/stack_decommissioning/graylog/decommission/network_connector",
        "/api/integrations/delete_integration",
    ):
        assert path in paths


@pytest.mark.parametrize(("path", "method"), BODY_ROUTES)
def test_a_route_refuses_another_customer_named_in_its_body(path, method):
    (route,) = [r for r in _routes() if r.path == path and method in r.methods]
    model = _body_model(route)

    async def scenario(client, db):
        for who, code in (("ana", "bbb"), ("mia", "ccc"), ("nobody", "aaa")):
            response = await client.request(method, path, json=_example_body(model, code), headers=as_user(who))
            assert response.status_code == 403, (who, response.text)
            assert detail(response) == f"Access denied to customer {code}"

    call(scenario)


def test_a_provision_route_still_runs_for_the_callers_own_customer():
    from app.integrations.huntress.routes import provision as huntress_provision

    provision = AsyncMock()
    schedule = AsyncMock()

    async def scenario(client, db):
        response = await client.post(
            "/api/huntress/provision",
            json={"customer_code": "aaa", "time_interval": 5},
            headers=as_user("ana"),
        )
        assert response.status_code == 200, response.text
        (request, _session), _ = provision.call_args
        assert request.customer_code == "aaa"

    with patch.object(huntress_provision, "provision_huntress", provision), patch.object(
        huntress_provision,
        "add_scheduler_jobs",
        schedule,
    ):
        call(scenario)


def test_a_collection_route_still_runs_for_the_callers_own_customer():
    from app.integrations.modules.routes import huntress as huntress_module

    collect = AsyncMock(return_value=huntress_module.InvokeHuntressResponse(success=True, message="collected"))

    async def scenario(client, db):
        response = await client.post("/api/integrations/modules/huntress", json={"customer_code": "aaa"}, headers=as_user("ana"))
        assert response.status_code == 200, response.text
        (request, _session), _ = collect.call_args
        assert request.customer_code == "aaa"

    with patch.object(huntress_module, "collect_huntress_for_customer", collect):
        call(scenario)


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("app.schedulers.services.invoke_acronis", "collect_acronis_for_customer"),
        ("app.schedulers.services.invoke_carbonblack", "collect_carbonblack_for_customer"),
        ("app.schedulers.services.invoke_cato", "collect_cato_for_customer"),
        ("app.schedulers.services.invoke_darktrace", "collect_darktrace_for_customer"),
        ("app.schedulers.services.invoke_duo", "collect_duo_for_customer"),
        ("app.schedulers.services.invoke_huntress", "collect_huntress_for_customer"),
        ("app.schedulers.services.invoke_sap_siem", "collect_sap_siem_for_customer"),
        ("app.schedulers.services.invoke_mimecast", "invoke_mimecast_for_customer"),
        ("app.schedulers.services.invoke_mimecast", "pull_ttp_urls_for_customer"),
        ("app.integrations.cato.services.provision", "create_integration_meta"),
        ("app.incidents.services.incident_alert", "get_customer_by_auth_key"),
    ],
)
def test_the_scheduler_and_services_call_without_a_user(module, name):
    """Jobs and services run with no request: they call the unchecked function, never a route."""
    function = getattr(importlib.import_module(module), name)
    signature = inspect.signature(function)
    assert "current_user" not in signature.parameters
    assert not any(isinstance(p.default, fastapi_params.Depends) for p in signature.parameters.values())


# --- every route in scope, by construction -------------------------------------------------------------


def _dependency_names(dependant):
    for dependency in dependant.dependencies:
        yield getattr(dependency.call, "__name__", "")
        yield from _dependency_names(dependency)


def _carries_a_tenant_check(route: APIRoute) -> bool:
    if "verify_customer_code_access" in set(_dependency_names(route.dependant)):
        return True
    return "enforce_customer_access(" in inspect.getsource(route.endpoint)


def test_every_route_in_scope_that_names_a_customer_checks_it():
    unchecked = []
    for route in _routes():
        if not _in_scope(route):
            continue
        model = _body_model(route)
        names_a_customer = "{customer_code}" in route.path or (model is not None and "customer_code" in model.model_fields)
        if names_a_customer and not _carries_a_tenant_check(route):
            unchecked.append((route.path, sorted(route.methods)))
    assert unchecked == []


def _declared_routes():
    """Every route an in-scope module declares, whether or not the app mounts its router."""
    for name in IN_SCOPE_MODULES:
        names = [name]
        package = importlib.import_module(name)
        if hasattr(package, "__path__"):
            names += [info.name for info in pkgutil.walk_packages(package.__path__, f"{name}.")]
        for module_name in names:
            for value in vars(importlib.import_module(module_name)).values():
                if isinstance(value, APIRouter):
                    yield from (r for r in value.routes if isinstance(r, APIRoute) and r.endpoint.__module__ == module_name)


def test_a_route_the_app_does_not_mount_checks_the_customer_too():
    # The Carbon Black and Darktrace collection routers aren't mounted: their scheduler jobs call the
    # functions. Mounting one later must not open a route without the check.
    declared = list(_declared_routes())
    assert {"collect_carbonblack_route", "collect_darktrace_route"} <= {route.endpoint.__name__ for route in declared}
    unchecked = []
    for route in declared:
        model = _body_model(route)
        names_a_customer = "{customer_code}" in route.path or (model is not None and "customer_code" in model.model_fields)
        if names_a_customer and not _carries_a_tenant_check(route):
            unchecked.append(f"{route.endpoint.__module__}.{route.endpoint.__name__}")
    assert unchecked == []


@pytest.mark.parametrize(("name", "request_model"), [("carbonblack", "InvokeCarbonBlackRequest"), ("darktrace", "InvokeDarktraceRequest")])
def test_an_unmounted_collection_route_refuses_another_customer(name, request_model):
    module = importlib.import_module(f"app.integrations.modules.routes.{name}")
    route = getattr(module, f"collect_{name}_route")
    model = getattr(module, request_model)
    collect = AsyncMock(return_value="collected")

    async def scenario(client, db):
        async with db.factory() as session:
            for who, code in (("ana", "bbb"), ("mia", "ccc"), ("nobody", "aaa")):
                with pytest.raises(HTTPException) as refused:
                    await route(model(customer_code=code), current_user=USERS[who], session=session)
                assert (refused.value.status_code, refused.value.detail) == (403, f"Access denied to customer {code}")
            collect.assert_not_called()
            for who, code in (("ana", "aaa"), ("mia", "bbb")):
                assert await route(model(customer_code=code), current_user=USERS[who], session=session) == "collected"
                (request, _session), _ = collect.call_args
                assert request.customer_code == code

    with patch.object(module, f"collect_{name}_for_customer", collect):
        call(scenario)


@pytest.mark.parametrize(
    "path",
    [*LISTS, "/api/integrations/integration_customer/{integration_name}/{auth_key_name}/{auth_key_value}"],
)
def test_every_list_in_scope_narrows_to_the_callers_customers(path):
    (route,) = [r for r in _routes() if r.path == path]
    assert "scoped_customer_codes(" in inspect.getsource(route.endpoint)


# --- what is readable, and logs -------------------------------------------------------------------------


def _catalogue_keys() -> set:
    source = (Path(__file__).resolve().parents[1] / "app" / "db" / "db_populate.py").read_text()
    block = source.split("async def get_available_integrations_auth_keys_list", 1)[1].split("async def ", 1)[0]
    return set(re.findall(r'\(\s*"[^"]+",\s*"([A-Z0-9_]+)"\s*\)', block))


def test_every_readable_key_is_in_the_catalogue_and_none_looks_like_a_secret():
    catalogue = _catalogue_keys()
    assert "CLIENT_SECRET" in catalogue, "the catalogue parse found nothing"
    assert integration_schema.READABLE_AUTH_KEYS <= catalogue
    for key in integration_schema.READABLE_AUTH_KEYS:
        assert not re.search(r"SECRET|PASSWORD|TOKEN|PRIVATE|UUID", key), key


@pytest.mark.parametrize(
    "key",
    [
        "CLIENT_SECRET",
        "APP_KEY",
        "ACCESS_KEY",
        "SECRET_KEY",
        "API_KEY",
        "USER_KEY",
        "API_SECRET",
        "INTEGRATION_KEY",
        "PUBLIC_TOKEN",
        "PRIVATE_TOKEN",
        "BASIC_AUTH_PASSWORD",
        "SECRET_ACCESS_KEY",
        "COLLECTOR_UUID",
        "A_KEY_ADDED_LATER",
    ],
)
def test_a_credential_is_masked_when_serialized(key):
    model = integration_schema.IntegrationAuthKeys(id=1, auth_key_name=key, auth_value="the-value", subscription_id=1)
    assert model.model_dump()["auth_value"] == MASK
    assert "the-value" not in model.model_dump_json()
    # Code that reads the attribute (provisioning) still gets the value.
    assert model.auth_value == "the-value"
    assert integration_schema.is_unchanged_secret(key, MASK) and integration_schema.is_unchanged_secret(key, " ")
    assert not integration_schema.is_unchanged_secret(key, "a-new-value")


def test_a_readable_key_is_returned_and_can_be_cleared():
    model = integration_schema.IntegrationAuthKeys(id=1, auth_key_name="TENANT_ID", auth_value="tenant", subscription_id=1)
    assert model.model_dump()["auth_value"] == "tenant"
    assert not integration_schema.is_unchanged_secret("TENANT_ID", "")


def test_the_frontend_reads_back_the_same_keys():
    source = (Path(__file__).resolve().parents[2] / "frontend/src/components/customers/integrations/utils.ts").read_text()
    match = re.search(r"export const READABLE_AUTH_KEYS = \[([^\]]*)\]", source)
    assert match, "READABLE_AUTH_KEYS not found in the frontend"
    assert set(re.findall(r'"([A-Z0-9_]+)"', match.group(1))) == integration_schema.READABLE_AUTH_KEYS


def test_an_auth_key_in_a_log_line_carries_no_value():
    row = IntegrationAuthKeys(id=1, subscription_id=1, auth_key_name="CLIENT_SECRET", auth_value="the-value")
    model = integration_schema.IntegrationAuthKeys.model_validate(row)
    for text in (repr(row), str(row), repr(model), str(model), f"{[model]}"):
        assert "the-value" not in text


def test_reading_and_changing_integrations_logs_no_credential():
    lines = []
    sink = logger.add(lines.append, level="DEBUG", format="{message}")

    async def scenario(client, db):
        for path in (*LISTS, "/api/integrations/customer_integrations/aaa"):
            assert (await client.get(path, headers=as_user("admin"))).status_code == 200
        assert (
            await client.post("/api/integrations/create_integration", json=huntress_for("aaa"), headers=as_user("ana"))
        ).status_code == 200
        updated = await client.put(
            "/api/integrations/update_integration/aaa",
            json={
                "integration_name": "Office365",
                "integration_auth_keys": [{"auth_key_name": "CLIENT_SECRET", "auth_value": ROTATED_SECRET}],
            },
            headers=as_user("ana"),
        )
        assert updated.status_code == 200

    try:
        call(scenario)
    finally:
        logger.remove(sink)
    logged = "".join(str(line) for line in lines)
    assert logged, "nothing was captured"
    for secret in (*SECRET.values(), HUNTRESS_SECRET, ROTATED_SECRET):
        assert secret not in logged
