"""An alert's asset is only ever its own customer's agent.

An alert can name a host that runs no agent while another customer has an agent called the same, and a
Wazuh agent id is unique per manager only. Real routers and a real in-memory database (the harness of
test_alert_priority); SOCFortress AI is replaced.

Pinned here:
- ingest stores an agent's ids on an asset only when the agent is the alert's customer's, and the only
  one with the name;
- every alert response names the agent the asset is matched to, whatever ids are stored on it (older
  alerts hold another customer's); an agent moved away, several matches or none name no agent;
- an asset not matched yet is looked up when read, and nothing is looked up otherwise;
- the alert's asset card names the agent with its customer and host name;
- the AI artifact recommendation reads the operating system of the alert's own agent.

Run with: cd backend && python -m pytest tests/test_alert_asset_agent.py
"""

import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402

from app.agents.asset_context.services import agent_match  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402
from app.incidents.models import AlertContext  # noqa: E402
from app.incidents.models import Asset  # noqa: E402
from app.incidents.models import CaseAlertLink  # noqa: E402
from app.incidents.schema.incident_alert import CreateAlertRequestRoute  # noqa: E402
from app.incidents.services.incident_alert import (  # noqa: E402
    create_asset_context_payload,
)
from app.incidents.services.incident_alert import (  # noqa: E402
    retrieve_agent_details_from_db,
)
from app.threat_intel.routes import socfortress  # noqa: E402
from tests.soc_management_support import add_case  # noqa: E402
from tests.test_agent_asset_context import T0  # noqa: E402
from tests.test_agent_asset_context import USERS  # noqa: E402
from tests.test_agent_asset_context import as_user  # noqa: E402
from tests.test_alert_priority import _payload  # noqa: E402
from tests.test_alert_priority import alert_of  # noqa: E402
from tests.test_alert_priority import assets_of  # noqa: E402
from tests.test_alert_priority import run  # noqa: E402

ACME_WEB = "C.1111111111111111"
ACME_DC = "C.2222222222222222"
GLOBEX_WEB = "C.3333333333333333"


async def add_assets(db, alert_id, entries):
    """Assets as older alerts hold them: (name, stored agent id, stored client id, agent row id, how it
    was matched; None = not matched yet)."""
    async with db.factory() as s:
        context = AlertContext(source="wazuh", context={})
        s.add(context)
        await s.commit()
        for name, agent_id, client, row_id, how in entries:
            s.add(
                Asset(
                    alert_linked=alert_id,
                    asset_name=name,
                    agent_id=agent_id,
                    velociraptor_id=client,
                    customer_code="ACME",
                    alert_context_id=context.id,
                    index_name="wazuh-alerts-4.x",
                    index_id="doc-1",
                    agent_row_id=row_id,
                    agent_match=how,
                    agent_matched_at=T0 if how else None,
                ),
            )
            await s.flush()
        await s.commit()


# --- ingest -----------------------------------------------------------------------------------------


def test_ingest_stores_only_the_alert_s_customer_s_agent():
    async def scenario(client, db):
        acme = await alert_of(db)
        globex = await alert_of(db, customer="GLOBEX")
        async with db.factory() as s:
            for host in ("web-01", "globex-db", "orphan"):
                await create_asset_context_payload("ACME", _payload(host), acme, s)
            for host in ("web-01", "dc01"):
                await create_asset_context_payload("GLOBEX", _payload(host), globex, s)
        return [[(a.asset_name, a.agent_id, a.velociraptor_id) for a in await assets_of(db, alert)] for alert in (acme, globex)]

    acme, globex = run(scenario)
    # globex-db runs GLOBEX's agent; orphan's agent has no customer.
    assert acme == [("web-01", "001", ACME_WEB), ("globex-db", None, None), ("orphan", None, None)]
    # Both customers have a web-01 with the id 001: GLOBEX's alert gets GLOBEX's client.
    assert globex == [("web-01", "001", GLOBEX_WEB), ("dc01", None, None)]


@pytest.mark.parametrize(
    ("rows", "found"),
    [
        ([], None),
        (["WEB-01"], 0),
        (["WEB-01", "web-01"], 1),  # written exactly like the alert's
        (["WEB-01", "Web-01"], None),
        (["web-01", "web-01"], None),
    ],
)
def test_ingest_never_guesses_between_two_agents(rows, found):
    """``rows``: the customer's agents MySQL answers for ``web-01`` (it ignores case; SQLite doesn't)."""
    agents = [SimpleNamespace(hostname=hostname) for hostname in rows]
    result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: agents))
    agent = asyncio.run(retrieve_agent_details_from_db("web-01", "ACME", SimpleNamespace(execute=AsyncMock(return_value=result))))
    assert agent is (None if found is None else agents[found])


# --- every alert response ---------------------------------------------------------------------------

STORED = [
    ("web-01", "001", GLOBEX_WEB, 1, "agent_id"),  # matched to ACME's; GLOBEX's client was stored
    ("globex-db", "006", "C.6666666666666666", None, "none"),
    ("moved-host", "032", None, 32, "hostname"),  # GLOBEX's now
    ("dup-host", "004", None, None, "ambiguous"),
    ("dc01", "006", "C.6666666666666666", None, None),  # not matched yet
    ("nowhere", "033", None, None, None),  # not matched yet, and its agent has no customer
]
NAMED = [
    ("web-01", "001", ACME_WEB),
    ("globex-db", None, None),
    ("moved-host", None, None),
    ("dup-host", None, None),
    ("dc01", "002", ACME_DC),
    ("nowhere", None, None),
]


def named(alert):
    return [(a["asset_name"], a["agent_id"], a["velociraptor_id"]) for a in sorted(alert["assets"], key=lambda a: a["id"])]


def test_every_response_names_the_agent_the_asset_is_matched_to():
    async def scenario(client, db):
        alert_id = await alert_of(db)
        await add_assets(db, alert_id, STORED)
        async with db.factory() as s:
            case = await add_case(s)
            s.add(CaseAlertLink(case_id=case.id, alert_id=alert_id))
            await s.commit()
        base = "/incidents/db_operations"
        answers = {}
        for who, path in (
            ("ana", f"/alert/{alert_id}"),
            ("admin", f"/alert/{alert_id}"),
            ("jane", f"/alert/{alert_id}"),
            ("ana", "/alerts"),
            ("ana", "/alerts/filter?status=OPEN"),
            ("ana", f"/case/{case.id}"),
        ):
            answer = await client.get(base + path, headers=as_user(who))
            assert answer.status_code == 200, (path, answer.text)
            body = answer.json()
            [alert] = body["alerts"] if "alerts" in body else body["cases"][0]["alerts"]
            answers[who, path] = named(alert)
        return answers, [(a.asset_name, a.agent_id, a.velociraptor_id) for a in await assets_of(db, alert_id)]

    answers, stored = run(scenario)
    assert {key: value for key, value in answers.items() if value != NAMED} == {}
    # Read, never rewritten.
    assert stored == [entry[:3] for entry in STORED]


def test_a_response_looks_nothing_up_once_the_assets_are_matched():
    lookup = AsyncMock(side_effect=AssertionError("looked up"))

    async def scenario(client, db):
        alert_id = await alert_of(db)
        await add_assets(db, alert_id, [entry for entry in STORED if entry[-1]])
        with patch.object(agent_match, "resolve_assets", lookup):
            return await client.get(f"/incidents/db_operations/alert/{alert_id}", headers=as_user("ana"))

    answer = run(scenario)
    assert answer.status_code == 200 and named(answer.json()["alerts"][0]) == NAMED[:4]


def test_the_asset_card_names_the_agent_with_its_customer_and_host_name():
    async def scenario(client, db):
        alert_id = await alert_of(db)
        await add_assets(db, alert_id, STORED)
        answer = await client.get(f"/incidents/db_operations/alert/{alert_id}/asset-context", headers=as_user("ana"))
        return answer.json()["assets"]

    cards = run(scenario)
    assert [(c["asset_name"], c["agent_id"], c["customer_code"], c["hostname"], c["match"], c["match_pending"]) for c in cards] == [
        ("web-01", "001", "ACME", "web-01", "agent_id", False),
        ("globex-db", None, None, None, "none", False),
        ("moved-host", None, None, None, "none", False),
        ("dup-host", None, None, None, "ambiguous", False),
        # Looked up from what is stored on the asset: 006 is another host's, so its name decides.
        ("dc01", "002", "ACME", "dc01", "hostname", True),
        ("nowhere", None, None, None, "none", True),
    ]


# --- the AI artifact recommendation -----------------------------------------------------------------


def test_the_artifact_recommendation_is_for_the_alert_s_own_agent():
    """001 is ACME's Windows host and GLOBEX's Linux one."""
    sent = AsyncMock(return_value=SimpleNamespace(artifact_recommendations=[], general_thoughts=""))
    document = SimpleNamespace(source=SimpleNamespace(model_dump=lambda: {"syslog_type": "wazuh"}))

    async def scenario(client, db):
        acme = await alert_of(db, assets=[("web-01", 1, "agent_id")])
        globex = await alert_of(db, customer="GLOBEX", assets=[("web-01", None, None)])  # not matched yet
        async with db.factory() as s:
            (await s.get(Agents, 3)).os = "Ubuntu 22.04"
            await s.commit()

        outcomes = []
        with patch.object(socfortress, "_alert_for_ai", AsyncMock(return_value=document)), patch.object(
            socfortress,
            "fetch_artifacts",
            AsyncMock(return_value=[]),
        ), patch.object(socfortress, "get_license", AsyncMock(return_value=SimpleNamespace(license_key="key"))), patch.object(
            socfortress,
            "socfortress_velociraptor_recommendation_lookup",
            sent,
        ), patch.object(
            socfortress,
            "create_comment",
            AsyncMock(),
        ):
            for alert_id, agent_id in ((acme, "001"), (globex, "001"), (acme, "006"), (acme, None), (None, "001")):
                request = CreateAlertRequestRoute(index_name="wazuh-1", index_id="doc-1", alert_id=alert_id, agent_id=agent_id)
                async with db.factory() as s:
                    try:
                        await socfortress.ai_velociraptor_artifact_recommendation_socfortress(request, s, USERS["admin"])
                        outcomes.append(sent.await_args.kwargs["request"].os.value)
                    except HTTPException as refused:
                        outcomes.append(refused.status_code)
        return outcomes

    assert run(scenario) == ["Windows", "Linux", 404, 404, 404]
    assert sent.await_count == 2


@pytest.mark.parametrize("missing", [None, 999])
def test_no_alert_has_no_agents(missing):
    async def scenario(client, db):
        async with db.factory() as s:
            return await agent_match.alert_agents(missing, s)

    assert run(scenario) == []
