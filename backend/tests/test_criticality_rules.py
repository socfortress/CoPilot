"""Criticality rules (#1434): a level for every agent with one of a rule's tags, under
``/api/criticality_rules``.

Real routers, a real in-memory database and real request parsing, on test_agent_asset_context's harness.

Pinned here:
- the highest level counts, then the oldest rule; a level set by hand stays, whoever set it, and so does
  every level from before the rules;
- an agent no rule matches any more goes back to Not set, and Not set hands an agent to the rules at once;
- setting the level a rule gave makes it the person's;
- a tag counts for the customer the agent has now, and at once when a person adds or removes it;
- a change to a rule does what its review showed, or nothing; its audit rows commit with it;
- the review counts the alerts whose priority really changes;
- when the inventory can't be read, no level changes;
- only an admin sees and changes the rules, and a portal user never learns a rule's name.

MySQL's locks, and 25,000 agents: ``e2e/criticality_rules_mysql_e2e.py``.

Run with: cd backend && python -m pytest tests/test_criticality_rules.py
"""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from sqlalchemy import delete
from sqlalchemy import event
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.exc import OperationalError

import app.audit.models.audit  # noqa: F401 — registers audit_log
from app.agents.asset_context.routes.criticality_rules import ADMIN_ONLY
from app.agents.asset_context.schema.criticality_rules import MAX_TAGS
from app.agents.asset_context.schema.criticality_rules import RuleBody
from app.agents.asset_context.services import automatic_tags
from app.agents.asset_context.services import criticality
from app.agents.asset_context.services import criticality_rules as svc
from app.agents.asset_context.services.asset_context import TALON_REFUSED
from app.agents.asset_context.utils.criticality_rules import EXCEPT
from app.agents.asset_context.utils.criticality_rules import ONLY
from app.agents.asset_context.utils.criticality_rules import Agent
from app.agents.asset_context.utils.criticality_rules import HeldTag
from app.agents.asset_context.utils.criticality_rules import Rule
from app.agents.asset_context.utils.criticality_rules import is_workstation
from app.agents.asset_context.utils.criticality_rules import outcomes
from app.audit.models.audit import AuditLog
from app.db.universal_models import AgentAutomaticTag
from app.db.universal_models import AgentRuleLevel
from app.db.universal_models import Agents
from app.db.universal_models import CriticalityRule
from app.db.universal_models import Customers
from app.schedulers.services import refresh_automatic_tags as job
from tests import test_agent_asset_context as single
from tests.inventory_support import FakeInventory
from tests.inventory_support import host
from tests.test_agent_asset_context import as_user
from tests.test_agent_asset_context import level
from tests.test_agent_asset_context import move
from tests.test_agent_asset_context import read
from tests.test_agent_asset_context import rows
from tests.test_agent_asset_context import save
from tests.test_agent_asset_context import stored_agent
from tests.test_agent_asset_context import tag
from tests.test_alert_priority import alert_of
from tests.test_alert_priority import sql_numbers

# row id, agent id, host name, customer, Velociraptor client id
FLEET = [
    (1, "001", "web-01", "ACME", None),
    (2, "002", "dc01", "ACME", None),
    (3, "001", "db-eu", "GLOBEX", None),  # another manager's 001
    (4, "004", "sql-02", "ACME", None),
    (5, "005", "orphan", None, None),
]
ROW = {hostname: row_id for row_id, _id, hostname, _customer, _client in FLEET}


def pair(text):
    key, _, value = text.partition("=")
    return {"key": key, "value": value} if value else {"key": key}


def body(name, level, *tags, enabled=True, **more):
    return {"name": name, "level": level, "tags": [pair(tag) for tag in tags], "enabled": enabled, **more}


class World:
    def __init__(self, client, db):
        self.client, self.db = client, db

    async def ask(self, method, path="", who="admin", **options):
        return await self.client.request(method, f"/criticality_rules{path}", headers=as_user(who), **options)

    async def preview(self, rule=None, rule_id=None):
        async with self.db.factory() as s:
            version = (await s.execute(select(CriticalityRule.version).where(CriticalityRule.id == rule_id))).scalar()
        answer = await self.ask("POST", "/preview", json={"rule_id": rule_id, "version": version, "rule": rule})
        assert answer.status_code == 200, answer.text
        return answer.json()["review"]

    async def change(self, rule=None, rule_id=None, review=None):
        """Save a rule, or without one delete it, as ``review`` or a preview of its own shows it."""
        token = (review or await self.preview(rule, rule_id))["review"]
        if rule is None:
            return await self.ask("DELETE", f"/{rule_id}", params={"review": token})
        path, method = ("", "POST") if rule_id is None else (f"/{rule_id}", "PUT")
        return await self.ask(method, path, json={"rule": rule, "review": token})

    async def rule(self, *args, **more):
        """Add a rule, switched on. Answers its id."""
        answer = await self.change(body(*args, **more))
        assert answer.status_code == 200, answer.text
        return answer.json()["rule_id"]

    async def listed(self):
        answer = await self.ask("GET")
        assert answer.status_code == 200, answer.text
        return answer.json()["rules"]

    async def run(self):
        """What the job does once the automatic tags are refreshed."""
        async with self.db.factory() as s:
            return await svc.apply_rules(s)

    async def found(self, hostname, *tags, customer="ACME", on_network=True):
        """Automatic tags on an agent."""
        async with self.db.factory() as s:
            for text in tags:
                key, _, value = text.partition("=")
                row = {"agent_row_id": ROW[hostname], "customer_code": customer, "tag_key": key, "tag_value": value}
                s.add(AgentAutomaticTag(**row, listens_on_network=on_network))
            await s.commit()

    async def lost(self, hostname):
        async with self.db.factory() as s:
            await s.execute(delete(AgentAutomaticTag).where(AgentAutomaticTag.agent_row_id == ROW[hostname]))
            await s.commit()

    async def set_columns(self, hostname, **columns):
        """What was stored before the rules, or by someone's SQL."""
        async with self.db.factory() as s:
            agent = await s.get(Agents, ROW[hostname])
            for name, value in columns.items():
                setattr(agent, name, value)
            await s.commit()

    async def levels(self):
        """Every agent with a level: the level and the rule that gave it, None when it was set by hand."""
        names = {rule.id: rule.name for rule in await rows(self.db, CriticalityRule)}
        given = {row.agent_row_id: row for row in await rows(self.db, AgentRuleLevel)}
        levels = {}
        for agent in await rows(self.db, Agents):
            assert agent.critical_asset == (agent.criticality == "Critical"), agent.hostname
            row = given.pop(agent.id, None)
            assert row is None or row.level == agent.criticality, agent.hostname
            if agent.criticality:
                levels[agent.hostname] = (agent.criticality, names[row.rule_id] if row else None)
        assert not given
        return levels

    async def audited(self, action="agent.criticality_change"):
        """The audit rows written with the change. A person's own come after it, and are in ``audit_rows``."""
        return [row for row in await rows(self.db, AuditLog) if row.action == action]

    async def everything(self):
        return await self.levels(), await self.listed(), len(await rows(self.db, AuditLog))


def call(scenario, fleet=FLEET):
    async def _inner(client, db):
        return await scenario(World(client, db))

    with patch.object(single, "AGENTS", fleet), patch.object(single, "TABLES", (*single.TABLES, "audit_log")):
        return single.call(_inner)


def groups(review):
    """The review's groups: the level and rule now, the level and rule after, and the agents. Those set by
    hand with the level each keeps."""
    shown = {}
    for group in review["groups"]:
        assert group["agents"] == len(group["shown"])
        if group["by_hand"]:
            shown["by hand"] = {agent["hostname"]: agent["criticality"] for agent in group["shown"]}
        else:
            key = (group["criticality"], group["rule"], group["new_criticality"], group["new_rule"])
            shown[key] = [agent["hostname"] for agent in group["shown"]]
    return shown


# --- which agents a rule matches ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("os", "workstation"),
    [
        ("Microsoft Windows 11 Pro 10.0.26100.2314", True),
        ("Microsoft Windows 10 Enterprise LTSC 10.0.19044", True),
        ("Microsoft Windows 7 Professional", True),
        ("macOS 15.1", True),
        ("Mac OS X 10.15.7", True),
        ("Microsoft Windows Server 2022 Datacenter 10.0.20348.2849", False),
        ("Microsoft Windows Server 2008 R2 Standard", False),
        ("Microsoft Hyper-V Server 2019", False),
        ("Ubuntu 24.04.1 LTS", False),
        ("Debian GNU/Linux 12", False),
        ("", False),
    ],
)
def test_windows_without_server_and_macos_are_workstations(os, workstation):
    assert is_workstation(os) == workstation


def agent(*tags, os="Ubuntu 24.04", customer="ACME", level=None, rule_id=None):
    held = tuple(HeldTag(*tag) for tag in tags)
    return Agent(1, "001", "web-01", customer, os, level, level == "Critical", rule_id, held)


def rule(*tags, rule_id=1, level="High", enabled=True, **more):
    return Rule(rule_id, f"rule {rule_id}", level, tags, enabled=enabled, **more)


@pytest.mark.parametrize(
    ("wanted", "held", "matches"),
    [
        (("database", ""), ("database", "postgresql"), True),  # any value
        (("database", ""), ("database", ""), True),
        (("Database", "PostgreSQL"), ("database", "postgresql"), True),
        (("database", "PostgreSQL"), ("database", "mysql"), False),
        (("database", "PostgreSQL"), ("database", ""), False),
        (("database", ""), ("databases", ""), False),
        (("env", "prod"), ("env", "production"), False),
    ],
)
def test_a_tag_without_a_value_stands_for_any_value(wanted, held, matches):
    assert rule(wanted).matches(agent(held)) == matches
    assert rule(("other", ""), wanted).matches(agent(("pci", ""), held)) == matches  # one of them is enough


def test_listening_only_is_about_the_software_copilot_found():
    local, listening = ("database", "mysql", True, False), ("database", "mysql", True, True)
    by_hand = ("database", "mysql")
    wanted = ("database", "")
    assert [rule(wanted).matches(agent(tag)) for tag in (local, listening, by_hand)] == [True, True, True]
    assert [rule(wanted, listening_only=True).matches(agent(tag)) for tag in (local, listening, by_hand)] == [False, True, True]


def test_servers_only_leaves_workstations_out():
    laptop, server = agent(("database", ""), os="Microsoft Windows 11 Pro"), agent(("database", ""), os="Microsoft Windows Server 2022")
    assert [rule(("database", "")).matches(one) for one in (laptop, server)] == [True, True]
    assert [rule(("database", ""), servers_only=True).matches(one) for one in (laptop, server)] == [False, True]


@pytest.mark.parametrize(
    ("scope", "expected"),
    [
        ({}, ["ACME", "acme", "GLOBEX"]),
        ({"customer_scope": ONLY, "customer_codes": ("ACME",)}, ["ACME", "acme"]),
        ({"customer_scope": EXCEPT, "customer_codes": ("Acme",)}, ["GLOBEX"]),
    ],
)
def test_a_rule_covers_every_customer_some_or_all_but_some(scope, expected):
    customers = ["ACME", "acme", "GLOBEX"]
    assert [code for code in customers if rule(("pci", ""), **scope).matches(agent(("pci", ""), customer=code))] == expected


def test_the_highest_level_counts_then_the_oldest_rule():
    rules = [
        rule(("pci", ""), rule_id=9, level="Critical"),
        rule(("pci", ""), rule_id=2, level="High"),
        rule(("pci", ""), rule_id=3, level="Critical"),
        rule(("pci", ""), rule_id=1, level="Critical", enabled=False),
        rule(("env", ""), rule_id=4, level="Low"),
    ]
    agents = [agent(("pci", "")), agent(("env", "test")), agent(("env", "test"), ("pci", "")), agent(("other", "")), agent()]
    assert [outcome.rule.id if outcome.rule else None for outcome in outcomes(rules, agents)] == [3, 4, 3, None, None]


def test_the_rules_decide_for_an_agent_nobody_has_set():
    by_hand, by_rule, not_set = agent(("pci", ""), level="Low"), agent(level="Low", rule_id=1), agent(("pci", ""))
    decided = list(outcomes([rule(("pci", ""))], [by_hand, by_rule, not_set]))
    assert [(outcome.agent, outcome.level) for outcome in decided] == [(by_rule, None), (not_set, "High")]


# --- the request ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"name": "  "},
        {"name": "x" * 65},
        {"name": "<b>Servers</b>"},
        {"level": None},
        {"level": "Not set"},
        {"tags": []},
        {"tags": [{"key": "env=prod"}]},
        {"tags": [{"key": f"t{n}"} for n in range(MAX_TAGS + 1)]},
        {"customer_scope": "only", "customer_codes": []},
        {"customer_scope": "except", "customer_codes": []},
        {"customer_scope": "some", "customer_codes": ["ACME"]},
        {"enabled": None},
        {"version": 3},
    ],
)
def test_a_rule_that_can_t_be_meant_is_refused(change):
    whole = body("Servers", "high", "web-server", "WEB-SERVER", "app-server=Tomcat", customer_codes=["ACME"])
    kept = RuleBody.model_validate(whole)
    assert (kept.level, [(tag.key, tag.value) for tag in kept.tags]) == ("High", [("web-server", None), ("app-server", "Tomcat")])
    assert kept.customer_codes == []  # every customer
    with pytest.raises(ValidationError):
        RuleBody.model_validate({**whole, **change})


# --- what the rules do to the agents ---------------------------------------------------------------


def test_agents_get_their_rule_s_level_and_lose_it_with_the_tag():
    async def scenario(world):
        await world.rule("Databases", "Critical", "database", listening_only=True)
        await world.rule("Web servers", "High", "web-server")
        await world.found("web-01", "web-server=IIS")
        await world.found("sql-02", "database=MySQL", on_network=False)
        await world.found("db-eu", "database=PostgreSQL", "web-server=NGINX", customer="GLOBEX")
        first = await world.run(), await world.levels(), await world.run()
        await world.lost("web-01")
        await world.lost("db-eu")
        await world.found("db-eu", "web-server=NGINX", customer="GLOBEX")
        return first, await world.run(), await world.levels(), await world.audited()

    first, later, left, audited = call(scenario)
    assert first == ((2, 0), {"web-01": ("High", "Web servers"), "db-eu": ("Critical", "Databases")}, (0, 0))
    assert (later, left) == ((2, 0), {"db-eu": ("High", "Web servers")})
    assert [(row.entity_id, row.customer_code, row.actor_user_id, row.actor_username) for row in audited] == [
        ("001", "ACME", None, "criticality rules"),
        ("001", "GLOBEX", None, "criticality rules"),
    ] * 2
    nothing = {"criticality": None, "critical_asset": False}
    assert [(row.old_value, row.new_value) for row in audited] == [
        (nothing, {"criticality": "High", "critical_asset": False, "via": "rule", "rule": "Web servers"}),
        (nothing, {"criticality": "Critical", "critical_asset": True, "via": "rule", "rule": "Databases"}),
        ({"criticality": "High", "critical_asset": False, "rule": "Web servers"}, {**nothing, "via": "rule"}),
        (
            {"criticality": "Critical", "critical_asset": True, "rule": "Databases"},
            {"criticality": "High", "critical_asset": False, "via": "rule", "rule": "Web servers"},
        ),
    ]
    assert [row.details for row in audited[1:3]] == ['db-eu: rule "Databases"', 'web-01: no rule matches it any more (was "Web servers")']


def test_a_level_set_by_hand_stays():
    async def scenario(world):
        for hostname in ("web-01", "dc01", "sql-02"):
            await world.found(hostname, "pci")
        await level(world.client, "Medium", agent_id="001")
        await level(world.client, "Low", agent_id="002", who="jane")  # the customer, in the portal
        await world.set_columns("sql-02", criticality="High")  # before the upgrade
        review = await world.preview(body("PCI", "Critical", "pci"))
        saved = await world.change(body("PCI", "Critical", "pci"), review=review)
        await world.run()
        return review, saved.json(), await world.levels(), await world.listed()

    review, saved, levels, (listed,) = call(scenario)
    assert groups(review) == {"by hand": {"dc01": "Low", "sql-02": "High", "web-01": "Medium"}}
    assert (review["matching"], review["changing"], saved["changed"]) == (3, 0, 0)
    assert levels == {"web-01": ("Medium", None), "dc01": ("Low", None), "sql-02": ("High", None)}
    assert (listed["matching"], listed["setting"]) == (3, 0)


def test_not_set_hands_an_agent_to_the_rules(audit_rows):
    async def scenario(world):
        await world.rule("PCI", "Critical", "pci")
        answers = {}
        for who, agent_id, hostname in (("ana", "001", "web-01"), ("jane", "002", "dc01"), ("ana", "004", "sql-02")):
            await world.found(hostname, *([] if hostname == "sql-02" else ["pci"]))
            await level(world.client, "Low", agent_id=agent_id)
            first = await level(world.client, None, agent_id=agent_id, who=who)
            again = await level(world.client, None, agent_id=agent_id, who=who)
            answers[hostname] = first.json(), again.json()
        old_client = await world.client.post("/agents/001/noncritical", headers=as_user("ana"))
        return answers, old_client.json(), await world.levels(), (await read(world.client, "001")).json(), await world.audited()

    answers, old_client, levels, page, by_rule = call(scenario)
    by_the_rule = {
        "success": True,
        "message": "A criticality rule sets this agent's level",
        "criticality": "Critical",
        "critical_asset": True,
        "criticality_rule": "PCI",
    }
    assert answers["web-01"] == ({"agent_id": "001", **by_the_rule},) * 2
    assert answers["dc01"] == ({"agent_id": "002", **by_the_rule, "criticality_rule": None},) * 2  # a portal user
    assert [(answer["message"], answer["criticality"]) for answer in answers["sql-02"]] == [
        ("Criticality updated", None),
        ("Criticality unchanged", None),
    ]
    assert old_client == {"success": True, "message": "Agent 001 stays critical: a criticality rule sets its level"}
    assert levels == {"web-01": ("Critical", "PCI"), "dc01": ("Critical", "PCI")}
    assert page["asset_context"]["criticality_rule"] == "PCI"
    # The person's change and the rule's are told apart. Asking for Not set again changes nothing.
    assert [(row.entity_id, row.actor_username, row.new_value["criticality"]) for row in audit_rows if "criticality" in row.action] == [
        ("001", "ana", "Low"),
        ("001", "ana", None),
        ("002", "ana", "Low"),
        ("002", "jane", None),
        ("004", "ana", "Low"),
        ("004", "ana", None),
    ]
    assert [(row.entity_id, row.actor_username) for row in by_rule] == [("001", "criticality rules"), ("002", "criticality rules")]


def test_setting_the_level_a_rule_gave_makes_it_the_person_s(audit_rows):
    async def scenario(world):
        await world.rule("PCI", "Critical", "pci")
        for hostname in ("web-01", "dc01", "sql-02"):
            await world.found(hostname, "pci")
        await world.run()
        kept = await level(world.client, "Critical", agent_id="001")
        await world.client.post("/agents/002/critical", headers=as_user("ana"))
        for hostname in ("web-01", "dc01", "sql-02"):
            await world.lost(hostname)
        await world.run()
        again = await level(world.client, "Critical", agent_id="001")
        return kept.json(), await world.levels(), again.json(), (await read(world.client, "001")).json()

    kept, levels, again, page = call(scenario)
    assert (kept["message"], kept["criticality"], kept["criticality_rule"]) == ("Criticality updated", "Critical", None)
    assert levels == {"web-01": ("Critical", None), "dc01": ("Critical", None)}
    assert again["message"] == "Criticality unchanged" and page["asset_context"]["criticality_rule"] is None
    assert [(row.old_value, row.new_value) for row in audit_rows if "criticality" in row.action] == [
        (
            {"criticality": "Critical", "critical_asset": True, "rule": "PCI"},
            {"criticality": "Critical", "critical_asset": True, "via": via},
        )
        for via in ("criticality", "critical")
    ]


def test_a_level_changed_outside_copilot_counts_as_set_by_hand():
    async def scenario(world):
        await world.rule("PCI", "Critical", "pci")
        await world.found("web-01", "pci")
        await world.run()
        await world.set_columns("web-01", criticality="Low", critical_asset=False)
        await world.lost("web-01")
        ran = await world.run()
        return ran, (await read(world.client, "001")).json()["asset_context"], await stored_agent(world.db, 1)

    ran, page, agent = call(scenario)
    assert (ran, agent.criticality, page["criticality_rule"]) == ((0, 0), "Low", None)


def test_the_tags_people_change_count_at_once():
    async def scenario(world):
        await world.rule("Production", "High", "env=prod")
        await world.rule("PCI", "Critical", "pci")
        seen = []
        for key, value in (("env", "Prod"), ("PCI", None)):
            answer = (await tag(world.client, key, value)).json()["asset_context"]
            seen.append((answer["criticality"], answer["critical_asset"], answer["criticality_rule"]))
        pci = answer["tags"][1]["id"]
        for path in (f"/tags/{pci}", ""):  # one tag, then all that is left
            answer = await world.client.delete(f"/agents/002/asset-context{path}", headers=as_user("ana"))
            answer = answer.json()["asset_context"]
            seen.append((answer["criticality"], answer["critical_asset"], answer["criticality_rule"]))
        return seen, await world.levels()

    production = ("High", False, "Production")
    assert call(scenario) == ([production, ("Critical", True, "PCI"), production, (None, False, None)], {})


def test_a_person_s_change_stands_when_the_rules_can_t_be_applied():
    async def scenario(world):
        await world.rule("PCI", "Critical", "pci")

        async def busy(*_args):
            raise OperationalError("SELECT", {}, Exception(1205, "Lock wait timeout exceeded"))

        with patch.object(svc, "_apply", busy):
            tagged = await tag(world.client, "pci")
            cleared = await level(world.client, None)
        before = await world.levels()
        return tagged, cleared, before, await world.run(), await world.levels()

    tagged, cleared, before, ran, after = call(scenario)
    assert (tagged.status_code, cleared.status_code, before) == (200, 200, {})
    assert (ran, after) == ((1, 0), {"dc01": ("Critical", "PCI")})


def test_a_tag_counts_for_the_customer_the_agent_has_now():
    async def scenario(world):
        await world.rule("PCI", "Critical", "pci")
        await tag(world.client, "pci", agent_id="001")
        await world.found("dc01", "pci")
        await world.found("orphan", "pci")  # found while it was ACME's
        await world.run()
        before = await world.levels()
        for row_id in (1, 2):
            await move(world.db, row_id, "GLOBEX")
        await world.run()
        return before, await world.levels(), await world.listed()

    before, after, (listed,) = call(scenario)
    assert (before, after, listed["matching"]) == ({"web-01": ("Critical", "PCI"), "dc01": ("Critical", "PCI")}, {}, 0)


def test_another_customer_s_machine_starts_without_the_rule_s_level():
    async def scenario(world):
        await world.rule("PCI", "Critical", "pci")
        await world.found("web-01", "pci")
        await world.run()
        async with world.db.factory() as s:
            replaced = await criticality.clear_for_another_machine(await s.get(Agents, 1), s)
            await s.commit()
        return replaced, await world.levels()

    assert call(scenario) == ({"criticality": "Critical", "critical_asset": True}, {})


# --- the job --------------------------------------------------------------------------------------


def test_what_the_rules_would_give_without_some_tags(monkeypatch):
    """``levels_without``: only for agents that have their level from a rule, and only where it would be another one. However many
    are asked about at a time."""
    monkeypatch.setattr(svc, "CHUNK", 1)

    async def scenario(world):
        await world.rule("Internet-facing", "Critical", "public-ip", "Internet-Exposed")
        await world.rule("Databases", "High", "database")
        await world.rule("Certified", "Critical", "pci")
        await world.found("web-01", "public-ip")
        await world.found("sql-02", "database=MySQL", "internet-exposed")
        await world.found("dc01", "pci", "public-ip")
        await world.run()
        # The job hasn't been there since this one got its tag.
        await world.found("db-eu", "database=PostgreSQL", customer="GLOBEX")
        async with world.db.factory() as s:
            facing, others = {"public-ip", "internet-exposed"}, {"nothing-has-this"}
            return await world.levels(), [await svc.levels_without(keys, list(ROW.values()), s) for keys in (facing, others)]

    levels, (without, unchanged) = call(scenario)
    assert levels == {
        "web-01": ("Critical", "Internet-facing"),
        "sql-02": ("Critical", "Internet-facing"),
        "dc01": ("Critical", "Internet-facing"),
    }
    assert (without, unchanged) == ({ROW["web-01"]: None, ROW["sql-02"]: "High"}, {})


def test_the_job_follows_the_inventory_and_stops_when_it_can_t_be_read():
    iis = host("001", "web-01", running=["W3SVC"])
    without = host("001", "web-01", stopped=["W3SVC"])

    async def scenario(world):
        await world.rule("Web servers", "High", "web-server=IIS")
        clock = SimpleNamespace(now=datetime(2026, 12, 8, 10, 0))

        async def refreshed(session):
            return await automatic_tags.refresh(session, clock.now)

        async def run(*hosts, **problems):
            await world.set_columns("web-01", wazuh_last_seen=clock.now)
            fake = FakeInventory(*hosts, **problems)

            async def connect(_name):
                return fake

            with patch("app.agents.vulnerabilities.services.findings.create_wazuh_indexer_client_async", connect), patch.object(
                job,
                "refresh",
                refreshed,
            ), patch.object(job, "async_engine", world.db.engine):
                await job.refresh_automatic_tags()
            clock.now += timedelta(days=1)
            return (await world.levels()).get("web-01")

        seen = [await run(iis)]
        await world.lost("web-01")  # had a run got as far as the rules, the agent would be Not set again
        seen += [await run(iis, unreadable=kind) for kind in ("services", "networks")]
        seen += [await run(iis), *[await run(without) for _day in range(7)]]
        return seen

    high = ("High", "Web servers")
    assert call(scenario) == [high] * 10 + [None]


def test_nothing_is_read_while_no_rule_is_on():
    async def scenario(world):
        await world.change(body("PCI", "Critical", "pci", enabled=False))
        await world.found("web-01", "pci")
        async with statements(world.db) as seen:
            ran = await world.run()
        return ran, len(seen), await world.levels()

    assert call(scenario) == ((0, 0), 1, {})


@asynccontextmanager
async def statements(db):
    seen = []

    def listener(*args):
        seen.append(args[2])

    event.listen(db.engine.sync_engine, "before_cursor_execute", listener)
    try:
        yield seen
    finally:
        event.remove(db.engine.sync_engine, "before_cursor_execute", listener)


def test_the_statements_don_t_grow_with_the_agents():
    def counted(agents):
        fleet = [(n, f"{n:03}", f"web-{n}", "ACME", None) for n in range(1, agents + 1)]

        async def scenario(world):
            async with world.db.factory() as s:
                s.add_all(AgentAutomaticTag(agent_row_id=n, customer_code="ACME", tag_key="pci") for n in range(1, agents + 1))
                await s.commit()
            off, on = body("PCI", "Critical", "pci", enabled=False), body("PCI", "Critical", "pci")
            rule_id = (await world.change(off)).json()["rule_id"]
            counts = []
            for wanted in (on, off):
                review = await world.preview(wanted, rule_id)
                async with statements(world.db) as seen:
                    changed = await world.change(wanted, rule_id, review)
                assert changed.json()["changed"] == review["changing"] == agents
                counts.append(len(seen))
            async with world.db.factory() as s:
                (await s.get(CriticalityRule, rule_id)).enabled = True
                await s.commit()
            async with statements(world.db) as seen:
                assert await world.run() == (agents, 0)
            async with statements(world.db) as listing:
                await world.listed()
            return [*counts, len(seen), len(listing)]

        return call(scenario, fleet)

    assert counted(3) == counted(60)


@pytest.mark.parametrize(
    ("error", "left"),
    [
        (IntegrityError("INSERT", {}, Exception("another replica wrote it")), True),
        (OperationalError("SELECT", {}, Exception(1205, "Lock wait timeout exceeded")), True),
        (OperationalError("INSERT", {}, Exception(1146, "Table doesn't exist")), False),
    ],
)
def test_agents_another_change_holds_wait_for_the_next_run(error, left):
    async def scenario(world):
        await world.rule("PCI", "Critical", "pci")
        await world.found("web-01", "pci")
        await world.found("dc01", "pci")
        apply, calls = svc._apply, []

        async def first_chunk_fails(row_ids, session):
            calls.append(list(row_ids))
            if len(calls) == 1:
                raise error
            return await apply(row_ids, session)

        with patch.object(svc, "CHUNK", 1), patch.object(svc, "_apply", first_chunk_fails):
            if not left:
                with pytest.raises(OperationalError):
                    await world.run()
                return None
            ran = await world.run()
        return calls, ran, await world.levels(), await world.run(), len(await world.levels())

    if left:
        assert call(scenario) == ([[1], [2]], (1, 1), {"dc01": ("Critical", "PCI")}, (1, 0), 2)
    else:
        assert call(scenario) is None


# --- changing a rule ------------------------------------------------------------------------------


async def estate(world):
    """The issue's example, smaller: databases that are Not set, High by another rule, and set by hand."""
    await world.rule("Web and application servers", "High", "web-server", "app-server")
    await world.found("web-01", "database=SQL Server")
    await world.found("dc01", "database=MySQL", "web-server=Apache")
    await world.found("db-eu", "database=PostgreSQL", customer="GLOBEX")
    await world.found("sql-02", "database=SQL Server")
    await level(world.client, "Medium", agent_id="004")
    await world.run()


DATABASES = body("Database servers", "Critical", "database")


def test_the_review_shows_what_the_change_does_and_the_change_does_it():
    async def scenario(world):
        await estate(world)
        off = {**DATABASES, "enabled": False}
        idle = await world.preview(off)
        rule_id = (await world.change(off, review=idle)).json()["rule_id"]
        seen = {"off": (idle, await world.levels())}
        steps = {
            "on": DATABASES,
            "medium, ACME's": {**DATABASES, "level": "Medium", "customer_scope": "only", "customer_codes": ["acme"]},
            "back": DATABASES,
            "deleted": None,
        }
        for step, wanted in steps.items():
            review = await world.preview(wanted, rule_id)
            answer = await world.change(wanted, rule_id, review)
            assert (answer.status_code, answer.json()["changed"]) == (200, review["changing"]), answer.text
            seen[step] = review, await world.levels()
        return (
            seen,
            await world.audited("criticality_rule.create"),
            await world.audited("criticality_rule.update"),
            (await world.audited("criticality_rule.delete")),
        )

    seen, created, updated, deleted = call(scenario)
    web, databases = "Web and application servers", "Database servers"
    by_hand = {"sql-02": ("Medium", None)}
    before = {"dc01": ("High", web), **by_hand}
    after = {"web-01": ("Critical", databases), "dc01": ("Critical", databases), "db-eu": ("Critical", databases), **by_hand}

    review, levels = seen["off"]
    assert (review["matching"], review["changing"], review["groups"], levels) == (4, 0, [], before)
    review, levels = seen["on"]
    assert (review["matching"], review["changing"], levels) == (4, 3, after)
    assert list(groups(review).items()) == [
        ((None, None, "Critical", databases), ["db-eu", "web-01"]),
        (("High", web, "Critical", databases), ["dc01"]),
        ("by hand", {"sql-02": "Medium"}),
    ]
    review, levels = seen["medium, ACME's"]
    assert levels == {"web-01": ("Medium", databases), **before} and (review["matching"], review["changing"]) == (3, 3)
    assert groups(review) == {
        ("Critical", databases, "Medium", databases): ["web-01"],
        ("Critical", databases, "High", web): ["dc01"],  # the other rule's level is higher now
        ("Critical", databases, None, None): ["db-eu"],
        "by hand": {"sql-02": "Medium"},
    }
    assert seen["back"][1] == after
    review, levels = seen["deleted"]
    assert (levels, review["matching"]) == (before, 4)
    assert groups(review) == {
        ("Critical", databases, None, None): ["db-eu", "web-01"],
        ("Critical", databases, "High", web): ["dc01"],
    }

    stored = {
        "name": databases,
        "level": "Critical",
        "tags": ["database"],
        "servers_only": False,
        "listening_only": False,
        "customer_scope": "all",
        "customer_codes": [],
        "enabled": False,
    }
    assert [(row.old_value, row.new_value) for row in created[1:]] == [(None, stored)]
    assert [(row.old_value["enabled"], row.new_value["enabled"], row.new_value["customer_codes"]) for row in updated] == [
        (False, True, []),
        (True, True, ["ACME"]),
        (True, True, []),
    ]
    (gone,) = deleted
    assert (gone.old_value, gone.new_value, gone.actor_username) == ({**stored, "enabled": True}, None, "admin")
    assert (gone.entity_type, gone.details) == ("criticality_rule", "Database servers: 3 agent(s) changed level")


def test_an_admin_s_change_signs_the_agents_audit_rows():
    async def scenario(world):
        await world.found("web-01", "database")
        rule_id = await world.rule("Databases", "Critical", "database")
        await world.change(rule_id=rule_id)
        return await world.audited()

    on, off = call(scenario)
    assert {(row.actor_user_id, row.actor_username, bool(row.source_ip)) for row in (on, off)} == {(1, "admin", True)}
    assert (on.new_value["rule"], off.old_value["rule"], off.details) == (
        "Databases",
        "Databases",
        'web-01: no rule matches it any more (was "Databases")',
    )


def test_a_rule_that_gives_the_same_level_takes_over_without_a_change_of_level():
    async def scenario(world):
        await world.found("web-01", "database", "pci")
        first = await world.rule("Databases", "Critical", "database")
        second = await world.rule("PCI", "Critical", "pci")  # the older rule keeps the agent
        before = await world.levels()
        review = await world.preview(rule_id=first)
        await world.change(rule_id=first, review=review)
        listed = [(rule["id"], rule["matching"], rule["setting"]) for rule in await world.listed()]
        return before, review, await world.levels(), listed == [(second, 1, 1)], await world.audited()

    before, review, after, listed, audited = call(scenario)
    assert (before, after, listed) == ({"web-01": ("Critical", "Databases")}, {"web-01": ("Critical", "PCI")}, True)
    assert review["changing"] == 0 and groups(review) == {("Critical", "Databases", "Critical", "PCI"): ["web-01"]}
    assert len(audited) == 1  # the first rule's: the level hasn't changed since


def test_renaming_a_rule_touches_no_agent():
    async def scenario(world):
        await world.found("web-01", "database")
        rule_id = await world.rule("Databases", "Critical", "database")
        renamed = await world.change(body("DB servers", "Critical", "database"), rule_id)
        same = await world.change(body("DB servers", "Critical", "database"), rule_id)
        page = (await read(world.client, "001")).json()["asset_context"]
        return (
            renamed.json()["changed"],
            same.json()["changed"],
            page,
            await world.audited(),
            await world.audited("criticality_rule.update"),
        )

    renamed, same, page, agents, updates = call(scenario)
    assert (renamed, same, page["criticality_rule"], len(agents)) == (0, 0, "DB servers", 1)
    assert [(row.old_value["name"], row.new_value["name"]) for row in updates] == [("Databases", "DB servers")]  # saved as it was: nothing


async def _set_by_hand(world, _rule_id):
    await level(world.client, "Low", agent_id="001")


async def _tag_gone(world, _rule_id):
    await world.lost("web-01")


async def _another_agent(world, _rule_id):
    await world.found("sql-02", "database")


async def _moved(world, _rule_id):
    await move(world.db, 1, "GLOBEX")


async def _rule_edited(world, rule_id):
    await world.change(body("Databases", "Critical", "database", "db", enabled=False), rule_id)


async def _a_higher_rule(world, _rule_id):
    await world.rule("SQL", "Critical", "database=SQL Server")


async def _an_unrelated_rule(world, _rule_id):
    await world.rule("PCI", "Critical", "pci")


@pytest.mark.parametrize("during", [False, True])
@pytest.mark.parametrize(
    ("meanwhile", "refused"),
    [
        (_set_by_hand, True),
        (_tag_gone, True),
        (_another_agent, True),
        (_moved, True),
        (_rule_edited, True),
        (_a_higher_rule, True),
        (_an_unrelated_rule, False),
    ],
)
def test_a_change_that_would_do_something_else_is_refused(meanwhile, refused, during):
    """``during``: between the request's first look and its locks."""

    async def scenario(world):
        await world.found("web-01", "database=SQL Server")
        rule_id = (await world.change(body("Databases", "High", "database", enabled=False))).json()["rule_id"]
        wanted = body("Databases", "High", "database")
        review = await world.preview(wanted, rule_id)
        state = {}

        async def happen():
            if not state:
                state["busy"] = True
                await meanwhile(world, rule_id)
                state["before"] = await world.everything()

        rules = svc._rules

        async def locking(session, lock=None):
            if lock == svc.FOR_UPDATE:
                await happen()
            return await rules(session, lock)

        if during:
            with patch.object(svc, "_rules", locking):
                answer = await world.change(wanted, rule_id, review)
        else:
            await happen()
            answer = await world.change(wanted, rule_id, review)
        return answer, state["before"], await world.everything()

    answer, before, after = call(scenario)
    if refused:
        assert (answer.status_code, answer.json()["detail"]) == (409, svc.CHANGED)
        assert before == after
    else:
        assert answer.status_code == 200 and after[0] == {"web-01": ("High", "Databases")}


def test_switching_off_never_leaves_an_agent_the_job_set_meanwhile():
    async def scenario(world):
        await world.found("web-01", "database")
        rule_id = await world.rule("Databases", "Critical", "database")
        off = body("Databases", "Critical", "database", enabled=False)
        answers = []
        for wanted, hostname in ((off, "dc01"), (None, "sql-02")):
            review = await world.preview(wanted, rule_id)
            await world.found(hostname, "database")
            await world.run()
            answers.append((await world.change(wanted, rule_id, review)).status_code)
        before = await world.levels()
        await world.change(off, rule_id)
        return answers, before, await world.levels()

    critical = ("Critical", "Databases")
    assert call(scenario) == ([409, 409], {"web-01": critical, "dc01": critical, "sql-02": critical}, {})


def test_a_rule_deleted_meanwhile_is_a_404():
    async def scenario(world):
        rule_id = await world.rule("Databases", "Critical", "database")
        review = await world.preview(DATABASES, rule_id)
        await world.change(rule_id=rule_id)
        gone = [
            await world.change(DATABASES, rule_id, review),
            await world.change(rule_id=rule_id, review=review),
            await world.ask("POST", "/preview", json={"rule_id": rule_id, "version": 1, "rule": DATABASES}),
            await world.ask("POST", "/preview", json={"rule_id": rule_id, "version": 1}),
        ]
        return [(answer.status_code, answer.json()["detail"]) for answer in gone]

    assert call(scenario) == [(404, svc.RULE_NOT_FOUND)] * 4


def test_a_change_made_from_an_older_rule_is_refused():
    """A save replaces the whole rule: switching one on would undo what another admin changed meanwhile."""

    async def scenario(world):
        rule_id = (await world.change({**DATABASES, "enabled": False})).json()["rule_id"]
        seen = (await world.listed())[0]["version"]
        await world.change({**DATABASES, "level": "Low", "enabled": False}, rule_id)
        now = (await world.listed())[0]["version"]
        asked = [
            await world.ask("POST", "/preview", json={"rule_id": rule_id, "version": version, "rule": rule})
            for version in (seen, now, None)
            for rule in (DATABASES, None)
        ]
        return (
            [answer.status_code for answer in asked],
            asked[0].json()["detail"],
            (await world.ask("POST", "/preview", json={})).status_code,
        )

    assert call(scenario) == ([409, 409, 200, 200, 422, 422], svc.RULE_CHANGED, 422)


@pytest.mark.parametrize(
    ("error", "status"),
    [(RuntimeError("the database went away"), None), (OperationalError("SELECT", {}, Exception(1205, "Lock wait timeout exceeded")), 409)],
)
def test_a_change_that_fails_halfway_changes_nothing(error, status):
    async def scenario(world):
        await world.found("web-01", "database")
        await world.found("dc01", "database")
        rule_id = (await world.change({**DATABASES, "enabled": False})).json()["rule_id"]
        before = await world.everything()
        review = await world.preview(DATABASES, rule_id)
        write, calls = svc.add_audit_events, []

        async def second_fails(session, events):
            calls.append(events)
            if len(calls) == 2:
                raise error
            await write(session, events)

        with patch.object(svc, "add_audit_events", second_fails), patch.object(svc, "CHUNK", 1):
            if status is None:
                with pytest.raises(RuntimeError):
                    await world.change(DATABASES, rule_id, review)
            else:
                answer = await world.change(DATABASES, rule_id, review)
                assert (answer.status_code, answer.json()["detail"]) == (status, svc.BUSY)
        return before, await world.everything(), len(calls)

    before, after, calls = call(scenario)
    assert before == after and calls == 2


def test_a_rule_s_name_is_its_own_and_there_are_at_most_50():
    async def scenario(world):
        first = await world.rule("Databases", "Critical", "database")
        second = await world.rule("PCI", "High", "pci")
        taken = [
            await world.ask("POST", "/preview", json={"rule": body("DATABASES", "Low", "x")}),
            await world.ask("POST", "/preview", json={"rule_id": second, "version": 1, "rule": body("databases", "Low", "x")}),
        ]
        respelled = await world.change(body("DATABASES", "Critical", "database"), first)
        with patch.object(svc, "MAX_RULES", 2):
            full = await world.ask("POST", "/preview", json={"rule": body("One more", "Low", "x")})
            kept = await world.change(body("PCI scope", "High", "pci"), second)
        # MySQL's collation calls more names equal than Python does.
        duplicate = IntegrityError("INSERT", {}, Exception(1062, "Duplicate entry"))
        review = await world.preview(body("Café", "Low", "x"))
        with patch.object(svc, "_save", side_effect=duplicate):
            clash = await world.change(body("Café", "Low", "x"), review=review)
        return taken, respelled.status_code, full, kept.status_code, clash

    taken, respelled, full, kept, clash = call(scenario)
    assert [(answer.status_code, answer.json()["detail"]) for answer in (*taken, clash)] == [(422, svc.NAME_TAKEN)] * 3
    assert (full.status_code, full.json()["detail"]) == (422, svc.TOO_MANY_RULES)
    assert respelled == kept == 200


def test_a_rule_names_customers_that_exist_or_that_it_named_before():
    async def scenario(world):
        wanted = body("PCI", "High", "pci", customer_scope="except", customer_codes=["globex", "GLOBEX"])
        unknown = await world.ask("POST", "/preview", json={"rule": {**wanted, "customer_codes": ["GLOBEX", "NOPE"]}})
        rule_id = (await world.change(wanted)).json()["rule_id"]
        async with world.db.factory() as s:
            await s.execute(delete(Customers.__table__).where(Customers.customer_code == "GLOBEX"))
            await s.commit()
        kept = await world.change({**wanted, "level": "Low"}, rule_id)
        another = await world.ask("POST", "/preview", json={"rule": {**wanted, "name": "Another"}})
        return unknown, kept.status_code, another, (await world.listed())[0]["customer_codes"]

    unknown, kept, another, codes = call(scenario)
    assert (unknown.status_code, unknown.json()["detail"]) == (another.status_code, another.json()["detail"]) == (422, svc.UNKNOWN_CUSTOMER)
    assert (kept, codes) == (200, ["GLOBEX"])


# --- the alerts -----------------------------------------------------------------------------------


def test_the_review_counts_the_alerts_whose_priority_changes():
    async def scenario(world):
        web, dc, globex, unmatched = ("web-01", 1, "hostname"), ("dc01", 2, "hostname"), ("db-eu", 3, "hostname"), ("printer", None, "none")
        ids = [
            await alert_of(world.db, "High", [web]),
            await alert_of(world.db, "Critical", [web]),  # can't go higher
            await alert_of(world.db, "Informational", [web]),  # can't go lower
            await alert_of(world.db, None, [web, dc]),
            await alert_of(world.db, "Low", [web, unmatched]),
            await alert_of(world.db, "Medium", [dc], status="IN_PROGRESS"),
            await alert_of(world.db, "Medium", [globex], customer="GLOBEX", status="PENDING_CUSTOMER"),
            await alert_of(world.db, "Medium", [globex]),  # matched before the agent moved to GLOBEX
            await alert_of(world.db, "High", [web], status="CLOSED"),
            await alert_of(world.db, "High", [unmatched]),
        ]
        still_open = [alert_id for n, alert_id in enumerate(ids) if n != 8]
        await world.found("web-01", "web")
        await world.found("dc01", "web")
        await world.found("db-eu", "web", customer="GLOBEX")
        rule_id = (await world.change(body("Web", "High", "web", enabled=False))).json()["rule_id"]
        counted = []
        for step in ("Critical", "High", "Low", "Critical", None):
            wanted = body("Web", step, "web") if step else None
            review = await world.preview(wanted, rule_id)
            before = await sql_numbers(world.db, still_open)
            await world.change(wanted, rule_id, review)
            after = await sql_numbers(world.db, still_open)
            moved = [after[alert_id] - before[alert_id] for alert_id in still_open]
            assert (review["alerts_up"], review["alerts_down"]) == (sum(m < 0 for m in moved), sum(m > 0 for m in moved)), step
            counted.append((review["alerts_up"], review["alerts_down"]))
        return counted

    counted = call(scenario)
    assert counted[0] == (6, 0) and counted[1] == (0, 6) and counted[2][1] > 0


# --- the bulk edit --------------------------------------------------------------------------------


def test_a_bulk_edit_s_review_says_what_the_rules_do_next():
    agents = [
        {"agent_id": agent_id, "customer_code": "ACME", "hostname": hostname}
        for agent_id, hostname in (("001", "web-01"), ("002", "dc01"), ("004", "sql-02"))
    ]

    async def edit(world, changes):
        answer = await world.client.post(
            "/agents/asset-context/bulk/preview",
            json={"agents": agents, "changes": changes},
            headers=as_user("ana"),
        )
        review = answer.json()["review"]
        applied = {"agents": agents, "changes": changes, "review": review["review"]}
        answer = await world.client.post("/agents/asset-context/bulk", json=applied, headers=as_user("ana"))
        assert answer.status_code == 200, answer.text
        assert answer.json()["updated"] == review["changing"]
        counts = [(f["filled"], f["replaced"], f["unchanged"], f["by_rule"]) for f in review["fields"]]
        rules = [(rule["criticality"], rule["rule"], rule["agents"]) for rule in review["rules"]]
        return counts, rules, [agent["hostname"] for agent in review["lowered"]], await world.levels()

    async def scenario(world):
        await world.rule("PCI", "Critical", "pci")
        await world.rule("Web servers", "High", "web-server")
        await world.found("web-01", "web-server=IIS")
        await world.run()
        await level(world.client, "Critical", agent_id="004")
        return [
            # sql-02 was set by hand, so its tag changes nothing.
            await edit(world, {"tags": {"add": [{"key": "PCI"}]}}),
            # Two keep the rule's level as their own from now on. sql-02's was a person's already.
            await edit(world, {"criticality": "Critical"}),
            await edit(world, {"criticality": None}),
            # A rule's level can't be cleared: Not set hands an agent to the rules.
            await edit(world, {"criticality": None}),
            await edit(world, {"tags": {"remove": [{"key": "pci"}]}}),
            await edit(world, {"criticality": "Low", "tags": {"add": [{"key": "pci"}]}}),
        ]

    tagged, kept, cleared, again, untagged, both = call(scenario)
    pci, mine = ("Critical", "PCI"), ("Critical", None)
    assert tagged == ([], [("Critical", "PCI", 2)], [], {"web-01": pci, "dc01": pci, "sql-02": mine})
    assert kept == ([(0, 0, 1, 2)], [], [], {"web-01": mine, "dc01": mine, "sql-02": mine})
    # Cleared and at once Critical again: none of them ends up lower.
    assert cleared == ([(0, 3, 0, 0)], [("Critical", "PCI", 3)], [], {"web-01": pci, "dc01": pci, "sql-02": pci})
    assert again == ([(0, 0, 0, 3)], [], [], cleared[3])
    lowered = ["dc01", "sql-02", "web-01"]
    assert untagged == ([], [(None, None, 2), ("High", "Web servers", 1)], lowered, {"web-01": ("High", "Web servers")})
    assert both == ([(2, 1, 0, 0)], [], ["web-01"], {hostname: ("Low", None) for hostname in ("web-01", "dc01", "sql-02")})


# --- the list, and who may see it ------------------------------------------------------------------


def test_the_list_says_how_many_agents_each_rule_matches_and_sets():
    async def scenario(world):
        await estate(world)
        await world.rule("Database servers", "Critical", "database", "db=Main", servers_only=True, listening_only=True)
        await world.change(body("Unused", "Low", "nothing", enabled=False))
        return (await world.ask("GET")).json()

    answer = call(scenario)
    web, databases, unused = answer["rules"]
    assert [(rule["name"], rule["enabled"], rule["matching"], rule["setting"]) for rule in (web, databases, unused)] == [
        ("Web and application servers", True, 1, 0),
        ("Database servers", True, 4, 3),
        ("Unused", False, 0, 0),
    ]
    assert databases["tags"] == [{"key": "database", "value": ""}, {"key": "db", "value": "Main"}]
    assert (databases["servers_only"], databases["listening_only"], databases["customer_scope"], databases["updated_by"]) == (
        True,
        True,
        "all",
        "admin",
    )
    assert {"key": "domain-controller", "value": ""} in answer["automatic_tags"]
    assert {"key": "public-ip", "value": ""} in answer["automatic_tags"]


def test_only_an_admin_sees_and_changes_the_rules():
    async def scenario(world):
        rule_id = await world.rule("PCI", "Critical", "pci")
        before = await world.everything()
        wanted, review = {"rule": DATABASES, "review": "x"}, {"review": "x"}

        async def every_route(who):
            return [
                await world.ask("GET", who=who),
                await world.ask("POST", "/preview", who, json={"rule": DATABASES}),
                await world.ask("POST", who=who, json=wanted),
                await world.ask("PUT", f"/{rule_id}", who, json=wanted),
                await world.ask("DELETE", f"/{rule_id}", who, params=review),
            ]

        refused = {who: await every_route(who) for who in ("ana", "ron", "nobody", "jane", "talon-analyst")}
        with patch.dict(single.SCOPES, {"ana": ["admin"]}):  # a token from before a demotion
            demoted = await every_route("ana")
        promoted = SimpleNamespace(id=6, username="talon-analyst", role_id=1)
        with patch.dict(single.SCOPES, {"talon-analyst": ["admin"]}), patch.dict(single.USERS, {"talon-analyst": promoted}):
            talon = await every_route("talon-analyst")
        return refused, demoted, talon, before == await world.everything()

    refused, demoted, talon, unchanged = call(scenario)
    assert {answer.status_code for answers in refused.values() for answer in answers} == {403}
    assert {(answer.status_code, answer.json()["detail"]) for answer in demoted} == {(403, ADMIN_ONLY)}
    assert talon[0].status_code == 200
    assert {(answer.status_code, answer.json()["detail"]) for answer in talon[1:]} == {(403, TALON_REFUSED)}
    assert unchanged


def test_portal_users_see_the_level_and_never_the_rule():
    async def scenario(world):
        await world.rule("Crown jewels", "Critical", "pci")
        await world.found("dc01", "pci")
        await world.run()
        paths = ("/agents", "/agents/002", "/customer_portal/agents", "/customer_portal/agents/002/asset-context")
        return [await world.client.get(path, headers=as_user("jane")) for path in paths]

    answers = call(scenario)
    assert [answer.status_code for answer in answers] == [200] * 4
    assert all("Critical" in answer.text and "Crown jewels" not in answer.text and "rule" not in answer.text for answer in answers)


def test_only_the_criticality_service_writes_the_rules_levels():
    mentions = {path.name for path in (single.BACKEND / "app").rglob("*.py") if "AgentRuleLevel" in path.read_text()}
    assert mentions == {"universal_models.py", "criticality.py", "criticality_rules.py"}
    reader = (single.BACKEND / "app/agents/asset_context/services/criticality_rules.py").read_text()
    assert not any(f"{verb}(AgentRuleLevel" in reader for verb in ("insert", "update", "delete", "add"))


def test_a_save_of_the_context_alone_leaves_the_rules_alone():
    async def scenario(world):
        await world.rule("PCI", "Critical", "pci")
        with patch.object(svc, "_apply", side_effect=AssertionError("nothing a rule goes by has changed")):
            saved = await save(world.client)
        return saved.status_code

    assert call(scenario) == 200


def test_the_job_never_raises():
    async def failing(_session):
        raise ConnectionError("the database is down")

    with patch.object(job, "refresh", failing):
        assert asyncio.run(job.refresh_automatic_tags()) is None
