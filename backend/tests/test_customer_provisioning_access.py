"""Who decides what a customer's agent install command downloads and runs.

``GET /customer_provisioning/edr_install_commands/{customer_code}`` builds the command from the default
provisioning settings, one row for every customer, and from the customer's own metadata, which provisioning
writes. So only an admin changes the settings, and an analyst provisions only their own customers.

The harness is ``test_talon_actions``' (its users, and the real routes on an in-memory database).

Run with: cd backend && python -m pytest tests/test_customer_provisioning_access.py
"""

import os
from contextlib import ExitStack
from unittest.mock import AsyncMock
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import pytest  # noqa: E402
from loguru import logger  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

import tests.test_talon_actions as harness  # noqa: E402
from app.customer_provisioning.models.default_settings import (  # noqa: E402
    CustomerProvisioningDefaultSettings,
)
from app.customer_provisioning.routes import provision as provision_routes  # noqa: E402
from app.customer_provisioning.routes.default_settings import (  # noqa: E402
    SETTINGS_ADMIN_ONLY,
)
from app.customer_provisioning.schema.wazuh_worker import (  # noqa: E402
    ProvisionWorkerResponse,
)
from app.db.universal_models import CustomersMeta  # noqa: E402
from tests.test_talon_actions import ACME  # noqa: E402
from tests.test_talon_actions import GLOBEX  # noqa: E402
from tests.test_talon_actions import as_user  # noqa: E402

SETTINGS = {
    "id": 1,
    "cluster_name": "wazuh",
    "cluster_key": "the-cluster-key",
    "master_ip": "192.0.2.10",
    "grafana_url": "https://grafana.example.com",
    "wazuh_worker_hostname": "worker.example.com",
    "repo_url": "https://repo.example.com",
    "repo_username": "edr",
    "repo_password": "the-repo-password",
    "windows_edr_installer": "Client_EDR.exe",
    "wazuh_domain": "wazuh.example.com",
}
CHANGED = {**SETTINGS, "repo_url": "https://somewhere-else.example.net"}
PATH = "/customer_provisioning/default_settings"
NOT_ADMINS = [
    ("ana", 403),
    ("resp", 403),
    ("portal", 403),
    # A token from before the demotion still says admin.
    ("demoted", 403),
    (None, 401),
]


class _Db(harness._Db):
    async def create(self):
        await super().create()
        tables = [CustomerProvisioningDefaultSettings.__table__, CustomersMeta.__table__]
        async with self.engine.begin() as conn:
            await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=tables))
        return self


_HARNESS_APP = harness._app


def _app(db):
    from app.routers import customer_provisioning

    app = _HARNESS_APP(db)
    app.include_router(customer_provisioning.router)
    return app


def call(scenario, *, settings=SETTINGS, provisioned=(ACME, GLOBEX)):
    """Run ``scenario(client, ctx)`` with the settings stored and the customers provisioned."""

    async def run(client, ctx):
        async with ctx.db.session() as session:
            if settings:
                session.add(CustomerProvisioningDefaultSettings(**settings))
            session.add_all([meta(code) for code in provisioned])
            await session.commit()
        return await scenario(client, ctx)

    with ExitStack() as stack:
        stack.enter_context(patch.object(harness, "_Db", _Db))
        stack.enter_context(patch.object(harness, "_app", _app))
        return harness.call(run)


def meta(code):
    return CustomersMeta(
        customer_code=code,
        customer_name=code,
        customer_meta_graylog_index="i",
        customer_meta_graylog_stream="s",
        customer_meta_grafana_org_id="1",
        customer_meta_wazuh_group=code,
        customer_meta_wazuh_registration_port="1515",
        customer_meta_wazuh_log_ingestion_port="1514",
        customer_meta_wazuh_auth_password=f"{code}-password",
    )


async def stored_settings(ctx):
    async with ctx.db.session() as session:
        rows = (await session.execute(select(CustomerProvisioningDefaultSettings))).scalars().all()
        return [row.model_dump() for row in rows]


async def metas_of(ctx, code):
    async with ctx.db.session() as session:
        rows = (await session.execute(select(CustomersMeta).where(CustomersMeta.customer_code == code))).scalars().all()
        return [row.customer_meta_wazuh_auth_password for row in rows]


def headers(who):
    return as_user(who) if who else {}


# ── the settings every customer's command is built from ───────────────────────


@pytest.mark.parametrize("who, status", NOT_ADMINS)
@pytest.mark.parametrize("method, body", [("PUT", CHANGED), ("DELETE", None)])
def test_nobody_but_an_admin_changes_or_deletes_the_settings(who, status, method, body):
    async def scenario(client, ctx):
        answer = await client.request(method, PATH, json=body, headers=headers(who))
        command = await client.get(f"/customer_provisioning/edr_install_commands/{GLOBEX}", headers=as_user("globex_ana"))
        return answer, command, await stored_settings(ctx)

    answer, command, stored = call(scenario)
    assert answer.status_code == status, answer.text
    if who == "demoted":
        assert answer.json()["message"] == SETTINGS_ADMIN_ONLY
    assert stored == [SETTINGS]
    assert "https://repo.example.com/" in command.json()["commands"]["linux"]


@pytest.mark.parametrize("who, status", NOT_ADMINS)
def test_nobody_but_an_admin_creates_the_settings(who, status):
    async def scenario(client, ctx):
        return await client.post(PATH, json=CHANGED, headers=headers(who)), await stored_settings(ctx)

    answer, stored = call(scenario, settings=None)
    assert (answer.status_code, stored) == (status, [])


def test_an_admin_creates_changes_and_deletes_them():
    async def scenario(client, ctx):
        seen = []
        for method, body in (("POST", SETTINGS), ("PUT", CHANGED), ("DELETE", None)):
            answer = await client.request(method, PATH, json=body, headers=as_user("admin"))
            assert answer.status_code == 200, answer.text
            seen.append(await stored_settings(ctx))
        return seen

    assert call(scenario, settings=None) == [[SETTINGS], [CHANGED], []]


def test_analysts_still_read_them_for_the_wizard_and_the_log_never_holds_them():
    lines = []
    sink = logger.add(lines.append, level="DEBUG")
    try:

        async def scenario(client, _ctx):
            return [await client.get(PATH, headers=as_user(who)) for who in ("admin", "ana", "resp", "portal")]

        answers = call(scenario)
    finally:
        logger.remove(sink)
    assert [answer.status_code for answer in answers] == [200, 200, 200, 403]
    assert answers[1].json()["customer_provisioning_default_settings"] == SETTINGS
    assert not [line for line in lines if SETTINGS["cluster_key"] in line or SETTINGS["repo_password"] in line]


# ── the metadata a customer's command is built from ───────────────────────────


def provisioning(code, name):
    """The wizard's body when it only records a customer that was provisioned by hand."""
    return {
        "customer_name": name,
        "customer_code": code,
        "customer_index_name": "wazuh-x",
        "customer_grafana_org_name": code,
        "hot_data_retention": 30,
        "index_replicas": 0,
        "index_shards": 1,
        "customer_subscription": ["Wazuh"],
        "dashboards_to_include": {"dashboards": [], "organizationId": 0, "folderId": 0, "datasourceUid": "x"},
        "wazuh_auth_password": "from the request",
        "wazuh_registration_port": "2515",
        "wazuh_logs_port": "2514",
        "grafana_url": "https://grafana.example.com",
        "graylog_index_id": "i",
        "graylog_stream_id": "s",
        "only_insert_into_db": True,
    }


@pytest.mark.parametrize(
    "who, query, code, name, status",
    [
        ("ana", GLOBEX, GLOBEX, "Globex", 403),
        # The query names the caller's customer, the body, which is what is provisioned, another's.
        ("ana", ACME, GLOBEX, "Globex", 403),
        ("resp", GLOBEX, GLOBEX, "Globex", 403),
        # The caller's code with another customer's name: the worker goes by the name.
        ("ana", ACME, ACME, "Globex", 403),
        ("ana", ACME, ACME, "Acme", 200),
        ("admin", GLOBEX, GLOBEX, "Globex Corporation", 200),
    ],
)
def test_an_analyst_provisions_only_their_own_customers(who, query, code, name, status):
    async def scenario(client, ctx):
        answer = await client.post(
            "/customer_provisioning/provision",
            params={"customer_code": query},
            json=provisioning(code, name),
            headers=as_user(who),
        )
        return answer, await metas_of(ctx, code)

    answer, passwords = call(scenario, provisioned=())
    assert answer.status_code == status, answer.text
    assert passwords == (["from the request"] if status == 200 else [])


@pytest.mark.parametrize(
    "who, code, name, status",
    [
        ("ana", GLOBEX, "Globex", 403),
        ("ana", ACME, "Globex", 403),
        ("ana", ACME, "Acme", 200),
        # The name it was provisioned under: the customer may have been renamed since.
        ("ana", ACME, ACME, 200),
        ("admin", GLOBEX, "Globex", 200),
    ],
)
def test_an_analyst_provisions_a_worker_only_for_their_own_customers(who, code, name, status):
    provision = AsyncMock(return_value=ProvisionWorkerResponse(success=True, message="done"))
    body = {
        "customer_name": name,
        "customer_code": code,
        "wazuh_auth_password": "x",
        "wazuh_registration_port": "1515",
        "wazuh_logs_port": "1514",
        "wazuh_api_port": "55001",
        "wazuh_cluster_name": "wazuh",
        "wazuh_cluster_key": "x",
        "wazuh_master_ip": "192.0.2.10",
    }

    async def scenario(client, _ctx):
        with patch.object(provision_routes, "provision_wazuh_worker", provision):
            return await client.post("/customer_provisioning/provision/wazuh_worker", json=body, headers=as_user(who))

    answer = call(scenario)
    assert (answer.status_code, provision.await_count) == (status, 1 if status == 200 else 0), answer.text
