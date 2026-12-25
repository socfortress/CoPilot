"""What people say about the agents behind an asset's ports (#1468): the real router on a real in-memory database.

Pinned here:
- a person's word replaces what was said of that port before, or of every port, and is worked out at once: the port's
  agents, the websites that lead to the address, the ``internet-exposed`` tag and the criticality rules;
- it is stored with who and when, noted once in the journal and audited, all in one transaction;
- only the customer's own agents can be named, by id and host name, and an ambiguous one is refused;
- Wazuh is asked while no transaction is open, and what it doesn't say in time is left to the job. Velociraptor is
  asked only when nobody is named: what it said before made way for the word that is taken back.
"""

import asyncio

import pytest
from sqlalchemy import update
from sqlalchemy.exc import OperationalError

from app.attack_surface.models.attack_surface import AttackSurfaceAgentDecision
from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.schema.inventory import HALF_A_PORT
from app.attack_surface.schema.inventory import SAME_AGENT_TWICE
from app.attack_surface.services import agent_matching
from app.attack_surface.services import decisions
from app.db.universal_models import Agents
from tests.attack_surface_agents_support import asset
from tests.attack_surface_agents_support import listening
from tests.attack_surface_agents_support import run_fleet
from tests.attack_surface_scan_support import DAY
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import name
from tests.attack_surface_scan_support import service
from tests.attack_surface_scan_support import settings
from tests.test_attack_surface_agent_matching import internet_facing_servers

HERE = "192.0.2.10"
BY_ADDRESS, MAYBE, BY_HAND = ("matched", "address"), ("suggested", "address"), ("matched", "manual")


def agent(row_id: int, hostname: str, is_match: bool = True) -> dict:
    return {"agent_id": f"{row_id:03d}", "hostname": hostname, "is_match": is_match}


WEB1, WEB2, GATEWAY = agent(1, "web-01"), agent(2, "web-02"), agent(3, "gateway")


def body(*agents: dict, port=None, version: int = 1) -> dict:
    where = {"transport": "tcp", "port": port} if port else {"transport": None, "port": None}
    return {"expected_version": version, **where, "agents": list(agents)}


async def say(fleet, *agents: dict, who: str = "ana", path: str = "/ACME/assets/1/agents", **more) -> dict:
    return (await fleet.sky.world.ok("PUT", path, body(*agents, **more), who))["asset"]


async def an_address(fleet) -> None:
    """Two ports, a website that leads there, and three agents: the gateway has the address."""
    here = await fleet.db.add(settings()) and await fleet.db.add(asset(HERE, network={"names": ["www.example.com"], "names_total": 1}))
    website = await fleet.db.add(name("www.example.com", HERE))
    await fleet.db.add(service(here, 443, last_seen_at=NOW), service(here, 22, last_seen_at=NOW), service(website, 443, last_seen_at=NOW))
    await fleet.agent(1, "web-01", listening=listening(443))
    await fleet.agent(2, "web-02", listening=listening(443))
    await fleet.agent(3, "gateway", addresses=[HERE], listening=listening(22))


async def decided(fleet) -> list:
    return [row for row in await fleet.sky.world.audit() if row.action == "attack_surface.asset_agents"]


def shown(found: dict) -> dict:
    """An asset's answer: port -> agent -> state and method."""
    return {
        service["port"]: {match["agent"]["hostname"]: (match["state"], match["method"]) for match in service["agents"]}
        for service in found["services"]
    }


# --- what a person's word does ------------------------------------------------------------------------


def test_a_person_s_word_counts_at_once(monkeypatch):
    async def scenario(fleet):
        await an_address(fleet)
        await fleet.db.add(internet_facing_servers())
        await fleet.run_job()
        assert set(await fleet.tagged()) == {3}
        since = await fleet.sky.last_event()

        found = await say(fleet, WEB1, port=443)
        assert shown(found) == {22: {"gateway": BY_ADDRESS}, 443: {"web-01": BY_HAND, "gateway": MAYBE}}
        assert found["version"] == 2
        assert found["agent_decisions"] == [
            {
                "agent": {"agent_id": "001", "hostname": "web-01", "os": "Microsoft Windows Server 2022", "criticality": "Critical"}
                | {"last_seen": "2026-12-21T03:00:00Z"},
                "transport": "tcp",
                "port": 443,
                "is_match": True,
                "decided_by_username": "ana",
                "decided_at": "2026-12-21T03:00:00Z",
            },
        ]
        # The website, the tag and the server's level follow, without the job.
        assert await fleet.matches("www.example.com") == {443: {1: BY_HAND}}
        assert await fleet.tagged() == {
            1: f"Exposed to the internet: external scans reach it at {HERE} on port 443",
            3: f"Exposed to the internet: external scans reach it at {HERE} on port 22",
        }
        assert {row_id: row.criticality for row_id, row in (await fleet.agents()).items()} == {1: "Critical", 2: None, 3: "Critical"}

        # The journal has the person's word, and the job adds nothing to it.
        said = {"transport": "tcp", "port": 443, "before": [], "after": [{"agent": "web-01", "is_match": True}]}
        assert await fleet.sky.events(since=since, news=False) == [("agents_set", HERE, 443, said)]
        [event] = await fleet.db.rows(AttackSurfaceEvent, AttackSurfaceEvent.id > since)
        assert (event.actor_username, event.scan_id, event.observed_at) == ("ana", None, NOW)
        await fleet.run_job()
        assert await fleet.sky.last_event() == event.id
        [audited] = await decided(fleet)
        assert (audited.actor_username, audited.customer_code, audited.entity_id) == ("ana", "ACME", "1")
        assert audited.old_value == {"value": HERE, "transport": "tcp", "port": 443, "agents": []}
        assert audited.new_value == {"value": HERE, "transport": "tcp", "port": 443, "agents": [WEB1]}

    run_fleet(scenario, monkeypatch)


def test_it_isn_t_this_agent(monkeypatch):
    """Nothing is left then, and what was said of the port outweighs what is said of them all."""

    async def scenario(fleet):
        await an_address(fleet)
        await fleet.run_job()
        found = await say(fleet, agent(3, "gateway", False), port=443, who="rita")
        assert shown(found) == {22: {"gateway": BY_ADDRESS}, 443: {}}
        found = await say(fleet, GATEWAY, version=2)
        assert shown(found) == {22: {"gateway": BY_HAND}, 443: {}}
        found = await say(fleet, agent(3, "gateway", False), version=3)
        assert shown(found) == {22: {}, 443: {}}
        assert await fleet.tagged() == {}
        assert [(said["port"], said["is_match"], said["decided_by_username"]) for said in found["agent_decisions"]] == [
            (None, False, "ana"),
            (443, False, "rita"),
        ]
        # Whoever takes it back leaves it to CoPilot again.
        found = await say(fleet, version=4)
        assert shown(found) == {22: {"gateway": BY_ADDRESS}, 443: {}}
        found = await say(fleet, port=443, version=5)
        assert shown(found) == {22: {"gateway": BY_ADDRESS}, 443: {"gateway": BY_ADDRESS}}
        assert found["agent_decisions"] == [] and set(await fleet.tagged()) == {3}
        # Of every port, the journal names none.
        said = [(port, detail["after"]) for _, _, port, detail in await fleet.sky.events("agents_set")]
        gone, here = [{"agent": "gateway", "is_match": False}], [{"agent": "gateway", "is_match": True}]
        assert said == [(443, gone), (None, here), (None, gone), (None, []), (443, [])]

    run_fleet(scenario, monkeypatch)


def test_several_agents_behind_one_port(monkeypatch):
    async def scenario(fleet):
        await an_address(fleet)
        await say(fleet, WEB2, WEB1, port=443)
        fleet.clock.now += DAY
        found = await say(fleet, WEB1, agent(2, "web-02", False), port=443, who="rita", version=2)
        assert shown(found)[443] == {"web-01": BY_HAND, "gateway": MAYBE}
        # What didn't change keeps who said it, and when.
        assert [(said["agent"]["hostname"], said["is_match"], said["decided_by_username"]) for said in found["agent_decisions"]] == [
            ("web-01", True, "ana"),
            ("web-02", False, "rita"),
        ]
        assert [row.decided_at for row in await fleet.db.rows(AttackSurfaceAgentDecision)] == [NOW, NOW + DAY]
        before, after = ([{"agent": f"web-0{i}", "is_match": yes} for i, yes in ((1, True), (2, two))] for two in (True, False))
        assert (await fleet.sky.events("agents_set"))[-1][3] == {"transport": "tcp", "port": 443, "before": before, "after": after}

    run_fleet(scenario, monkeypatch)


def test_saying_the_same_again_writes_nothing(monkeypatch):
    async def scenario(fleet):
        await an_address(fleet)
        await say(fleet, WEB1)
        before = await fleet.sky.world.written()
        await say(fleet, WEB1, who="rita", version=2)
        await say(fleet, port=443, version=2)
        assert await fleet.sky.world.written() == before
        await fleet.sky.world.refused(409, decisions.STALE, "PUT", "/ACME/assets/1/agents", body(WEB2))

    run_fleet(scenario, monkeypatch)


def test_a_website_behind_something_no_scan_sees_through(monkeypatch):
    async def scenario(fleet):
        await fleet.db.add(settings())
        website = await fleet.db.add(name("shop.example.com", "198.51.100.77", edge="cdn", edge_provider="cloudflare"))
        await fleet.db.add(service(website, 443, last_seen_at=NOW))
        await fleet.agent(1, "web-01")
        found = await say(fleet, WEB1, port=443)
        assert shown(found) == {443: {"web-01": BY_HAND}}
        assert await fleet.tagged() == {1: "Exposed to the internet: external scans reach it at shop.example.com on port 443"}
        await say(fleet, port=443, version=2)
        assert await fleet.tagged() == {}

    run_fleet(scenario, monkeypatch)


# --- who can be named, and where ----------------------------------------------------------------------


def test_only_the_customer_s_own_agents_can_be_named(monkeypatch):
    async def scenario(fleet):
        await an_address(fleet)
        await fleet.agent(4, "web-04", "GLOBEX")
        await fleet.agent(5, "orphan", None)
        await fleet.agent(6, "twin")
        await fleet.agent(7, "twin", columns={"agent_id": "006"})
        world, path = fleet.sky.world, "/ACME/assets/1/agents"
        for named in (agent(4, "web-04"), agent(5, "orphan"), agent(1, "web-02"), agent(1, "WEB-01"), agent(99, "web-99")):
            await world.refused(422, decisions.UNKNOWN_AGENT, "PUT", path, body(named))
        await world.refused(409, decisions.SEVERAL_AGENTS, "PUT", path, body(agent(6, "twin")))
        await world.refused(422, decisions.UNKNOWN_PORT, "PUT", path, body(WEB1, port=8443))
        for broken, reason in (
            ({**body(WEB1), "port": 443}, HALF_A_PORT),
            ({**body(WEB1), "transport": "tcp"}, HALF_A_PORT),
            (body(WEB1, {**WEB1, "is_match": False}), SAME_AGENT_TWICE),
        ):
            answer = await world.call("PUT", path, broken)
            assert answer.status_code == 422 and reason in answer.json()["message"], answer.text
        for broken in (
            {**body(WEB1), "agents": [{**WEB1, "is_match": "yes"}]},
            {**body(WEB1), "agents": [{"agent_id": "001", "hostname": "web-01"}]},
            {**body(WEB1), "transport": "sctp", "port": 443},
            {**body(WEB1), "agents": [agent(i, f"web-{i}") for i in range(21)]},
            {name: value for name, value in body(WEB1).items() if name != "port"},
        ):
            assert (await world.call("PUT", path, broken)).status_code == 422, broken
        assert await fleet.db.rows(AttackSurfaceAgentDecision) == []

    run_fleet(scenario, monkeypatch)


def test_what_was_said_of_an_agent_that_left(monkeypatch):
    """It counts for nothing, and nobody of this customer hears of it."""

    async def scenario(fleet):
        await an_address(fleet)
        await say(fleet, WEB1, port=443)
        await fleet.db.run(update(Agents).where(Agents.id == 1).values(customer_code="GLOBEX"))
        found = (await fleet.sky.world.ok("GET", "/ACME/assets/1"))["asset"]
        assert (found["agent_decisions"], shown(found)[443]) == ([], {"gateway": MAYBE})
        await fleet.run_job()
        assert set(await fleet.tagged()) == {3}
        # The next word about the port takes its row along.
        found = await say(fleet, WEB2, port=443, version=2)
        assert shown(found)[443] == {"web-02": BY_HAND, "gateway": MAYBE}
        assert [row.agent_row_id for row in await fleet.db.rows(AttackSurfaceAgentDecision)] == [2]
        assert (await decided(fleet))[-1].old_value["agents"] == []

    run_fleet(scenario, monkeypatch)


# --- Wazuh, locks and failures -------------------------------------------------------------------------


@pytest.mark.parametrize("problem", ["unreadable", "slow"])
def test_wazuh_that_doesn_t_answer_stops_nobody(monkeypatch, problem):
    async def scenario(fleet):
        await an_address(fleet)
        await fleet.run_job()
        if problem == "slow":
            monkeypatch.setattr(agent_matching, "ASK_SECONDS", 0.05)

            async def never(name):
                await asyncio.sleep(30)

            monkeypatch.setattr(agent_matching, "read_agents", lambda *_, **__: never(""))
        else:
            fleet.problems = {"unreadable": "networks"}
        found = await say(fleet, WEB1, port=443)
        # What counts without a person still does. That CoPilot would have said otherwise comes back with the job.
        assert shown(found) == {22: {"gateway": BY_ADDRESS}, 443: {"web-01": BY_HAND}}
        assert set(await fleet.tagged()) == {1, 3}

    run_fleet(scenario, monkeypatch)


CLIENT, CONNECTS = "C.0123456789abcdef", ("suggested", "connects_from")


async def an_address_that_velociraptor_knows(fleet) -> None:
    await fleet.db.add(settings())
    here = await fleet.db.add(asset(HERE))
    await fleet.db.add(service(here, 443, last_seen_at=NOW), service(here, 22, last_seen_at=NOW))
    await fleet.agent(1, "web-01", columns={"velociraptor_id": CLIENT}, listening=listening(443))
    await fleet.agent(2, "web-02")
    fleet.clients = {"root": [(CLIENT, f"{HERE}:1")]}
    await fleet.run_job()
    fleet.orgs_asked.clear()


def test_velociraptor_isn_t_asked_when_an_agent_is_named(monkeypatch):
    async def scenario(fleet):
        await an_address_that_velociraptor_knows(fleet)
        found = await say(fleet, WEB2, port=22)
        assert shown(found) == {22: {"web-02": BY_HAND}, 443: {"web-01": CONNECTS}}
        assert fleet.orgs_asked == []

    run_fleet(scenario, monkeypatch)


def test_a_suggestion_is_back_as_soon_as_its_confirmation_is_taken_back(monkeypatch):
    """The confirmation took its place, and only Velociraptor knows."""

    async def scenario(fleet):
        await an_address_that_velociraptor_knows(fleet)
        assert shown(await say(fleet, WEB1, port=443))[443] == {"web-01": BY_HAND}
        assert shown(await say(fleet, port=443, version=2))[443] == {"web-01": CONNECTS}
        assert (fleet.orgs_asked, fleet.patience) == (["root"], agent_matching.CLIENT_SECONDS)
        # When it doesn't answer, the job brings the suggestion back.
        await say(fleet, WEB1, port=443, version=3)
        known, fleet.clients = fleet.clients, {"root": TimeoutError()}
        assert shown(await say(fleet, port=443, version=4))[443] == {}
        fleet.clients = known
        await fleet.run_job()
        assert (await fleet.matches(HERE))[443] == {1: CONNECTS}

    run_fleet(scenario, monkeypatch)


def test_an_agent_that_is_in_use_or_gone(monkeypatch):
    async def scenario(fleet):
        await an_address(fleet)
        path = "/ACME/assets/1/agents"

        async def in_use(session, agents):
            raise OperationalError("SELECT", {}, Exception(1205, "Lock wait timeout exceeded"))

        lock = decisions.lock_agents
        monkeypatch.setattr(decisions, "lock_agents", in_use)
        await fleet.sky.world.refused(409, decisions.AGENT_BUSY, "PUT", path, body(WEB1))

        async def just_left(session, agents):
            await session.execute(update(Agents).where(Agents.id < 3).values(customer_code="GLOBEX"))
            await lock(session, agents)

        monkeypatch.setattr(decisions, "lock_agents", just_left)
        await fleet.sky.world.refused(409, decisions.AGENT_BUSY, "PUT", path, body(WEB1))
        # No port has this one, and none gets it.
        await fleet.sky.world.refused(409, decisions.AGENT_BUSY, "PUT", path, body(agent(2, "web-02", False)))
        monkeypatch.setattr(decisions, "lock_agents", lock)
        assert (await fleet.agents())[1].customer_code == "ACME"
        await say(fleet, WEB1)

    run_fleet(scenario, monkeypatch)


def test_what_follows_may_fail(monkeypatch):
    async def scenario(fleet):
        await an_address(fleet)
        exposed = agent_matching.set_exposed

        async def broken(*_, **__):
            raise RuntimeError("no")

        monkeypatch.setattr(agent_matching, "set_exposed", broken)
        found = await say(fleet, WEB1, port=443)
        assert shown(found)[443] == {"web-01": BY_HAND, "gateway": MAYBE}
        assert await fleet.tagged() == {}
        monkeypatch.setattr(agent_matching, "set_exposed", exposed)
        await fleet.run_job()
        assert set(await fleet.tagged()) == {1, 3}

    run_fleet(scenario, monkeypatch)
