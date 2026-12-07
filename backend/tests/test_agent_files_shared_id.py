"""Collecting from an agent, and the files CoPilot stored from it, when another agent carries the same
Wazuh id (#1414) or host name.

Real routers and a real in-memory database (the rows of test_agent_deletion_shared_id); token decoding
and user lookup are replaced, and so are Velociraptor and MinIO: nothing leaves the process.

Pinned here:
- a file is collected from one named agent: the customer, and within one customer the host name, say
  which; an id that more than one of the caller's agents still answers is refused, never guessed;
- an artifact is collected by host name, refused where several agents answer to it, unless the request
  names the agent;
- what was collected is filed under the agent it was collected from;
- the stored files listed, read, downloaded and deleted are the caller's own agents', whoever else carries
  the id; a file nobody can tell the owner of is for admins (tests/test_agent_files_owner.py has the rest
  of a file's life);
- each file carries the customer it was collected for;
- another customer's agent and one that doesn't exist are the same 403 to an analyst; an admin gets a
  404.

Run with: cd backend && python -m pytest tests/test_agent_files_shared_id.py
"""

import os
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy import update  # noqa: E402

from app.auth.utils import AuthHandler  # noqa: E402
from app.connectors.velociraptor.routes import artifacts as velociraptor  # noqa: E402
from app.connectors.velociraptor.schema.artifacts import Artifacts  # noqa: E402
from app.connectors.velociraptor.schema.artifacts import ArtifactsResponse  # noqa: E402
from app.connectors.velociraptor.schema.artifacts import (  # noqa: E402
    CollectArtifactResponse,
)
from app.connectors.velociraptor.schema.artifacts import CollectFileBody  # noqa: E402
from app.connectors.velociraptor.services import artifacts as velociraptor_service  # noqa: E402
from app.data_store import data_store_routes as data_store  # noqa: E402
from app.db.db_session import get_db  # noqa: E402
from app.db.universal_models import AgentDataStore  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402
from tests.test_agent_deletion_shared_id import ACME_CLIENT  # noqa: E402
from tests.test_agent_deletion_shared_id import ALL_FLOWS  # noqa: E402
from tests.test_agent_deletion_shared_id import GLOBEX_CLIENT  # noqa: E402
from tests.test_agent_deletion_shared_id import NEW_03_CLIENT  # noqa: E402
from tests.test_agent_deletion_shared_id import SCOPES  # noqa: E402
from tests.test_agent_deletion_shared_id import USERS  # noqa: E402
from tests.test_agent_deletion_shared_id import run  # noqa: E402
from tests.test_agent_deletion_shared_id import state  # noqa: E402
from tests.test_agent_deletion_shared_id import without  # noqa: E402

#: The real one: ``call`` replaces the route's.
RUN_FILE_COLLECTION = velociraptor_service.run_file_collection

WEB_01 = {"customer_code": "ACME", "hostname": "web-01"}
DB_01 = {"customer_code": "GLOBEX", "hostname": "db-01"}


def call(scenario):
    """``scenario(client, db, upstream)`` with both routers; ``upstream`` records what would have
    reached Velociraptor and MinIO."""
    upstream = SimpleNamespace(
        collected=AsyncMock(return_value=CollectArtifactResponse(success=True, message="collected", results=[])),
        download=AsyncMock(return_value=b"x"),
        delete=AsyncMock(),
    )

    async def _inner(db):
        async with db.session() as session:
            await session.execute(update(Agents).values(velociraptor_org="root"))
            await session.commit()

        api = FastAPI()
        api.include_router(velociraptor.velociraptor_artifacts_router, prefix="/artifacts")
        api.include_router(data_store.agent_data_store_router, prefix="/agent_data_store")

        async def _session():
            async with db.session() as session:
                yield session

        async def resolve_user(self, request, username):
            return USERS.get(username)

        api.dependency_overrides[get_db] = _session
        with patch.object(AuthHandler, "decode_token", lambda self, token: (token, SCOPES.get(token, []))), patch.object(
            AuthHandler,
            "_resolve_user",
            resolve_user,
        ), patch.object(velociraptor, "run_file_collection", upstream.collected), patch.object(
            data_store,
            "download_data_store",
            upstream.download,
        ), patch.object(
            data_store,
            "delete_file",
            upstream.delete,
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://test") as client:
                return await scenario(client, db, upstream)

    return run(_inner)


def as_user(name):
    return {"Authorization": f"Bearer {name}"}


async def file_ids(db) -> dict:
    """Each stored file's row id, by its flow."""
    async with db.session() as session:
        return {flow: row_id for row_id, flow in (await session.execute(select(AgentDataStore.id, AgentDataStore.flow_id))).all()}


# ── collecting a file ───────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("who", "agent_id", "named", "outcome"),
    [
        ("admin", "001", WEB_01, ("web-01", ACME_CLIENT)),
        ("admin", "001", DB_01, ("db-01", GLOBEX_CLIENT)),
        ("admin", "001", {}, 409),
        ("admin", "001", {"customer_code": "ACME", "hostname": "db-01"}, 404),
        ("ana", "001", {}, ("web-01", ACME_CLIENT)),  # the only 001 of her customers
        ("ana", "001", DB_01, 403),
        ("ana", "003", {}, 409),
        ("ana", "003", {"customer_code": "ACME", "hostname": "new-03"}, ("new-03", NEW_03_CLIENT)),
        ("ana", "999", {}, 403),
        ("admin", "999", {}, 404),
    ],
)
def test_a_file_is_collected_from_the_one_agent_named(who, agent_id, named, outcome):
    async def scenario(client, db, upstream):
        body = {"file": "Users\\x.txt", "root_disk": "C:"}
        answer = await client.post(f"/artifacts/collect/file/agent/{agent_id}", json=body, params=named, headers=as_user(who))
        return answer, upstream.collected

    answer, collected = call(scenario)
    if isinstance(outcome, int):
        assert answer.status_code == outcome, answer.text
        collected.assert_not_awaited()
    else:
        assert answer.status_code == 200, answer.text
        target = collected.await_args.args[0]
        assert (target.hostname, target.velociraptor_id) == outcome
        assert collected.await_args.kwargs["agent"].hostname == outcome[0]


def test_a_file_is_filed_under_the_agent_it_was_collected_from():
    """A machine re-enrolled in Wazuh keeps its Velociraptor client, so a stale row can carry it too."""

    async def scenario(client, db, upstream):
        body = CollectFileBody(
            hostname="new-03",
            velociraptor_id=NEW_03_CLIENT,
            velociraptor_org="root",
            artifact_name="Generic.Collectors.File",
            file="x",
            root_disk="C:",
        )
        finish = AsyncMock()
        async with db.session() as session:
            await session.execute(update(Agents).where(Agents.hostname == "old-03").values(velociraptor_id=NEW_03_CLIENT))
            agent = (await session.execute(select(Agents).where(Agents.hostname == "new-03"))).scalar_one()
            with patch.object(velociraptor_service.UniversalService, "create", AsyncMock()), patch.object(
                velociraptor_service,
                "start_file_collection",
                AsyncMock(return_value="F.1"),
            ), patch.object(velociraptor_service, "finish_file_collection", finish):
                await RUN_FILE_COLLECTION(body, session, agent=agent)
                await RUN_FILE_COLLECTION(body, session)
        return [call.args[3].hostname for call in finish.await_args_list]

    assert call(scenario) == ["new-03", "new-03"]  # without the agent: the one with the client and the host name


# ── collecting an artifact ──────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("who", "named", "outcome"),
    [
        # The host name alone, which an agent of each customer answers to.
        ("admin", {}, 409),
        ("ana", {}, 403),
        ("admin", {"agent_id": "001", "customer_code": "ACME"}, ("ACME", ACME_CLIENT)),
        ("admin", {"agent_id": "001", "customer_code": "GLOBEX"}, ("GLOBEX", GLOBEX_CLIENT)),
        ("admin", {"agent_id": "001"}, 409),
        ("admin", {"agent_id": "002", "customer_code": "ACME"}, 404),  # another host's agent
        ("ana", {"agent_id": "001", "customer_code": "ACME"}, ("ACME", ACME_CLIENT)),
        ("ana", {"agent_id": "001"}, ("ACME", ACME_CLIENT)),
        ("ana", {"agent_id": "001", "customer_code": "GLOBEX"}, 403),
        ("ana", {"agent_id": "999", "customer_code": "ACME"}, 403),
    ],
)
def test_an_artifact_is_collected_from_the_agent_named_where_two_share_a_host_name(who, named, outcome):
    listing = ArtifactsResponse(success=True, message="ok", artifacts=[Artifacts(name="Windows.System.Pslist", description="")])
    start = AsyncMock(return_value="F.1")
    finish = AsyncMock(return_value=CollectArtifactResponse(success=True, message="collected", results=[]))

    async def scenario(client, db, upstream):
        async with db.session() as session:
            await session.execute(update(Agents).where(Agents.hostname == "db-01").values(hostname="web-01"))
            await session.commit()
        with patch.multiple(
            velociraptor,
            get_all_artifacts_for_os_prefix=AsyncMock(return_value=listing),
            enforce_collect_artifact_policy=AsyncMock(),
            validate_artifact_parameters=AsyncMock(),
            start_artifact_collection=start,
            finish_artifact_collection=finish,
        ):
            body = {"hostname": "web-01", "artifact_name": "Windows.System.Pslist"}
            collected = await client.post("/artifacts/collect", json=body, params=named, headers=as_user(who))
            return collected, await client.get("/artifacts/hostname/web-01", params=named, headers=as_user(who))

    collected, listed = call(scenario)
    if isinstance(outcome, int):
        assert collected.status_code == outcome, collected.text
        start.assert_not_awaited()
        if named:
            assert listed.status_code == outcome, listed.text
    else:
        assert (collected.status_code, listed.status_code) == (200, 200), collected.text
        agent = finish.await_args.kwargs["agent"]
        assert (agent.customer_code, start.await_args.args[0].velociraptor_id) == outcome
        assert [artifact["name"] for artifact in listed.json()["artifacts"]] == ["Windows.System.Pslist"]


# ── the stored files ────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("who", "agent_id", "named", "outcome"),
    [
        ("ana", "001", {}, {"F.ACME": "ACME"}),
        ("ana", "001", WEB_01, {"F.ACME": "ACME"}),
        ("ana", "001", DB_01, 403),
        ("ana", "999", {}, 403),
        ("gus", "001", {}, {"F.GLOBEX": "GLOBEX"}),
        # An admin also gets the file nobody can tell the owner of, with each agent that has its id.
        ("admin", "001", DB_01, {"F.GLOBEX": "GLOBEX", "F.NOBODY": None}),
        ("admin", "001", {}, {"F.ACME": "ACME", "F.GLOBEX": "GLOBEX", "F.NOBODY": None}),
        ("admin", "999", {}, 404),
        # The files from the agent's earlier client are its own too.
        ("ana", "002", {}, {"F.LAPTOP": "ACME", "F.LAPTOP-BEFORE": "ACME"}),
        ("admin", "002", {}, {"F.LAPTOP": "ACME", "F.LAPTOP-BEFORE": "ACME"}),
        ("ana", "003", {"hostname": "new-03"}, {"F.NEW-03": "ACME"}),
        ("ana", "003", {"hostname": "old-03"}, {}),
    ],
)
def test_the_files_listed_are_the_agent_s_own(who, agent_id, named, outcome):
    async def scenario(client, db, upstream):
        return await client.get(f"/agent_data_store/agent/{agent_id}/artifacts", params=named, headers=as_user(who))

    answer = call(scenario)
    if isinstance(outcome, int):
        assert answer.status_code == outcome, answer.text
    else:
        body = answer.json()
        assert answer.status_code == 200 and body["total"] == len(outcome), answer.text
        assert {item["flow_id"]: item["customer_code"] for item in body["data"]} == outcome


def test_a_flow_narrows_the_list():
    async def scenario(client, db, upstream):
        answer = await client.get("/agent_data_store/agent/002/artifacts", params={"flow_id": "F.LAPTOP"}, headers=as_user("ana"))
        return [item["flow_id"] for item in answer.json()["data"]]

    assert call(scenario) == ["F.LAPTOP"]


@pytest.mark.parametrize(
    ("who", "agent_id", "flow", "status", "customer"),
    [
        ("ana", "001", "F.ACME", 200, "ACME"),
        ("ana", "001", "F.GLOBEX", 404, None),  # another customer's file, under an id she has too
        ("ana", "001", "F.NOBODY", 404, None),
        ("ana", "002", "F.ACME", 404, None),  # not this agent's
        ("ana", "999", "F.ACME", 403, None),
        ("admin", "001", "F.GLOBEX", 200, "GLOBEX"),
        ("admin", "001", "F.NOBODY", 200, None),
        ("admin", "999", "F.ACME", 404, None),
    ],
)
def test_one_file_is_read_and_downloaded_only_from_the_caller_s_agents(who, agent_id, flow, status, customer):
    async def scenario(client, db, upstream):
        path = f"/agent_data_store/agent/{agent_id}/artifacts/{(await file_ids(db))[flow]}"
        details = await client.get(path, headers=as_user(who))
        return details, await client.get(f"{path}/download", headers=as_user(who)), upstream.download

    details, download, minio = call(scenario)
    assert (details.status_code, download.status_code) == (status, status), details.text
    if status == 200:
        assert details.json()["data"]["customer_code"] == customer and download.content == b"x"
        minio.assert_awaited_once_with("velociraptor-artifacts", f"{agent_id}/{flow}/f.zip")
    else:
        minio.assert_not_awaited()


def test_an_admin_deletes_one_file_and_no_other():
    async def scenario(client, db, upstream):
        path = f"/agent_data_store/agent/001/artifacts/{(await file_ids(db))['F.GLOBEX']}"
        refused = await client.delete(path, headers=as_user("ana"))  # deleting a stored file is an admin's
        deleted = await client.delete(path, headers=as_user("admin"))
        return refused, deleted, (await state(db))["flows"], upstream.delete

    refused, deleted, left, minio = call(scenario)
    assert (refused.status_code, deleted.status_code) == (403, 200)
    assert left == without(ALL_FLOWS, "F.GLOBEX")
    minio.assert_awaited_once_with("velociraptor-artifacts", "001/F.GLOBEX/f.zip")
