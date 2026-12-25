"""E2E for the software behind scanned ports, and what Wazuh lists as vulnerable in it (#1468), on real MySQL 8.0 and 8.4:
migration d1468a0e1f2a, several backends, people and deletions at once, and size. NOT collected by pytest: run by hand.
It needs Docker, starts its own throwaway servers on 127.0.0.1:13320 and removes them after (the helpers of
``attack_surface_agents_mysql_e2e.py``).

    cd backend && PYTHONPATH=$PWD ../.venv/bin/python tests/e2e/attack_surface_software_mysql_e2e.py

``E2E_SERVERS=8.4`` runs one server, and the names of parts (``unit several apart people edits deleted busy size latin1``)
only those.
An emulated server (8.0 on Apple silicon) may take five times as long for everything that is timed.

What it proves, with the real scheduler, ingests, job, routes and SQL. The scan host, the internet, Wazuh and MinIO are
the unit tests' fakes, so no request leaves the machine:
- a start (``apply_migrations``) on the release before adds the three tables and touches no other; the models and the
  database agree; the downgrade takes them away again, and nothing else; an upgrade that was stopped after any of its
  steps goes on at the next start; and a new database gets the same;
- the unit tests of the software hold on MySQL;
- three backends that do the job again and again while three store a night's scans, with other software every night, end
  with what one would have;
- backends that look after other agents at the same time never wait for each other;
- a person's word brings its agent's software at once, or the job does that is matching the same agent just then, and what
  is stored fits together after;
- an admin who edits the agents of several customers at once, and the job, only ever wait for each other in turn;
- customers and agents deleted meanwhile: every deletion goes through, without a deadlock, and nothing of them is left;
- an agent another transaction holds (as a Talon response action does) delays its part of the job by 5 seconds and leaves
  it for the next run;
- how long the job, the lists and a person's word take with 25,000 agents and 45,000 open ports, the statements they need,
  and how long they keep the backend's event loop busy;
- a database that MySQL 5.7 made, with latin1 for its tables, keeps every character of what Wazuh writes, and something it
  can't keep holds up the one agent that has it.
"""

import asyncio
import gc
import itertools
import random
import time
from collections import Counter
from unittest.mock import AsyncMock
from unittest.mock import patch

from tests.e2e import attack_surface_agents_mysql_e2e as matching

mysql, tags, scans = matching.mysql, matching.tags, matching.scans
check, query, fill_table, deadlocks = matching.check, matching.query, matching.fill_table, matching.deadlocks

from sqlalchemy import event  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import DBAPIError  # noqa: E402

from app.agents.asset_context.services.bulk import Found  # noqa: E402
from app.agents.asset_context.services.bulk import read_agents  # noqa: E402
from app.agents.services.deletion import AgentRef  # noqa: E402
from app.agents.services.deletion import delete_agent_from_database  # noqa: E402
from app.attack_surface.models.attack_surface import AttackSurfaceAsset  # noqa: E402
from app.attack_surface.services import port_software  # noqa: E402
from app.attack_surface.services.software_facts import Known  # noqa: E402
from app.attack_surface.utils.port_software import Listed  # noqa: E402
from app.attack_surface.utils.port_software import Package  # noqa: E402
from app.attack_surface.utils.port_software import Software  # noqa: E402
from app.attack_surface.utils.port_software import Traced  # noqa: E402
from app.connectors.talon.services.talon_action_execution import (  # noqa: E402
    host_lock_queries,
)
from app.customers.routes import customers as customer_routes  # noqa: E402
from app.db.db_setup import apply_migrations  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402
from app.db.universal_models import Customers  # noqa: E402
from tests.attack_surface_agents_support import listening  # noqa: E402
from tests.attack_surface_runner import Net  # noqa: E402
from tests.attack_surface_scan_support import DAY  # noqa: E402
from tests.attack_surface_scan_support import NOW  # noqa: E402
from tests.inventory_support import flaw  # noqa: E402
from tests.inventory_support import host as inventory_of  # noqa: E402

PREVIOUS, NEW = "c1468a0d1e2f", "d1468a0e1f2a"
SOFTWARE, LINK, FLAW = "attack_surface_agent_software", "attack_surface_match_software", "attack_surface_agent_vulnerability"
NEW_TABLES = {SOFTWARE, LINK, FLAW}
MATCH = "attack_surface_agent_match"

BEHIND = f"""{LINK} l JOIN {MATCH} m ON m.id = l.match_id JOIN attack_surface_service s ON s.id = m.service_id
             JOIN attack_surface_asset a ON a.id = s.asset_id LEFT JOIN {SOFTWARE} w ON w.id = l.software_id"""
#: What is stored, without the ids and dates that no two runs share.
STORED = {
    "software": f"SELECT customer_code, agent_row_id, identity, name, version, problem, severity, epss, digest FROM {SOFTWARE}",
    "answers": f"""SELECT a.customer_code, a.value, s.port, m.agent_row_id, COALESCE(w.identity, ''), COALESCE(l.method, ''),
                   COALESCE(l.problem, ''), CAST(l.evidence AS CHAR) FROM {BEHIND}""",
    "vulnerabilities": f"""SELECT w.agent_row_id, w.identity, v.cve, v.severity, v.package_name, v.package_version, v.description
                           FROM {FLAW} v JOIN {SOFTWARE} w ON w.id = v.software_id""",
}
#: What never is, once the job has run and nobody else writes.
WRONG = {
    "ports that count without an answer": f"""SELECT COUNT(*) FROM {MATCH} m JOIN attack_surface_service s ON s.id = m.service_id
        JOIN attack_surface_asset a ON a.id = s.asset_id LEFT JOIN {LINK} l ON l.match_id = m.id
        WHERE m.state = 'matched' AND s.state = 'open' AND a.scope = 'in_scope' AND a.gone_at IS NULL AND l.id IS NULL""",
    "answers of a port that doesn't": f"SELECT COUNT(*) FROM {BEHIND} WHERE m.state <> 'matched' OR s.state <> 'open'",
    "answers with another agent's software": f"SELECT COUNT(*) FROM {BEHIND} WHERE w.agent_row_id <> m.agent_row_id",
    "software on no port": f"SELECT COUNT(*) FROM {SOFTWARE} w LEFT JOIN {LINK} l ON l.software_id = w.id WHERE l.id IS NULL",
    "software of another customer's agent": f"""SELECT COUNT(*) FROM {SOFTWARE} w LEFT JOIN agents g ON g.id = w.agent_row_id
        WHERE NOT (g.customer_code <=> w.customer_code)""",
    "software rated otherwise than its worst": f"""SELECT COUNT(*) FROM (SELECT w.severity,
        MIN(FIELD(v.severity, 'critical', 'high', 'medium', 'low', 'unrated')) worst FROM {SOFTWARE} w
        LEFT JOIN {FLAW} v ON v.software_id = w.id GROUP BY w.id, w.severity) rated
        WHERE NOT (severity <=> ELT(worst, 'critical', 'high', 'medium', 'low', 'unrated'))""",
}


def everything():
    return {name: sorted(query(sql)) for name, sql in STORED.items()}


def wrong():
    return {name: count for name, sql in WRONG.items() if (count := query(sql)[0][0])}


def left_over():
    """How much of it there is."""
    return tuple(query(f"SELECT COUNT(*) FROM {table}")[0][0] for table in (SOFTWARE, LINK, FLAW))


# -- servers, and how they change --

OLD, UPDATED = "1.22.1-9+deb12u2", "1.22.1-9+deb12u3"
RATINGS = ("Critical", "High", "Medium", "Low", "-")


def server(row_id, name, *addresses, program="nginx", version=OLD, ssh=True):
    """A Linux server as Wazuh describes it. ``program`` answers on the web ports of ``premises``, with five
    vulnerabilities until it is updated."""
    flaws = [flaw(f"CVE-2026-1{n:03}", program, version, rating, 9.8 - n) for n, rating in enumerate(RATINGS) if version == OLD]
    packages = [(program, version), ("libc6", "2.36")] + [("openssh-server", "1:9.2p1")] * ssh
    return inventory_of(
        f"{row_id:03}",
        name,
        "debian",
        addresses=addresses,
        listening=listening(443, 8080, process=program),
        packages=packages,
        vulnerabilities=[*flaws, flaw("CVE-2026-2000", "openssh-server", "1:9.2p1"), flaw("CVE-2026-3000", "libc6", "2.36")],
    )


def updates(fleet, agents, night):
    """What Wazuh says of the servers this night: some are updated, some run something else, some have lost a package, and
    every fourth night each two have swapped their addresses. And the day's EPSS scores."""
    for (n, host), row_id in agents.items():
        swapped = night % 4 == 0 and host != matching.WEBSITE
        fleet.hosts[row_id] = server(
            row_id,
            f"c{n}-{host}",
            f"198.18.{n}.{(host - 1 ^ 1) + 1 if swapped else host}",
            program="apache2" if (host + night) % 5 == 0 else "nginx",
            version=UPDATED if (host + night) % 4 == 0 else OLD,
            ssh=(host + night) % 3 != 0,
        )
    fleet.scores = {f"CVE-2026-1{n:03}": (n + night % 50 + 1) / 100 for n in range(5)}


# -- several backends --


def the_work_of(how_many):
    """Four nights of four customers with an agent on every host. Everything that is stored of their software."""
    codes, net = scans.codes_of(4), Net()
    for n in range(len(codes)):
        scans.premises(net, n)

    async def scenario(fleet):
        await scans.move_in(fleet.sky, codes)
        agents, runs = await matching.staff(fleet, codes, hosts=8), 0
        for night in range(1, 5):
            for n in range(len(codes)):
                scans.changes(net, n, night)
            updates(fleet, agents, night)
            _, times = await matching.beside(fleet.sky.night(), *[fleet.run_job] * (how_many if how_many > 1 else 0))
            await fleet.report()
            await asyncio.gather(*(fleet.run_job() for _ in range(how_many)))
            runs += sum(times) + how_many
        return everything(), wrong(), runs

    return matching.with_agents(how_many, scenario, net)


def several_backends():
    (one, _, _), said = the_work_of(1)
    before = deadlocks()
    (three, amiss, runs), complaints = the_work_of(3)
    details = f"{', '.join(f'{len(rows)} {name}' for name, rows in one.items())}; {runs} runs of the job, {deadlocks() - before} deadlocks"
    check("three backends that look for the software during the nights end with what one does", three == one and all(one.values()), details)
    check("...and it fits together", amiss == {}, str(amiss))
    check("...without a complaint", said == matching.other_than_left(complaints) == [], str((said + complaints)[:3]))


def side_by_side():
    """Each looks after the agents of another customer, as when people confirm agents at the same time."""
    codes, net = scans.codes_of(4), Net()
    for n in range(len(codes)):
        scans.premises(net, n)

    async def scenario(fleet):
        await scans.move_in(fleet.sky, codes)
        agents = await matching.staff(fleet, codes, hosts=8)
        updates(fleet, agents, 0)
        await fleet.sky.night()
        await fleet.run_job()
        found = []

        def look_after(n):
            mine, nights = {where: row_id for where, row_id in agents.items() if where[0] == n}, itertools.count(n + 1)

            async def look():
                updates(fleet, mine, next(nights))
                found.append(await fleet.find(*mine.values()))

            return look

        before = deadlocks()
        await matching.beside(asyncio.sleep(15), *(look_after(n) for n in range(len(codes))))
        met, left = deadlocks() - before, sum(run.failed for run in found)
        details = f"{len(found)} runs, {sum(run.changed for run in found)} agents changed, {left} left for a next run, {met} deadlocks"
        check("four backends that look after other agents never wait for each other", (met, left, wrong()) == (0, 0, {}), details)

    matching.with_agents(4, scenario, net)


# -- people --


def people_at_once():
    [code], net = scans.codes_of(1), Net()
    scans.premises(net, 0, hosts=60)

    async def scenario(fleet):
        await scans.move_in(fleet.sky, [code])
        agents, nights = await matching.staff(fleet, [code], hosts=60), itertools.count(1)
        for _ in range(2):  # the first is a sample
            await fleet.sky.night()
        await fleet.report()
        await fleet.run_job()
        everyone, stored = await fleet.db.rows(Agents), await fleet.sky.assets(code)
        assets = [stored[f"198.18.0.{host}"].id for host in range(1, 61)]
        statuses, empty = Counter(), []

        async def words(how_many):
            for _ in range(how_many):
                [asset] = await fleet.db.rows(AttackSurfaceAsset, AttackSurfaceAsset.id == random.choice(assets))
                named = random.choice(everyone)
                answer = await fleet.sky.world.call("PUT", f"/{code}/assets/{asset.id}/agents", matching.word(named, asset.version))
                statuses[answer.status_code] += 1
                if answer.status_code == 200:
                    [port] = [one for one in answer.json()["asset"]["services"] if one["port"] == 22]
                    theirs = [match["software"] for match in port["agents"] if match["agent"]["hostname"] == named.hostname]
                    empty.extend([asset.value] * (theirs == [[]]))

        async def job():
            updates(fleet, agents, next(nights))
            await fleet.run_job()

        before = deadlocks()
        _, times = await matching.beside(asyncio.gather(*(words(40) for _ in range(4))), *[job] * 2)
        met, fine = deadlocks() - before, set(statuses) <= {200, 409} and statuses[200] > 100
        check("160 words of four people while the job runs", fine, f"{dict(statuses)}; {sum(times)} runs of the job")
        # Every other run here gives most of the agents other ports. Whoever does brings their software, a moment later.
        brought = "ports that count without an answer" not in wrong()
        details = f"{statuses[200] - len(empty)} with the word, {len(empty)} with a run under way, {wrong()}"
        check("...each brings its agent's software", brought, details)
        await fleet.run_job()
        check("...and what is stored fits together", wrong() == {} and all(left_over()), f"{wrong()} {left_over()}")
        return met

    met, complaints = matching.with_agents(3, scenario, net)
    of_tags = sum("Exposed to the internet" in line and "OperationalError" in line for line in complaints)
    check("...and nobody waits for each other, but over an agent's tag", met <= of_tags, f"{met} deadlocks, {of_tags} of them over the tag")
    check("...without a complaint", matching.other_than_left(complaints) == [], str(Counter(complaints).most_common(3)))


def edits_meanwhile():
    codes, net = scans.codes_of(3), Net()
    for n in range(len(codes)):
        scans.premises(net, n)

    async def scenario(fleet):
        await scans.move_in(fleet.sky, codes)
        agents, nights = await matching.staff(fleet, codes, hosts=8, in_turn=True), itertools.count(1)
        updates(fleet, agents, 0)
        await fleet.sky.night()
        await fleet.run_job()
        everyone = [Found(row.id, row.agent_id, row.customer_code, row.hostname) for _, row in sorted((await fleet.agents()).items())]
        found, lost = [], []

        async def edit():
            async with fleet.db.session() as session:
                try:
                    await read_agents(everyone, session, rules=False, context=False, lock=True)
                    await asyncio.sleep(0.01)
                except DBAPIError as e:
                    lost.append(e)
                    await session.rollback()

        async def look():
            updates(fleet, agents, next(nights))
            found.append(await fleet.find())

        async def long_enough():
            """Ten seconds, and more where the job is slower: it has to have run a few times."""
            for _ in range(12):
                await asyncio.sleep(10)
                if len(found) > 5:
                    return

        before = deadlocks()
        _, times = await matching.beside(long_enough(), look, edit, edit)
        met, left = deadlocks() - before, sum(run.failed for run in found)
        done = f"{times[0]} runs, {sum(run.changed for run in found)} agents changed, {sum(times[1:])} edits"
        fine = (met, left, lost, wrong()) == (0, 0, [], {}) and all(count > 5 for count in times)
        details = f"{done}; {met} deadlocks, {left} agents left, {len(lost)} edits lost"
        check("someone who edits all customers' agents at once, and the job, wait for each other in turn", fine, details)

    matching.with_agents(3, scenario, net)


# -- what goes while the job runs --


def deleted_meanwhile():
    codes, net = scans.codes_of(6), Net()
    for n in range(len(codes)):
        scans.premises(net, n, hosts=20)

    async def scenario(fleet):
        sky = fleet.sky
        await scans.move_in(sky, codes)
        agents, nights = await matching.staff(fleet, codes, hosts=20), itertools.count(1)
        updates(fleet, agents, 0)
        await sky.night()
        await fleet.run_job()
        everyone, before = await fleet.db.rows(Agents), deadlocks()
        left, outcomes = Counter(), Counter()

        async def look_again():
            """The job always has something to write: every time it is another night for Wazuh."""
            updates(fleet, agents, next(nights))
            left["assets"] += (await fleet.match()).failed
            left["agents"] += (await fleet.find()).failed

        async def one_by_one(gone):
            for agent in gone:
                await asyncio.sleep(random.random() * 0.4)
                async with fleet.db.session() as session:
                    try:
                        await delete_agent_from_database(session, AgentRef.of(agent))
                        outcomes["deleted"] += 1
                    except Exception as e:  # noqa: BLE001 - counted
                        outcomes[type(e).__name__] += 1

        half = [agent for agent in everyone if agent.id % 2]
        _, times = await matching.beside(asyncio.gather(*(one_by_one(half[at::4]) for at in range(4))), *[look_again] * 3)
        met = deadlocks() - before
        details = f"{dict(outcomes)}; {sum(times)} runs of the job, left for a next one: {dict(left)}, {met} deadlocks"
        check(
            f"{len(half)} agents deleted while the job runs: all are, without a deadlock",
            (outcomes, met) == ({"deleted": len(half)}, 0),
            details,
        )
        await fleet.run_job()
        theirs = query(f"SELECT COUNT(*) FROM {SOFTWARE} WHERE agent_row_id % 2 = 1")[0][0]
        check(
            "...nothing of them is left, and the rest fits together",
            theirs == 0 and wrong() == {} and all(left_over()),
            f"{wrong()} {left_over()}",
        )

        left.clear(), outcomes.clear()
        before = deadlocks()

        async def leave(code):
            await asyncio.sleep(random.random() * 8)
            outcomes[await scans.gone(sky, code)] += 1

        sky.clock.now = (sky.clock.now + DAY).replace(hour=1, minute=0)
        leaving = asyncio.gather(*(leave(code) for code in codes))
        _, times = await matching.beside(leaving, *[look_again] * 3, lambda: sky.tick(5))
        met = deadlocks() - before
        details = f"{dict(outcomes)}; {sum(times[:3])} runs of the job, left for a next one: {dict(left)}, {met} deadlocks"
        check("6 customers deleted while a night is stored and the job runs: all are", (outcomes, met) == ({"deleted": 6}, 0), details)
        check("...and nothing of them is left", left_over() == (0, 0, 0), str(left_over()))

    with patch.object(customer_routes, "on_customer_deleted", AsyncMock()):
        _, complaints = matching.with_agents(3, scenario, net)
    others = matching.other_than_left(complaints)
    check("...without another complaint", others == [], str(Counter(others).most_common(3)))


def a_busy_agent():
    """One that a Talon response action holds while Velociraptor runs."""
    codes, net = scans.codes_of(3), Net()
    for n in range(len(codes)):
        scans.premises(net, n)

    async def scenario(fleet):
        await scans.move_in(fleet.sky, codes)
        agents = await matching.staff(fleet, codes, hosts=8)
        updates(fleet, agents, 0)
        await fleet.sky.night()
        await fleet.match()
        busy = (await fleet.agents())[agents[1, 3]]
        async with fleet.db.session() as talon:
            for lock in host_lock_queries(busy.hostname, "C.0123456789abcdef"):
                await talon.execute(lock)
            begun = time.perf_counter()
            found = await fleet.find()
            took = time.perf_counter() - begun
        done = {code: count for code, count in query(f"SELECT customer_code, COUNT(DISTINCT agent_row_id) FROM {SOFTWARE} GROUP BY 1")}
        left = done == {codes[0]: 9, codes[2]: 9} and found.failed == 9 and 5 <= took < 10
        check("an agent a Talon action holds leaves its part of the job for the next run, and no other", left, f"{took:.1f} s, {found}")
        found = await fleet.find()
        check("...which does it", (found.changed, found.failed, wrong()) == (9, 0, {}), str(found))

        # What another transaction is writing isn't waited for when software only gets the day's scores.
        fleet.scores = {cve: score + 0.3 for cve, score in fleet.scores.items()}
        [(rated, one)] = query(f"SELECT COUNT(*), MIN(id) FROM {SOFTWARE} WHERE epss IS NOT NULL")
        behind = f"SELECT id FROM {SOFTWARE} WHERE epss < 0.3"
        async with fleet.db.session() as another:
            await another.execute(text(f"SELECT id FROM {SOFTWARE} WHERE id = :one FOR UPDATE"), {"one": one})
            begun = time.perf_counter()
            found = await fleet.find()
            took, late = time.perf_counter() - begun, query(behind)
        fine = (found.changed, found.failed, list(late)) == (0, 0, [(one,)]) and took < 4
        check(
            "the day's scores don't wait for software that is being written",
            fine,
            f"{rated - len(late)} of {rated} in {took:.1f} s, {found}",
        )
        await fleet.find()
        check("...which gets its own from the next run", not query(behind))

    with patch.object(port_software, "CHUNK", 9):  # a customer's
        matching.with_agents(1, scenario, net)


# -- size --

CUSTOMERS, SERVERS, WEBSITES = matching.CUSTOMERS, matching.NAMED, matching.WEBSITES
#: What Wazuh lists in the web server of every tenth agent: the worst of it. None is nothing, NO_DATA of all it has.
NO_DATA = "no data"
WORST = ("critical", "high", "high", "medium", "medium", "medium", "medium", None, None, NO_DATA)
HOW_MANY = {"critical": 8, "high": 6, "medium": 4}


def what_wazuh_lists(version="1"):
    """NGINX on port 443 and OpenSSH on 22 of every agent, and what is vulnerable in NGINX."""
    nginx = Software("NGINX", "name", {"process": "nginx"}, (Package("nginx", version), Package("nginx-common", version)))
    ssh = Software("OpenSSH", "name", {"process": "sshd"}, (Package("openssh-server", "1:9.2p1"),))
    listed = {
        worst: [
            Listed(f"CVE-2026-{version}{n:03}", False, "nginx", version, severity, 9.0 - n, "A flaw in a web server " * 8, "9")
            for n, severity in enumerate([worst, *["medium"] * (many - 1)])
        ]
        for worst, many in HOW_MANY.items()
    }

    async def read(client, asked):
        found = {}
        for pair, ports in asked.items():
            worst = WORST[int(pair[0]) % 10]
            answers = {seen: Traced((nginx if seen.port[1] == 443 else ssh,)) for seen in ports}
            its = {one.identity: one for traced in answers.values() for one in traced.software}
            lists = {identity: listed.get(worst, []) if one is nginx else [] for identity, one in its.items()}
            found[pair] = Known("", answers, its, lists, any_listed=worst != NO_DATA)
        return found

    return patch.object(port_software, "read_software", read)


def ports_like(wanted, of_ssh=0):
    """How many open ports have such a web server behind them, those of its websites included. ``of_ssh``: how many of every
    ten agents have such an SSH server."""
    its = sum(1 for n in range(SERVERS) if WORST[n % 10] in wanted) + sum(1 for n in range(WEBSITES) if WORST[n % 10] in wanted)
    return (its + SERVERS * of_ssh // 10) * CUSTOMERS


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
            agents, ports = matching.a_large_estate(codes)
            gc.collect()
            gc.freeze()  # what the test itself holds: the garbage collector's passes over it don't count
            with matching.what_wazuh_says():
                await fleet.match()
            print(f"  ({agents:,} agents, {ports:,} open ports, written and matched in {time.monotonic() - begun:.0f} s)")
            await the_job(fleet, server)
            await the_lists(sky, server, codes)
            await a_word(sky, server, codes[3])
        finally:
            gc.unfreeze()
            event.remove(sky.db.engine.sync_engine, "before_cursor_execute", server.count)
            await server.engine.dispose()

    _, complaints = matching.with_agents(1, scenario)
    check("...without a complaint", complaints == [], str(complaints[:3]))


async def the_job(fleet, server):
    servers, ports = SERVERS * CUSTOMERS, (2 * SERVERS + WEBSITES) * CUSTOMERS
    fleet.scores = {f"CVE-2026-1{n:03}": (n + 1) / 100 for n in range(8)}
    with what_wazuh_lists():
        await server.measured("the first run", fleet.find, lambda run: run == (ports, ports, servers, 0), within=180)
        print(f"  ({', '.join(f'{count:,}' for count in left_over())}: software, answers, vulnerabilities)")
        fine = left_over()[:2] == (2 * servers, ports) and wrong() == {}
        check("...stores each server's software once, and all that is listed in it", fine, str(wrong()))
        await server.measured("a run that finds the same", fleet.find, lambda run: run == (ports, ports, 0, 0), within=60)
        fleet.scores = {cve: score + 0.5 for cve, score in fleet.scores.items()}
        fleet.clock.now += DAY
        await server.measured("a day later, with new EPSS scores", fleet.find, lambda run: run == (ports, ports, 0, 0), within=120)
        dated = query(f"SELECT COUNT(*) FROM {SOFTWARE} WHERE checked_at = %s AND (severity IS NULL OR epss > 0.5)", (fleet.clock.now,))
        check("...which all of it gets", dated[0][0] == 2 * servers, f"{dated[0][0]:,}")
    with what_wazuh_lists("2"):
        await server.measured("every web server is updated", fleet.find, lambda run: run == (ports, ports, servers, 0), within=180)
        others = query(f"SELECT COUNT(*) FROM {FLAW} WHERE cve LIKE 'CVE-2026-1%%'")[0][0]
        check("...and has other vulnerabilities", others == 0 and wrong() == {} and left_over()[2] > 0, f"{left_over()}")
    fleet.scores = {f"CVE-2026-1{n:03}": (n + 1) / 100 for n in range(8)}
    with what_wazuh_lists():
        await fleet.find()


async def the_lists(sky, server, codes):
    async def ok(path, who="admin"):
        answer = await sky.world.call("GET", path, who=who)
        assert answer.status_code == 200, f"{path}: {answer.status_code} {answer.text[:300]}"
        return answer.json()

    def every(path, passed, within=10):
        return server.measured(path, lambda: ok(path), passed, within)

    def vulnerable(value, expected, order=""):
        path = f"/services?vulnerable={value}{order}"
        return every(path, lambda found: found["total"] == expected and len(found["services"]) == 50)

    rated = ("critical", "high", "medium")
    counted = {**NOTHING, **{name: ports_like((name,)) // CUSTOMERS for name in rated}}
    await every("/overview", lambda found: [row["vulnerable_ports"] for row in found["customers"]].count(counted) == CUSTOMERS)
    await vulnerable("critical", ports_like(rated[:1]))
    await vulnerable("high", ports_like(rated[:2]))
    await vulnerable("any", ports_like(rated))
    await vulnerable("none", ports_like((None,), of_ssh=9))
    await vulnerable("unknown", ports_like((NO_DATA,), of_ssh=1))
    await vulnerable("any", ports_like(rated), "&sort=vulnerability&offset=5000")
    everything_open = (2 * matching.ADDRESSES + WEBSITES) * CUSTOMERS
    first = lambda found: found["services"][0]["vulnerabilities"]["critical"] == 1 and found["total"] == everything_open  # noqa: E731
    await every("/services?sort=vulnerability", first)
    await every("/services?q=CVE-2026-1007", lambda found: found["total"] == ports_like(rated[:1]))
    await every("/services?q=nginx", lambda found: found["total"] == (SERVERS + WEBSITES) * CUSTOMERS)
    told = lambda found: sorted(port["vulnerable"] for port in found["services"])  # noqa: E731
    await every("/services?q=srv-7-00040", lambda found: told(found) == ["listed", "listed", "none"])
    await every("/services?agent_id=00040&hostname=srv-7-00040", lambda found: found["total"] == 3)
    await every(
        f"/services?customer_codes={codes[7]}&vulnerable=critical",
        lambda found: found["total"] == ports_like(rated[:1]) // CUSTOMERS,
    )
    [[service_id, asset_id]] = query(
        "SELECT s.id, a.id FROM attack_surface_service s JOIN attack_surface_asset a ON a.id = s.asset_id WHERE a.value = %s AND s.port = 443",
        (matching.address(7, 40),),
    )
    its = lambda port: [len(match["software"][0]["listed"] or []) for match in port["agents"]]  # noqa: E731
    await every(f"/{codes[7]}/services/{service_id}", lambda found: its(found["service"]) == [8])
    await every(
        f"/{codes[7]}/assets/{asset_id}",
        lambda found: {port["vulnerable"] for port in found["asset"]["services"]} == {"listed", "none"},
    )


NOTHING = {"critical": 0, "high": 0, "medium": 0, "low": 0, "unrated": 0}


async def a_word(sky, server, code):
    """One of two servers that have an address is confirmed."""
    asset_id = query("SELECT id FROM attack_surface_asset WHERE value = %s", (matching.address(3, 1750),))[0][0]
    [asset] = await sky.db.rows(AttackSurfaceAsset, AttackSurfaceAsset.id == asset_id)
    [agent] = await sky.db.rows(Agents, Agents.hostname == "srv-3-01750")

    def confirmed(answer):
        found = {port["port"]: port["agents"][0]["software"] for port in answer.json()["asset"]["services"]}
        return answer.status_code == 200 and {port: [one["name"] for one in software] for port, software in found.items()} == {
            22: ["OpenSSH"],
            443: ["NGINX"],
        }

    with matching.what_wazuh_says(), what_wazuh_lists():
        await server.measured(
            "a person's word, with the software of the agent that was named",
            lambda: sky.world.call("PUT", f"/{code}/assets/{asset_id}/agents", matching.word(agent, asset.version, port=None)),
            confirmed,
            within=5,
        )
    begun, before = time.monotonic(), left_over()
    with patch.object(customer_routes, "on_customer_deleted", AsyncMock()):
        outcome = await scans.gone(sky, code)
    gone = [was - now for was, now in zip(before, left_over())]
    check("deleting a customer with all of it", outcome == "deleted" and all(gone), f"{time.monotonic() - begun:.1f} s, {gone} rows")


# -- the migration --


def agree():
    return tags.new_tables(NEW_TABLES) == NEW_TABLES and tags.model_differences(NEW_TABLES) == []


def migration():
    mysql.alembic("upgrade", PREVIOUS)
    matching.a_scanned_customer("E2E_SCANNED")
    its = {"customer_code": "E2E_SCANNED", "agent_row_id": 7}
    match = {
        "id": 1,
        **its,
        "service_id": 1,
        "state": "matched",
        "method": "address",
        "evidence": "{}",
        "matched_at": NOW,
        "confirmed_at": NOW,
    }
    fill_table(MATCH, [match])
    before, matched = tags.tables(), query(f"SELECT * FROM {MATCH}")
    begun = time.monotonic()
    apply_migrations()
    seconds, after = time.monotonic() - begun, tags.tables()
    check("a start on the release before adds the three tables", agree(), f"{seconds:.1f} s; {tags.model_differences(NEW_TABLES)}")
    untouched = {name: after.get(name) for name in before} == before and query(f"SELECT * FROM {MATCH}") == matched
    check("...and touches no other", untouched and len(after) == len(before) + 3 and left_over() == (0, 0, 0))
    apply_migrations()
    check("a second start changes nothing", tags.tables() == after)
    fill_table(SOFTWARE, [{"id": 1, **its, "identity": "0" * 64, "name": "NGINX", "digest": "0" * 64, "checked_at": NOW}])
    fill_table(LINK, [{"match_id": 1, "software_id": 1, "method": "name", "evidence": "{}"}])
    fill_table(FLAW, [{"software_id": 1, "cve": "CVE-2026-1", "severity": "high", "package_name": "nginx"}])
    mysql.alembic("downgrade", PREVIOUS)
    same = tags.tables() == before and query(f"SELECT * FROM {MATCH}") == matched
    check("the downgrade takes the three tables away, with rows in them, and nothing else", same)
    matching.stopped_half_way(PREVIOUS, NEW, 6, agree)
    query("DELETE FROM agents")
    query("DELETE FROM customers WHERE customer_code = 'E2E_SCANNED'")


# -- a database from before --


def an_old_database():
    """MySQL 5.7 made databases with latin1, which every table that comes later gets too."""
    query("DROP DATABASE copilot", who=mysql.ROOT)
    query("CREATE DATABASE copilot CHARACTER SET latin1", who=mysql.ROOT)
    apply_migrations()
    of_tables = "SELECT TABLE_NAME, COLUMN_NAME, CHARACTER_SET_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = 'copilot'"
    charsets = {(table, column): charset for table, column, charset in query(of_tables) if table in NEW_TABLES and charset}
    any_character = {column for (_, column), charset in charsets.items() if charset == "utf8mb4"}
    fine = agree() and any_character == {"name", "version", "package_name", "package_version", "fixed_in", "description"}
    check("a database that MySQL 5.7 made gets the same, with any character in what Wazuh writes", fine, str(Counter(charsets.values())))

    [code], net = scans.codes_of(1), Net()
    scans.premises(net, 0)
    odd = "Versions ≤ 1.22 of 東京 🙂 are affected"

    async def scenario(fleet):
        await scans.move_in(fleet.sky, [code])
        agents = await matching.staff(fleet, [code], hosts=8)
        updates(fleet, agents, 1)
        for row_id, cve in ((1, "CVE-2026-9000"), (2, "CVE-2026-≤")):
            its = [flaw(cve, "nginx", OLD, description=odd, fixed_in="≥ 1.24")]
            packages = [("nginx", OLD), ("東京", "≤ 2")]
            its = {"packages": packages, "vulnerabilities": its, "listening": [*listening(443, 8080), ("東京", "::", 3389)]}
            fleet.hosts[row_id] = inventory_of(f"{row_id:03}", f"c0-{row_id}", "debian", addresses=[f"198.18.0.{row_id}"], **its)
        await fleet.sky.night()
        await fleet.match()
        found = await fleet.find()
        stored = query(f"SELECT v.description, v.fixed_in FROM {FLAW} v WHERE v.cve = 'CVE-2026-9000'")
        its = query(f"SELECT name, version FROM {SOFTWARE} WHERE agent_row_id = 1 AND name <> 'NGINX'")
        fine = (stored, its) == (((odd, "≥ 1.24"),), (("東京", "≤ 2"),))
        check("...and keeps it as it is", fine, f"{stored} {its}")
        # A CVE isn't text that anyone writes: what isn't one doesn't go in.
        without = [row_id for row_id in agents.values() if not query(f"SELECT id FROM {SOFTWARE} WHERE agent_row_id = %s", (row_id,))]
        check(
            "what the database doesn't take holds up the agent that has it, and no other",
            (found.failed, without) == (1, [2]),
            str(found),
        )

    _, complaints = matching.with_agents(1, scenario, net)
    check("...which the log names", complaints == ["Software on open ports: agent 2 left for the next run: DataError"], str(complaints))


if __name__ == "__main__":
    matching.run(
        migration,
        agree,
        {
            "unit": lambda: scans.the_unit_tests("test_attack_surface_*software*.py"),
            "several": several_backends,
            "apart": side_by_side,
            "people": people_at_once,
            "edits": edits_meanwhile,
            "deleted": deleted_meanwhile,
            "busy": a_busy_agent,
            "size": size,
            "latin1": an_old_database,
        },
    )
