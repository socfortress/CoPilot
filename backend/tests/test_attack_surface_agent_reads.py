"""The agents behind the ports, as the lists and pages show them (#1468): the real router on a real in-memory
database, with matches as the job stores them.

Pinned here:
- a port shows its agents with why, those that count first, and an exposure shows its port's;
- every open port is one of three: its agent is known, waits for a person, or isn't known at all. The filter and the
  overview count alike;
- an agent's own page finds its ports, by id and host name together: two customers' agents can share an id;
- nobody sees an agent that has gone to another customer, or one behind a port that closed, before the job has run
  again too.
"""

from typing import Any
from typing import List

import pytest
from sqlalchemy import update

from app.attack_surface.models.attack_surface import AttackSurfaceAgentMatch
from app.db.universal_models import Agents
from tests.attack_surface_agents_support import agent
from tests.attack_surface_scan_support import DAY
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import Sky
from tests.attack_surface_scan_support import asset
from tests.attack_surface_scan_support import job
from tests.attack_surface_scan_support import name
from tests.attack_surface_scan_support import run_scans
from tests.attack_surface_scan_support import service
from tests.attack_surface_scan_support import settings
from tests.test_attack_surface_inventory import finding


def match(
    service_id: int,
    agent_row_id: int,
    state: str = "matched",
    method: str = "address",
    code: str = "ACME",
) -> AttackSurfaceAgentMatch:
    return AttackSurfaceAgentMatch(
        customer_code=code,
        service_id=service_id,
        agent_row_id=agent_row_id,
        state=state,
        method=method,
        evidence={"address": "192.0.2.10"},
        matched_at=NOW - DAY,
        confirmed_at=NOW,
    )


async def stock(sky: Sky) -> None:
    """ACME: a port with its agent, one that waits for a person, one with both, one with nobody, one that closed since
    the job ran, and a website. GLOBEX has an agent with the same Wazuh id."""
    await sky.db.add(settings(), settings("GLOBEX"), job("scan"))
    here = await sky.db.add(asset("192.0.2.10"))
    website = await sky.db.add(name("www.example.com", "192.0.2.10"))
    theirs = await sky.db.add(asset("198.51.100.77", code="GLOBEX"))
    dismissed = await sky.db.add(asset("203.0.113.9", scope="dismissed"))
    for row in (
        service(here, 443, name="http", product="nginx", host_name="web-01", host_name_source="ntlm"),
        service(here, 3389, name="ms-wbt-server"),
        service(here, 22, name="ssh"),
        service(here, 8080, name="http"),
        service(website, 443, name="http"),
        service(theirs, 443, "GLOBEX", name="http"),
        service(dismissed, 443, name="http"),
        service(here, 25, state="gone", gone_at=NOW - DAY),
    ):
        await sky.db.add(row)
    await sky.db.add(agent(1, "web-01", criticality="Critical", critical_asset=True), agent(2, "ts-01"), agent(3, "dc-01"))
    await sky.db.add(agent(4, "web-04", "GLOBEX", agent_id="001"))
    await sky.db.add(
        match(1, 1),
        match(2, 3, "suggested", "connects_from"),
        match(2, 2, "suggested", "connects_from"),
        match(3, 3, "suggested", "same_address"),
        match(3, 1),
        match(5, 1),
        match(6, 4, code="GLOBEX"),
        match(7, 2),
        match(8, 1),
    )
    await sky.db.add(finding(here, 2, "rdp_exposed", "high"), finding(here, 1, "weak_tls", "low", status="resolved", resolved_at=NOW))
    await sky.db.add(finding(here, 1, "admin_panel", "medium"))


async def ports(sky: Sky, query: str = "", who: str = "admin") -> List[Any]:
    """The listed ports: asset and number."""
    answer = await sky.world.ok("GET", f"/services?{query}", who=who)
    assert answer["total"] == len(answer["services"])
    return sorted((row["asset"]["value"], row["port"]) for row in answer["services"])


def names(agents: List[Any]) -> List[Any]:
    return [(found["agent"]["hostname"], found["state"]) for found in agents]


# --- a port and its agents ------------------------------------------------------------------------------


def test_a_port_shows_its_agents_and_why(monkeypatch):
    async def scenario(sky):
        await stock(sky)
        listed = (await sky.world.ok("GET", "/services?customer_codes=ACME", who="ana"))["services"]
        by_port = {(row["asset"]["value"], row["port"]): row for row in listed}
        web = by_port[("192.0.2.10", 443)]
        assert web["agents"] == [
            {
                "agent": {
                    "agent_id": "001",
                    "hostname": "web-01",
                    "os": "Microsoft Windows Server 2022",
                    "criticality": "Critical",
                    "last_seen": "2026-12-21T03:00:00Z",
                },
                "state": "matched",
                "method": "address",
                "evidence": {"address": "192.0.2.10"},
                "matched_at": "2026-12-20T03:00:00Z",
                "confirmed_at": "2026-12-21T03:00:00Z",
                "software": [],
            },
        ]
        assert (web["host_name"], web["host_name_source"]) == ("web-01", "ntlm")
        assert web["open_findings"] == {"critical": 0, "high": 0, "medium": 1, "low": 0, "informational": 0}
        # Those that count come first, and then by name.
        assert names(by_port[("192.0.2.10", 22)]["agents"]) == [("web-01", "matched"), ("dc-01", "suggested")]
        assert names(by_port[("192.0.2.10", 3389)]["agents"]) == [("dc-01", "suggested"), ("ts-01", "suggested")]
        assert by_port[("192.0.2.10", 8080)]["agents"] == []

        # The same on the port's own page and on its asset's.
        own = (await sky.world.ok("GET", "/ACME/services/1", who="rita"))["service"]
        assert (own["agents"], own["open_findings"]) == (web["agents"], web["open_findings"])
        page = (await sky.world.ok("GET", "/ACME/assets/1", who="rita"))["asset"]
        assert {row["port"]: names(row["agents"]) for row in page["services"] if row["agents"]} == {
            22: [("web-01", "matched"), ("dc-01", "suggested")],
            443: [("web-01", "matched")],
            3389: [("dc-01", "suggested"), ("ts-01", "suggested")],
        }
        assert {row["rule"]: names(row["agents"]) for row in page["findings"]} == {
            "rdp_exposed": [("dc-01", "suggested"), ("ts-01", "suggested")],
            "admin_panel": [("web-01", "matched")],
            "weak_tls": [("web-01", "matched")],
        }

    run_scans(scenario, monkeypatch)


def test_an_exposure_shows_its_port_s_agents(monkeypatch):
    async def scenario(sky):
        await stock(sky)
        found = (await sky.world.ok("GET", "/findings", who="ana"))["findings"]
        assert {row["rule"]: names(row["agents"]) for row in found} == {
            "rdp_exposed": [("dc-01", "suggested"), ("ts-01", "suggested")],
            "admin_panel": [("web-01", "matched")],
        }
        # Found by the server's name too.
        for query, rules in (
            ("web-0", ["admin_panel"]),
            ("TS-01", ["rdp_exposed"]),
            ("192.0.2", ["admin_panel", "rdp_exposed"]),
            ("%", []),
        ):
            answer = await sky.world.ok("GET", f"/findings?q={query}")
            assert sorted(row["rule"] for row in answer["findings"]) == rules, query
            assert (answer["total"], sum(answer["severities"].values())) == (len(rules), len(rules))

    run_scans(scenario, monkeypatch)


# --- filters and counts ---------------------------------------------------------------------------------

HERE, WWW, THEIRS = "192.0.2.10", "www.example.com", "198.51.100.77"


@pytest.mark.parametrize(
    "query, expected",
    [
        ("agent=matched", [(HERE, 22), (HERE, 443), (THEIRS, 443), (WWW, 443)]),
        ("agent=suggested", [(HERE, 3389)]),
        ("agent=none", [(HERE, 8080)]),
        ("agent=none&agent=suggested", [(HERE, 3389), (HERE, 8080)]),
        ("agent_id=001&hostname=web-01", [(HERE, 22), (HERE, 443), (WWW, 443)]),
        ("agent_id=003&hostname=dc-01", [(HERE, 22), (HERE, 3389)]),
        ("agent_id=003&hostname=dc-01&agent=suggested", [(HERE, 3389)]),
        ("agent_id=003&hostname=web-01", []),
        ("agent_id=001&customer_codes=GLOBEX", [(THEIRS, 443)]),
        ("q=TS-0", [(HERE, 3389)]),
        ("q=nginx", [(HERE, 443)]),
        ("q=_", []),
        ("state=gone&agent=matched&agent=suggested", []),
        ("state=gone&agent=none", [(HERE, 25)]),
        ("state=gone&agent_id=001&hostname=web-01", []),
        ("state=gone&q=web-0", []),
    ],
)
def test_ports_are_found_by_their_agent(query, expected, monkeypatch):
    async def scenario(sky):
        await stock(sky)
        assert await ports(sky, query) == expected

    run_scans(scenario, monkeypatch)


def test_the_overview_counts_what_the_filter_lists(monkeypatch):
    async def scenario(sky):
        await stock(sky)
        acme, globex = (await sky.world.ok("GET", "/overview"))["customers"]
        for line, code in ((acme, "ACME"), (globex, "GLOBEX")):
            assert line["open_ports"] == len(await ports(sky, f"customer_codes={code}"))
            assert line["ports_matched"] == len(await ports(sky, f"customer_codes={code}&agent=matched"))
            assert line["ports_suggested"] == len(await ports(sky, f"customer_codes={code}&agent=suggested"))
        assert (acme["ports_matched"], acme["ports_suggested"], acme["open_ports"], acme["exposed_agents"]) == (3, 1, 5, 1)
        assert (globex["ports_matched"], globex["ports_suggested"], globex["exposed_agents"]) == (1, 0, 1)

    run_scans(scenario, monkeypatch)


# --- another customer's ---------------------------------------------------------------------------------


def test_an_agent_that_went_to_another_customer_is_shown_to_neither(monkeypatch):
    async def scenario(sky):
        await stock(sky)
        await sky.db.run(update(Agents).where(Agents.id == 1).values(customer_code="GLOBEX"))
        assert "web-01" not in str((await sky.world.ok("GET", "/ACME/services/1"))["service"]["agents"])
        assert await ports(sky, "agent=matched") == [(THEIRS, 443)]
        assert await ports(sky, "agent=none") == [(HERE, 443), (HERE, 8080), (WWW, 443)]
        assert await ports(sky, "q=web-01") == await ports(sky, "agent_id=001&hostname=web-01") == []
        acme, globex = (await sky.world.ok("GET", "/overview"))["customers"]
        assert (acme["ports_matched"], acme["exposed_agents"], globex["exposed_agents"]) == (0, 0, 1)
        page = (await sky.world.ok("GET", "/ACME/assets/1"))["asset"]
        assert "web-01" not in str([page["findings"], [row["agents"] for row in page["services"]]])

    run_scans(scenario, monkeypatch)


def test_analysts_find_their_own_customers_ports_only(monkeypatch):
    async def scenario(sky):
        await stock(sky)
        assert await ports(sky, "agent_id=001", who="ana") == [(HERE, 22), (HERE, 443), (WWW, 443)]
        assert await ports(sky, "agent_id=001&customer_codes=GLOBEX", who="ana") == []

    run_scans(scenario, monkeypatch)
