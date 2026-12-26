"""E2E for the list of what to fix first (#1468), on real MySQL 8.0 and 8.4: what it says while everything that it goes by
changes, and its size. NOT collected by pytest: run by hand. It needs Docker, starts its own throwaway servers on
127.0.0.1:13320 and removes them after (the helpers of ``attack_surface_software_mysql_e2e.py``).

    cd backend && PYTHONPATH=$PWD ../.venv/bin/python tests/e2e/attack_surface_fixes_mysql_e2e.py

``E2E_SERVERS=8.4`` runs one server, and the names of parts (``unit meanwhile size``) only those.
About 7 minutes for 8.4, and 45 for an emulated server (8.0 on Apple silicon), which may take five times as long for
everything that is timed.

What it proves, with the real routes, job and SQL. The scan host, the internet, Wazuh and MinIO are the unit tests' fakes,
so no request leaves the machine:
- the unit tests of the list hold on MySQL;
- people who read it while three backends store nights of scans, look for the software and lose agents and customers always
  get an answer, and one that fits together;
- with 25,000 agents, 45,000 open ports, 40,000 exposures and a CISA list as long as the real one it has as many rows as plain
  SQL counts, each in the priority that plain SQL gives it, as many for a triage status, and its pages have every row once, in
  order;
- how long it takes then, the statements it needs, and how long it keeps the backend's event loop busy;
- it takes no longer, and the services' list neither, while MySQL's statistics call some of those tables empty, as they can for
  a while once a job has filled them.
"""

import asyncio
import gc
import itertools
import random
import time
from collections import Counter
from unittest.mock import AsyncMock
from unittest.mock import patch

from tests.e2e import attack_surface_software_mysql_e2e as listed

matching, scans, tags = listed.matching, listed.scans, listed.tags
check, query, deadlocks, ROOT = listed.check, listed.query, listed.deadlocks, tags.mysql.ROOT

from sqlalchemy import event  # noqa: E402

from app.agents.asset_context.services import criticality_rules  # noqa: E402
from app.agents.services.deletion import AgentRef  # noqa: E402
from app.agents.services.deletion import delete_agent_from_database  # noqa: E402
from app.attack_surface.schema.inventory import MAX_PAGE  # noqa: E402
from app.customers.routes import customers as customer_routes  # noqa: E402
from app.db.db_setup import apply_migrations  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402
from app.db.universal_models import CriticalityRule  # noqa: E402
from app.db.universal_models import Customers  # noqa: E402
from tests.attack_surface_runner import Net  # noqa: E402

PRIORITIES = ("P1", "P2", "P3", "P4", "P5")


# -- while everything changes --


def amiss(answer):
    """What doesn't fit together in an answer."""
    rows, found = answer["fixes"], []
    if len(rows) != min(MAX_PAGE, answer["total"]) or sum(answer["priorities"].values()) != answer["total"]:
        found.append("the count")
    if [row["priority"] for row in rows] != sorted(row["priority"] for row in rows):
        found.append("the order")
    for row in rows:
        if not 1 <= len(row["places"]) <= row["places_total"] or len(row["agents"]) > row["agents_total"]:
            found.append("a row's ports or agents")
        if row["kind"] == "exposure":
            fine = row["title"] and all(place["evidence"] and place["severity"] for place in row["places"])
        else:
            its = row["software"]
            fine = len(row["agents"]) == 1 and its["names"] and its["listed"] and its["listed_by"] == row["basis"]
            fine = fine and next(rating for rating, count in its["vulnerabilities"].items() if count) == row["severity"]
            fine = fine and (its["kev"] > 0) == (row["basis"] == "kev") == all(one["kev"] for one in its["listed"])
        if not fine:
            found.append(row["kind"])
    return found


def read_meanwhile():
    codes, net = scans.codes_of(6), Net()
    for n in range(len(codes)):
        scans.premises(net, n, hosts=20)

    async def scenario(fleet):
        sky = fleet.sky
        await scans.move_in(sky, codes)
        agents, nights = await matching.staff(fleet, codes, hosts=20), itertools.count(1)
        listed.updates(fleet, agents, 0)
        await sky.night()
        await fleet.run_job()
        statuses, wrong, kinds, bases = Counter(), Counter(), Counter(), Counter()

        async def read():
            answer = await sky.world.call("GET", f"/fixes?limit={MAX_PAGE}")
            statuses[answer.status_code] += 1
            if answer.status_code == 200:
                wrong.update(amiss(answer.json()))
                kinds.update(row["kind"] for row in answer.json()["fixes"])
                bases.update(row["basis"] for row in answer.json()["fixes"])

        async def job():
            night = next(nights)
            listed.updates(fleet, agents, night)
            fleet.exploited = {f"CVE-2026-1{night % 5:03}": False}
            await fleet.run_job()

        async def delete(gone):
            for agent in gone:
                await asyncio.sleep(random.random() * 0.4)
                async with fleet.db.session() as session:
                    await delete_agent_from_database(session, AgentRef.of(agent))

        async def leave(code):
            await asyncio.sleep(random.random() * 8)
            assert await scans.gone(sky, code) == "deleted"

        before, gone = deadlocks(), [agent for agent in await fleet.db.rows(Agents) if agent.id % 3 == 0]
        for n in range(len(codes)):
            scans.changes(net, n, 3)
        writing = asyncio.gather(sky.night(), *(delete(gone[at::4]) for at in range(4)))
        _, times = await matching.beside(writing, read, read, read, job)
        sky.clock.now = (sky.clock.now + matching.DAY).replace(hour=1, minute=0)
        leaving = asyncio.gather(*(leave(code) for code in codes[1:]))
        _, more = await matching.beside(leaving, read, read, read, job, lambda: sky.tick(5))
        met, reads = deadlocks() - before, sum(times[:3]) + sum(more[:3])
        details = f"{len(gone)} agents and 5 customers deleted, {times[3] + more[3]} runs of the job; {dict(kinds)}, {met} deadlocks"
        fine = statuses == {200: reads} and reads > 30 and set(kinds) == {"exposure", "software"} and bases["kev"] > 10
        check(f"{reads} reads while all of it changes get an answer", fine, f"{dict(statuses)}; {details}; {dict(bases)}")
        check("...that fits together", not wrong, str(dict(wrong)))

    with patch.object(customer_routes, "on_customer_deleted", AsyncMock()):
        _, complaints = matching.with_agents(3, scenario, net)
    others = matching.other_than_left(complaints)
    check("...without a complaint", others == [], str(Counter(others).most_common(3)))


# -- size --

#: The best score among the 8, 6 or 4 vulnerabilities that ``listed.what_wazuh_lists`` puts into a tenth, two tenths or four
#: tenths of the web servers: 30 %, 4 % and 0.4 %.
SCORES = {f"CVE-2026-1{n:03}": score for n, score in enumerate((0.001, 0.002, 0.003, 0.004, 0.02, 0.04, 0.3))}
#: CISA's list, as long as it is, and the one on it that ``AFTERWARDS`` puts into some of the software.
EXPLOITED = "CVE-2026-8888"
CISA = {**{f"CVE-2024-{n}": False for n in range(10_000, 11_866)}, EXPLOITED: True}

#: On every web port. On a tenth of the others, twice: half of the databases need no password. And one certificate for each ten
#: names of a customer.
EXPOSURES = {
    "weak_tls": ("medium", "s.port = 443"),
    "exposed_rdp": ("high", "s.port = 22 AND s.id % 10 = 1"),
    "exposed_database": ("high", "s.port = 22 AND s.id % 10 = 3"),
    "database_without_password": ("critical", "s.port = 22 AND s.id % 20 = 3"),
    "certificate_expired": ("critical", "s.tls_cert_sha256 IS NOT NULL"),
}
CERTIFICATES = """UPDATE attack_surface_service s JOIN attack_surface_asset a ON a.id = s.asset_id
    SET s.tls_cert_sha256 = SHA2(CONCAT(a.customer_code, a.id DIV 10), 256) WHERE a.kind = 'dns_domain'"""

#: People gave two of every five agents a level, Not set included. And one server of fifty one through its addresses, half of
#: which they are looking into.
BY_HAND = "UPDATE agents SET criticality = ELT(1 + id % 5, 'Low', 'High'), os = 'Microsoft Windows Server 2022 Standard'"
OF_ADDRESSES = """UPDATE attack_surface_asset SET criticality = 'Critical',
    triage_status = IF(id % 100 = 1, 'investigating', 'accepted_risk') WHERE id % 50 = 1"""

#: Once the job has run: on two servers of ten, all of it is a part of Windows, and what answers on port 22 is vulnerable too.
#: Attackers are known to exploit that on a third of them, and one vulnerability of half of the web servers with a score of 4 % or
#: more. And nobody scans some of the addresses any more.
PARTS = "f.agent_row_id % 10 IN (1, 4)"
AFTERWARDS = (
    f"UPDATE {listed.SOFTWARE} f SET f.packages = NULL WHERE {PARTS}",
    f"""INSERT INTO {listed.FLAW} (software_id, cve, severity, package_name)
        SELECT f.id, IF(f.id % 3, 'CVE-2026-9999', '{EXPLOITED}'), 'critical', 'Windows' FROM {listed.SOFTWARE} f
        WHERE {PARTS} AND f.name = 'OpenSSH'""",
    f"UPDATE {listed.FLAW} SET cve = '{EXPLOITED}' WHERE cve = 'CVE-2026-1005' AND software_id % 4 < 2",
    f"UPDATE {listed.SOFTWARE} f SET f.severity = 'critical', f.epss = 0.0005 WHERE {PARTS} AND f.name = 'OpenSSH'",
    "UPDATE attack_surface_asset SET last_checked_at = last_checked_at - INTERVAL 22 DAY WHERE id % 50 = 7",
    "UPDATE attack_surface_service SET last_seen_at = last_seen_at - INTERVAL 91 DAY WHERE id % 50 = 9",
)
LATELY = f"(a.last_checked_at >= '{matching.NOW}' - INTERVAL 21 DAY AND s.last_seen_at >= '{matching.NOW}' - INTERVAL 90 DAY)"

#: The rule in plain SQL: how much each agent's level counts, and what it moves a start by.
COUNTS = """SELECT g.id, IF(g.criticality IS NULL OR r.agent_row_id IS NOT NULL, 1, FIELD(g.criticality, 'Low', '', 'Medium', 'High', 'Critical') - 1) w
    FROM agents g LEFT JOIN agent_rule_level r ON r.agent_row_id = g.id"""
MOVED = "GREATEST(1, LEAST(5, {start} + (w = 0) - (w = 4)))"
OF_LEVEL = "MAX(IF(a.criticality = 'Critical', 4, NULL))"
LOOKED_INTO = "MAX(a.triage_status = 'investigating') looked_into"

#: What is behind open ports, and where: a row for each of the software and each of its ports, or for all of Windows.
KNOWN = f"EXISTS (SELECT 1 FROM {listed.FLAW} v WHERE v.software_id = f.id AND v.cve = '{EXPLOITED}')"
SOFTWARE = f"""SELECT {MOVED.format(start="start")} number, COUNT(*), SUM(looked_into) FROM (
    SELECT GREATEST(MAX(c.w), COALESCE({OF_LEVEL}, 0)) w, MIN(LEAST(
        CASE f.severity WHEN 'critical' THEN 2 WHEN 'high' THEN 3 WHEN 'medium' THEN 4 ELSE 5 END,
        CASE WHEN {KNOWN} OR f.epss >= 0.1 THEN 1 WHEN f.epss >= 0.01 THEN 2 ELSE 5 END)) start, {LOOKED_INTO}
    FROM {listed.SOFTWARE} f JOIN {listed.LINK} l ON l.software_id = f.id JOIN {listed.MATCH} m ON m.id = l.match_id
    JOIN attack_surface_service s ON s.id = m.service_id JOIN attack_surface_asset a ON a.id = s.asset_id JOIN ({COUNTS}) c ON c.id = f.agent_row_id
    WHERE f.severity IS NOT NULL AND {LATELY} GROUP BY f.agent_row_id, IF(f.packages IS NULL, 0, f.id)) rows_ GROUP BY number"""
#: A certificate, or the server: the agent that counts there, or the address.
WHAT = (
    """IF(f.rule = 'certificate_expired', s.tls_cert_sha256, COALESCE(CONCAT('agent ', m.agent_row_id), a.network ->> '$.a[0]', a.value))"""
)
#: A database that needs no password is only listed as that.
SAID_BETTER = """f.rule = 'exposed_database' AND EXISTS (SELECT 1 FROM attack_surface_finding b
    WHERE b.service_id = f.service_id AND b.rule = 'database_without_password')"""
OF_EXPOSURES = f"""SELECT {MOVED.format(start="start")} number, COUNT(*), SUM(looked_into) FROM (
    SELECT GREATEST(MAX(COALESCE(c.w, 1)), COALESCE({OF_LEVEL}, 0)) w, MIN(FIELD(f.severity, 'critical', 'high', 'medium')) start,
        {LOOKED_INTO}
    FROM attack_surface_finding f JOIN attack_surface_service s ON s.id = f.service_id JOIN attack_surface_asset a ON a.id = f.asset_id
    LEFT JOIN {listed.MATCH} m ON m.service_id = s.id AND m.state = 'matched' LEFT JOIN ({COUNTS}) c ON c.id = m.agent_row_id
    WHERE {LATELY} AND NOT ({SAID_BETTER}) GROUP BY f.customer_code, f.rule, {WHAT}) rows_ GROUP BY number"""
PORTS = f"SELECT SUM({LATELY}), SUM(NOT {LATELY}) FROM attack_surface_service s JOIN attack_surface_asset a ON a.id = s.asset_id"


def size():
    codes = scans.codes_of(matching.CUSTOMERS, "E2E_SIZE")

    async def scenario(fleet):
        sky, server = fleet.sky, tags.Server()
        try:
            await an_estate(fleet, codes)
            gc.collect()
            gc.freeze()  # what the test itself holds: the garbage collector's passes over it don't count
            event.listen(sky.db.engine.sync_engine, "before_cursor_execute", server.count)
            await the_list(sky, server, codes)
            await while_the_statistics_lag(sky)
        finally:
            gc.unfreeze()
            await server.engine.dispose()

    _, complaints = matching.with_agents(1, scenario)
    check("...without a complaint", complaints == [], str(complaints[:3]))


async def an_estate(fleet, codes):
    begun = time.monotonic()
    await fleet.db.add(*(Customers(customer_code=code, customer_name=code) for code in codes))
    for code in codes:
        await fleet.sky.customer(code=code)
    agents, ports = matching.a_large_estate(codes)
    for sql in (CERTIFICATES, BY_HAND, OF_ADDRESSES):
        query(sql)
    for rule, (severity, where) in EXPOSURES.items():
        query(
            f"""INSERT INTO attack_surface_finding (customer_code, asset_id, service_id, rule, dedupe_key, severity, evidence,
                first_seen_at, opened_at, last_seen_at) SELECT s.customer_code, s.asset_id, s.id, '{rule}', CONCAT('{rule}:', s.id),
                '{severity}', JSON_OBJECT('port', s.port), s.first_seen_at, s.first_seen_at, s.last_seen_at
                FROM attack_surface_service s WHERE {where}""",
        )
    # The one that comes with CoPilot, switched on: the harness has emptied the table.
    tagged = [{"key": key, "value": ""} for key in ("public-ip", "internet-exposed")]
    rule = {"level": "Critical", "servers_only": True, "enabled": True}
    await fleet.db.add(CriticalityRule(name="Internet-facing servers", tags=tagged, **rule))
    fleet.scores, fleet.exploited = SCORES, CISA
    with matching.what_wazuh_says(), listed.what_wazuh_lists():
        await fleet.run_job()
    async with fleet.db.session() as session:
        ruled = await criticality_rules.apply_rules(session)
    for sql in AFTERWARDS:
        query(sql)
    found = query("SELECT COUNT(*) FROM attack_surface_finding")[0][0]
    print(f"  ({agents:,} agents, {ports:,} open ports, {found:,} exposures, in {time.monotonic() - begun:.0f} s; {ruled})")


async def the_list(sky, server, codes):
    async def ok(path):
        answer = await sky.world.call("GET", path)
        assert answer.status_code == 200, f"{path}: {answer.status_code} {answer.text[:300]}"
        return answer.json()

    def every(path, passed, within=10):
        return server.measured(path, lambda: ok(path), passed, within)

    def named(row):
        return [agent["agent"]["hostname"] for agent in row["agents"]]

    counted = {kind: query(sql) for kind, sql in (("software", SOFTWARE), ("exposure", OF_EXPOSURES))}
    of_software, of_exposures = (Counter({PRIORITIES[number - 1]: count for number, count, _ in its}) for its in counted.values())
    looked_into = {kind: int(sum(count for _, _, count in its)) for kind, its in counted.items()}
    [(lately, no_more)] = query(PORTS)
    both = of_software + of_exposures
    print(f"  (software {dict(sorted(of_software.items()))}, exposures {dict(sorted(of_exposures.items()))}, looked into {looked_into})")
    check("there is something of everything", min(*looked_into.values(), no_more) > 10 and set(both) == set(PRIORITIES[:5]))

    def has(expected, shown=50):
        return lambda found: Counter(found["priorities"]) == expected and len(found["fixes"]) == shown

    ports = {"open_ports": lately, "unscanned_ports": no_more}
    every_port = lambda found: {name: found[name] for name in ports} == ports  # noqa: E731
    await every("/fixes", lambda found: has(both)(found) and found["total"] == sum(both.values()) and every_port(found))
    await every(f"/fixes?limit={MAX_PAGE}", has(both, MAX_PAGE))
    await every(f"/fixes?offset={sum(both.values()) - 50}", has(both))
    await every("/fixes?kind=software", has(of_software))
    await every("/fixes?kind=exposure", has(of_exposures))
    await every("/fixes?priority=P3", lambda found: has(both)(found) and found["total"] == both["P3"])
    for kind, count in looked_into.items():
        await every(f"/fixes?triage=investigating&kind={kind}", lambda found, count=count: found["total"] == count)
    its = lambda found: 1 < found["total"] < 6 and all("srv-7-00042" in named(row) for row in found["fixes"])  # noqa: E731
    await every("/fixes?q=srv-7-00042", its)
    await every("/fixes?q=CVE-2026-1007", lambda found: found["total"] == listed.SERVERS * matching.CUSTOMERS // 10)
    await every("/fixes?q=nginx", lambda found: found["total"] == sum(of_software.values()))
    await every(f"/fixes?customer_codes={codes[7]}", lambda found: {row["customer_code"] for row in found["fixes"]} == {codes[7]})
    everyone = await asyncio.gather(*(ok(f"/fixes?customer_codes={code}&limit=1") for code in codes))
    check("...the customers' lists add up", sum((Counter(one["priorities"]) for one in everyone), Counter()) == both)

    rows, offset = [], 0
    while offset < everyone[7]["total"]:
        rows += (await ok(f"/fixes?customer_codes={codes[7]}&limit={MAX_PAGE}&offset={offset}"))["fixes"]
        offset += MAX_PAGE
    once = len({(row["kind"], row["id"]) for row in rows}) == len(rows) == everyone[7]["total"]
    check("a customer's pages have every row once", once, f"{len(rows):,} rows")
    bases = {None: 0, "kev": 1, "epss": 2, "severity": 3}
    order = [(row["priority"], row["start"], bases[row["software"] and row["basis"]]) for row in rows]
    check("...in order", order == sorted(order), str(dict(Counter(row["basis"] for row in rows if row["software"]))))
    known, others = ([row for row in rows if row["software"] and (row["basis"] == "kev") == its] for its in (True, False))
    fine = {row["start"] for row in known} == {"P1"} and not any(row["software"]["kev"] for row in others)
    fine = fine and all([one["cve"] for one in row["software"]["listed"]] == [EXPLOITED] for row in known)
    check("...what attackers are known to exploit at P1, and only that", fine and min(len(known), len(others)) > 50, f"{len(known)} rows")
    without = [place["service_id"] for row in rows if row["rule"] == "database_without_password" for place in row["places"]]
    listed_too = {place["service_id"] for row in rows if row["rule"] == "exposed_database" for place in row["places"]}
    check("...and a database that needs no password only as that", len(without) > 10 and listed_too.isdisjoint(without) and listed_too)
    # The rule made 3 of 5 agents Critical for facing the internet, which raises none of them.
    facing = Counter(row["change"] for row in rows if row["facing"])
    critical = query("SELECT COUNT(*) FROM agents WHERE criticality = 'Critical'")[0][0]
    fine = critical > 0 and facing.total() > 100 and not facing["raised"]
    check("...and none is raised for facing the internet", fine, f"{critical:,} agents are Critical for it; {dict(facing)}")


#: The large tables behind the lists.
LARGE = [
    "agents",
    *(f"attack_surface_{name}" for name in ("asset", "service", "finding")),
    listed.MATCH,
    listed.LINK,
    listed.SOFTWARE,
    listed.FLAW,
]


def take_for_empty(tables):
    for table in LARGE:
        query(f"ANALYZE TABLE copilot.{table}", who=ROOT)
    for table in tables:
        its = f"WHERE database_name = 'copilot' AND table_name = '{table}'"
        query(f"UPDATE mysql.innodb_table_stats SET n_rows = 0, clustered_index_size = 1, sum_of_other_index_sizes = 1 {its}", who=ROOT)
        query(f"UPDATE mysql.innodb_index_stats SET stat_value = stat_name NOT LIKE 'n_diff%' {its}", who=ROOT)
        query(f"FLUSH TABLE copilot.{table}", who=ROOT)


async def while_the_statistics_lag(sky):
    """Where MySQL chose how to join, a list took minutes then (``common.joined_as_written``)."""
    most, pick = 20 * tags.Server.patience, random.Random(1)
    lagging = [*([table] for table in LARGE), LARGE, *(pick.sample(LARGE, pick.randint(2, 6)) for _ in range(6))]
    query(f"SET GLOBAL max_execution_time = {most * 1000}", who=ROOT)
    await sky.db.engine.dispose()  # a connection has the limit from when it was opened
    times, failed = [], []
    for tables in lagging:
        take_for_empty(tables)
        for path in ("/fixes?q=srv-7-00042", "/services?q=srv-7-00042", "/services?vulnerable=none", "/overview"):
            begun = time.monotonic()
            try:
                fine = (await sky.world.call("GET", path)).status_code == 200
            except Exception:  # stopped by the limit
                fine = False
            times.append(time.monotonic() - begun)
            if not fine or times[-1] > most:
                failed.append((path, *(table.removeprefix("attack_surface_") for table in tables)))
    take_for_empty([])
    query("SET GLOBAL max_execution_time = 0", who=ROOT)
    details = f"at most {max(times):.1f} s; {len(failed)} failed: {failed[:3]}"
    check(f"{len(times)} reads while MySQL takes some of the tables for empty", not failed, details)


if __name__ == "__main__":
    matching.run(
        apply_migrations,
        None,
        {"unit": lambda: scans.the_unit_tests("test_attack_surface_fix*.py"), "meanwhile": read_meanwhile, "size": size},
    )
