"""Matching the open ports of external scans to Wazuh agents (#1468): what the job stores, what the journal says of
it, and the ``internet-exposed`` tag. The scans, the inventory and Velociraptor are ``attack_surface_agents_support``'s.

The rules themselves are pinned in ``test_attack_surface_agent_rules.py``, and what is read of the agents in
``test_attack_surface_agent_facts.py``. MySQL's locks and sizes: ``e2e/attack_surface_agents_mysql_e2e.py``.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import delete
from sqlalchemy import select
from sqlalchemy import update
from sqlalchemy.dialects import mysql
from sqlalchemy.dialects import sqlite
from sqlalchemy.exc import OperationalError

from app.agents.asset_context.services import automatic_tags
from app.agents.asset_context.utils import software
from app.attack_surface.models.attack_surface import AttackSurfaceAgentMatch
from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.services import agent_matching
from app.attack_surface.services import common
from app.db.lock_wait import can_skip_locked
from app.db.universal_models import AgentAutomaticTag
from app.db.universal_models import Agents
from app.db.universal_models import CriticalityRule
from app.schedulers.services import refresh_automatic_tags as job
from tests.attack_surface_agents_support import asset
from tests.attack_surface_agents_support import listening
from tests.attack_surface_agents_support import run_fleet
from tests.attack_surface_runner import Cert
from tests.attack_surface_runner import Net
from tests.attack_surface_runner import https
from tests.attack_surface_runner import port
from tests.attack_surface_scan_support import DAY
from tests.attack_surface_scan_support import MINUTE
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import name
from tests.attack_surface_scan_support import service
from tests.attack_surface_scan_support import settings
from tests.inventory_support import host

HERE, THERE = "192.0.2.10", "192.0.2.11"
SHOP = Cert(("shop.example.com",))
BY_NAME, BY_ADDRESS = ("matched", "host_name"), ("matched", "address")


def remote_desktop(name: str) -> dict:
    """Remote Desktop, with the certificate that Windows signs for the computer itself."""
    cert = Cert((name,), self_signed=True)
    return port("ms-wbt-server", scripts={"ssl-cert": {"output": f"Subject: commonName={name}", "data": cert.nmap()}})


def office() -> Net:
    """A terminal server behind a firewall that passes its port on, and a web shop with the address on its card."""
    net = Net()
    net.host(HERE, {3389: remote_desktop("TS01.corp.example")})
    net.name("shop.example.com", THERE)
    net.host(THERE, {80: port("http", product="nginx"), 443: https(SHOP)})
    net.site("shop.example.com", THERE, SHOP)
    return net


async def two_nights(fleet) -> None:
    """The first night is a sample, and nobody had looked before it."""
    await fleet.sky.customer("example.com", "192.0.2.0/28")
    await fleet.sky.night()
    await fleet.sky.night()


async def office_agents(fleet) -> None:
    await fleet.agent(1, "acme-ts", hostname="TS01.corp.example")
    await fleet.agent(2, "shop", platform="debian", addresses=[THERE], listening=listening(443))


# --- how rows are locked ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "how, lock",
    [({}, "FOR UPDATE"), ({"read": True}, "LOCK IN SHARE MODE"), ({"skip_locked": True}, "FOR UPDATE SKIP LOCKED")],
)
def test_rows_are_locked_by_their_ids(how, lock):
    """In that order, and those alone, whatever MySQL would rather do with a small table: the e2e looks at its locks."""
    theirs = select(AttackSurfaceAsset.id).where(AttackSurfaceAsset.customer_code == "ACME")
    query = common.locked_by_id(theirs, AttackSurfaceAsset, [3, 1, 2], **how)
    sent = " ".join(str(query.compile(dialect=mysql.dialect(), compile_kwargs={"literal_binds": True})).split())
    assert "FROM attack_surface_asset FORCE INDEX (PRIMARY) WHERE" in sent
    assert sent.endswith(f"attack_surface_asset.id IN (1, 2, 3) ORDER BY attack_surface_asset.id {lock}")
    assert "FORCE" not in str(query.compile(dialect=sqlite.dialect()))


def test_locked_rows_are_only_skipped_where_the_database_can():
    """An older MySQL, and MariaDB as SQLAlchemy knows it, would refuse the query."""

    def asked(dialect):
        return asyncio.run(can_skip_locked(SimpleNamespace(connection=AsyncMock(return_value=SimpleNamespace(dialect=dialect)))))

    of_today = mysql.dialect()
    of_today.use_mysql_for_share = True  # what SQLAlchemy finds out when it connects to 8.0.1 or later
    assert [asked(dialect) for dialect in (of_today, mysql.dialect(), sqlite.dialect())] == [True, False, False]


# --- from a scan to its agents ------------------------------------------------------------------------


def test_after_a_night_each_port_has_its_agent(monkeypatch):
    async def scenario(fleet):
        await two_nights(fleet)
        await office_agents(fleet)
        await fleet.agent(3, "laptop")
        done = await fleet.match()
        assert (done.ports, done.changed, done.failed) == (5, 5, 0)
        assert await fleet.matches(HERE) == {3389: {1: BY_NAME}}
        assert await fleet.matches(THERE) == {80: {2: BY_ADDRESS}, 443: {2: BY_ADDRESS}}
        assert await fleet.matches("shop.example.com") == {80: {2: BY_ADDRESS}, 443: {2: BY_ADDRESS}}

        rows = {**await fleet.match_rows(HERE), **await fleet.match_rows(THERE)}
        assert rows[3389][1].evidence == {
            "name": "TS01.corp.example",
            "source": "rdp_certificate",
            "inventory_name": "ts01.corp.example",
        }
        assert rows[443][2].evidence == {"address": THERE, "listening": True, "process": "nginx"}
        # Something in front of it answers here: Wazuh knows of nothing on this port.
        assert rows[80][2].evidence == {"address": THERE, "listening": False}
        website = (await fleet.match_rows("shop.example.com"))[443][2]
        assert website.evidence == {"address": THERE, "listening": True, "process": "nginx", "via": THERE}
        assert {row.customer_code for row in (rows[3389][1], rows[443][2], website)} == {"ACME"}
        assert {rows[443][2].matched_at, rows[443][2].confirmed_at, website.confirmed_at} == {fleet.clock.now}

        assert (await fleet.tag()) == (2, 0, 0)
        assert await fleet.tagged() == {
            1: f"Exposed to the internet: external scans reach it at {HERE} on port 3389",
            2: f"Exposed to the internet: external scans reach it at {THERE} on ports 80 and 443",
        }

    run_fleet(scenario, monkeypatch, office())


def test_a_second_run_writes_nothing(monkeypatch):
    async def scenario(fleet):
        await two_nights(fleet)
        await office_agents(fleet)
        await fleet.run_job()
        before = await fleet.db.rows(AttackSurfaceAgentMatch)
        fleet.clock.now += 30 * MINUTE
        with fleet.statements() as sent:
            assert (await fleet.match()).changed == 0
            assert await fleet.tag() == (0, 0, 0)
        assert not [statement for statement in sent if not statement.startswith("SELECT")]
        # Once a day a match says that it still holds.
        fleet.clock.now += DAY
        await fleet.report()
        assert (await fleet.match()).changed == 0
        after = await fleet.db.rows(AttackSurfaceAgentMatch)
        assert [(row.id, row.matched_at) for row in after] == [(row.id, row.matched_at) for row in before]
        assert {row.confirmed_at for row in after} == {fleet.clock.now}
        assert len(await fleet.sky.events("agents_changed", news=False)) == 3

    run_fleet(scenario, monkeypatch, office())


def test_nothing_is_asked_before_a_scan_found_a_port(monkeypatch):
    async def scenario(fleet):
        await office_agents(fleet)
        fleet.problems = {"unreadable": "networks"}
        assert await fleet.match() == (0, 0, 0)
        assert await fleet.tag() == (0, 0, 0)

    run_fleet(scenario, monkeypatch)


def test_many_assets_are_matched_in_parts(monkeypatch):
    monkeypatch.setattr(agent_matching, "CHUNK", 2)
    monkeypatch.setattr(common, "ROWS_PER_TURN", 3)

    async def scenario(fleet):
        await fleet.db.add(settings())
        for i in range(1, 8):
            ip = await fleet.db.add(asset(f"192.0.2.{i}"))
            website = await fleet.db.add(name(f"w{i}.example.com", f"192.0.2.{i}"))
            await fleet.db.add(service(ip, 443), service(website, 443), service(ip, 22))
            await fleet.agent(i, f"web-{i}", addresses=[f"192.0.2.{i}"], listening=listening(443))
        assert await fleet.match() == (21, 21, 0)
        for i in range(1, 8):
            assert await fleet.matches(f"192.0.2.{i}") == {22: {i: BY_ADDRESS}, 443: {i: BY_ADDRESS}}
            assert await fleet.matches(f"w{i}.example.com") == {443: {i: BY_ADDRESS}}

    run_fleet(scenario, monkeypatch)


# --- by hand-made rows: what changes afterwards -------------------------------------------------------


async def one_port(fleet, number: int = 443, **more) -> int:
    """An address with an open port, and its settings."""
    await fleet.db.add(settings())
    asset_id = await fleet.db.add(asset(HERE))
    return await fleet.db.add(service(asset_id, number, **{"last_seen_at": NOW, **more}))


def test_an_agent_that_goes_silent_stays_for_three_weeks(monkeypatch):
    async def scenario(fleet):
        await one_port(fleet)
        await fleet.agent(1, "web-01", addresses=[HERE], listening=listening(443))
        await fleet.run_job()
        matched_at = (await fleet.match_rows(HERE))[443][1].matched_at

        async def later(days):
            """The scans go on finding the port, and nobody hears of the agent."""
            fleet.clock.now = NOW + days * DAY
            await fleet.scan()
            await fleet.run_job()
            return (await fleet.match_rows(HERE))[443][1]

        last_known = (await later(2)).confirmed_at
        assert last_known == NOW + 2 * DAY
        # Its date stands still from here on.
        kept = await later(22)
        assert (kept.state, kept.confirmed_at, kept.matched_at) == ("matched", last_known, matched_at)
        assert set(await fleet.tagged()) == {1}
        since = await fleet.sky.last_event()
        dropped = await later(23)
        assert (dropped.state, dropped.method, dropped.confirmed_at) == ("suggested", "address", last_known)
        assert dropped.matched_at == fleet.clock.now
        assert await fleet.tagged() == {}
        assert await fleet.sky.events(since=since) == [("agents_changed", HERE, 443, {"before": ["web-01"], "after": []})]

        await fleet.report()
        await fleet.run_job()
        assert await fleet.matches(HERE) == {443: {1: BY_ADDRESS}}
        assert set(await fleet.tagged()) == {1}

    run_fleet(scenario, monkeypatch)


def test_a_server_of_the_same_name_doesn_t_take_over_from_a_silent_agent(monkeypatch):
    async def scenario(fleet):
        await one_port(fleet, 3389, host_name="dc01.b.example", host_name_source="rdp_certificate")
        await fleet.agent(2, "b-dc01", hostname="DC01")
        await fleet.run_job()
        # The other site gets an agent, and then this one's stops.
        await fleet.agent(1, "a-dc01", hostname="DC01")
        for day in range(1, 7):
            fleet.clock.now = NOW + day * DAY
            await fleet.scan()
            await fleet.report(1)
            await fleet.run_job()
            assert await fleet.matches(HERE) == {3389: {1: ("suggested", "host_name"), 2: BY_NAME}}
            assert set(await fleet.tagged()) == {2}
        assert await fleet.sky.events("agents_changed") == []

    run_fleet(scenario, monkeypatch)


def test_an_agent_that_only_passes_a_port_on(monkeypatch):
    """The computer behind it has no agent, and doesn't give its name every night."""

    async def scenario(fleet):
        await one_port(fleet)
        await fleet.agent(1, "gw", addresses=[HERE], listening=listening(22))
        for night, given in enumerate((("SRV09", "ntlm"), (None, None), ("SRV09", "ntlm"), (None, None))):
            fleet.clock.now = NOW + night * DAY
            await fleet.scan(host_name=given[0], host_name_source=given[1])
            await fleet.report()
            await fleet.run_job()
            assert await fleet.matches(HERE) == {443: {1: ("suggested", "address")}}
            assert await fleet.tagged() == {}
        assert await fleet.sky.events(news=False) == []

    run_fleet(scenario, monkeypatch)


def test_a_match_doesn_t_come_and_go_with_every_run(monkeypatch):
    """Wazuh's list of agents still has an address that the agent's network cards don't."""

    async def scenario(fleet):
        await one_port(fleet)
        await fleet.agent(1, "web-01", columns={"ip_address": HERE}, addresses=[THERE], listening=listening(443))
        for _ in range(3):
            await fleet.run_job()
            assert (await fleet.matches(HERE), await fleet.tagged()) == ({}, {})
        assert await fleet.sky.events(news=False) == []

    run_fleet(scenario, monkeypatch)


def test_an_address_that_moves_to_another_agent(monkeypatch):
    async def scenario(fleet):
        await one_port(fleet)
        website = await fleet.db.add(name("www.example.com", HERE))
        await fleet.db.add(service(website, 443, last_seen_at=NOW))
        await fleet.agent(1, "web-01", addresses=[HERE], listening=listening(443))
        await fleet.agent(2, "web-02")
        await fleet.run_job()
        # The first agent that CoPilot finds isn't a change of the port.
        assert await fleet.sky.events("agents_changed") == []
        assert await fleet.sky.events("agents_changed", news=False) == [
            ("agents_changed", HERE, 443, {"before": [], "after": ["web-01"]}),
        ]

        fleet.hosts[1] = host("001", "web-01")
        fleet.hosts[2] = host("002", "web-02", addresses=[HERE], listening=listening(443, process="httpd"))
        await fleet.run_job()
        assert await fleet.matches(HERE) == await fleet.matches("www.example.com") == {443: {2: BY_ADDRESS}}
        assert set(await fleet.tagged()) == {2}
        # A website follows its address without a word.
        assert await fleet.sky.events("agents_changed") == [
            ("agents_changed", HERE, 443, {"before": ["web-01"], "after": ["web-02"]}),
        ]
        [event] = await fleet.db.rows(AttackSurfaceEvent, AttackSurfaceEvent.baseline.is_(False))
        assert (event.scan_id, event.actor_username, event.observed_at) == (None, None, fleet.clock.now)

    run_fleet(scenario, monkeypatch)


def test_a_port_that_closes_and_an_asset_that_goes(monkeypatch):
    async def scenario(fleet):
        await one_port(fleet)
        [here] = await fleet.db.rows(AttackSurfaceAsset)
        await fleet.db.add(service(here.id, 22, last_seen_at=NOW), service(here.id, 53, transport="udp", last_seen_at=NOW))
        await fleet.agent(1, "web-01", addresses=[HERE], listening=listening(22, 443))
        await fleet.run_job()
        assert await fleet.tagged() == {1: f"Exposed to the internet: external scans reach it at {HERE} on ports 22, 443 and UDP 53"}
        [tag] = await fleet.db.rows(AgentAutomaticTag)
        since = await fleet.sky.last_event()

        fleet.clock.now += DAY
        await fleet.close(22, HERE)
        assert (await fleet.match()).changed == 1
        assert await fleet.tag() == (0, 0, 0)  # the same tag, with one port less
        assert await fleet.tagged() == {1: f"Exposed to the internet: external scans reach it at {HERE} on ports 443 and UDP 53"}
        assert [(row.id, row.found_at) for row in await fleet.db.rows(AgentAutomaticTag)] == [(tag.id, tag.found_at)]
        # The journal has the port's own entry for that.
        assert await fleet.sky.events(since=since, news=False) == []

        # Somebody dismisses the address.
        await fleet.db.run(update(AttackSurfaceAsset).values(scope="dismissed"))
        await fleet.run_job()
        assert await fleet.matches(HERE) == {}
        assert await fleet.tagged() == {}
        assert await fleet.sky.events(since=since, news=False) == []
        await fleet.db.run(update(AttackSurfaceAsset).values(scope="in_scope"))
        await fleet.run_job()
        assert set(await fleet.tagged()) == {1}
        await fleet.db.run(update(AttackSurfaceAsset).values(gone_at=fleet.clock.now))
        await fleet.run_job()
        assert (await fleet.matches(HERE), await fleet.tagged()) == ({}, {})

    run_fleet(scenario, monkeypatch)


def test_a_customer_is_matched_to_its_own_agents_only(monkeypatch):
    async def scenario(fleet):
        await one_port(fleet)
        await fleet.agent(1, "web-01", "GLOBEX", addresses=[HERE], listening=listening(443))
        await fleet.agent(2, "orphan", None, addresses=[HERE], listening=listening(443))
        await fleet.run_job()
        assert (await fleet.matches(HERE), await fleet.tagged()) == ({}, {})

        # Wazuh's groups give the agent to the customer, and later take it away again.
        await fleet.db.run(update(Agents).where(Agents.id == 1).values(customer_code="ACME"))
        await fleet.run_job()
        assert await fleet.matches(HERE) == {443: {1: BY_ADDRESS}}
        assert [row.customer_code for row in await fleet.db.rows(AgentAutomaticTag)] == ["ACME"]
        await fleet.db.run(update(Agents).where(Agents.id == 1).values(customer_code="GLOBEX"))
        await fleet.say(HERE, 1)
        await fleet.run_job()
        assert (await fleet.matches(HERE), await fleet.tagged()) == ({}, {})

    run_fleet(scenario, monkeypatch)


def test_what_a_person_said_outweighs_the_scans(monkeypatch):
    async def scenario(fleet):
        await one_port(fleet)
        website = await fleet.db.add(name("www.example.com", HERE))
        await fleet.db.add(service(website, 443, last_seen_at=NOW))
        await fleet.agent(1, "firewall", addresses=[HERE])
        await fleet.agent(2, "web-02")
        await fleet.agent(3, "web-03")
        await fleet.say(HERE, 2)
        await fleet.run_job()
        assert await fleet.matches(HERE) == {443: {1: ("suggested", "address"), 2: ("matched", "manual")}}
        by_hand = (await fleet.match_rows(HERE))[443][2]
        assert by_hand.evidence == {"by": "ana", "at": f"{NOW.isoformat()}Z", "every_port": True}
        assert await fleet.matches("www.example.com") == {443: {2: ("matched", "manual")}}
        assert set(await fleet.tagged()) == {2}
        # Of the website itself, somebody said something else.
        await fleet.say("www.example.com", 3, port=443)
        await fleet.say("www.example.com", 2, is_match=False)
        await fleet.run_job()
        assert await fleet.matches("www.example.com") == {443: {3: ("matched", "manual")}}
        # The internet reaches that one too, as through a load balancer that no scan can look behind.
        assert await fleet.tagged() == {
            2: f"Exposed to the internet: external scans reach it at {HERE} on port 443",
            3: "Exposed to the internet: external scans reach it at www.example.com on port 443",
        }

    run_fleet(scenario, monkeypatch)


# --- who is asked, and what goes wrong ----------------------------------------------------------------

CLIENT = "C.0123456789abcdef"


def test_velociraptor_is_asked_only_while_a_port_has_no_agent(monkeypatch):
    async def scenario(fleet):
        await one_port(fleet)
        fleet.clients = {"root": [(CLIENT, f"{HERE}:50123")]}
        await fleet.agent(1, "web-01", columns={"velociraptor_id": CLIENT, "velociraptor_org": "root"}, listening=listening(443))
        await fleet.run_job()
        assert fleet.orgs_asked == ["root"]
        assert await fleet.matches(HERE) == {443: {1: ("suggested", "connects_from")}}
        [row] = (await fleet.match_rows(HERE))[443].values()
        assert row.evidence == {"address": HERE, "listening": True, "process": "nginx", "seen_by": "velociraptor"}
        # A suggestion waits for a person.
        assert await fleet.tagged() == {}
        # Velociraptor doesn't answer: what it said before stays.
        fleet.clients = {"root": HTTPException(status_code=504, detail="slow")}
        assert await fleet.match() == (1, 0, 0)
        assert fleet.orgs_asked == ["root"] * 2
        await fleet.say(HERE, 1)
        await fleet.run_job()
        assert await fleet.matches(HERE) == {443: {1: ("matched", "manual")}}
        fleet.orgs_asked.clear()
        await fleet.run_job()
        assert fleet.orgs_asked == []

    run_fleet(scenario, monkeypatch)


@pytest.mark.parametrize("kind", ["networks", "system", "ports"])
def test_an_inventory_that_can_t_be_read_changes_nothing(monkeypatch, kind):
    async def scenario(fleet):
        await one_port(fleet)
        await fleet.agent(1, "web-01", addresses=[HERE], listening=listening(443))
        await fleet.run_job()
        fleet.hosts.clear()
        fleet.problems = {"unreadable": kind}
        with pytest.raises(ConnectionError):
            await fleet.match()
        assert await fleet.matches(HERE) == {443: {1: BY_ADDRESS}}

    run_fleet(scenario, monkeypatch)


def goes_while_it_is_read(monkeypatch, fleet, change: str) -> None:
    """What happens to agent 1 after the inventory was read, and before anything is locked."""
    read = agent_matching.read_agents

    async def read_and_lose(*arguments, **more):
        found = await read(*arguments, **more)
        gone = delete(Agents.__table__) if change == "deleted" else update(Agents.__table__).values(customer_code="GLOBEX")
        await fleet.db.run(gone.where(Agents.__table__.c.id == 1))
        return found

    monkeypatch.setattr(agent_matching, "read_agents", read_and_lose)


@pytest.mark.parametrize("change", ["deleted", "given to another customer"])
def test_an_agent_that_goes_while_its_ports_are_matched(monkeypatch, change):
    """The rest of its chunk waits for the next run too."""

    async def scenario(fleet):
        await one_port(fleet)
        other = await fleet.db.add(asset(THERE))
        await fleet.db.add(service(other, 443, last_seen_at=NOW))
        await fleet.agent(1, "web-01", addresses=[HERE], listening=listening(443))
        await fleet.agent(2, "web-02", addresses=[THERE], listening=listening(443))
        read = agent_matching.read_agents
        goes_while_it_is_read(monkeypatch, fleet, change)
        assert await fleet.match() == (2, 0, 2)
        assert (await fleet.matches(HERE), await fleet.matches(THERE)) == ({}, {})
        monkeypatch.setattr(agent_matching, "read_agents", read)
        assert await fleet.match() == (2, 1, 0)
        assert (await fleet.matches(HERE), await fleet.matches(THERE)) == ({}, {443: {2: BY_ADDRESS}})

    run_fleet(scenario, monkeypatch)


def test_an_agent_that_gets_another_address_and_goes_meanwhile(monkeypatch):
    """That it loses a port doesn't make it anyone's: it gets one too."""

    async def scenario(fleet):
        await fleet.db.add(settings())
        for address in (THERE, HERE):
            await fleet.db.add(service(await fleet.db.add(asset(address)), 443, last_seen_at=NOW))
        await fleet.agent(1, "web-01", addresses=[HERE], listening=listening(443))
        await fleet.match()
        fleet.hosts[1] = host("001", "web-01", addresses=[THERE], listening=listening(443))
        goes_while_it_is_read(monkeypatch, fleet, "given to another customer")
        assert await fleet.match() == (2, 0, 2)
        assert (await fleet.matches(THERE), await fleet.matches(HERE)) == ({}, {443: {1: BY_ADDRESS}})

    run_fleet(scenario, monkeypatch)


def test_what_another_transaction_holds_waits_for_the_next_run(monkeypatch):
    async def scenario(fleet):
        monkeypatch.setattr(agent_matching, "CHUNK", 1)
        await one_port(fleet)
        other = await fleet.db.add(asset(THERE))
        await fleet.db.add(service(other, 443, last_seen_at=NOW))
        await fleet.agent(1, "web-01", addresses=[HERE], listening=listening(443))
        await fleet.agent(2, "web-02", addresses=[THERE], listening=listening(443))
        lock, held = agent_matching.lock_customer, [True]

        async def locked_once(session, settings_id):
            if held.pop() if held else False:
                raise OperationalError("SELECT", {}, Exception(1205, "Lock wait timeout exceeded"))
            await lock(session, settings_id)

        monkeypatch.setattr(agent_matching, "lock_customer", locked_once)
        assert await fleet.match() == (2, 1, 1)
        assert await fleet.match() == (2, 1, 0)

        # Anything else is a fault, and says so.
        async def broken(session, settings_id):
            raise OperationalError("SELECT", {}, Exception(2013, "Lost connection"))

        monkeypatch.setattr(agent_matching, "lock_customer", broken)
        await fleet.close(443, HERE)
        with pytest.raises(OperationalError):
            await fleet.match()

    run_fleet(scenario, monkeypatch)


# --- the tag ------------------------------------------------------------------------------------------


def test_the_tag_is_for_what_a_scan_saw_lately(monkeypatch):
    async def scenario(fleet):
        await one_port(fleet)
        await fleet.agent(1, "web-01", addresses=[HERE], listening=listening(443))
        await fleet.run_job()
        # Scanning was switched off.
        fleet.clock.now = NOW + 21 * DAY
        await fleet.run_job()
        assert set(await fleet.tagged()) == {1}
        fleet.clock.now += MINUTE
        await fleet.run_job()
        assert await fleet.tagged() == {}
        assert await fleet.matches(HERE) == {443: {1: BY_ADDRESS}}

    run_fleet(scenario, monkeypatch)


def test_the_tag_waits_for_the_scan_that_looks_at_the_port(monkeypatch):
    """The nightly scan asks for the usual ports. With many addresses, the one of every port comes by after weeks."""

    async def scenario(fleet):
        await one_port(fleet, 33890)
        await fleet.agent(1, "web-01", addresses=[HERE], listening=listening(33890))
        for days, tagged in ((0, {1}), (30, {1}), (90, {1}), (91, set())):
            fleet.clock.now = NOW + days * DAY
            await fleet.scan(443)
            await fleet.report()
            await fleet.run_job()
            assert (days, set(await fleet.tagged())) == (days, tagged)

    run_fleet(scenario, monkeypatch)


def test_the_tag_follows_the_agent_s_customer(monkeypatch):
    async def scenario(fleet):
        await fleet.agent(1, "web-01")
        await fleet.agent(2, "web-02", "GLOBEX")
        at = {HERE: [("tcp", 443)]}
        async with fleet.db.session() as session:
            # What was read just before the agent went to another customer, or was deleted.
            reached = {1: automatic_tags.Reached("ACME", at), 2: automatic_tags.Reached("ACME", at), 9: automatic_tags.Reached("ACME", at)}
            assert await automatic_tags.set_exposed(reached, session) == (1, 0, 0)
            assert set(await fleet.tagged()) == {1}
            # Of those alone.
            assert await automatic_tags.set_exposed({}, session, among=[2]) == (0, 0, 0)
            assert set(await fleet.tagged()) == {1}
            assert await automatic_tags.set_exposed({}, session, among=[1, 2]) == (0, 1, 0)
            assert await fleet.tagged() == {}

    run_fleet(scenario, monkeypatch)


def test_the_evidence_says_where_and_no_more_than_it_has_to():
    reached = {f"192.0.2.{i}": [("tcp", 443)] for i in range(1, 12)}
    reached["192.0.2.2"] = [("udp", 53), *(("tcp", number) for number in (8443, 22, 80, 443, 25, 110))]
    evidence = software.exposed_evidence(reached)
    assert [place["at"] for place in evidence["reached"]] == [f"192.0.2.{i}" for i in range(1, 6)]
    assert evidence["reached"][1] == {"at": "192.0.2.2", "ports": [22, 25, 80, 110, 443], "more_ports": 2}
    assert software.describe("internet-exposed", "", evidence) == (
        "Exposed to the internet: external scans reach it at 192.0.2.1 on port 443, "
        "and at 192.0.2.2 on ports 22, 25, 80, 110, 443 and 2 more, and at 192.0.2.3 on port 443, "
        "and at 192.0.2.4 on port 443, and at 192.0.2.5 on port 443, and at 6 more addresses"
    )


# --- the whole job ------------------------------------------------------------------------------------


def run_whole_job(fleet, monkeypatch):
    monkeypatch.setattr(job, "AsyncSession", lambda _engine: fleet.db.session())
    return job.refresh_automatic_tags()


def internet_facing_servers() -> CriticalityRule:
    tags = [{"key": "public-ip", "value": ""}, {"key": "internet-exposed", "value": ""}]
    return CriticalityRule(
        name="Internet-facing servers",
        level="Critical",
        tags=tags,
        servers_only=True,
        listening_only=False,
        customer_scope="all",
        customer_codes=[],
        enabled=True,
        updated_by_username="admin",
    )


def test_one_run_of_the_job_goes_from_a_port_to_the_server_s_level(monkeypatch):
    async def scenario(fleet):
        await one_port(fleet, 3389)
        await fleet.agent(1, "ts-01", addresses=[HERE], running=["TermService"], listening=[("svchost.exe", "0.0.0.0", 3389)])
        await fleet.agent(2, "laptop", columns={"os": "Microsoft Windows 11 Pro"}, addresses=[THERE])
        await fleet.agent(3, "srv-03")
        await fleet.db.add(internet_facing_servers())
        await run_whole_job(fleet, monkeypatch)
        assert set(await fleet.tagged()) == {1}
        assert {row_id: row.criticality for row_id, row in (await fleet.agents()).items()} == {1: "Critical", 2: None, 3: None}
        # The inventory knows nothing of the tag, and leaves it alone. When the port closes, it goes, and so does the level.
        for _ in range(8):
            fleet.clock.now += DAY
            await fleet.report()
            await run_whole_job(fleet, monkeypatch)
        assert set(await fleet.tagged()) == {1}
        await fleet.close(3389, HERE)
        await run_whole_job(fleet, monkeypatch)
        assert await fleet.tagged() == {}
        assert (await fleet.agents())[1].criticality is None

    run_fleet(scenario, monkeypatch)


def test_the_rules_are_applied_when_the_ports_can_t_be_matched(monkeypatch):
    async def scenario(fleet):
        await one_port(fleet)
        await fleet.agent(1, "db-01", running=["MSSQLSERVER"], listening=[("sqlservr.exe", "0.0.0.0", 1433)])
        rule = internet_facing_servers()
        rule.tags = [{"key": "database", "value": ""}]
        await fleet.db.add(rule)

        async def broken(session):
            raise RuntimeError("no")

        monkeypatch.setattr(job, "match_ports", broken)
        await run_whole_job(fleet, monkeypatch)
        assert (await fleet.agents())[1].criticality == "Critical"

    run_fleet(scenario, monkeypatch)
