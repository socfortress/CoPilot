"""E2E for matching open ports to agents (#1468) on real MySQL 8.0 and 8.4: migration c1468a0d1e2f, several backends,
people and deletions at once, and size. NOT collected by pytest: run by hand. It needs Docker, starts its own throwaway
servers on 127.0.0.1:13320 and removes them after (the helpers of ``attack_surface_inventory_mysql_e2e.py``).

    cd backend && PYTHONPATH=$PWD ../.venv/bin/python tests/e2e/attack_surface_agents_mysql_e2e.py

``E2E_SERVERS=8.4`` runs one server. ``mysql:8.0.46-debian`` has no arm64 build, so on Apple silicon it runs emulated,
and everything that is timed may take five times as long there.

What it proves, with the real scheduler, ingests, job, routes and SQL. The scan host, the internet, Wazuh's inventory and
MinIO are the unit tests' fakes, so no request leaves the machine:
- a start (``apply_migrations``) on the release before adds the two tables and the column in place: no table is copied,
  and what the scans had stored stays; the models and the database agree; the downgrade takes them away again with the
  tag ``internet-exposed``, and nothing else; an upgrade that was stopped after any of its steps goes on at the next
  start; and a new database gets the same;
- the unit tests of the matching hold on MySQL;
- a transaction that locks rows by their ids locks those and no other, in that order, however small the table;
- three backends that match the ports again and again while three store a night's scans end with what one would have, and
  every change is in the journal once;
- people at once: of several words on one version one goes through; a word given while a night is stored and the job runs
  is never lost, and every port ends with what was said of it last;
- customers and agents deleted meanwhile: every deletion goes through, without a deadlock, and nothing of them is left;
- an agent another transaction holds (as a Talon response action does) delays its assets by 5 seconds and leaves them for
  the next run; a person's word on it is a 409, and no pooled connection keeps the short wait;
- how long the job, the tag, the lists and a person's word take with 25,000 agents and 45,000 open ports, the statements
  they need, and how long they keep the backend's event loop busy.
"""

import asyncio
import gc
import itertools
import random
import sys
import time
from collections import Counter
from contextlib import contextmanager
from unittest.mock import AsyncMock
from unittest.mock import patch

from tests.e2e import attack_surface_inventory_mysql_e2e as scans

mysql, tags = scans.mysql, scans.tags
check, query, fill_table, deadlocks = scans.check, scans.query, scans.fill_table, scans.deadlocks

from sqlalchemy import event  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402

from app.agents.services.deletion import AgentRef  # noqa: E402
from app.agents.services.deletion import delete_agent_from_database  # noqa: E402
from app.attack_surface.models.attack_surface import (  # noqa: E402
    AttackSurfaceAgentDecision,
)
from app.attack_surface.models.attack_surface import AttackSurfaceAsset  # noqa: E402
from app.attack_surface.services import agent_facts  # noqa: E402
from app.attack_surface.services.common import locked_by_id  # noqa: E402
from app.connectors.talon.services.talon_action_execution import (  # noqa: E402
    host_lock_queries,
)
from app.customers.routes import customers as customer_routes  # noqa: E402
from app.db.db_setup import apply_migrations  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402
from app.db.universal_models import Customers  # noqa: E402
from tests.attack_surface_agents_support import listening  # noqa: E402
from tests.attack_surface_agents_support import run_fleet  # noqa: E402
from tests.attack_surface_runner import Net  # noqa: E402
from tests.attack_surface_runner import ssh  # noqa: E402
from tests.attack_surface_scan_support import DAY  # noqa: E402
from tests.attack_surface_scan_support import NOW  # noqa: E402
from tests.inventory_support import host as inventory_of  # noqa: E402

PREVIOUS, NEW = "a1464b0c1d2e", "c1468a0d1e2f"
NEW_TABLES = {"attack_surface_agent_match", "attack_surface_agent_decision"}
#: The table that gets a column.
SERVICES = "attack_surface_service"
#: What ``premises`` gives every host, and its website's.
PORTS = (22, 443, 3389, 8080)
WEBSITE = 200


# -- agents beside the scans --


def with_agents(how_many, scenario, net=None):
    """``with_backends``, with a ``Fleet``. Answers what the scenario does, and the complaints that were logged."""

    async def in_a_crowd(fleet):
        fleet.db.check_idle = lambda: None  # one of them is always in a transaction while another asks Wazuh
        return await scenario(fleet)

    return scans.with_backends(how_many, in_a_crowd, net, run=run_fleet)


async def staff(fleet, codes, hosts, in_turn=False):
    """An agent on every host of ``premises``: ``(n, host)`` -> its ``agents.id``. ``in_turn``: the customers' take turns, the
    last customer's first."""
    places = [(n, host) for n in range(len(codes)) for host in (*range(1, hosts + 1), WEBSITE)]
    found = {}
    for n, host in sorted(places, key=lambda place: (place[1], -place[0])) if in_turn else places:
        found[n, host] = len(found) + 1
        await fleet.agent(found[n, host], f"c{n}-{host}", codes[n], addresses=[f"198.18.{n}.{host}"], listening=listening(*PORTS))
    return found


async def beside(work, *jobs):
    """Do ``work`` while each of the ``jobs`` is done again and again. Its answer, and how often each was done."""
    over = asyncio.Event()

    async def again(job):
        times = 0
        while not over.is_set():
            await job()
            times += 1
        return times

    running = [asyncio.create_task(again(job)) for job in jobs]
    try:
        answer = await work
    finally:
        over.set()
    return answer, await asyncio.gather(*running)


def other_than_left(complaints):
    """What was logged besides the assets and agents that wait for the next run because another one had them."""
    return [line for line in complaints if "left for the next run" not in line]


def left_over():
    """How many matches and decisions there are."""
    return tuple(query(f"SELECT COUNT(*) FROM {table}")[0][0] for table in sorted(NEW_TABLES))


# -- locks --


def held():
    """The rows that transactions have locked: the table, the index and the key of each."""
    locks = "SELECT OBJECT_NAME, INDEX_NAME, LOCK_DATA FROM performance_schema.data_locks WHERE LOCK_TYPE = 'RECORD'"
    return sorted(query(locks, who=mysql.ROOT))


def only_what_is_asked_for():
    """The tables are small here, and MySQL would rather read all of one, or an index with all that is asked for."""
    codes, net = scans.codes_of(4), Net()
    for n in range(len(codes)):
        scans.premises(net, n)

    async def scenario(fleet):
        await scans.move_in(fleet.sky, codes)
        await staff(fleet, codes, hosts=8)
        await fleet.sky.night()
        theirs = {}
        for model, columns in (
            (AttackSurfaceAsset, (AttackSurfaceAsset.id, AttackSurfaceAsset.kind)),
            (Agents, (Agents.id, Agents.customer_code)),
        ):
            ids = [row.id for row in await fleet.db.rows(model, model.customer_code == codes[1])][::2]
            for read in (False, True):
                async with fleet.db.session() as session:
                    its = select(*columns).where(model.customer_code == codes[1])
                    found = [row.id for row in await session.execute(locked_by_id(its, model, ids[::-1], read=read))]
                    asked = sorted((model.__tablename__, "PRIMARY", str(row_id)) for row_id in ids)
                    theirs[model.__tablename__, read] = found == ids and held() == asked
                    await session.rollback()
        check("rows that are locked by their ids are those, in that order, and no other", all(theirs.values()), str(theirs))

    with_agents(1, scenario, net)


# -- several backends --


def the_work_of(how_many):
    """Five nights of four customers with an agent on every host. What is matched, tagged and in the journal."""
    codes, net = scans.codes_of(4), Net()
    for n in range(len(codes)):
        scans.premises(net, n)

    async def scenario(fleet):
        await scans.move_in(fleet.sky, codes)
        agents = await staff(fleet, codes, hosts=8)
        runs = Counter()
        for night in range(1, 6):
            for n in range(len(codes)):
                scans.changes(net, n, night)
                if night == 5:  # an address goes to another agent
                    fleet.hosts[agents[n, 5]] = inventory_of(f"{agents[n, 5]:03}", f"c{n}-5")
                    both = [f"198.18.{n}.5", f"198.18.{n}.6"]
                    fleet.hosts[agents[n, 6]] = inventory_of(f"{agents[n, 6]:03}", f"c{n}-6", addresses=both, listening=listening(*PORTS))
            _, times = await beside(fleet.sky.night(), *[fleet.run_job] * (how_many if how_many > 1 else 0))
            await fleet.report()
            await asyncio.gather(*(fleet.run_job() for _ in range(how_many)))
            runs[night] = sum(times) + how_many
        matched = {}
        for code in codes:
            for value in await fleet.sky.assets(code):
                for port, rows in (await fleet.match_rows(value, code)).items():
                    for agent, row in rows.items():
                        matched[code, value, port, agent] = (row.state, row.method, str(row.evidence))
        journal = Counter(map(str, await fleet.sky.events("agents_changed", news=False)))
        return matched, await fleet.tagged(), journal, sum(runs.values())

    return with_agents(how_many, scenario, net)


def several_backends():
    (matched, tagged, journal, _), said = the_work_of(1)
    before = deadlocks()
    (theirs, their_tags, their_journal, runs), complaints = the_work_of(3)
    details = f"{len(matched)} matches, {len(tagged)} agents tagged; {runs} runs of the job, {deadlocks() - before} deadlocks"
    check("three backends that match during the nights end with what one does", (theirs, their_tags) == (matched, tagged), details)
    check("...without a complaint", said == other_than_left(complaints) == [], str((said + complaints)[:3]))
    news = [entry for entry in journal if "c0-5" in entry and "c0-6" in entry]
    once = their_journal == journal and set(journal.values()) == {1} and news
    check("...and tell every change once", once, f"{sum(journal.values())} entries; {news[:1]}")


# -- people --


def word(agent, version, port=22, is_match=True):
    where = {"transport": "tcp", "port": port} if port else {"transport": None, "port": None}
    said = {"agent_id": agent.agent_id, "hostname": agent.hostname, "is_match": is_match}
    return {"expected_version": version, **where, "agents": [said]}


async def one_goes_through(fleet, code, asset, agents):
    """Ten times eight words on the version everyone has open."""
    rounds, path = [], f"/{code}/assets/{asset.id}/agents"
    for n in range(10):
        [now] = await fleet.db.rows(AttackSurfaceAsset, AttackSurfaceAsset.id == asset.id)
        rounds.append(await scans.at_once(fleet.sky, [("PUT", path, word(agents[n * 8 + k], now.version)) for k in range(8)]))
    [now] = await fleet.db.rows(AttackSurfaceAsset, AttackSurfaceAsset.id == asset.id)
    check("eight words on one version at once: one goes through, the others are a 409", rounds == [[200] + [409] * 7] * 10, str(rounds[0]))
    audited = [row for row in await fleet.sky.world.audit() if row.entity_id == str(asset.id)]
    told = [entry for entry in await fleet.sky.events("agents_set") if entry[1] == asset.value]
    check("...with one entry and one audit row each", now.version - asset.version == len(told) == len(audited) == 10)
    check("...and one agent said of the port", len(await fleet.db.rows(AttackSurfaceAgentDecision)) == 1)


async def said_meanwhile(fleet, code, assets, agents):
    """Four people who say whose machine answers for as long as a night lasts in which every host changed, while two
    backends match the ports again and again."""
    statuses, latest = Counter(), {}

    async def say():
        [asset] = await fleet.db.rows(AttackSurfaceAsset, AttackSurfaceAsset.id == random.choice(assets).id)
        agent = random.choice(agents)
        answer = await fleet.sky.world.call("PUT", f"/{code}/assets/{asset.id}/agents", word(agent, asset.version))
        statuses[answer.status_code] += 1
        if answer.status_code == 200 and answer.json()["asset"]["version"] > asset.version:
            if asset.version >= latest.get(asset.value, (0,))[0]:
                latest[asset.value] = (asset.version, agent.id)

    for asset in assets:
        fleet.sky.net.hosts[asset.value].tcp[22] = ssh("9.9p2", "two")
    before = deadlocks()
    jobs, times = await beside(fleet.sky.night(), *[say] * 4, *[fleet.run_job] * 2)
    met = deadlocks() - before
    fine = {job.status for job in jobs} == {"completed"} and set(statuses) <= {200, 409} and statuses[200] > 50
    details = f"{dict(statuses)}; {sum(times[4:])} runs of the job, {met} deadlocks"
    check("words given all through a night and the job: stored, or a 409 when someone else was faster", fine and met == 0, details)
    await fleet.run_job()
    stored = await fleet.sky.assets(code)
    names = {row.id: value for value, row in stored.items()}
    said = {
        names[row.asset_id]: row.agent_row_id
        for row in await fleet.db.rows(AttackSurfaceAgentDecision, AttackSurfaceAgentDecision.port > 0)
    }
    lost = {value: agent for value, (_, agent) in latest.items() if said[value] != agent}
    check("...none is lost", lost == {}, f"{len(latest)} assets")
    wrong = []
    for value, agent in said.items():
        counting = {row_id for row_id, row in (await fleet.match_rows(value, code))[22].items() if row.state == "matched"}
        wrong += [value] * (counting != {agent})
    check("...and every port has the agent it was given last", wrong == [], str(wrong[:3]))


def people_at_once():
    [code], net = scans.codes_of(1), Net()
    scans.premises(net, 0, hosts=100)

    async def scenario(fleet):
        await scans.move_in(fleet.sky, [code])
        await staff(fleet, [code], hosts=100)
        for _ in range(2):  # the first is a sample
            await fleet.sky.night()
        await fleet.report()
        await fleet.run_job()
        agents = await fleet.db.rows(Agents)
        stored = await fleet.sky.assets(code)
        assets = [stored[f"198.18.0.{host}"] for host in range(1, 101)]
        await one_goes_through(fleet, code, assets[0], agents)
        words = [("PUT", f"/{code}/assets/{asset.id}/agents", word(agents[-1], asset.version)) for asset in assets[1:41]]
        statuses = await scans.at_once(fleet.sky, words)
        check("the same agent named for 40 assets at once: all go through", statuses == [200] * 40, str(Counter(statuses)))
        # Two people who name each other's agents, on assets in opposite order.
        words = [("PUT", f"/{code}/assets/{assets[at].id}/agents", word(agents[at - 1], 1, port=None)) for at in range(50, 90)]
        statuses = await scans.at_once(fleet.sky, words + words[::-1])
        check("...and every asset's neighbour, twice: once each", statuses == [200] * 40 + [409] * 40, str(Counter(statuses)))
        await fleet.report()
        await said_meanwhile(fleet, code, [assets[0], *assets[1:41]], agents)

    _, complaints = with_agents(3, scenario, net)
    check("...without a complaint", other_than_left(complaints) == [], str(Counter(complaints).most_common(3)))


# -- what goes while the job runs --


def deleted_meanwhile():
    codes, net = scans.codes_of(8), Net()
    for n in range(len(codes)):
        scans.premises(net, n, hosts=20)

    async def scenario(fleet):
        sky = fleet.sky
        await scans.move_in(sky, codes)
        staffed, turns = await staff(fleet, codes, hosts=20), itertools.count(1)
        await sky.night()
        await fleet.run_job()
        some = await sky.assets(codes[0])
        agents = await fleet.db.rows(Agents)
        for host in range(1, 11):
            address = some[f"198.18.0.{host}"]
            await sky.world.ok("PUT", f"/{codes[0]}/assets/{address.id}/agents", word(agents[host], address.version))
        kept, before = left_over(), deadlocks()

        async def match_again():
            """The job always has something to write: every other time, each two agents have swapped their addresses."""
            swapped = next(turns) % 2
            for (n, host), row_id in staffed.items():
                if host != WEBSITE and row_id in fleet.hosts:
                    address = f"198.18.{n}.{(host - 1 ^ 1) + 1 if swapped else host}"
                    fleet.hosts[row_id] = inventory_of(f"{row_id:03}", f"c{n}-{host}", addresses=[address], listening=listening(*PORTS))
            matched = await fleet.match()
            left["assets"] += matched.failed
            await fleet.tag()

        left, outcomes = Counter(), Counter()

        async def one_by_one(gone):
            for agent in gone:
                await asyncio.sleep(random.random() * 0.4)
                async with fleet.db.session() as session:
                    try:
                        await delete_agent_from_database(session, AgentRef.of(agent))
                        outcomes["deleted"] += 1
                    except Exception as e:  # noqa: BLE001 - counted
                        outcomes[type(e).__name__] += 1

        half = [agent for agent in agents if agent.id % 2]
        _, times = await beside(asyncio.gather(*(one_by_one(half[at::4]) for at in range(4))), *[match_again] * 3)
        met = deadlocks() - before
        details = f"{dict(outcomes)}; {sum(times)} runs of the job, {left['assets']} assets left for a next one, {met} deadlocks"
        check("84 agents deleted while the job runs: all are, without a deadlock", (outcomes, met) == ({"deleted": len(half)}, 0), details)
        for agent in half:
            fleet.hosts.pop(agent.id)
        await fleet.run_job()
        theirs = query("SELECT COUNT(*) FROM attack_surface_agent_match m LEFT JOIN agents a ON a.id = m.agent_row_id WHERE a.id IS NULL")
        check("...and nothing of them is left", theirs[0][0] == 0 and 0 < left_over()[1] < kept[1], f"{kept} before, {left_over()} after")

        left.clear(), outcomes.clear()
        before = deadlocks()

        async def leave(code):
            await asyncio.sleep(random.random() * 8)
            outcomes[await scans.gone(sky, code)] += 1

        async def store_again():
            await sky.tick(5)

        sky.clock.now = (sky.clock.now + DAY).replace(hour=1, minute=0)
        _, times = await beside(asyncio.gather(*(leave(code) for code in codes)), *[match_again] * 3, store_again)
        met = deadlocks() - before
        details = f"{dict(outcomes)}; {sum(times[:3])} runs of the job, {left['assets']} assets left for a next one, {met} deadlocks"
        check("8 customers deleted while a night is stored and the job runs: all are", (outcomes, met) == ({"deleted": 8}, 0), details)
        check("...nothing of them is left, and their agents are nobody's", left_over() == (0, 0) and await nobodys(fleet), str(left_over()))

    async def nobodys(fleet):
        await fleet.run_job()
        return {agent.customer_code for agent in await fleet.db.rows(Agents)} == {None} and await fleet.tagged() == {}

    with patch.object(customer_routes, "on_customer_deleted", AsyncMock()):
        _, complaints = with_agents(3, scenario, net)
    others = other_than_left(complaints)
    check("...without another complaint", others == [], str(Counter(others).most_common(3)))


def a_busy_agent():
    """One that a Talon response action holds while Velociraptor runs."""
    codes, net = scans.codes_of(3), Net()
    for n in range(len(codes)):
        scans.premises(net, n)

    async def scenario(fleet):
        sky = fleet.sky
        await scans.move_in(sky, codes)
        agents = await staff(fleet, codes, hosts=8)
        await sky.night()
        busy = (await fleet.agents())[agents[1, 3]]
        async with fleet.db.session() as talon:
            for lock in host_lock_queries(busy.hostname, "C.0123456789abcdef"):
                await talon.execute(lock)
            begun = time.perf_counter()
            matched = await fleet.match()
            took = time.perf_counter() - begun
            done = {code: len(await fleet.matches(f"198.18.{n}.3", code)) for n, code in enumerate(codes)}
            check(
                "an agent a Talon action holds leaves its customer's addresses for the next run, and no other",
                matched.failed > 0 and done == {codes[0]: 3, codes[1]: 0, codes[2]: 3},
                f"{took:.1f} s, {matched}",
            )
            asset = await sky.asset("198.18.1.3", codes[1])
            begun = time.perf_counter()
            answer = await sky.world.call("PUT", f"/{codes[1]}/assets/{asset.id}/agents", word(busy, asset.version))
            took = time.perf_counter() - begun
            said = answer.json()["message"]
            check(
                "...a person's word on it is a 409 that says why",
                answer.status_code == 409 and "in use" in said,
                f"{took:.1f} s: {said}",
            )
        waits = set()
        async with fleet.db.session() as a, fleet.db.session() as b, fleet.db.session() as c:
            for session in (a, b, c):
                waits.add((await session.execute(text("SELECT @@SESSION.innodb_lock_wait_timeout"))).scalar())
        check("...no pooled connection keeps the short wait", waits == {50}, str(waits))
        matched = await fleet.match()
        done = {code: len(await fleet.matches(f"198.18.{n}.3", code)) for n, code in enumerate(codes)}
        check("...and the next run does the rest", matched.failed == 0 and set(done.values()) == {3}, str(matched))

    with_agents(1, scenario, net)


# -- size --

CUSTOMERS, AGENTS, ADDRESSES, WEBSITES = 10, 2500, 2000, 500
#: Of each customer's addresses: one agent has it, up to here; its port gives the agent's name; two agents have it.
ON_CARD, NAMED, SHARED = 1500, 1700, 1800


def address(customer, n):
    return f"198.18.{customer * 8 + n // 250}.{n % 250 + 1}"


def a_large_estate(codes):
    """What a night left of these customers, and their agents. The ids are given: the tables start empty."""
    agents, assets, services = [], [], []
    for at, code in enumerate(codes):
        for n in range(AGENTS):
            agents.append(
                {
                    "id": at * AGENTS + n + 1,
                    "agent_id": f"{n:05}",
                    "hostname": f"srv-{at}-{n:05}",
                    "customer_code": code,
                    "ip_address": "10.0.0.5",
                    "os": "Windows",
                    "wazuh_last_seen": NOW,
                },
            )
        values = [("ip", address(at, n), None) for n in range(ADDRESSES)]
        values += [("dns_domain", f"www{n}.c{at}.example.com", address(at, n)) for n in range(WEBSITES)]
        for n, (kind, value, leads_to) in enumerate(values):
            asset_id = len(assets) + 1
            assets.append(
                {
                    "id": asset_id,
                    "customer_code": code,
                    "kind": kind,
                    "value": value,
                    "scope": "in_scope",
                    "scope_reason": "declared_range" if kind == "ip" else "declared_domain",
                    "confidence": 90,
                    "discovery": scans.json.dumps({"seed": None, "steps": []}),
                    "network": scans.json.dumps({"a": [leads_to]} if leads_to else {}),
                    "first_seen_at": NOW - DAY,
                    "last_seen_at": NOW,
                    "last_checked_at": NOW,
                },
            )
            for port in (22, 443) if kind == "ip" else (443,):
                named = kind == "ip" and ON_CARD <= n < NAMED
                services.append(
                    {"asset_id": asset_id, "customer_code": code, "transport": "tcp", "port": port, "state": "open"}
                    | {"name": "http", "host_name": f"SRV-{at}-{n:05}" if named else None, "host_name_source": "ntlm" if named else None}
                    | {"first_seen_at": NOW - DAY, "last_seen_at": NOW},
                )
    for table, rows in (("agents", agents), ("attack_surface_asset", assets), (SERVICES, services)):
        for at in range(0, len(rows), 10000):
            fill_table(table, rows[at : at + 10000])
    return len(agents), len(services)


def what_wazuh_says(moved=0):
    """Of every agent with a public address. ``moved``: how far the addresses went on to the next agents."""
    found = {}
    listens = {("tcp", 22): [(1, "sshd")], ("tcp", 443): [(1, "nginx")]}

    def has(customer, n, value):
        name = f"srv-{customer}-{n % AGENTS:05}"
        host = found.setdefault((f"{n % AGENTS:05}", name), agent_facts._Host({name}, {"wazuh"}, has_cards=True, has_ports=True))
        host.cards.add(value)
        host.sockets.update(listens)

    for customer in range(CUSTOMERS):
        for n in range(SHARED):
            if n < ON_CARD or n >= NAMED:
                has(customer, n + moved, address(customer, n))
            if n >= NAMED:
                has(customer, n + moved + 1, address(customer, n))

    async def read(agents, question):
        return {pair: host for pair, host in found.items() if pair in agents}

    return patch.object(agent_facts, "_read_inventory", read)


def size():
    codes = scans.codes_of(CUSTOMERS, "E2E_SIZE")

    async def scenario(fleet):
        sky, server = fleet.sky, tags.Server()
        event.listen(sky.db.engine.sync_engine, "before_cursor_execute", server.count)
        try:
            await sky.db.add(*(Customers(customer_code=code, customer_name=code) for code in codes))
            for code in codes:
                await sky.customer(code=code)
            begun = time.monotonic()
            agents, ports = a_large_estate(codes)
            print(f"  ({agents:,} agents, {ports:,} open ports, written in {time.monotonic() - begun:.0f} s)")
            gc.collect()
            gc.freeze()  # what the test itself holds: the garbage collector's passes over it don't count
            await the_job(fleet, server)
            await the_lists(sky, server, codes)
            await a_word(sky, server, codes[3])
        finally:
            gc.unfreeze()
            event.remove(sky.db.engine.sync_engine, "before_cursor_execute", server.count)
            await server.engine.dispose()

    _, complaints = with_agents(1, scenario)
    check("...without a complaint", complaints == [], str(complaints[:3]))


async def the_job(fleet, server):
    #: Address's port with one agent, with two, and a website's.
    one, two, website = 2 * NAMED * CUSTOMERS, 2 * 2 * (SHARED - NAMED) * CUSTOMERS, WEBSITES * CUSTOMERS
    ports = (2 * ADDRESSES + WEBSITES) * CUSTOMERS
    with what_wazuh_says():
        first = await server.measured("the first run", fleet.match, lambda run: run == (ports, one + two + website, 0), within=120)
        print(f"  ({first})")
        tag = lambda: fleet.tag()  # noqa: E731
        await server.measured("...tagging what it found", tag, lambda run: run == (NAMED * CUSTOMERS, 0, 0))
        await server.measured("a run that finds the same", fleet.match, lambda run: run == (ports, 0, 0), within=60)
        await server.measured("...with no tag to change", tag, lambda run: run == (0, 0, 0), within=10)
        fleet.clock.now += DAY
        # The addresses' ports are a day older than the clock, as after a night without a scan.
        await server.measured("a day later, when every match gets its date", fleet.match, lambda run: run == (ports, 0, 0), within=120)
        dated = query("SELECT COUNT(*) FROM attack_surface_agent_match WHERE confirmed_at = %s", (fleet.clock.now,))[0][0]
        check("...every one of them", dated == one + two + website, f"{dated:,}")
    since = await fleet.sky.last_event()
    with what_wazuh_says(moved=1):
        moved = await server.measured(
            "every address goes to the next agent",
            fleet.match,
            lambda run: run.failed == 0 < run.changed,
            within=180,
        )
    told = query("SELECT COUNT(*) FROM attack_surface_event WHERE id > %s AND kind = 'agents_changed'", (since,))[0][0]
    check("...with an entry in the journal for every port", told == 2 * ON_CARD * CUSTOMERS, f"{told:,} entries, {moved.changed:,} matches")
    await fleet.tag()


async def the_lists(sky, server, codes):
    async def ok(path, who="admin"):
        answer = await sky.world.call("GET", path, who=who)
        assert answer.status_code == 200, f"{path}: {answer.status_code} {answer.text[:300]}"
        return answer.json()

    def every(path, passed, within=5):
        return server.measured(path, lambda: ok(path), passed, within)

    known, unsure = (2 * NAMED + WEBSITES) * CUSTOMERS, 2 * (SHARED - NAMED) * CUSTOMERS
    unknown = 2 * (ADDRESSES - SHARED) * CUSTOMERS
    await every("/overview", lambda found: sum(row["ports_matched"] for row in found["customers"]) == known)
    await every("/services", lambda found: found["total"] == known + unsure + unknown and len(found["services"]) == 50)
    await every("/services?agent=matched", lambda found: found["total"] == known)
    await every("/services?agent=suggested", lambda found: found["total"] == unsure)
    await every("/services?agent=none", lambda found: found["total"] == unknown)
    await every("/services?agent=none&agent=suggested", lambda found: found["total"] == unknown + unsure)
    await every("/services?q=srv-7-00042", lambda found: found["total"] == 3)
    await every("/services?agent_id=00042&hostname=srv-7-00042", lambda found: found["total"] == 3)
    await every(f"/services?agent_id=00042&hostname=srv-7-00042&customer_codes={codes[7]}", lambda found: found["total"] == 3)
    await every("/findings?q=srv-7", lambda found: found["total"] == 0)
    asset_id = query("SELECT id FROM attack_surface_asset WHERE value = %s", (address(7, 41),))[0][0]
    await every(
        f"/{codes[7]}/assets/{asset_id}",
        lambda found: found["asset"]["services"][0]["agents"][0]["agent"]["hostname"] == "srv-7-00042",
    )


async def a_word(sky, server, code):
    asset_id = query("SELECT id FROM attack_surface_asset WHERE value = %s", (address(3, 1900),))[0][0]
    [asset] = await sky.db.rows(AttackSurfaceAsset, AttackSurfaceAsset.id == asset_id)
    [agent] = await sky.db.rows(Agents, Agents.hostname == "srv-3-01900")
    with what_wazuh_says(moved=1):
        await server.measured(
            "a person's word",
            lambda: sky.world.call("PUT", f"/{code}/assets/{asset_id}/agents", word(agent, asset.version, port=None)),
            lambda answer: answer.status_code == 200 and len(answer.json()["asset"]["services"]) == 2,
            within=5,
        )
    begun = time.monotonic()
    query("DELETE FROM customers WHERE customer_code = 'none'")
    with patch.object(customer_routes, "on_customer_deleted", AsyncMock()):
        outcome = await scans.gone(sky, code)
    check("deleting a customer with 4,300 matches", outcome == "deleted", f"{time.monotonic() - begun:.1f} s")


# -- the migration --


def agree():
    return tags.new_tables(NEW_TABLES) == NEW_TABLES and tags.model_differences(NEW_TABLES | {SERVICES}) == []


def a_scanned_customer(code):
    """What the release before had stored of a customer."""
    fill_table("customers", [{"customer_code": code, "customer_name": code}])
    fill_table("agents", [{"id": 7, "agent_id": "007", "hostname": "web-01", "customer_code": code, "wazuh_last_seen": NOW}])
    seen = {"customer_code": code, "first_seen_at": NOW, "last_seen_at": NOW}
    fill_table("attack_surface_asset", [{"id": 1, "kind": "ip", "value": "198.18.0.1", "scope": "in_scope", **seen} | FOUND])
    ports = [
        {"id": n, "asset_id": 1, "transport": "tcp", "port": n, "state": "open", "host_name": f"HOST-{n}", **seen} for n in range(1, 5001)
    ]
    fill_table(SERVICES, ports)


FOUND = {"scope_reason": "declared_range", "confidence": 90, "discovery": "{}"}
KEPT = "SELECT id, asset_id, customer_code, transport, port, state, host_name, first_seen_at, last_seen_at FROM attack_surface_service"


def migration():
    mysql.alembic("upgrade", PREVIOUS)
    a_scanned_customer("E2E_SCANNED")
    before, kept = tags.tables(), query(KEPT)
    begun = time.monotonic()
    apply_migrations()
    seconds, after = time.monotonic() - begun, tags.tables()
    differences = tags.model_differences(NEW_TABLES | {SERVICES})
    check("a start on the release before adds both tables and the column", agree(), f"{seconds:.1f} s; {differences}")
    in_place = {name: after.get(name) for name in before} == before
    check("...no table is copied, and what the scans had stored stays", in_place and query(KEPT) == kept, f"{len(kept):,} ports")
    empty = query("SELECT COUNT(host_name_source) FROM attack_surface_service")[0][0]
    check("...with no source for the names stored before", empty == 0)
    apply_migrations()
    check("a second start changes nothing", tags.tables() == after)
    its = {"customer_code": "E2E_SCANNED", "agent_row_id": 7}
    dates = {"matched_at": NOW, "confirmed_at": NOW}
    fill_table("attack_surface_agent_match", [{**its, "service_id": 1, "state": "matched", "method": "address", "evidence": "{}", **dates}])
    fill_table("attack_surface_agent_decision", [{**its, "asset_id": 1, "is_match": 1, "decided_at": NOW}])
    tag = {**its, "tag_value": "", "evidence": "{}", "found_at": NOW}
    fill_table("agent_automatic_tag", [{**tag, "tag_key": "internet-exposed"}, {**tag, "tag_key": "public-ip"}])
    mysql.alembic("downgrade", PREVIOUS)
    same = tags.tables() == before and query(KEPT) == kept
    check("the downgrade takes away both tables and the column, with rows in them, and nothing else", same)
    tagged = [key for key, in query("SELECT tag_key FROM agent_automatic_tag")]
    check("...but the tag that goes by them", tagged == ["public-ip"], str(tagged))
    stopped_half_way(PREVIOUS, NEW, 6, agree)
    query("DELETE FROM agents")
    query("DELETE FROM customers WHERE customer_code = 'E2E_SCANNED'")


def stopped_half_way(previous, new, how_many, right):
    """MySQL keeps every step of an upgrade that stops. Each start here meets one step more than the one before."""
    with mysql_steps() as steps:
        mysql.alembic("upgrade", new)
    mysql.alembic("downgrade", previous)
    outcomes = []
    for taken in range(1, len(steps) + 1):
        for step in steps[:taken]:
            query(step)
        apply_migrations()
        outcomes.append(right())
        mysql.alembic("downgrade", previous)
    check("an upgrade stopped after any of its steps goes on at the next start", all(outcomes) and len(steps) == how_many, str(outcomes))
    apply_migrations()


@contextmanager
def mysql_steps():
    """The statements that change the database's tables while this lasts."""
    steps = []

    def heard(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith(("ALTER", "CREATE")):
            steps.append(statement)

    event.listen(Engine, "before_cursor_execute", heard)
    try:
        yield steps
    finally:
        event.remove(Engine, "before_cursor_execute", heard)


def a_new_database(right):
    query("DROP DATABASE copilot", who=mysql.ROOT)
    query("CREATE DATABASE copilot", who=mysql.ROOT)
    apply_migrations()
    check("a new database gets the same", right())


# -- the server --


def run(migration, right, parts):
    """The migration on every server, then these parts, or those that were named. ``right`` says whether the database has what
    the migration adds, for one that adds something."""
    wanted = sys.argv[1:] or list(parts)
    for image, platform in mysql.SERVERS:
        print(f"\n{image}{' (emulated)' if platform else ''}")
        tags.Server.patience = 5 if platform else 1
        try:
            mysql.start(image, platform)
            migration()
            for part in wanted:
                begun = time.monotonic()
                parts[part]()
                print(f"  ({part}: {time.monotonic() - begun:.0f} s)")
            if right:
                a_new_database(right)
        finally:
            mysql.stop()
    failed = [label for label, passed in mysql.results if not passed]
    print(f"\n{len(mysql.results) - len(failed)} passed, {len(failed)} failed")
    sys.exit(1 if failed or not mysql.results else 0)


if __name__ == "__main__":
    run(
        migration,
        agree,
        {
            "unit": lambda: scans.the_unit_tests("test_attack_surface_agent_*.py"),
            "locks": only_what_is_asked_for,
            "several": several_backends,
            "people": people_at_once,
            "deleted": deleted_meanwhile,
            "busy": a_busy_agent,
            "size": size,
        },
    )
