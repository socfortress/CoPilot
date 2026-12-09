"""Issue #1381: a Wazuh agent is filed under the customer any of its groups names, not only the first.

An agent enrolled before its customer existed keeps `default` as its first group, and the
customer's `Windows_<code>` group is added after it. The sync read only the first group, so the
agent never reached its customer (and a first group like `web_servers` named a customer
`servers` the foreign key refused, so the agent wasn't synced at all).

The resolver is pure; the sync runs on in-memory SQLite with foreign keys on, Wazuh replaced by
a list of agents. No network, no MySQL.

Run with: cd backend && ../.venv/bin/python -m pytest tests/test_agent_customer_from_groups.py
"""

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import datetime

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import pytest  # noqa: E402
from sqlalchemy import event  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402
from sqlmodel import select  # noqa: E402

import app.agents.services.sync as sync  # noqa: E402
import app.agents.wazuh.services.agents as wazuh_agents  # noqa: E402
import app.customer_provisioning.services.wazuh_manager as provisioning  # noqa: E402
from app.agents.wazuh.schema.agents import WazuhAgent  # noqa: E402
from app.agents.wazuh.schema.agents import WazuhAgentsList  # noqa: E402
from app.agents.wazuh.utils.customer_groups import CustomerCodes  # noqa: E402
from app.agents.wazuh.utils.customer_groups import GroupCustomer  # noqa: E402
from app.agents.wazuh.utils.customer_groups import customer_from_groups  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402
from app.db.universal_models import Customers  # noqa: E402

CODES = CustomerCodes(["acme", "globex", "acme_corp"])


# ---- the resolver ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "groups, customer_code, group",
    [
        # The issue: the customer's group after `default`.
        (["default", "Windows_acme"], "acme", "Windows_acme"),
        # What already worked keeps working.
        (["Windows_acme"], "acme", "Windows_acme"),
        (["Linux_globex", "default"], "globex", "Linux_globex"),
        # A first group that names no customer used to name one anyway (`servers`).
        (["web_servers", "Mac_globex"], "globex", "Mac_globex"),
        # A code with an underscore is the whole text after the first one (split("_")[1] read "acme").
        (["Windows_acme_corp"], "acme_corp", "Windows_acme_corp"),
        # MySQL matched `ACME` to `acme` anyway; the stored spelling comes back.
        (["Windows_ACME"], "acme", "Windows_ACME"),
        # One customer through several groups: read from the last of them.
        (["Windows_acme", "default", "Linux_acme"], "acme", "Linux_acme"),
        # Nothing that names a customer.
        (["default"], None, None),
        (["default", "Windows_initech"], None, None),
        (["_acme", "Windows_", "acme"], None, None),
        ([], None, None),
        (None, None, None),
    ],
)
def test_the_customer_comes_from_any_group(groups, customer_code, group):
    owner = customer_from_groups(groups, CODES)
    assert (owner.customer_code, owner.group, owner.claimed_by) == (customer_code, group, ())


@pytest.mark.parametrize(
    "groups, claimed_by",
    [
        (["Windows_acme", "Linux_globex"], ("acme", "globex")),
        (["default", "Linux_globex", "Windows_acme", "Mac_globex"], ("globex", "acme")),
    ],
)
def test_groups_of_two_customers_give_the_agent_to_neither(groups, claimed_by):
    assert customer_from_groups(groups, CODES) == GroupCustomer(claimed_by=claimed_by)


def test_a_spelling_two_codes_share_matches_only_exactly():
    codes = CustomerCodes(["Acme", "acme"])
    assert codes.lookup("acme") == "acme"
    assert codes.lookup("Acme") == "Acme"
    assert codes.lookup("ACME") is None


# ---- collection keeps every group -----------------------------------------------------------------------------------


def test_collection_keeps_every_group_in_wazuh_order(monkeypatch):
    payload = {
        "success": True,
        "data": {
            "data": {
                "total_affected_items": 2,
                "affected_items": [
                    {"id": "000", "name": "wazuh-manager", "ip": "127.0.0.1", "os": {"name": "Ubuntu"}, "status": "active"},
                    {
                        "id": "001",
                        "name": "win-01",
                        "ip": "192.0.2.10",
                        "os": {"name": "Microsoft Windows 11"},
                        "group": ["default", "Windows_acme"],
                        "lastKeepAlive": "2026-11-28T10:00:00+00:00",
                        "version": "Wazuh v4.14.1",
                        "status": "active",
                    },
                ],
            },
        },
    }

    async def fake_get(endpoint, params=None):
        return payload

    monkeypatch.setattr(wazuh_agents, "send_get_request", fake_get)
    manager, agent = asyncio.run(wazuh_agents.collect_wazuh_agents()).agents

    assert (manager.agent_groups, manager.agent_label) == ([], "Unknown")
    assert (agent.agent_groups, agent.agent_label) == (["default", "Windows_acme"], "default")


# ---- the sync, on a database that enforces the foreign key ----------------------------------------------------------


def wazuh_agent(agent_id, name, groups, registered_at=None):
    return WazuhAgent(
        agent_id=agent_id,
        agent_name=name,
        agent_ip="192.0.2.10",
        agent_os="Microsoft Windows 11",
        agent_label=groups[0] if groups else "Unknown",
        agent_groups=groups,
        agent_last_seen="2026-11-28T10:00:00+00:00",
        registered_at=registered_at,
        wazuh_agent_version="Wazuh v4.14.1",
        wazuh_agent_status="active",
    )


AGENTS = [
    wazuh_agent("001", "issue-host", ["default", "Windows_acme"]),
    wazuh_agent("002", "known-host", ["default", "Linux_globex"]),
    wazuh_agent("003", "web-host", ["web_servers", "Windows_acme"]),
    wazuh_agent("004", "plain-host", ["default"]),
    wazuh_agent("005", "contested-host", ["Windows_acme", "Linux_globex"]),
    wazuh_agent("006", "orphan-host", ["web_servers"]),
]


async def run_sync(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine.sync_engine, "connect")
    def _foreign_keys(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    tables = [SQLModel.metadata.tables[name] for name in ("customers", "agents", "agent_datastore")]
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=tables))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as s:
        s.add_all([Customers(customer_code="acme", customer_name="Acme"), Customers(customer_code="globex", customer_name="Globex")])
        await s.commit()
        # Synced before the customer's group was added: no customer, `default` as its label.
        s.add(
            Agents(
                agent_id="002",
                ip_address="192.0.2.10",
                os="Ubuntu",
                hostname="known-host",
                label="default",
                wazuh_last_seen=datetime(2026, 11, 1),
                wazuh_agent_version="Wazuh v4.14.1",
                customer_code=None,
            ),
        )
        await s.commit()

        # The harness enforces the key, as MySQL does: the old parse's `servers` is refused.
        s.add(
            Agents(
                agent_id="999",
                ip_address="192.0.2.99",
                os="Ubuntu",
                hostname="fk-probe",
                label="web_servers",
                wazuh_last_seen=datetime(2026, 11, 1),
                wazuh_agent_version="Wazuh v4.14.1",
                customer_code="servers",
            ),
        )
        with pytest.raises(IntegrityError):
            await s.commit()

    async def fake_fetch():
        return WazuhAgentsList(agents=AGENTS, success=True, message="ok")

    @asynccontextmanager
    async def fake_session():
        async with factory() as session:
            yield session

    monkeypatch.setattr(sync, "fetch_wazuh_agents", fake_fetch)
    monkeypatch.setattr(sync, "get_db_session", fake_session)
    response = await sync.sync_agents_wazuh()

    async with factory() as s:
        rows = {agent.hostname: (agent.customer_code, agent.label) for agent in (await s.execute(select(Agents))).scalars()}
    await engine.dispose()
    return response, rows


def test_the_sync_files_each_agent_under_the_customer_its_groups_name(monkeypatch):
    response, rows = asyncio.run(run_sync(monkeypatch))

    assert rows == {
        "issue-host": ("acme", "Windows_acme"),
        "known-host": ("globex", "Linux_globex"),
        "web-host": ("acme", "Windows_acme"),
        "plain-host": (None, "default"),
        "contested-host": (None, "Windows_acme"),
        "orphan-host": (None, "web_servers"),
    }
    assert response.success is True
    assert "(6 of 6)" in response.message
    assert "Left without a customer, in groups of several customers: contested-host (acme, globex)" in response.message
    assert "Failed to sync" not in response.message


# ---- provisioning writes the label the sync reads -------------------------------------------------------------------


class _Request:
    customer_code = "acme_corp"
    customer_name = "Acme Corp"
    wazuh_cluster_name = "acme-cluster"


def test_provisioning_labels_the_group_with_the_whole_customer_code(monkeypatch):
    sent = {}

    async def put(endpoint, data, xml_data=False):
        sent.update(endpoint=endpoint, data=data)
        return {"success": True}

    monkeypatch.setattr(provisioning, "send_wazuh_put_request", put)
    template_path = provisioning.get_template_path(provisioning.WazuhAgentsTemplatePaths.LINUX_AGENT)
    asyncio.run(provisioning.configure_wazuh_group("Linux_acme_corp", template_path, _Request()))

    assert sent["endpoint"] == "/groups/Linux_acme_corp/configuration"
    assert '<label key="customer">acme_corp</label>' in sent["data"]
    assert customer_from_groups(["default", "Linux_acme_corp"], CustomerCodes(["acme_corp"])).customer_code == "acme_corp"
