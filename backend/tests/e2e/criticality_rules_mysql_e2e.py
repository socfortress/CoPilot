"""E2E for the criticality rules (#1434) on real MySQL 8.0 and 8.4: migration c1434b0d2e3f, the job, and
changing a rule. NOT collected by pytest: run by hand. It needs Docker, starts its own throwaway servers on
127.0.0.1:13320 and removes them after (the helpers of ``agent_id_keys_mysql_e2e.py`` and
``automatic_tags_mysql_e2e.py``).

    cd backend && PYTHONPATH=$PWD ../.venv/bin/python tests/e2e/criticality_rules_mysql_e2e.py

About 10 minutes (``mysql:8.0.46-debian`` has no arm64 build, so on Apple silicon it runs emulated).
``E2E_SERVERS=8.4`` runs one server.

What it proves, with CoPilot's own code:
- a start (``apply_migrations``) on v0.2.05's database adds the two tables, touches no other and leaves every
  level as it was; the four rules are there, switched off, and one that was deleted doesn't come back; the
  models and the database agree; the downgrade takes both tables away and keeps the levels, and a new
  database gets them;
- 25,000 agents of 10 customers and 50,000 open alerts: how long the list, a review, a change and a run of
  the job take, the statements they need, and how long they keep the backend's event loop busy;
- two runs at once give every agent its level once;
- people setting levels during a run keep them, and people changing tags while an admin switches the rule
  on and off leave every agent as the rules say;
- an agent another transaction holds (as a Talon response action does) makes a change a 409 that saves
  nothing, delays the job's chunk by 5 seconds and leaves it for the next run; no pooled connection keeps
  the short wait;
- two admins adding a rule at the same time, the same name in another spelling included: never a 500;
- a deleted agent takes its row along, and a rule can't be deleted from under its agents.
"""

import asyncio
import random
import sys
import time
from types import SimpleNamespace

from tests.e2e import agent_id_keys_mysql_e2e as mysql
from tests.e2e import automatic_tags_mysql_e2e as tags

check, query, fill_table = mysql.check, mysql.query, mysql.bulk
ADMIN, AGENTS, CUSTOMERS, NOW, PER_CUSTOMER = tags.ADMIN, tags.AGENTS, tags.CUSTOMERS, tags.NOW, tags.PER_CUSTOMER

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.agents.asset_context.schema.asset_context import AssetTagBody  # noqa: E402
from app.agents.asset_context.schema.criticality_rules import RuleBody  # noqa: E402
from app.agents.asset_context.services import asset_context  # noqa: E402
from app.agents.asset_context.services import criticality_rules as svc  # noqa: E402
from app.agents.asset_context.services.criticality import set_criticality  # noqa: E402
from app.connectors.talon.services.talon_action_execution import (  # noqa: E402
    host_lock_queries,
)
from app.db.db_session import async_engine  # noqa: E402
from app.db.db_setup import apply_migrations  # noqa: E402
from app.db.universal_models import Agents  # noqa: E402

RELEASED, PREVIOUS = "539e6a04250b", "b1434a0c1d2e"
NEW_TABLES = {"criticality_rule", "agent_rule_level"}
ALERTS = 2 * AGENTS
PERSON = SimpleNamespace(id=2, username="e2e-analyst", role_id=1)


def levels():
    """How many agents have each level."""
    return dict(query("SELECT COALESCE(criticality, 'Not set'), COUNT(*) FROM agents GROUP BY 1"))


def by_rule():
    """How many agents each rule sets. Every row has to carry its agent's level, and critical_asset has to agree."""
    wrong = query(
        "SELECT (SELECT COUNT(*) FROM agent_rule_level r JOIN agents a ON a.id = r.agent_row_id WHERE NOT r.level <=> a.criticality) "
        "+ (SELECT COUNT(*) FROM agents WHERE critical_asset != (criticality <=> 'Critical'))",
    )[0][0]
    assert wrong == 0, f"{wrong} agent(s) whose stored level, rule's level and flag disagree"
    return dict(query("SELECT c.name, COUNT(*) FROM agent_rule_level r JOIN criticality_rule c ON c.id = r.rule_id GROUP BY 1"))


def rule_ids():
    return dict(query("SELECT name, id FROM criticality_rule"))


def start_over(enabled=()):
    """Every agent back to Not set, and only these rules on."""
    query("DELETE FROM agent_rule_level")
    query("UPDATE agents SET criticality = NULL, critical_asset = 0")
    query("UPDATE criticality_rule SET enabled = 0, version = version + 1")
    for name in enabled:
        query("UPDATE criticality_rule SET enabled = 1 WHERE name = %s", (name,))


def body(name, level, *keys, enabled=True, **more):
    return RuleBody.model_validate({"name": name, "level": level, "tags": [{"key": key} for key in keys], "enabled": enabled, **more})


async def stored(server, name, **changes):
    """A stored rule as the body of a save that changes these fields."""
    async with server.sessions() as session:
        rule = next(rule for rule in await svc.list_rules(session) if rule.name == name)
    return RuleBody.model_validate(
        {**{field: getattr(rule, field) for field in RuleBody.model_fields}, "tags": [tag.model_dump() for tag in rule.tags], **changes},
    )


async def review(server, rule_id, rule):
    version = query("SELECT version FROM criticality_rule WHERE id = %s", (rule_id,))[0][0] if rule_id else None
    async with server.sessions() as session:
        return await svc.preview(rule_id, version, rule, session)


async def change(server, rule_id, rule, token):
    async with server.sessions() as session:
        return await svc.change(rule_id, rule, token, ADMIN, session)


async def switch(server, name, enabled):
    """Switch a rule on or off as an admin does. Answers how many agents changed level."""
    rule_id, rule = rule_ids()[name], await stored(server, name, enabled=enabled)
    return (await change(server, rule_id, rule, (await review(server, rule_id, rule)).review))[1]


async def run(server):
    async with server.sessions() as session:
        return await svc.apply_rules(session)


# -- the data --


def automatic_tags_of(n):
    """Every third agent is a web server, every fourth a database server, every 50th a domain controller."""
    return (
        [("web-server", "IIS", True)] * (n % 3 == 0)
        + [("database", "SQL Server", n % 8 == 0)] * (n % 4 == 0)
        + [("domain-controller", "", True)] * (n % 50 == 0)
    )


#: What the rules give the agents of one customer, by rule, with all four switched on.
PER_RULE = {"Domain controllers": 0, "Database servers": 0, "Web and application servers": 0}
for _n in range(PER_CUSTOMER):
    _held = {key: listens for key, _value, listens in automatic_tags_of(_n)}
    if "domain-controller" in _held:
        PER_RULE["Domain controllers"] += 1
    elif _held.get("database"):
        PER_RULE["Database servers"] += 1
    elif "web-server" in _held:
        PER_RULE["Web and application servers"] += 1
EXPECTED = {name: count * len(CUSTOMERS) for name, count in PER_RULE.items()}


def seed_tags_and_alerts():
    query("UPDATE agents SET os = 'Microsoft Windows Server 2022 Datacenter 10.0.20348'")
    ids = query("SELECT id, agent_id, customer_code FROM agents ORDER BY id")
    fill_table(
        "agent_automatic_tag",
        [
            {
                "agent_row_id": row_id,
                "customer_code": code,
                "tag_key": key,
                "tag_value": value,
                "listens_on_network": listens,
                "evidence": "{}",
                "found_at": NOW,
            }
            for row_id, agent_id, code in ids
            for key, value, listens in automatic_tags_of(int(agent_id))
        ],
    )
    fill_table("incident_management_alertcontext", [{"id": 1, "source": "wazuh"}])
    alerts = [
        {"id": n + 1, "status": "OPEN", "severity": ("High", "Medium", None)[n % 3], "customer_code": ids[n % AGENTS][2], "source": "wazuh"}
        for n in range(ALERTS)
    ]
    fill_table("incident_management_alert", alerts)
    assets = [
        {
            "alert_linked": n + 1,
            "alert_context_id": 1,
            "customer_code": ids[n % AGENTS][2],
            "agent_row_id": ids[n % AGENTS][0],
            "agent_match": "hostname",
        }
        for n in range(ALERTS)
    ]
    fill_table("incident_management_asset", assets)


# -- the scenarios --


async def size(server):
    print(f"  ({AGENTS:,} agents, {query('SELECT COUNT(*) FROM agent_automatic_tag')[0][0]:,} automatic tags, {ALERTS:,} open alerts)")

    async def listed():
        async with server.sessions() as session:
            return {rule.name: rule.matching for rule in await svc.list_rules(session)}

    matching = {"Database servers": sum(n % 8 == 0 for n in range(PER_CUSTOMER)) * 10, "Internet-facing servers": 0}
    matching |= {
        "Domain controllers": EXPECTED["Domain controllers"],
        "Web and application servers": sum(n % 3 == 0 for n in range(PER_CUSTOMER)) * 10,
    }
    await server.measured("the list", listed, lambda found: found == matching, within=10)
    for name in ("Web and application servers", "Database servers", "Domain controllers"):
        rule_id, rule = rule_ids()[name], await stored(server, name, enabled=True)
        seen = await server.measured(
            f"switching on {name}: the review",
            lambda: review(server, rule_id, rule),
            lambda found: found.changing > 0,
            within=15,
        )
        print(f"        {seen.changing:,} agents change, {seen.alerts_up:,} alerts up, {seen.alerts_down:,} down")
        await server.measured(
            "...the change",
            lambda: change(server, rule_id, rule, seen.review),
            lambda saved: saved == (rule_id, seen.changing),
            within=60,
        )
    check("every agent has the level of its highest rule", by_rule() == EXPECTED, str(by_rule()))
    audited = query("SELECT COUNT(*) FROM audit_log WHERE action = 'agent.criticality_change'")[0][0]
    check("...and an audit row per level that changed", audited >= sum(EXPECTED.values()), f"{audited:,}")
    await server.measured("a run with nothing to do", lambda: run(server), lambda done: done == (0, 0), within=15)
    start_over(EXPECTED)
    await server.measured("a run that gives every level", lambda: run(server), lambda done: done == (sum(EXPECTED.values()), 0), within=90)
    check("...the same as the changes did", by_rule() == EXPECTED, str(by_rule()))


async def two_at_once(server):
    start_over(EXPECTED)
    both = await asyncio.gather(run(server), run(server))
    left = await run(server)
    check(
        "two runs at once give every agent its level once",
        by_rule() == EXPECTED,
        f"{[tuple(done) for done in both]}, then {tuple(left)}",
    )
    check("...between them, nothing twice", sum(done.changed for done in (*both, left)) == sum(EXPECTED.values()))


async def people_meanwhile(server):
    """People set levels by hand while the job gives every agent its level."""
    start_over(EXPECTED)
    chosen = [row[0] for row in query("SELECT id FROM agents WHERE MOD(id, 100) = 0 ORDER BY id DESC")]
    done, kept = asyncio.Event(), []

    async def person(row_ids):
        for row_id in row_ids:
            async with server.sessions() as session:
                agent = (await session.execute(select(Agents).where(Agents.id == row_id))).scalar_one()
                await set_criticality(agent, "Low", PERSON, session)
            kept.append(row_id)
            if done.is_set():
                return

    people = [asyncio.create_task(person(chosen[at::3])) for at in range(3)]
    ran = await run(server)
    done.set()
    await asyncio.gather(*people)
    again = await run(server)
    low = {
        row[0]
        for row in query(
            "SELECT id FROM agents a WHERE criticality = 'Low' AND NOT EXISTS (SELECT 1 FROM agent_rule_level r WHERE r.agent_row_id = a.id)",
        )
    }
    check("people setting levels during a run keep them", low == set(kept), f"{len(kept)} levels; {tuple(ran)}, then {tuple(again)}")
    by_rule()


async def tags_meanwhile(server):
    """People add and remove a tag while an admin switches the rule that goes by it on and off."""
    start_over()
    token = (await review(server, None, body("Crown jewels", "Critical", "crown-jewel"))).review
    await change(server, None, body("Crown jewels", "Critical", "crown-jewel"), token)
    done, taps = asyncio.Event(), 0

    async def person(numbers):
        nonlocal taps
        while not done.is_set():
            for n in numbers:
                async with server.sessions() as session:
                    agent_id = f"{n:05}"
                    agent = await asset_context.visible_agent(agent_id, PERSON, session)
                    held = [tag for tag in await asset_context.current_tags(agent, session) if tag.tag_key == "crown-jewel"]
                    if held:
                        await asset_context.remove_tag(agent_id, held[0].id, PERSON, session)
                    else:
                        await asset_context.add_tag(agent_id, AssetTagBody(key="crown-jewel"), PERSON, session)
                taps += 1
                await asyncio.sleep(random.random())

    people = [asyncio.create_task(person(range(at, at + 5))) for at in (0, 100, 200)]
    refused = switched = 0
    for turn in range(100):
        try:
            await switch(server, "Crown jewels", bool(turn % 2))
            switched += 1
        except HTTPException as e:
            assert e.status_code == 409, e.detail
            refused += 1
    done.set()
    await asyncio.gather(*people)
    on = query("SELECT enabled FROM criticality_rule WHERE name = 'Crown jewels'")[0][0]
    tagged = {row[0] for row in query("SELECT agent_row_id FROM agent_asset_tag WHERE tag_key = 'crown-jewel'")}
    given = {row[0] for row in query("SELECT id FROM agents WHERE criticality = 'Critical'")}
    by_rule()
    details = f"{taps} tag changes, {switched} switches, {refused} refused because something had changed"
    check(
        "tags changed while a rule is switched on and off: every agent is as the rules say",
        given == (tagged if on else set()) and switched > 5,
        details,
    )
    check("...so the job has nothing to do", await run(server) == (0, 0))


async def a_busy_agent(server):
    start_over(["Domain controllers"])
    row_id, hostname = query("SELECT id, hostname FROM agents WHERE customer_code = %s AND agent_id = '00050'", (CUSTOMERS[0],))[0]
    web, rule = rule_ids()["Domain controllers"], await stored(server, "Domain controllers", level="High")
    async with server.sessions() as talon:
        for lock in host_lock_queries(hostname, "C.0123456789abcdef"):
            await talon.execute(lock)
        begun = time.perf_counter()
        ran = await run(server)
        took = time.perf_counter() - begun
        check(
            "an agent a Talon action holds leaves its chunk for the next run",
            ran.failed > 0 and ran.changed + ran.failed == 500,
            f"{tuple(ran)}, {took:.1f} s",
        )
    await run(server)
    check("...which the next run completes", by_rule() == {"Domain controllers": 500}, str(by_rule()))
    before = query("SELECT * FROM criticality_rule"), levels(), query("SELECT COUNT(*) FROM audit_log")
    token = (await review(server, web, rule)).review
    async with server.sessions() as talon:
        for lock in host_lock_queries(hostname, "C.0123456789abcdef"):
            await talon.execute(lock)
        try:
            answer = await change(server, web, rule, token)
        except HTTPException as e:
            answer = (e.status_code, e.detail)
    after = query("SELECT * FROM criticality_rule"), levels(), query("SELECT COUNT(*) FROM audit_log")
    check("a change that needs it is a 409 and saves nothing", answer == (409, svc.BUSY) and before == after, str(answer[0]))
    waits = set()
    async with server.sessions() as a, server.sessions() as b, server.sessions() as c:
        for session in (a, b, c):
            waits.add((await session.execute(text("SELECT @@SESSION.innodb_lock_wait_timeout"))).scalar())
    check("no pooled connection keeps the short wait", waits == {50}, str(waits))


async def two_admins(server):
    async def add(name):
        rule = body(name, "Low", "nothing")
        try:
            return (await change(server, None, rule, (await review(server, None, rule)).review))[1]
        except HTTPException as e:
            return e.status_code

    names = query("SELECT name FROM criticality_rule")
    answers = await asyncio.gather(add("Café"), add("Cafe"))
    check("two admins add the same name in two spellings: one is saved, the other a 422", sorted(answers) == [0, 422], str(answers))
    answers = await asyncio.gather(*(add(f"Rule {n}") for n in range(5)))
    check("five rules added at once are all saved", answers == [0] * 5, str(answers))
    check("...each once", len(query("SELECT name FROM criticality_rule")) == len(names) + 6)
    query("DELETE FROM agent_rule_level")
    query("DELETE FROM criticality_rule")
    answers = await asyncio.gather(*(add(f"First {n}") for n in range(5)))
    saved = len(query("SELECT name FROM criticality_rule"))
    check("...and when there was no rule at all, saved or a 409", set(answers) <= {0, 409} and answers.count(0) == saved > 0, str(answers))


def constraints():
    query(
        "INSERT INTO agent_rule_level (agent_row_id, rule_id, level, set_at) SELECT (SELECT MIN(id) FROM agents), MIN(id), 'Low', NOW() FROM criticality_rule",
    )
    check("a rule can't be deleted from under its agents", mysql.refused("DELETE FROM criticality_rule") == 1451)
    query("DELETE FROM agents WHERE id = (SELECT agent_row_id FROM agent_rule_level)")
    check("a deleted agent takes its row along", query("SELECT COUNT(*) FROM agent_rule_level")[0][0] == 0)


def migration():
    mysql.alembic("upgrade", RELEASED)
    tags.seed()
    for level, share in (("Critical", 7), ("Low", 11)):
        query("UPDATE agents SET criticality = %s, critical_asset = %s WHERE MOD(id, %s) = 0", (level, level == "Critical", share))
    query("UPDATE agents SET critical_asset = (criticality <=> 'Critical')")
    before, agents = tags.tables(), levels()
    begun = time.monotonic()
    apply_migrations()
    seconds, after = time.monotonic() - begun, tags.tables()
    check("a start on v0.2.05's database adds the tables", tags.new_tables(NEW_TABLES) == NEW_TABLES, f"{seconds:.1f} s")
    check("...touches no other, and no level", {name: after.get(name) for name in before} == before and levels() == agents, str(agents))
    rules = query("SELECT name, level, enabled, updated_by_username FROM criticality_rule ORDER BY id")
    check("...with four rules, switched off", [(row[2], row[3]) for row in rules] == [(0, None)] * 4, str([row[:2] for row in rules]))
    check("the models and the database agree", tags.model_differences(NEW_TABLES) == [], str(tags.model_differences(NEW_TABLES)))
    query("DELETE FROM criticality_rule WHERE name = 'Domain controllers'")
    apply_migrations()
    check("a second start changes nothing: a deleted rule doesn't come back", tags.tables() == after and len(rule_ids()) == 3)
    mysql.alembic("downgrade", PREVIOUS)
    left = {name: table for name, table in after.items() if name.removeprefix("copilot/") not in NEW_TABLES}
    check("the downgrade takes both tables away, and no level", tags.tables() == left and levels() == agents)
    apply_migrations()
    check("...and the next start brings them back", len(rule_ids()) == 4 and tags.model_differences(NEW_TABLES) == [])


def a_new_database():
    query("DROP DATABASE copilot", who=mysql.ROOT)
    query("CREATE DATABASE copilot", who=mysql.ROOT)
    apply_migrations()
    check("a new database gets the same", len(rule_ids()) == 4 and tags.model_differences(NEW_TABLES) == [])


async def scenarios():
    server = tags.Server()
    try:
        for scenario in (size, two_at_once, people_meanwhile, tags_meanwhile, a_busy_agent, two_admins):
            await scenario(server)
    finally:
        await server.engine.dispose()
        await async_engine.dispose()  # the audit rows of people's changes


def main():
    for image, platform in mysql.SERVERS:
        print(f"\n{image}{' (emulated)' if platform else ''}")
        try:
            mysql.start(image, platform)
            migration()
            start_over()
            seed_tags_and_alerts()
            asyncio.run(scenarios())
            constraints()
            a_new_database()
        finally:
            mysql.stop()
    failed = [label for label, passed in mysql.results if not passed]
    print(f"\n{len(mysql.results) - len(failed)} passed, {len(failed)} failed")
    sys.exit(1 if failed or not mysql.results else 0)


if __name__ == "__main__":
    main()
