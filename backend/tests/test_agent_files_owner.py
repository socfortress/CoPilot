"""Whose a collected file is, for as long as CoPilot keeps it.

The sync finds an agent's row by host name, which Wazuh gives to the next machine that registers with it:
the row can become another customer's machine. A file keeps the agent and the customer it was collected
for, and an agent shows its present customer's files only. Real routers, the sync's own update and an
in-memory database (the rows of test_agent_deletion_shared_id); Velociraptor and MinIO are replaced:
nothing leaves the process.

Run with: cd backend && python -m pytest tests/test_agent_files_owner.py
"""

import os
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import pytest  # noqa: E402
from sqlalchemy import delete  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy import update  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

from app.agents.services.agent_rows import delete_agent_rows  # noqa: E402
from app.auth.models.users import UserCustomerAccess  # noqa: E402
from app.connectors.velociraptor.schema.artifacts import (  # noqa: E402
    CollectArtifactBody,
)
from app.connectors.velociraptor.schema.artifacts import CollectFileBody  # noqa: E402
from app.connectors.velociraptor.services import artifacts as velociraptor_service  # noqa: E402
from app.customers.routes import customers as customers_routes  # noqa: E402
from app.db.universal_models import AgentDataStore  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402
from app.db.universal_models import Customers  # noqa: E402
from tests.test_agent_deletion_shared_id import ACME_CLIENT  # noqa: E402
from tests.test_agent_deletion_shared_id import GLOBEX_CLIENT  # noqa: E402
from tests.test_agent_deletion_shared_id import LAPTOP_CLIENT  # noqa: E402
from tests.test_agent_deletion_shared_id import NOW  # noqa: E402
from tests.test_agent_deletion_shared_id import REGISTERED_SINCE  # noqa: E402
from tests.test_agent_deletion_shared_id import agent_row  # noqa: E402
from tests.test_agent_deletion_shared_id import file_row  # noqa: E402
from tests.test_agent_deletion_shared_id import resync  # noqa: E402
from tests.test_agent_deletion_shared_id import row_of  # noqa: E402
from tests.test_agent_files_shared_id import as_user  # noqa: E402
from tests.test_agent_files_shared_id import call  # noqa: E402
from tests.test_agent_files_shared_id import file_ids  # noqa: E402

LAPTOP_FILES = ["F.LAPTOP", "F.LAPTOP-BEFORE"]
#: Of the machine that takes another one's name.
NEW_CLIENT = "C.9999999999999999"


async def add(db, *rows):
    async with db.session() as session:
        session.add_all(rows)
        await session.commit()


async def match_client(db, hostname, client):
    """The agent's Velociraptor client, as the sync or an admin sets it."""
    async with db.session() as session:
        await session.execute(update(Agents).where(Agents.hostname == hostname).values(velociraptor_id=client))
        await session.commit()


async def collect(db, hostname, flow, client):
    """A file collected from the agent as it is now, with ``client``."""
    await match_client(db, hostname, client)
    agent = await row_of(db, hostname)
    await add(db, file_row(agent.agent_id, client, flow, agent))


async def delete_customer(db, code):
    async with db.engine.begin() as connection:
        await connection.run_sync(lambda c: SQLModel.metadata.tables["customersmeta"].create(c, checkfirst=True))
    async with db.session() as session:
        await session.execute(delete(UserCustomerAccess).where(UserCustomerAccess.customer_code == code))
        await session.commit()
        with patch.object(customers_routes, "on_customer_deleted", AsyncMock()):
            await customers_routes.delete_customer(code, session)


async def seen(client, agent_id):
    """The agent's files as ACME's analyst, GLOBEX's and an admin get them: the flows, or a refusal's status."""
    shown = {}
    for who in ("ana", "gus", "admin"):
        answer = await client.get(f"/agent_data_store/agent/{agent_id}/artifacts", headers=as_user(who))
        shown[who] = sorted(item["flow_id"] for item in answer.json()["data"]) if answer.status_code == 200 else answer.status_code
    return shown


# ── the agent's name goes to another machine ────────────────────────────────────────────────────


@pytest.mark.parametrize("customers", [["GLOBEX"], [None, "GLOBEX"]])
def test_another_customers_machine_does_not_get_the_files(customers):
    """GLOBEX's web-01 registered once ACME's was gone; in no customer's group at first, say."""

    async def scenario(client, db, upstream):
        for customer in customers:
            await resync(db, "web-01", "007", customer)
        path = f"/agent_data_store/agent/007/artifacts/{(await file_ids(db))['F.ACME']}"
        requests = [("GET", path, "gus"), ("GET", f"{path}/download", "gus"), ("GET", path, "admin"), ("DELETE", path, "admin")]
        answers = [(await client.request(method, url, headers=as_user(who))).status_code for method, url, who in requests]
        return await seen(client, "007"), answers, upstream

    shown, answers, minio = call(scenario)
    assert shown == {"ana": 403, "gus": [], "admin": []}
    assert answers == [404] * 4
    minio.download.assert_not_awaited()
    minio.delete.assert_not_awaited()


def test_the_machine_finds_its_files_as_another_agent_with_the_same_client():
    async def scenario(client, db, upstream):
        await resync(db, "web-01", "007", "GLOBEX")
        await add(db, agent_row("009", "ACME", "web-01-b", ACME_CLIENT), agent_row("010", "ACME", "web-01-c", GLOBEX_CLIENT))
        return await seen(client, "009"), await seen(client, "010")

    back, wrong_client = call(scenario)
    assert back == {"ana": ["F.ACME"], "gus": 403, "admin": ["F.ACME"]}
    # GLOBEX's client on an agent of ACME's, by mistake: none of GLOBEX's files.
    assert wrong_client == {"ana": [], "gus": 403, "admin": []}


@pytest.mark.parametrize("customers", [["GLOBEX"], [None, "GLOBEX"]])
def test_another_machine_with_the_same_wazuh_id_does_not_get_the_files(customers):
    """It gets what was collected since it was registered."""

    async def scenario(client, db, upstream):
        async with db.session() as session:
            await session.execute(update(AgentDataStore).values(collection_time=REGISTERED_SINCE - timedelta(days=1)))
            await session.commit()
        for customer in customers:
            await resync(db, "laptop-7", "002", customer, registered_at=REGISTERED_SINCE)
            await collect(db, "laptop-7", f"F.{customer}", NEW_CLIENT)
        return await seen(client, "002")

    collected = sorted(f"F.{customer}" for customer in customers)
    assert call(scenario) == {"ana": 403, "gus": collected, "admin": collected}


@pytest.mark.parametrize("customers", [["GLOBEX"], [None, "GLOBEX"]])
@pytest.mark.parametrize("new_client", [NEW_CLIENT, None])
def test_nor_what_was_collected_before_the_sync_noticed_it(customers, new_client):
    """From ACME's laptop-7, after GLOBEX's had registered with its Wazuh id."""

    async def scenario(client, db, upstream):
        for customer in customers:
            await resync(db, "laptop-7", "002", customer, registered_at=REGISTERED_SINCE)
            await match_client(db, "laptop-7", new_client)
        return await seen(client, "002")

    assert call(scenario) == {"ana": 403, "gus": [], "admin": []}


def test_the_only_customer_does_not_get_the_files_of_the_one_before():
    """One customer at a time: INITECH's laptop-7 takes the row ACME's left."""

    async def scenario(client, db, upstream):
        await delete_customer(db, "ACME")
        await delete_customer(db, "GLOBEX")
        await add(db, Customers(customer_code="INITECH", customer_name="Initech"), UserCustomerAccess(user_id=3, customer_code="INITECH"))
        await resync(db, "laptop-7", "008", "INITECH", single_customer=True)
        path = f"/agent_data_store/agent/008/artifacts/{(await file_ids(db))['F.LAPTOP']}/download"
        return await seen(client, "008"), (await client.get(path, headers=as_user("gus"))).status_code

    assert call(scenario) == ({"ana": 403, "gus": [], "admin": LAPTOP_FILES}, 404)


@pytest.mark.parametrize("single_customer", [True, False])
@pytest.mark.parametrize(
    "syncs",
    [
        [("008", "ACME")],
        # Registered in no customer's group at first, or again because it had dropped out of its group.
        [("008", None), ("008", "ACME")],
        [("002", None), ("008", "ACME")],
    ],
)
def test_an_agent_registered_again_keeps_its_files(syncs, single_customer):
    """Downloads used to look for the file under the agent's new id, where it isn't."""

    async def scenario(client, db, upstream):
        for agent_id, customer in syncs:
            await resync(db, "laptop-7", agent_id, customer, single_customer=single_customer)
        listed = await client.get("/agent_data_store/agent/008/artifacts", headers=as_user("ana"))
        path = f"/agent_data_store/agent/008/artifacts/{(await file_ids(db))['F.LAPTOP']}"
        download = await client.get(f"{path}/download", headers=as_user("ana"))
        deleted = await client.delete(path, headers=as_user("admin"))
        return listed.json()["data"], download, deleted, upstream

    listed, download, deleted, minio = call(scenario)
    assert {item["flow_id"]: (item["agent_id"], item["customer_code"]) for item in listed} == dict.fromkeys(LAPTOP_FILES, ("008", "ACME"))
    assert (download.status_code, deleted.status_code) == (200, 200)
    for used in (minio.download, minio.delete):
        used.assert_awaited_once_with("velociraptor-artifacts", "002/F.LAPTOP/f.zip")


# ── the agent changes customer by its Wazuh groups: the same machine ─────────────────────────────


def test_the_files_move_with_an_agent_that_changes_groups():
    """Those from its present client: F.LAPTOP-BEFORE stays ACME's."""

    async def scenario(client, db, upstream):
        steps = []
        for customer in (None, "GLOBEX", "ACME"):
            await resync(db, "laptop-7", "002", customer)
            steps.append(await seen(client, "002"))
        return steps

    assert call(scenario) == [
        {"ana": 403, "gus": 403, "admin": LAPTOP_FILES},
        {"ana": 403, "gus": ["F.LAPTOP"], "admin": ["F.LAPTOP"]},
        {"ana": LAPTOP_FILES, "gus": 403, "admin": LAPTOP_FILES},
    ]


@pytest.mark.parametrize(
    "other",
    [
        {"agent_row_id": 1},  # collected from web-01, which has the same client
        {"agent_id": "001"},  # before the agent got its present Wazuh id
        {"collection_time": NOW - timedelta(days=60)},  # before it was registered
        {"velociraptor_id": NEW_CLIENT},
    ],
)
def test_the_move_takes_only_what_came_from_the_agent_as_it_is(other):
    async def scenario(client, db, upstream):
        file = file_row("002", LAPTOP_CLIENT, "F.OTHER", await row_of(db, "laptop-7"))
        for column, value in other.items():
            setattr(file, column, value)
        await add(db, file)
        await resync(db, "laptop-7", "002", "GLOBEX", registered_at=NOW - timedelta(days=50))
        async with db.session() as session:
            return dict((await session.execute(select(AgentDataStore.flow_id, AgentDataStore.customer_code))).tuples().all())

    customers = call(scenario)
    assert (customers["F.LAPTOP"], customers["F.OTHER"]) == ("GLOBEX", "ACME")


def test_another_agent_with_the_same_wazuh_id_keeps_its_files():
    async def scenario(client, db, upstream):
        for customer in (None, "ACME"):
            await resync(db, "web-01", "001", customer)
        shown = await seen(client, "001")
        return shown["ana"], shown["gus"]

    assert call(scenario) == (["F.ACME"], ["F.GLOBEX"])


def test_an_earlier_machines_files_stay_with_their_customer_when_the_agent_changes_groups():
    async def scenario(client, db, upstream):
        await resync(db, "web-01", "007", "GLOBEX")
        await collect(db, "web-01", "F.NEW", NEW_CLIENT)
        steps = []
        for customer in ("ACME", "GLOBEX", None, "GLOBEX"):
            await resync(db, "web-01", "007", customer)
            steps.append(await seen(client, "007"))
        return steps

    assert call(scenario) == [
        {"ana": ["F.ACME", "F.NEW"], "gus": 403, "admin": ["F.ACME", "F.NEW"]},
        {"ana": 403, "gus": ["F.NEW"], "admin": ["F.NEW"]},
        # In no customer's group, an admin gets whatever was collected from it.
        {"ana": 403, "gus": 403, "admin": ["F.ACME", "F.NEW"]},
        {"ana": 403, "gus": ["F.NEW"], "admin": ["F.NEW"]},
    ]


@pytest.mark.parametrize(
    ("agent_id", "ana"),
    [
        ("011", ["F.FRESH"]),  # the same registration, now in ACME's group
        ("012", []),  # registered again: maybe not the same machine
    ],
)
def test_a_file_of_no_customer_is_for_admins(agent_id, ana):
    async def scenario(client, db, upstream):
        await add(db, agent_row("011", None, "fresh-11", "C.0000000000000011"))
        await collect(db, "fresh-11", "F.FRESH", "C.0000000000000011")
        before = await seen(client, "011")
        await resync(db, "fresh-11", agent_id, "ACME")
        return before, await seen(client, agent_id)

    before, after = call(scenario)
    assert before == {"ana": 403, "gus": 403, "admin": ["F.FRESH"]}
    assert after == {"ana": ana, "gus": 403, "admin": ["F.FRESH"]}


def test_the_wazuh_id_finds_only_the_files_nothing_else_places():
    """On ACME's agent 011, an admin gets neither the other 011's file nor one GLOBEX's deleted 011 left."""

    async def scenario(client, db, upstream):
        await add(db, agent_row("011", None, "fresh-11", "C.0000000000000011"), agent_row("011", "ACME", "web-11", None))
        await collect(db, "fresh-11", "F.FRESH", "C.0000000000000011")
        left = file_row("011", "C.0000000000000012", "F.GLOBEX-LEFT")
        left.customer_code = "GLOBEX"
        await add(db, left, file_row("011", "C.0000000000000013", "F.UNPLACED"))
        web_11 = {"customer_code": "ACME", "hostname": "web-11"}
        listed = await client.get("/agent_data_store/agent/011/artifacts", params=web_11, headers=as_user("admin"))
        return [item["flow_id"] for item in listed.json()["data"]]

    assert call(scenario) == ["F.UNPLACED"]


# ── deletions ───────────────────────────────────────────────────────────────────────────────────


def test_deleting_an_agent_deletes_its_customers_files_only():
    async def scenario(client, db, upstream):
        await resync(db, "web-01", "007", None)
        await collect(db, "web-01", "F.NOBODY", NEW_CLIENT)
        await resync(db, "web-01", "010", "GLOBEX")
        await collect(db, "web-01", "F.NEW", NEW_CLIENT)
        agent = await row_of(db, "web-01")
        async with db.session() as session:
            await delete_agent_rows(session, row_id=agent.id, agent_id=agent.agent_id, customer_code=agent.customer_code)
            await session.commit()
            columns = (AgentDataStore.flow_id, AgentDataStore.agent_row_id, AgentDataStore.customer_code)
            left = {flow: owner for flow, *owner in (await session.execute(select(*columns))).all()}
        await add(db, agent_row("009", "ACME", "web-01", ACME_CLIENT))
        return left, await seen(client, "009")

    left, back = call(scenario)
    assert "F.NEW" not in left and (left["F.ACME"], left["F.NOBODY"]) == ([None, "ACME"], [None, None])
    assert back == {"ana": ["F.ACME"], "gus": 403, "admin": ["F.ACME"]}


def test_a_deleted_customers_files_never_go_to_the_next_one_with_its_code():
    async def scenario(client, db, upstream):
        await delete_customer(db, "ACME")
        await add(
            db,
            Customers(customer_code="ACME", customer_name="Another Acme"),
            UserCustomerAccess(user_id=2, customer_code="ACME"),
            agent_row("009", "ACME", "web-09", ACME_CLIENT),
        )
        return await seen(client, "002"), await seen(client, "009"), await seen(client, "001")

    own_agent, next_customer, shared_id = call(scenario)
    assert own_agent == {"ana": 403, "gus": 403, "admin": LAPTOP_FILES}
    assert next_customer == {"ana": [], "gus": 403, "admin": ["F.ACME"]}
    assert shared_id["gus"] == ["F.GLOBEX"]


# ── collecting ──────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["file", "artifact"])
def test_a_file_is_the_customers_it_was_asked_for_whatever_the_sync_does_meanwhile(kind):
    async def scenario(client, db, upstream):
        target = {
            "hostname": "web-01",
            "velociraptor_id": ACME_CLIENT,
            "velociraptor_org": "root",
            "artifact_name": "Generic.Collectors.File",
        }
        stored = {
            "success": True,
            "bucket_name": "velociraptor-artifacts",
            "object_key": "k",
            "file_name": "f",
            "file_size": 1,
            "file_hash": "h",
        }
        fetch = AsyncMock(return_value=stored)
        async with db.session() as session:
            agent = (await session.execute(select(Agents).where(Agents.hostname == "web-01"))).scalar_one()

            async def flow_ends(*args, **kwargs):
                await resync(db, "web-01", "007", "GLOBEX")
                await session.refresh(agent)

            velociraptor = SimpleNamespace(
                watch_flow_completion_async=flow_ends,
                read_collection_results_async=AsyncMock(return_value={"success": True, "message": "ok", "results": []}),
            )
            with patch.object(velociraptor_service, "fetch_file_from_filestore", fetch):
                if kind == "file":
                    body = CollectFileBody(**target, file="x", root_disk="C:")
                    await velociraptor_service.finish_file_collection(body, "F.LATE", session, agent, velociraptor)
                else:
                    await velociraptor_service.finish_artifact_collection(
                        CollectArtifactBody(**target),
                        "F.LATE",
                        session,
                        velociraptor,
                        agent,
                    )
        async with db.session() as session:
            file = (await session.execute(select(AgentDataStore).where(AgentDataStore.flow_id == "F.LATE"))).scalar_one()
        return file, fetch.await_args.kwargs["agent_id"], (await row_of(db, "web-01")), await seen(client, "007")

    file, stored_under, agent, shown = call(scenario)
    assert (file.agent_row_id, file.customer_code, file.agent_id, stored_under) == (agent.id, "ACME", "001", "001")
    assert (agent.agent_id, agent.customer_code) == ("007", "GLOBEX")
    assert shown == {"ana": 403, "gus": [], "admin": []}
