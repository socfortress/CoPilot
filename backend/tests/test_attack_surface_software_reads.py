"""The software behind the ports and its vulnerabilities, as the lists and pages show them (#1468): the real router on a
real in-memory database, with the software as the job stores it.

Pinned here:
- a port shows what answers for each agent that counts, and how much Wazuh lists in it. All of it is only on the port's
  own page, what attackers are known to exploit first and then the likeliest to be;
- a port without a known vulnerability is one of two: nothing is listed in anything that answers there, or that isn't
  known. The answer, the filter and the overview never differ;
- nobody sees the software of an agent that has gone to another customer, or behind a port that closed, before the job
  has run again too.
"""

from datetime import timedelta
from itertools import combinations
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

import pytest
from sqlalchemy import event
from sqlalchemy import update

from app.attack_surface.models.attack_surface import AttackSurfaceAgentSoftware
from app.attack_surface.models.attack_surface import AttackSurfaceAgentVulnerability
from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceMatchSoftware
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.services import behind
from app.db.universal_models import Agents
from app.threat_intel.services import epss_scores
from app.threat_intel.services import kev_list
from tests.attack_surface_agents_support import agent
from tests.attack_surface_agents_support import cisa_lists
from tests.attack_surface_scan_support import DAY
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import Sky
from tests.attack_surface_scan_support import asset
from tests.attack_surface_scan_support import run_scans
from tests.attack_surface_scan_support import service
from tests.attack_surface_scan_support import settings
from tests.test_attack_surface_agent_reads import match
from tests.test_attack_surface_agent_reads import ports
from tests.test_attack_surface_inventory import finding

HERE, THEIRS = "192.0.2.10", "198.51.100.77"
#: CVE, its severity, its CVSS and its EPSS score.
FLAWS: Dict[str, Tuple[str, Optional[float], Optional[float]]] = {
    "CVE-2026-0001": ("critical", 9.8, 0.02),
    "CVE-2026-0002": ("high", 7.5, 0.91),
    "CVE-2026-0003": ("high", 8.8, None),
    "CVE-2026-0004": ("medium", 5.3, 0.02),
    "CVE-2026-0005": ("unrated", None, None),
}
NONE = {"critical": 0, "high": 0, "medium": 0, "low": 0, "unrated": 0}


def count(**found: int) -> Dict[str, int]:
    return {**NONE, **found}


async def software(sky: Sky, agent_row_id: int, name: str, *cves: str, code: str = "ACME", **more: Any) -> int:
    """An agent's software, with these vulnerabilities."""
    listed = [FLAWS[cve] for cve in cves]
    worst = next((severity for severity in NONE if severity in {one[0] for one in listed}), None)
    row = {
        "version": "1.0",
        "packages": [{"name": name.lower(), "version": "1.0"}],
        "severity": worst,
        "epss": max((one[2] for one in listed if one[2] is not None), default=None),
        "digest": "0" * 64,
        "checked_at": NOW,
    }
    identity = f"{name}-{agent_row_id}"
    stored = AttackSurfaceAgentSoftware(customer_code=code, agent_row_id=agent_row_id, identity=identity, name=name, **{**row, **more})
    software_id = await sky.db.add(stored)
    for cve in cves:
        severity, cvss, _ = FLAWS[cve]
        said = {"package_name": name.lower(), "package_version": "1.0", "fixed_in": "1.1", "description": f"About {cve}"}
        await sky.db.add(
            AttackSurfaceAgentVulnerability(software_id=software_id, cve=cve, severity=severity, cvss=cvss, detected_at=NOW, **said),
        )
    return software_id


async def answers(sky: Sky, match_id: int, *software_ids: Optional[int], method: str = "name", **more: Any) -> None:
    """What answers for a match. None is software that isn't known."""
    for software_id in software_ids:
        said = {"method": method, "evidence": {"process": "nginx"}} if software_id else {"problem": "no_package"}
        await sky.db.add(AttackSurfaceMatchSoftware(match_id=match_id, software_id=software_id, **{**said, **more}))


def with_scores(monkeypatch):
    """What runs a scenario: with today's EPSS scores, or with none. And with these vulnerabilities on CISA's list, each with
    whether ransomware used it, or without the list. MinIO can be asked for both, so no transaction may be open then."""

    def run(scenario, scores=True, exploited: Optional[Dict[str, bool]] = {}, released=NOW - DAY):
        async def with_files(sky):
            async def current():
                sky.db.check_idle()
                known = {epss_scores.cve_key(cve): (score, 0.5) for cve, (_, _, score) in FLAWS.items() if score is not None}
                return epss_scores.EpssScores("2026-12-21", known) if scores else None

            async def known():
                sky.db.check_idle()
                return cisa_lists(exploited, released)

            monkeypatch.setattr(epss_scores, "current", current)
            monkeypatch.setattr(kev_list, "current", known)
            await scenario(sky)

        return run_scans(with_files, monkeypatch)

    return run


@pytest.fixture
def run(monkeypatch):
    return with_scores(monkeypatch)


async def web_server(sky: Sky) -> None:
    """A web server on two ports: NGINX, and beside it on the first one an application. A second agent answers there
    too, a third could, and GLOBEX has one of its own."""
    await sky.db.add(settings(), settings("GLOBEX"))
    here, theirs = await sky.db.add(asset(HERE)), await sky.db.add(asset(THEIRS, code="GLOBEX"))
    for row in (service(here, 443, name="https"), service(here, 80, name="http"), service(theirs, 443, "GLOBEX", name="https")):
        await sky.db.add(row)
    await sky.db.add(agent(1, "web-01"), agent(2, "web-02"), agent(3, "web-03"), agent(4, "their-01", "GLOBEX"))
    for row in (match(1, 1), match(1, 2), match(1, 3, "suggested"), match(2, 1), match(3, 4, code="GLOBEX")):
        await sky.db.add(row)
    nginx = await software(sky, 1, "NGINX", "CVE-2026-0002", "CVE-2026-0004")
    shop = await software(sky, 1, "Shop", "CVE-2026-0001", "CVE-2026-0002", "CVE-2026-0003", "CVE-2026-0005")
    await answers(sky, 1, shop, nginx)
    await answers(sky, 4, nginx)
    await answers(sky, 2, None)
    await answers(sky, 5, await software(sky, 4, "NGINX", "CVE-2026-0001", code="GLOBEX"))


async def listed(sky: Sky, query: str = "", who: str = "admin") -> Dict[Tuple[str, int], Any]:
    answer = await sky.world.ok("GET", f"/services?{query}", who=who)
    assert answer["total"] == len(answer["services"])
    return {(row["asset"]["value"], row["port"]): row for row in answer["services"]}


# --- a port and its software ------------------------------------------------------------------------------


def test_a_port_shows_what_answers_for_its_agents(run):
    async def scenario(sky):
        await web_server(sky)
        https = (await listed(sky, who="ana"))[(HERE, 443)]
        first, second, suggested = https["agents"]
        assert [agent["agent"]["hostname"] for agent in https["agents"]] == ["web-01", "web-02", "web-03"]
        assert [found["name"] for found in first["software"]] == ["Shop", "NGINX"]
        assert first["software"][1] == {
            "id": 1,
            "name": "NGINX",
            "version": "1.0",
            "packages": [{"name": "nginx", "version": "1.0"}],
            "method": "name",
            "evidence": {"process": "nginx"},
            "problem": None,
            "vulnerabilities": count(high=1, medium=1),
            "epss": 0.91,
            "checked_at": "2026-12-21T03:00:00Z",
            "listed": None,
        }
        assert second["software"] == [
            dict.fromkeys(("id", "name", "version", "packages", "method", "epss", "checked_at", "listed"))
            | {"evidence": {}, "problem": "no_package", "vulnerabilities": NONE},
        ]
        assert suggested["software"] == []
        # CVE-2026-0002 is in both, and counts once.
        assert https["vulnerabilities"] == count(critical=1, high=2, medium=1, unrated=1)
        assert (https["vulnerable"], https["epss"]) == ("listed", 0.91)

        # The same on the port's own page, but for all of it, and on its asset's.
        own = (await sky.world.ok("GET", "/ACME/services/1", who="rita"))["service"]
        for found in [one for match in own["agents"] for one in match["software"]]:
            found["listed"] = None
        assert {name: own[name] for name in ("agents", "vulnerabilities", "vulnerable", "epss")} == {
            name: https[name] for name in ("agents", "vulnerabilities", "vulnerable", "epss")
        }
        await sky.db.add(finding(1, 1, "admin_panel", "medium"))
        page = (await sky.world.ok("GET", "/ACME/assets/1", who="rita"))["asset"]
        assert {row["port"]: row["agents"] for row in page["services"]}[443] == https["agents"]
        assert page["findings"][0]["agents"] == https["agents"]

    run(scenario)


def test_a_port_s_own_page_lists_them_all(run, monkeypatch):
    monkeypatch.setitem(FLAWS, "CVE-2026-0005", ("unrated", None, 0.0))

    async def scenario(sky):
        await web_server(sky)
        shop, nginx = (await sky.world.ok("GET", "/ACME/services/1", who="rita"))["service"]["agents"][0]["software"]
        # The highest score first. One without a score isn't one with a score of 0.
        assert [(one["cve"], one["epss"]) for one in shop["listed"]] == [
            ("CVE-2026-0002", 0.91),
            ("CVE-2026-0001", 0.02),
            ("CVE-2026-0005", 0.0),
            ("CVE-2026-0003", None),
        ]
        assert [one["cve"] for one in nginx["listed"]] == ["CVE-2026-0002", "CVE-2026-0004"]
        assert nginx["listed"][0] == {
            "cve": "CVE-2026-0002",
            "severity": "high",
            "cvss": 7.5,
            "epss": 0.91,
            "kev": None,
            "package_name": "nginx",
            "package_version": "1.0",
            "fixed_in": "1.1",
            "description": "About CVE-2026-0002",
            "detected_at": "2026-12-21T03:00:00Z",
        }

    run(scenario)


def test_what_attackers_are_known_to_exploit_comes_first_there(run, monkeypatch):
    """Without a score too, so that a long list never leaves it out."""
    monkeypatch.setattr(behind, "MAX_LISTED", 3)

    async def scenario(sky):
        await web_server(sky)
        shop, nginx = (await sky.world.ok("GET", "/ACME/services/1", who="rita"))["service"]["agents"][0]["software"]
        assert [(one["cve"], one["epss"], one["kev"]) for one in shop["listed"]] == [
            ("CVE-2026-0001", 0.02, {"added": "2026-12-01", "ransomware": False}),
            ("CVE-2026-0003", None, {"added": "2026-12-01", "ransomware": True}),
            ("CVE-2026-0002", 0.91, None),
        ]
        assert [(one["cve"], one["kev"]) for one in nginx["listed"]] == [("CVE-2026-0002", None), ("CVE-2026-0004", None)]

    run(scenario, exploited={"CVE-2026-0001": False, "CVE-2026-0003": True})


@pytest.mark.parametrize("exploited, days, recent", [({}, 29, True), ({}, 30, False), (None, 0, False)])
def test_a_port_says_when_cisa_s_list_is_old_or_missing(run, exploited, days, recent):
    async def scenario(sky):
        await web_server(sky)
        clean = await sky.db.add(service(1, 8443, name="https"))
        await answers(sky, await sky.db.add(match(clean, 2)), await software(sky, 2, "NGINX"))
        said = {port: (await sky.world.ok("GET", f"/ACME/services/{port}", who="rita"))["service"]["has_kev"] for port in (1, clean)}
        # Nothing is listed on the second one that could be on it.
        assert said == {1: recent, clean: True}

    run(scenario, exploited=exploited, released=NOW - days * DAY)


def test_without_scores_the_worst_come_first(run):
    async def scenario(sky):
        await web_server(sky)
        shop, _ = (await sky.world.ok("GET", "/ACME/services/1"))["service"]["agents"][0]["software"]
        cves = ["CVE-2026-0001", "CVE-2026-0003", "CVE-2026-0002", "CVE-2026-0005"]
        assert [(one["cve"], one["epss"]) for one in shop["listed"]] == [(cve, None) for cve in cves]

    run(scenario, scores=False)


def test_a_very_long_list_ends_somewhere(run, monkeypatch):
    monkeypatch.setattr(behind, "MAX_LISTED", 2)

    async def scenario(sky):
        await web_server(sky)
        shop, _ = (await sky.world.ok("GET", "/ACME/services/1"))["service"]["agents"][0]["software"]
        assert [one["cve"] for one in shop["listed"]] == ["CVE-2026-0002", "CVE-2026-0001"]
        assert shop["vulnerabilities"] == count(critical=1, high=2, unrated=1)

    run(scenario)


# --- whether a port is vulnerable ---------------------------------------------------------------------------

#: What an agent that counts can have on a port, and what that says.
ONE = {
    "not looked at yet": "unknown",
    "not known": "unknown",
    "nothing listed at all": "unknown",
    "clean": "none",
    "clean, as far as it is known": "unknown",
    "low": "listed",
    "critical": "listed",
    "critical, as far as it is known": "listed",
}


async def add_agent(sky: Sky, row_id: int, service_id: int, has: str) -> None:
    await sky.db.add(agent(row_id, f"agent-{row_id}"))
    match_id = await sky.db.add(match(service_id, row_id, "suggested" if has == "suggested" else "matched"))
    if has == "not known":
        await answers(sky, match_id, None)
    elif has == "nothing listed at all":
        await answers(sky, match_id, await software(sky, row_id, "NGINX", problem="no_data"))
    elif has in ONE and has != "not looked at yet":
        cves = {"critical": ["CVE-2026-0001"], "low": ["CVE-2026-0005"]}.get(has.partition(",")[0], [])
        await answers(sky, match_id, await software(sky, row_id, "NGINX", *cves), *([None] if "as far as" in has else []))


def test_every_port_with_an_agent_that_counts_is_vulnerable_or_not_or_not_known(run):
    """One agent, or two of them: the answer, the filter and the overview say the same."""

    async def scenario(sky):
        await sky.db.add(settings())
        here = await sky.db.add(asset(HERE))
        cases = [(), ("suggested",), *((one,) for one in ONE), *combinations(ONE, 2)]
        for number, agents in enumerate(cases, 1):
            service_id = await sky.db.add(service(here, number))
            for i, has in enumerate(agents):
                await add_agent(sky, 10 * number + i, service_id, has)

        def expected(agents) -> Optional[str]:
            said = {ONE[has] for has in agents if has in ONE}
            return next((state for state in ("listed", "unknown", "none") if state in said), None)

        rows = await listed(sky, "limit=100")
        told = {number: rows[(HERE, number)]["vulnerable"] for number in range(1, len(cases) + 1)}
        assert told == {number: expected(agents) for number, agents in enumerate(cases, 1)}
        assert set(told.values()) == {None, "listed", "unknown", "none"}

        async def filtered(value: str) -> List[int]:
            return sorted(port for _, port in await listed(sky, f"limit=100&vulnerable={value}"))

        assert await filtered("any") == [number for number, state in told.items() if state == "listed"]
        assert await filtered("none") == [number for number, state in told.items() if state == "none"]
        assert await filtered("unknown") == [number for number, state in told.items() if state == "unknown"]
        critical = [number for number, agents in enumerate(cases, 1) if any(has.startswith("critical") for has in agents)]
        assert await filtered("critical") == await filtered("high") == critical
        (line,) = (await sky.world.ok("GET", "/overview?customer_codes=ACME"))["customers"]
        assert line["vulnerable_ports"] == count(critical=len(critical), unrated=len(await filtered("any")) - len(critical))

    run(scenario)


async def shops(sky: Sky) -> None:
    """Ports of one agent, each with software of its own."""
    await sky.db.add(settings())
    here = await sky.db.add(asset(HERE))
    await sky.db.add(agent(1, "web-01"))
    for port, cves in ((1, ()), (2, ("CVE-2026-0005",)), (3, ("CVE-2026-0004",)), (4, ("CVE-2026-0002",)), (5, ("CVE-2026-0003",))):
        service_id = await sky.db.add(service(here, port))
        await answers(sky, await sky.db.add(match(service_id, 1)), await software(sky, 1, f"Shop {port}", *cves))
    both = await sky.db.add(match(await sky.db.add(service(here, 6)), 1))
    await answers(sky, both, 3, await software(sky, 1, "Shop 6", "CVE-2026-0001"))
    await sky.db.add(service(here, 7), service(here, 8, state="gone", gone_at=NOW))


@pytest.mark.parametrize(
    "query, expected",
    [
        ("vulnerable=critical", [6]),
        ("vulnerable=high", [4, 5, 6]),
        ("vulnerable=any", [2, 3, 4, 5, 6]),
        ("vulnerable=none", [1]),
        ("vulnerable=unknown", []),
        ("vulnerable=high&agent=none", []),
        ("q=shop 4", [4]),
        ("q=SHOP", [1, 2, 3, 4, 5, 6]),
        ("q=cve-2026-0002", [4]),
        ("q=CVE-2026-000", [2, 3, 4, 5, 6]),
        ("q=2026-0002", []),
        ("q=CVE-%25", []),
        ("q=CVE-2026_", []),
    ],
)
def test_ports_are_found_by_their_vulnerabilities(run, query, expected):
    async def scenario(sky):
        await shops(sky)
        assert [port for _, port in await ports(sky, query)] == expected

    run(scenario)


def test_a_whole_cve_finds_that_one_only(run, monkeypatch):
    """Its number has four digits at least. Fewer are the beginning of one."""
    monkeypatch.setitem(FLAWS, "CVE-2026-00021", ("low", 3.1, None))

    async def scenario(sky):
        await shops(sky)
        await answers(sky, 1, await software(sky, 1, "Shop 1, again", "CVE-2026-00021"))
        found = {part: [port for _, port in await ports(sky, f"q={part}")] for part in ("cve-2026-0002", "CVE-2026-00021", "CVE-2026-002")}
        assert found == {"cve-2026-0002": [4], "CVE-2026-00021": [1], "CVE-2026-002": []}
        assert [port for _, port in await ports(sky, "q=CVE-2026-000")] == [1, 2, 3, 4, 5, 6]

    run(scenario)


def test_the_likeliest_to_be_exploited_come_first(run):
    async def scenario(sky):
        await shops(sky)

        async def ordered(query: str = "") -> List[int]:
            answer = await sky.world.ok("GET", f"/services?sort=vulnerability{query}")
            assert answer["total"] == 7
            return [row["port"] for row in answer["services"]]

        # 3 and 6 have the same score, and 6 the worse severity. Then those without a score, and those without any.
        assert await ordered() == [4, 6, 3, 5, 2, 1, 7]
        assert [await ordered(f"&limit=3&offset={offset}") for offset in (0, 3, 6)] == [[4, 6, 3], [5, 2, 1], [7]]

    run(scenario)


# --- another customer's ---------------------------------------------------------------------------------


def test_software_is_shown_with_its_own_customer_s_agents_only(run):
    async def scenario(sky):
        await web_server(sky)
        assert await ports(sky, "vulnerable=any", who="ana") == [(HERE, 80), (HERE, 443)]
        assert await ports(sky, "q=CVE-2026-0001", who="ana") == [(HERE, 443)]
        assert await ports(sky, "vulnerable=any&customer_codes=GLOBEX", who="ana") == []
        overview = (await sky.world.ok("GET", "/overview"))["customers"]
        assert [line["vulnerable_ports"] for line in overview] == [count(critical=1, high=1), count(critical=1)]

        # The job hasn't run since its agent went to another customer.
        await sky.db.run(update(Agents).where(Agents.id == 1).values(customer_code="GLOBEX"))
        left = await listed(sky, "customer_codes=ACME")
        assert {port: (row["vulnerable"], row["epss"], row["vulnerabilities"]) for (_, port), row in left.items()} == {
            443: ("unknown", None, NONE),
            80: (None, None, NONE),
        }
        assert "Shop" not in str(left) and "Shop" not in str(await sky.world.ok("GET", "/ACME/services/1"))
        assert await ports(sky, "vulnerable=any") == [(THEIRS, 443)]
        assert await ports(sky, "q=Shop") == []
        overview = (await sky.world.ok("GET", "/overview"))["customers"]
        assert [line["vulnerable_ports"] for line in overview] == [NONE, count(critical=1)]
        order = await sky.world.ok("GET", "/services?sort=vulnerability")
        assert [(row["asset"]["value"], row["port"]) for row in order["services"]] == [(THEIRS, 443), (HERE, 80), (HERE, 443)]

    run(scenario)


def test_a_port_that_closed_has_none_any_more(run):
    async def scenario(sky):
        await web_server(sky)
        await sky.db.run(update(AttackSurfaceService).where(AttackSurfaceService.id == 1).values(state="gone", gone_at=NOW))
        (closed,) = (await listed(sky, "state=gone")).values()
        assert (closed["agents"], closed["vulnerable"], closed["vulnerabilities"], closed["epss"]) == ([], None, NONE, None)
        assert await ports(sky, "state=gone&vulnerable=any") == []
        (acme, _) = (await sky.world.ok("GET", "/overview"))["customers"]
        assert acme["vulnerable_ports"] == count(high=1)

    run(scenario)


def test_an_asset_out_of_scope_isn_t_counted(run):
    async def scenario(sky):
        await web_server(sky)
        await sky.db.run(update(AttackSurfaceAsset).where(AttackSurfaceAsset.id == 1).values(scope="dismissed"))
        (acme, _) = (await sky.world.ok("GET", "/overview"))["customers"]
        assert acme["vulnerable_ports"] == NONE
        assert await ports(sky, "vulnerable=any&customer_codes=ACME") == []

    run(scenario)


# --- how much is read ------------------------------------------------------------------------------------


def test_a_long_list_takes_no_more_queries_than_a_short_one(run):
    async def scenario(sky):
        await sky.db.add(settings())
        here = await sky.db.add(asset(HERE))
        await sky.db.add(agent(1, "web-01"))
        nginx = await software(sky, 1, "NGINX", *FLAWS)

        async def add(count: int, first: int) -> None:
            for port in range(first, first + count):
                await answers(sky, await sky.db.add(match(await sky.db.add(service(here, port)), 1)), nginx)

        async def queries(path: str) -> int:
            sent: List[str] = []
            note = lambda _connection, _cursor, statement, *_: sent.append(statement)  # noqa: E731
            event.listen(sky.db.engine.sync_engine, "before_cursor_execute", note)
            try:
                await sky.world.ok("GET", path)
            finally:
                event.remove(sky.db.engine.sync_engine, "before_cursor_execute", note)
            return len(sent)

        await add(1, 1)
        few = [await queries("/services?limit=200"), await queries("/ACME/assets/1"), await queries("/overview")]
        await add(99, 2)
        assert [await queries("/services?limit=200"), await queries("/ACME/assets/1"), await queries("/overview")] == few

    run(scenario)


def test_how_old_an_answer_is(run):
    """The page says so when Wazuh couldn't be read for days."""

    async def scenario(sky):
        await web_server(sky)
        checked = update(AttackSurfaceAgentSoftware).where(AttackSurfaceAgentSoftware.id == 1)
        await sky.db.run(checked.values(checked_at=NOW - timedelta(days=4)))
        (nginx,) = (await listed(sky))[(HERE, 80)]["agents"][0]["software"]
        assert nginx["checked_at"] == "2026-12-17T03:00:00Z"

    run(scenario)
