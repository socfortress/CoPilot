"""What to fix first, as the page shows it (#1468): the real route on a real in-memory database. ``test_attack_surface_fix_rules``
has the order itself.

Pinned here:
- exposures and vulnerable software are in one list, a row for each thing to fix on a server, with where it is, whose agent that
  is and why it is that urgent;
- what is on CISA's list of known exploited vulnerabilities counts at once, and is what a row names then. An old list still
  does, and the page says so;
- a server that is Critical only because it faces the internet isn't raised for it: everything here does;
- a search finds a server only where the row then names it, and shows it with its port first;
- what CoPilot can't tell about is counted, and is the same ports that the list of services calls unknown;
- nobody sees anything of another customer's, or of what isn't there any more, before the jobs have run again too;
- a longer list takes no more queries, and nothing is held while MinIO is asked for the scores and the list;
- MySQL is told in which order to read the tables, for this list and those of the ports and findings.
"""

import re
from typing import Any
from typing import Dict
from typing import List

import pytest
from sqlalchemy import event
from sqlalchemy import update
from sqlalchemy.dialects import mysql
from sqlalchemy.sql import visitors
from sqlalchemy.sql.selectable import Exists
from sqlalchemy.sql.selectable import Join
from sqlalchemy.sql.selectable import Select
from sqlmodel import SQLModel

from app.agents.asset_context.services import criticality_rules
from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.services import fixes
from app.attack_surface.services.behind import is_that_cve
from app.attack_surface.services.exposure import RULES
from app.attack_surface.services.scope import UNDECLARED_DOMAIN
from app.db.universal_models import AgentAssetTag
from app.db.universal_models import AgentAutomaticTag
from app.db.universal_models import Agents
from app.db.universal_models import CriticalityRule
from tests.attack_surface_agents_support import agent
from tests.attack_surface_agents_support import asset
from tests.attack_surface_scan_support import DAY
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import Sky
from tests.attack_surface_scan_support import name
from tests.attack_surface_scan_support import service
from tests.attack_surface_scan_support import settings
from tests.test_attack_surface_agent_reads import match
from tests.test_attack_surface_inventory import finding
from tests.test_attack_surface_software_reads import FLAWS
from tests.test_attack_surface_software_reads import answers
from tests.test_attack_surface_software_reads import count
from tests.test_attack_surface_software_reads import software
from tests.test_attack_surface_software_reads import with_scores

HERE, HERE_V6, THERE, THEIRS = "192.0.2.10", "2001:db8::10", "192.0.2.20", "198.51.100.77"
SHA = "ab" * 32


@pytest.fixture
def run(monkeypatch):
    return with_scores(monkeypatch)


async def port(sky: Sky, asset_id: int, number: int, *agents: int, code: str = "ACME", state: str = "matched", **more: Any) -> int:
    """An open port, with these agents."""
    service_id = await sky.db.add(service(asset_id, number, code, **more))
    for row_id in agents:
        await sky.db.add(match(service_id, row_id, state, code=code))
    return service_id


async def expose(sky: Sky, service_id: int, rule: str, severity: str = "high", **more: Any) -> int:
    (row,) = await sky.db.rows(AttackSurfaceService, AttackSurfaceService.id == service_id)
    return await sky.db.add(finding(row.asset_id, service_id, rule, severity, row.customer_code, **more))


async def office(sky: Sky) -> Dict[str, int]:
    """ACME's web server at three places, a computer that nobody knows, and GLOBEX's own. The ids of its ports."""
    await sky.db.add(settings(), settings("GLOBEX"))
    await sky.db.add(agent(1, "web-01", criticality="High"), agent(2, "files-01"), agent(3, "their-01", "GLOBEX"))
    here, v6 = await sky.db.add(asset(HERE)), await sky.db.add(asset(HERE_V6))
    www = await sky.db.add(name("www.example.com", HERE, triage_status="investigating", triage_assignee="rita"))
    there, theirs = await sky.db.add(asset(THERE)), await sky.db.add(asset(THEIRS, code="GLOBEX"))
    ids = {
        "https": await port(sky, here, 443, 1, tls_cert_sha256=SHA),
        "https6": await port(sky, v6, 443, 1),
        "www": await port(sky, www, 443, 1, tls_cert_sha256=SHA),
        "rdp": await port(sky, there, 3389, 2, state="suggested"),
        "theirs": await port(sky, theirs, 443, 3, code="GLOBEX"),
    }
    for where in ("https", "https6", "www"):
        await expose(sky, ids[where], "weak_tls", "medium", evidence={"port": 443, "offers": ["TLS 1.0"]})
    await expose(sky, ids["rdp"], "exposed_rdp", evidence={"port": 3389})
    await expose(sky, ids["theirs"], "exposed_database")
    nginx = await software(sky, 1, "NGINX", "CVE-2026-0002", "CVE-2026-0004")
    # The matches are numbered as their ports are.
    for match_id in (1, 2, 3):
        await answers(sky, match_id, nginx)
    await answers(sky, 5, await software(sky, 3, "NGINX", "CVE-2026-0001", code="GLOBEX"))
    return ids


async def listed(sky: Sky, query: str = "", who: str = "admin") -> List[Any]:
    answer = await sky.world.ok("GET", f"/fixes?{query}", who=who)
    assert answer["total"] == len(answer["fixes"])
    return answer["fixes"]


def called(row: Any) -> str:
    return row["rule"] or " and ".join(row["software"]["names"])


def brief(rows: List[Any]) -> List[Any]:
    return [(row["priority"], called(row), row["customer_code"]) for row in rows]


def where(row: Any) -> List[Any]:
    return [(place["asset"]["value"], place["port"]) for place in row["places"]]


# --- the list ---------------------------------------------------------------------------------------------


def test_exposures_and_vulnerable_software_are_in_one_list(run):
    async def scenario(sky):
        await office(sky)
        rows = await listed(sky)
        assert brief(rows) == [
            ("P1", "NGINX", "ACME"),  # a score of 91 %
            ("P2", "exposed_rdp", "ACME"),
            ("P2", "exposed_database", "GLOBEX"),
            ("P2", "NGINX", "GLOBEX"),  # a critical vulnerability, with a score of 2 %
            ("P3", "weak_tls", "ACME"),
        ]
        assert [row["customer_name"] for row in rows] == ["Acme Corp", "Acme Corp", "Globex", "Globex", "Acme Corp"]
        assert brief(await listed(sky, "customer_codes=GLOBEX")) == [("P2", "exposed_database", "GLOBEX"), ("P2", "NGINX", "GLOBEX")]
        assert (await sky.world.ok("GET", "/fixes"))["has_epss"] is True

    run(scenario)


def test_what_an_exposure_shows(run):
    async def scenario(sky):
        ids = await office(sky)
        row = (await listed(sky))[-1]
        assert row["rule"] == "weak_tls"
        assert (row["title"], row["remediation"]) == RULES["weak_tls"][:2]
        assert (row["kind"], row["severity"], row["epss"], row["software"]) == ("exposure", "medium", None, None)
        assert (row["start"], row["basis"], row["change"]) == ("P3", "severity", None)
        # The level is its server's, though a High one moves nothing.
        assert (row["criticality"], row["criticality_of"], row["facing"]) == ("High", None, None)
        assert [(one["agent"]["hostname"], one["agent"]["agent_id"], one["state"]) for one in row["agents"]] == [
            ("web-01", "001", "matched"),
        ]
        assert (row["agents_total"], row["places_total"], row["triage"]) == (1, 3, {"untriaged": 2, "investigating": 1})
        assert where(row) == [(HERE, 443), (HERE_V6, 443), ("www.example.com", 443)]
        first, _, www = row["places"]
        assert (first["service_id"], first["transport"], first["severity"]) == (ids["https"], "tcp", "medium")
        assert (first["evidence"], first["opened_at"]) == ({"port": 443, "offers": ["TLS 1.0"]}, "2026-12-20T03:00:00Z")
        assert (www["triage_status"], www["triage_assignee"], www["asset"]["kind"]) == ("investigating", "rita", "dns_domain")

    run(scenario)


def test_what_vulnerable_software_shows(run):
    async def scenario(sky):
        await office(sky)
        row = (await listed(sky))[0]
        assert (row["kind"], row["severity"], row["epss"]) == ("software", "high", pytest.approx(0.91))
        assert (row["start"], row["basis"], row["change"], row["rule"], row["title"]) == ("P1", "epss", None, None, None)
        assert row["remediation"] == fixes.UPDATE
        installed = row["software"]
        assert (installed["names"], installed["version"]) == (["NGINX"], "1.0")
        assert installed["packages"] == [{"name": "nginx", "version": "1.0"}]
        assert installed["vulnerabilities"] == count(high=1, medium=1)
        assert [(one["cve"], one["epss"], one["fixed_in"]) for one in installed["listed"]] == [
            ("CVE-2026-0002", 0.91, "1.1"),
            ("CVE-2026-0004", 0.02, "1.1"),
        ]
        assert (installed["listed_by"], installed["kev"], {one["kev"] for one in installed["listed"]}) == ("epss", 0, {None})
        assert (where(row), row["places_total"]) == ([(HERE, 443), (HERE_V6, 443), ("www.example.com", 443)], 3)
        assert {(place["severity"], place["evidence"], place["opened_at"]) for place in row["places"]} == {(None, None, None)}
        assert [one["agent"]["hostname"] for one in row["agents"]] == ["web-01"]

    run(scenario)


def cves(row: Any) -> List[str]:
    return [one["cve"] for one in row["software"]["listed"]]


def test_the_vulnerabilities_that_put_it_there_are_named(run):
    """The likeliest to be exploited, or the worst when that is what it goes by. Of what is searched for, only that."""

    async def scenario(sky):
        await sky.db.add(settings(), agent(1, "web-01"))
        await port(sky, await sky.db.add(asset(HERE)), 443, 1)
        shop = await software(sky, 1, "Shop", *reversed(FLAWS))
        await answers(sky, 1, shop)
        (row,) = await listed(sky)
        assert (row["basis"], row["software"]["listed_by"]) == ("epss", "epss")
        assert cves(row) == ["CVE-2026-0002", "CVE-2026-0001", "CVE-2026-0004"]
        assert row["software"]["vulnerabilities"] == count(critical=1, high=2, medium=1, unrated=1)
        # Nothing in it is likely to be exploited, as the job last stored it.
        await sky.db.run(update(fixes.AttackSurfaceAgentSoftware).values(epss=0.004))
        (row,) = await listed(sky)
        assert (row["basis"], row["software"]["listed_by"]) == ("severity", "severity")
        assert cves(row) == ["CVE-2026-0001", "CVE-2026-0002", "CVE-2026-0003"]
        for query, found in (("CVE-2026-0005", ["CVE-2026-0005"]), ("cve-2026-000", ["CVE-2026-0002", "CVE-2026-0001", "CVE-2026-0004"])):
            (row,) = await listed(sky, f"q={query}")
            assert (row["software"]["listed_by"], cves(row)) == ("search", found)
            # Whatever is named, it is the same row.
            assert (row["priority"], row["software"]["vulnerabilities"]["high"]) == ("P2", 2)
        (row,) = await listed(sky, "q=shop")
        assert row["software"]["listed_by"] == "severity"

    run(scenario)


def test_what_attackers_are_known_to_exploit_comes_first(run, monkeypatch):
    """Whatever its score. The row then names what is on CISA's list, and only that."""
    monkeypatch.setattr(fixes, "MAX_LISTED", 2)

    async def scenario(sky):
        await office(sky)
        windows = await software(sky, 3, "IIS", *FLAWS, code="GLOBEX", packages=None)
        await answers(sky, 5, windows)
        rows = await listed(sky, "kind=software")
        assert [(row["priority"], row["start"], row["basis"], called(row), row["customer_code"]) for row in rows] == [
            ("P1", "P1", "kev", "NGINX", "ACME"),
            ("P1", "P1", "kev", "IIS", "GLOBEX"),
            ("P2", "P2", "epss", "NGINX", "GLOBEX"),
        ]
        nginx, iis, other = (row["software"] for row in rows)
        assert (rows[0]["epss"], rows[0]["severity"], nginx["vulnerabilities"]) == (0.91, "high", count(high=1, medium=1))
        assert [(one["listed_by"], one["kev"]) for one in (nginx, iis, other)] == [("kev", 1), ("kev", 3), ("epss", 0)]
        known, used = {"added": "2026-12-01", "ransomware": False}, {"added": "2026-12-01", "ransomware": True}
        assert [(one["cve"], one["epss"], one["kev"]) for one in nginx["listed"]] == [("CVE-2026-0004", 0.02, used)]
        # The first of three, by their scores and then by how bad they are.
        assert [(one["cve"], one["kev"]) for one in iis["listed"]] == [("CVE-2026-0004", used), ("CVE-2026-0003", known)]
        assert [row["remediation"] for row in rows] == [
            f"{fixes.UPDATE} {fixes.LOOK}",
            f"{fixes.UPDATE_WINDOWS} {fixes.LOOK}",
            fixes.UPDATE,
        ]
        # What is searched for is named, and it is where it was.
        (row,) = await listed(sky, "q=CVE-2026-0002&customer_codes=ACME")
        assert (row["priority"], row["basis"], row["software"]["listed_by"], row["software"]["kev"]) == ("P1", "kev", "search", 1)
        assert [(one["cve"], one["kev"]) for one in row["software"]["listed"]] == [("CVE-2026-0002", None)]

    run(scenario, exploited={"CVE-2026-0003": False, "CVE-2026-0004": True, "CVE-2026-0005": False, "CVE-2019-0708": True})


def test_what_is_windows_own_on_a_server_is_one_row(run):
    """One update fixes it, on whichever of its ports it is. A CVE that is about two parts of it counts once."""

    async def scenario(sky):
        await sky.db.add(settings(), agent(1, "web-01"), agent(2, "web-02"))
        here, there = await sky.db.add(asset(HERE)), await sky.db.add(asset(THERE))
        for number in (443, 80, 3389):
            await port(sky, here, number, 1)
        await port(sky, there, 443, 2)
        windows = {"packages": None, "version": "10.0.20348.1"}
        iis = await software(sky, 1, "IIS", "CVE-2026-0003", "CVE-2026-0004", **windows)
        http = await software(sky, 1, "HTTP.sys", "CVE-2026-0002", "CVE-2026-0004", **windows)
        rdp = await software(sky, 1, "Remote Desktop", "CVE-2026-0001", **windows)
        exchange = await software(sky, 1, "Exchange", "CVE-2026-0005")
        await answers(sky, 1, iis, http, exchange)
        await answers(sky, 2, http)
        await answers(sky, 3, http, rdp)
        await answers(sky, 4, await software(sky, 2, "IIS", "CVE-2026-0004", **windows))
        rows = {(row["agents"][0]["agent"]["hostname"], called(row)): row for row in await listed(sky)}
        assert set(rows) == {("web-01", "HTTP.sys and IIS and Remote Desktop"), ("web-01", "Exchange"), ("web-02", "IIS")}
        row = rows["web-01", "HTTP.sys and IIS and Remote Desktop"]
        assert (row["id"], row["severity"], row["epss"], row["priority"]) == (iis, "critical", pytest.approx(0.91), "P1")
        assert (where(row), row["places_total"]) == ([(HERE, 80), (HERE, 443), (HERE, 3389)], 3)
        assert row["software"]["vulnerabilities"] == count(critical=1, high=2, medium=1)
        assert (row["software"]["version"], row["software"]["packages"]) == ("10.0.20348.1", None)
        assert (row["remediation"], rows["web-01", "Exchange"]["remediation"]) == (fixes.UPDATE_WINDOWS, fixes.UPDATE)
        # A port that two parts answer on counts once.
        assert row["triage"] == {"untriaged": 3}
        # Found by any part of it, it is all there, and where that part is comes first.
        for query, first in (("q=remote", 3389), ("q=CVE-2026-0003", 443), ("q=iis", 443), ("q=http.sys", 80)):
            (found,) = [one for one in await listed(sky, query) if one["id"] == iis]
            assert (called(found), found["places_total"], where(found)[0]) == ("HTTP.sys and IIS and Remote Desktop", 3, (HERE, first))

    run(scenario)


def test_the_same_software_on_two_servers_is_two_rows(run):
    async def scenario(sky):
        await sky.db.add(settings(), agent(1, "web-01"), agent(2, "web-02"))
        here = await sky.db.add(asset(HERE))
        await port(sky, here, 443, 1, 2)
        await port(sky, here, 80, 2)
        for row_id, matches in ((1, [1]), (2, [2, 3])):
            nginx = await software(sky, row_id, "NGINX", "CVE-2026-0002")
            for match_id in matches:
                await answers(sky, match_id, nginx)
        rows = await listed(sky)
        assert [(row["agents"][0]["agent"]["hostname"], where(row)) for row in rows] == [
            ("web-01", [(HERE, 443)]),
            ("web-02", [(HERE, 80), (HERE, 443)]),
        ]

    run(scenario)


def test_a_certificate_on_two_servers_is_one_row(run):
    async def scenario(sky):
        await sky.db.add(settings(), agent(1, "web-01"), agent(2, "mail-01", criticality="Critical"))
        www, mail = await sky.db.add(name("www.example.com", "192.0.2.1")), await sky.db.add(name("mail.example.com", "192.0.2.2"))
        for asset_id, number, row_id in ((www, 8443, 1), (www, 443, 1), (mail, 443, 2)):
            its = await port(sky, asset_id, number, row_id, tls_cert_sha256=SHA)
            await expose(sky, its, "certificate_expired", "medium")
            await expose(sky, its, "weak_tls", "medium")
        certificate, *others = [row for row in await listed(sky) if row["rule"] == "certificate_expired"] + [
            row for row in await listed(sky) if row["rule"] == "weak_tls"
        ]
        assert where(certificate) == [("mail.example.com", 443), ("www.example.com", 443), ("www.example.com", 8443)]
        # The most critical first.
        assert [one["agent"]["hostname"] for one in certificate["agents"]] == ["mail-01", "web-01"]
        assert (certificate["priority"], certificate["change"], certificate["criticality_of"]) == ("P2", "raised", None)
        assert [(row["priority"], where(row)) for row in others] == [
            ("P2", [("mail.example.com", 443)]),
            ("P3", [("www.example.com", 443), ("www.example.com", 8443)]),
        ]

    run(scenario)


def test_a_port_is_under_the_exposure_that_says_the_most_of_it(run):
    """What lets anyone in is open to the internet as well. One place is enough for it, and the more urgent one."""

    async def scenario(sky):
        await sky.db.add(settings(), agent(1, "db-01"))
        here = await sky.db.add(asset(HERE))
        redis, mysql, vnc = [await port(sky, here, number, 1) for number in (6379, 3306, 5900)]
        for its in (redis, mysql):
            await expose(sky, its, "exposed_database")
        await expose(sky, vnc, "exposed_vnc")
        lets_anyone_in = await expose(sky, redis, "database_without_password", "critical")
        await expose(sky, vnc, "vnc_without_password", "critical")
        answer = await sky.world.ok("GET", "/fixes")
        assert [(row["priority"], called(row), where(row)) for row in answer["fixes"]] == [
            ("P1", "database_without_password", [(HERE, 6379)]),
            ("P1", "vnc_without_password", [(HERE, 5900)]),
            ("P2", "exposed_database", [(HERE, 3306)]),
        ]
        assert (answer["total"], answer["priorities"]) == (3, {"P1": 2, "P2": 1, "P3": 0, "P4": 0, "P5": 0})
        assert [called(row) for row in await listed(sky, "q=open to the internet")] == ["exposed_database"]
        # Both are open, and say so wherever a port's exposures are listed.
        assert len(await sky.db.rows(AttackSurfaceFinding, AttackSurfaceFinding.service_id == redis)) == 2

        # With a password, it is one of those that are open to the internet.
        await sky.db.run(update(AttackSurfaceFinding).where(AttackSurfaceFinding.id == lets_anyone_in).values(status="resolved"))
        assert [(row["priority"], called(row), where(row)) for row in await listed(sky)] == [
            ("P1", "vnc_without_password", [(HERE, 5900)]),
            ("P2", "exposed_database", [(HERE, 3306), (HERE, 6379)]),
        ]

    run(scenario)


def test_an_exposure_of_a_later_version_is_listed_by_its_id(run):
    """As after a downgrade: the rules that this CoPilot doesn't know leave their findings behind."""

    async def scenario(sky):
        await sky.db.add(settings())
        its = await port(sky, await sky.db.add(asset(HERE)), 6379)
        for rule, severity in (("exposed_database", "high"), ("a_later_rule", "critical")):
            await expose(sky, its, rule, severity)
        assert [(row["priority"], row["title"], bool(row["remediation"])) for row in await listed(sky)] == [
            ("P1", "a_later_rule", False),
            ("P2", "A database is open to the internet", True),
        ]

    run(scenario)


def test_without_an_agent_that_counts_its_address_is_the_server(run):
    """A name's too, when it leads there. Who could be it is named, and counts for nothing."""

    async def scenario(sky):
        await sky.db.add(settings(), agent(1, "maybe-01", criticality="Critical"), agent(2, "maybe-02"))
        there = await sky.db.add(asset(THERE))
        for number in (443, 8443):
            await expose(sky, await port(sky, there, number, 1, 2, state="suggested"), "weak_tls", "medium")
        old = await port(sky, await sky.db.add(name("old.example.com", THERE, "203.0.113.4")), 443)
        only_v6 = await port(sky, await sky.db.add(name("new.example.com", HERE_V6)), 443)
        nowhere = await port(sky, await sky.db.add(asset("gone.example.com")), 443)
        for its in (old, only_v6, nowhere):
            await expose(sky, its, "weak_tls", "medium")
        rows = await listed(sky)
        assert [where(row) for row in rows] == [
            [(THERE, 443), (THERE, 8443), ("old.example.com", 443)],
            [("new.example.com", 443)],
            [("gone.example.com", 443)],
        ]
        assert [(one["agent"]["hostname"], one["state"]) for one in rows[0]["agents"]] == [
            ("maybe-01", "suggested"),
            ("maybe-02", "suggested"),
        ]
        assert (rows[0]["priority"], rows[0]["criticality"], rows[0]["criticality_of"], rows[0]["agents_total"]) == ("P3", None, THERE, 2)
        assert (rows[1]["agents"], rows[1]["agents_total"]) == ([], 0)

    run(scenario)


def test_software_of_an_agent_that_only_might_be_there_isn_t_listed(run):
    """What was found while it counted can still be stored."""

    async def scenario(sky):
        await sky.db.add(settings(), agent(1, "web-01"))
        await port(sky, await sky.db.add(asset(HERE)), 443, 1, state="suggested")
        await answers(sky, 1, await software(sky, 1, "NGINX", "CVE-2026-0002"))
        assert await listed(sky) == []
        await sky.db.run(update(fixes.AttackSurfaceAgentMatch).values(state="matched"))
        assert brief(await listed(sky)) == [("P1", "NGINX", "ACME")]

    run(scenario)


def test_all_who_could_be_the_server_are_counted(run):
    """Each port has its own, and the row names ten of them."""

    async def scenario(sky):
        await sky.db.add(settings(), *(agent(row_id, f"maybe-{row_id:02d}") for row_id in range(1, 15)))
        there = await sky.db.add(asset(THERE))
        for number, its in ((80, range(1, 9)), (443, range(7, 15))):
            await expose(sky, await port(sky, there, number, *its, state="suggested"), "weak_tls", "medium")
        (row,) = await listed(sky)
        assert [one["agent"]["hostname"] for one in row["agents"]] == [f"maybe-{row_id:02d}" for row_id in range(1, 11)]
        assert row["agents_total"] == 14

    run(scenario)


def test_a_row_names_the_first_of_many(run, monkeypatch):
    monkeypatch.setattr(fixes, "MAX_PLACES", 10)

    async def scenario(sky):
        await sky.db.add(settings(), *(agent(row_id, f"web-{row_id:02d}") for row_id in range(1, 14)))
        await sky.db.run(update(Agents).where(Agents.id == 13).values(criticality="Critical"))
        for at in range(1, 14):
            its = await port(sky, await sky.db.add(asset(f"192.0.2.{at}")), 443, at, tls_cert_sha256=SHA)
            await expose(sky, its, "certificate_weak", "medium")
        (row,) = await listed(sky)
        assert (row["places_total"], where(row)) == (13, [(f"192.0.2.{at}", 443) for at in range(1, 11)])
        named = [one["agent"]["hostname"] for one in row["agents"]]
        assert (row["agents_total"], named) == (13, ["web-13", *(f"web-{at:02d}" for at in range(1, 10))])
        assert (row["priority"], row["criticality"], row["criticality_of"]) == ("P2", "Critical", None)

        nginx = await software(sky, 1, "NGINX", "CVE-2026-0004")
        for at in range(1, 14):
            its = await port(sky, await sky.db.add(name(f"site-{at:02d}.example.com", "192.0.2.1")), 443, 1)
            (matched,) = await sky.db.rows(fixes.AttackSurfaceAgentMatch, fixes.AttackSurfaceAgentMatch.service_id == its)
            await answers(sky, matched.id, nginx)
        # The one that decides is named, though it isn't among the first.
        last = update(AttackSurfaceAsset).where(AttackSurfaceAsset.value == "site-13.example.com")
        await sky.db.run(last.values(criticality="Critical"))
        (row,) = await listed(sky, "kind=software")
        assert (row["places_total"], len(row["places"]), row["places"][0]["asset"]["value"]) == (13, 10, "site-01.example.com")
        assert (row["priority"], row["change"], row["criticality"], row["criticality_of"]) == (
            "P1",
            "raised",
            "Critical",
            "site-13.example.com",
        )

    run(scenario)


def test_what_is_asked_for_is_among_the_first_of_many(run, monkeypatch):
    """The ports, and the server behind the most critical one: that stays first, since the row shows its level beside it."""
    monkeypatch.setattr(fixes, "MAX_PLACES", 3)
    monkeypatch.setattr(fixes, "MAX_AGENTS", 3)

    async def scenario(sky):
        await sky.db.add(settings(), *(agent(row_id, f"web-{row_id:02d}") for row_id in range(1, 9)))
        await sky.db.run(update(Agents).where(Agents.id == 5).values(criticality="High"))
        nginx = await software(sky, 1, "NGINX", "CVE-2026-0004")
        for at in range(1, 9):
            its = await port(sky, await sky.db.add(asset(f"192.0.2.{at}")), 443, at, tls_cert_sha256=SHA)
            await expose(sky, its, "certificate_weak", "medium")
            site = await port(sky, await sky.db.add(name(f"site-{at}.example.com", "192.0.2.1")), 443, 1)
            (matched,) = await sky.db.rows(fixes.AttackSurfaceAgentMatch, fixes.AttackSurfaceAgentMatch.service_id == site)
            await answers(sky, matched.id, nginx)
        looked_at = update(AttackSurfaceAsset).where(AttackSurfaceAsset.value.in_(["192.0.2.6", "site-6.example.com"]))
        await sky.db.run(looked_at.values(triage_status="investigating"))

        async def first(query: str) -> Any:
            (row,) = await listed(sky, query)
            assert (row["places_total"], row["triage"], row["criticality_of"]) == (8, {"untriaged": 7, "investigating": 1}, None)
            return [value for value, _ in where(row)], [one["agent"]["hostname"] for one in row["agents"]]

        servers = ["web-05", "web-01", "web-02"]
        assert await first("kind=exposure") == (["192.0.2.1", "192.0.2.2", "192.0.2.3"], servers)
        assert await first("kind=exposure&q=192.0.2.7") == (["192.0.2.7", "192.0.2.1", "192.0.2.2"], servers)
        assert await first("kind=exposure&triage=investigating") == (["192.0.2.6", "192.0.2.1", "192.0.2.2"], servers)
        for asked, then in (("WEB-08", ["web-05", "web-08", "web-01"]), ("web-05", servers)):
            row = await first(f"kind=exposure&q={asked}")
            assert row == ([f"192.0.2.{int(asked[-2:])}", "192.0.2.1", "192.0.2.2"], then)
        # All of it is asked for: then it is as without a search.
        assert await first("kind=exposure&q=certificate") == await first("kind=exposure")
        sites = ["site-1.example.com", "site-2.example.com"]
        assert await first("kind=software") == ([*sites, "site-3.example.com"], ["web-01"])
        for query in ("q=site-6", "triage=investigating", "q=nginx&triage=investigating", "q=web-01&triage=investigating"):
            assert await first(f"kind=software&{query}") == (["site-6.example.com", *sites], ["web-01"])

    run(scenario)


def test_a_search_for_a_server_that_is_only_suggested(run, monkeypatch):
    """It finds what the row then names it for: not where another one counts, on that port or on another of the row's."""
    monkeypatch.setattr(fixes, "MAX_PLACES", 2)
    monkeypatch.setattr(fixes, "MAX_AGENTS", 2)

    async def scenario(sky):
        await sky.db.add(settings(), *(agent(row_id, f"maybe-{row_id}") for row_id in range(1, 5)), agent(9, "web-09"))
        there = await sky.db.add(asset(THERE))
        for number in (1, 2, 3, 4):
            its = await port(sky, there, 8000 + number, *((3, 4) if number == 4 else (number,)), state="suggested")
            await expose(sky, its, "weak_tls", "medium")
        # Beside one that counts, on the same port.
        both = await port(sky, await sky.db.add(asset(HERE)), 443, 9)
        await sky.db.add(match(both, 4, "suggested"))
        await expose(sky, both, "exposed_database")

        async def found(query: str) -> List[Any]:
            rows = await listed(sky, query)
            return [
                (called(row), [number for _, number in where(row)], [one["agent"]["hostname"] for one in row["agents"]]) for row in rows
            ]

        assert await found("") == [("exposed_database", [443], ["web-09"]), ("weak_tls", [8001, 8002], ["maybe-1", "maybe-2"])]
        assert await found("q=maybe-4") == [("weak_tls", [8004, 8001], ["maybe-4", "maybe-1"])]
        assert await found("q=maybe-3") == [("weak_tls", [8003, 8004], ["maybe-3", "maybe-1"])]
        assert await found("q=web-09") == [("exposed_database", [443], ["web-09"])]
        assert await found("q=maybe-4&triage=expected") == []

        # A certificate where one is confirmed, and the other only suggested. And where that one is confirmed.
        await sky.db.run(update(AttackSurfaceFinding).values(status="resolved"))
        for number, row_id in ((1443, 9), (2443, 4)):
            its = await port(sky, there, number, row_id, tls_cert_sha256=SHA)
            await expose(sky, its, "certificate_expired")
            if row_id == 9:
                await sky.db.add(match(its, 4, "suggested"))
        assert await found("") == [("certificate_expired", [1443, 2443], ["maybe-4", "web-09"])]
        assert await found("q=maybe-4") == [("certificate_expired", [2443, 1443], ["maybe-4", "web-09"])]

    run(scenario)


def test_who_could_be_the_server_is_looked_for_on_all_of_its_ports(run, monkeypatch):
    """Not only on those that a row names."""
    monkeypatch.setattr(fixes, "MAX_PLACES", 2)

    async def scenario(sky):
        await sky.db.add(settings(), agent(1, "maybe-1"), agent(2, "maybe-2"))
        there = await sky.db.add(asset(THERE))
        for number, agents in ((8001, []), (8002, []), (8003, [2]), (8004, [1])):
            await expose(sky, await port(sky, there, number, *agents, state="suggested"), "weak_tls", "medium")
        (row,) = await listed(sky)
        assert (where(row), row["places_total"]) == ([(THERE, 8001), (THERE, 8002)], 4)
        assert ([one["agent"]["hostname"] for one in row["agents"]], row["agents_total"]) == (["maybe-1", "maybe-2"], 2)

    run(scenario)


# --- how critical it is -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "of_agent, of_address, expected",
    [
        (None, None, ("P2", None, None, None)),
        ("Critical", None, ("P1", "raised", "Critical", None)),
        ("Low", None, ("P3", "lowered", "Low", None)),
        ("Medium", None, ("P2", None, "Medium", None)),
        (None, "Critical", ("P1", "raised", "Critical", "www.example.com")),
        ("Low", "Critical", ("P1", "raised", "Critical", "www.example.com")),
        ("Critical", "Low", ("P1", "raised", "Critical", None)),
        ("High", "High", ("P2", None, "High", None)),
        (None, "Low", ("P2", None, None, None)),
        ("Low", "Low", ("P3", "lowered", "Low", None)),
    ],
)
def test_the_level_that_counts_is_said_with_what_has_it(run, of_agent, of_address, expected):
    """A name, or else the server: one can be called as the other is."""

    async def scenario(sky):
        await sky.db.add(settings(), agent(1, "www.example.com", criticality=of_agent))
        its = await port(sky, await sky.db.add(name("www.example.com", HERE, criticality=of_address)), 443, 1)
        await expose(sky, its, "exposed_database")
        await answers(sky, 1, await software(sky, 1, "Shop", "CVE-2026-0001"))
        rows = await listed(sky)
        assert [called(row) for row in rows] == ["exposed_database", "Shop"]
        assert [(row["priority"], row["change"], row["criticality"], row["criticality_of"]) for row in rows] == [expected] * 2
        assert [one["agent"]["hostname"] for row in rows for one in row["agents"]] == ["www.example.com"] * 2

    run(scenario)


def test_of_several_addresses_the_most_critical_counts(run):
    """Whichever comes first, for an exposure as for the software. The agent is only Low."""

    async def scenario(sky):
        await sky.db.add(settings(), agent(1, "web-01", criticality="Low"))
        here = await sky.db.add(asset(HERE, criticality="Medium"))
        www = await sky.db.add(name("www.example.com", HERE, criticality="Critical"))
        shop = await software(sky, 1, "Shop", "CVE-2026-0001")
        for match_id, where_it_is in enumerate((here, www), 1):
            await expose(sky, await port(sky, where_it_is, 443, 1), "exposed_database")
            await answers(sky, match_id, shop)
        rows = await listed(sky)
        assert [(called(row), where(row)) for row in rows] == [
            (its, [(HERE, 443), ("www.example.com", 443)]) for its in ("exposed_database", "Shop")
        ]
        assert [(row["priority"], row["criticality"], row["criticality_of"]) for row in rows] == [("P1", "Critical", "www.example.com")] * 2

    run(scenario)


def test_the_level_is_never_that_of_a_server_that_only_might_be_there(run):
    """It has the same one as the address, which it counts with at another port."""

    async def scenario(sky):
        await sky.db.add(settings(), agent(1, "web-01", criticality="High"))
        await port(sky, await sky.db.add(asset(HERE)), 443, 1)
        there = await port(sky, await sky.db.add(asset(THERE, criticality="High")), 3389, 1, state="suggested")
        await expose(sky, there, "exposed_rdp")
        (row,) = await listed(sky)
        assert (row["agents"][0]["agent"]["hostname"], row["agents"][0]["state"]) == ("web-01", "suggested")
        assert (row["criticality"], row["criticality_of"]) == ("High", THERE)

    run(scenario)


def test_a_server_that_nobody_knows_isn_t_mixed_up_with_one_beside_it(run):
    """A certificate on two: the agent of one is Low, and nothing is known of the other, which counts."""

    async def scenario(sky):
        await sky.db.add(settings(), agent(1, "web-01", criticality="Low"))
        for value, agents in ((HERE, [1]), (THERE, [])):
            its = await port(sky, await sky.db.add(asset(value)), 443, *agents, tls_cert_sha256=SHA)
            await expose(sky, its, "certificate_expired", "medium")
        (row,) = await listed(sky)
        assert (row["priority"], row["change"], row["criticality"], row["criticality_of"]) == ("P3", None, None, THERE)

    run(scenario)


async def rule(sky: Sky, title: str, level: str, *tags: str, **more: Any) -> int:
    pairs = [{"key": key, "value": value} for key, _, value in (tag.partition("=") for tag in tags)]
    return await sky.db.add(CriticalityRule(name=title, level=level, tags=pairs, **{"enabled": True, **more}))


async def tagged(sky: Sky, row_id: int, *tags: str, by_hand: bool = False, code: str = "ACME") -> None:
    model = AgentAssetTag if by_hand else AgentAutomaticTag
    for key, _, value in (tag.partition("=") for tag in tags):
        await sky.db.add(model(agent_row_id=row_id, customer_code=code, tag_key=key, tag_value=value))


async def follow_the_rules(sky: Sky) -> None:
    async with sky.db.session() as session:
        await criticality_rules.apply_rules(session)


async def exposed_agent(sky: Sky, row_id: int, hostname: str, **more: Any) -> None:
    """An agent whose Remote Desktop is open to the internet."""
    await sky.db.add(agent(row_id, hostname, **more))
    its = await port(sky, await sky.db.add(asset(f"192.0.2.{row_id}")), 3389, row_id)
    await expose(sky, its, "exposed_rdp")


async def verdicts(sky: Sky) -> Dict[str, Any]:
    """Of each agent: its row's priority, the level that counts, the one that doesn't, and the one it has."""
    said = {}
    for row in await listed(sky):
        ((one,), facing) = row["agents"], row["facing"]
        assert (facing or one["agent"], row["criticality_of"]) == (one["agent"], None)
        doesn_t_count = facing["criticality"] if facing else None
        said[one["agent"]["hostname"]] = (row["priority"], row["criticality"], doesn_t_count, one["agent"]["criticality"])
    return said


def test_facing_the_internet_doesn_t_count_twice(run):
    """The rule that comes with CoPilot makes each of these servers Critical. Only those that are for another reason are here."""

    async def scenario(sky):
        await sky.db.add(settings())
        await rule(sky, "Internet-facing servers", "Critical", "public-ip", "Internet-Exposed")
        await rule(sky, "Domain controllers", "Critical", "domain-controller")
        await rule(sky, "Databases", "High", "database")
        await exposed_agent(sky, 1, "plain-01")
        await exposed_agent(sky, 2, "dc-01")
        await exposed_agent(sky, 3, "sql-01")
        await exposed_agent(sky, 4, "by-hand-01", criticality="Critical")
        await exposed_agent(sky, 5, "tagged-01")
        for row_id in (1, 2, 3, 4):
            await tagged(sky, row_id, "internet-exposed")
        await tagged(sky, 1, "public-ip")
        await tagged(sky, 2, "domain-controller")
        await tagged(sky, 3, "database=PostgreSQL")
        # For a server that no scan reaches, people add the tag by hand.
        await tagged(sky, 5, "INTERNET-exposed", by_hand=True)
        await follow_the_rules(sky)
        assert {row.criticality for row in await sky.db.rows(Agents)} == {"Critical"}

        assert await verdicts(sky) == {
            "plain-01": ("P2", None, "Critical", "Critical"),
            "dc-01": ("P1", "Critical", None, "Critical"),
            "sql-01": ("P2", "High", "Critical", "Critical"),
            # Someone chose it, and may have had another reason.
            "by-hand-01": ("P1", "Critical", None, "Critical"),
            "tagged-01": ("P2", None, "Critical", "Critical"),
        }

    run(scenario)


def test_an_address_someone_calls_critical_still_counts(run):
    """Then there is nothing to explain about the agent."""

    async def scenario(sky):
        await sky.db.add(settings())
        await rule(sky, "Internet-facing servers", "Critical", "internet-exposed")
        await exposed_agent(sky, 1, "plain-01")
        await tagged(sky, 1, "internet-exposed")
        await follow_the_rules(sky)
        await sky.db.run(update(AttackSurfaceAsset).values(criticality="Critical"))
        (row,) = await listed(sky)
        assert (row["priority"], row["criticality"], row["criticality_of"], row["facing"]) == ("P1", "Critical", "192.0.2.1", None)

    run(scenario)


@pytest.mark.parametrize("level", ["High", "Medium", "Low"])
def test_whatever_level_a_rule_gives_for_facing_the_internet_it_doesn_t_count(run, level):
    """An admin can have the rule give another one. Then the row says of it that it doesn't count, and never that nobody has
    assessed the server, or that it has the level its other tags give it."""

    async def scenario(sky):
        await sky.db.add(settings())
        await rule(sky, "Internet-facing servers", level, "internet-exposed")
        await exposed_agent(sky, 1, "plain-01")
        await tagged(sky, 1, "internet-exposed")
        await follow_the_rules(sky)
        assert await verdicts(sky) == {"plain-01": ("P2", None, level, level)}
        if level != "Low":
            await rule(sky, "Test machines", "Low", "test")
            await tagged(sky, 1, "test")
            assert await verdicts(sky) == {"plain-01": ("P3", "Low", level, level)}

    run(scenario)


def test_the_level_that_doesn_t_count_is_named_beyond_the_first_servers_too(run, monkeypatch):
    """Of one certificate on several servers. The one whose level counts is first, and the other is none of those named."""
    monkeypatch.setattr(fixes, "MAX_AGENTS", 2)

    async def scenario(sky):
        await sky.db.add(settings(), *(agent(row_id, f"web-{row_id}", criticality="High") for row_id in (1, 2, 3)), agent(4, "web-4"))
        await rule(sky, "Internet-facing servers", "Critical", "internet-exposed")
        await tagged(sky, 4, "internet-exposed")
        await follow_the_rules(sky)
        for at in (1, 2, 3, 4):
            its = await port(sky, await sky.db.add(asset(f"192.0.2.{at}")), 443, at, tls_cert_sha256=SHA)
            await expose(sky, its, "certificate_weak", "medium")
        (row,) = await listed(sky)
        assert [one["agent"]["hostname"] for one in row["agents"]] == ["web-1", "web-2"]
        assert (row["priority"], row["criticality"], row["criticality_of"]) == ("P3", "High", None)
        assert (row["facing"]["hostname"], row["facing"]["criticality"]) == ("web-4", "Critical")

    run(scenario)


def test_a_server_that_nobody_confirmed_there_isn_t_called_critical_for_facing_the_internet(run):
    """It is at another port. Here it counts for nothing, and that nobody has confirmed it is why."""

    async def scenario(sky):
        await sky.db.add(settings())
        await rule(sky, "Internet-facing servers", "Critical", "internet-exposed")
        await exposed_agent(sky, 1, "plain-01")
        await tagged(sky, 1, "internet-exposed")
        await follow_the_rules(sky)
        other = await port(sky, await sky.db.add(asset(THERE)), 21, 1, state="suggested")
        await expose(sky, other, "ftp_anonymous_login", "medium")
        rdp, ftp = await listed(sky)
        assert (called(rdp), rdp["agents"][0]["state"], rdp["facing"]["hostname"]) == ("exposed_rdp", "matched", "plain-01")
        assert (called(ftp), ftp["agents"][0]["state"], ftp["facing"]) == ("ftp_anonymous_login", "suggested", None)
        assert ftp["agents"][0]["agent"]["criticality"] == "Critical"

    run(scenario)


def test_rules_that_don_t_go_by_the_internet_are_left_alone(run):
    """One that lowers, too. And one for the internet that is switched off gives no level to take away."""

    async def scenario(sky):
        await sky.db.add(settings())
        facing = await rule(sky, "Internet-facing servers", "Critical", "public-ip", enabled=False)
        await rule(sky, "Test machines", "Low", "test")
        await rule(sky, "Domain controllers", "Critical", "domain-controller")
        for row_id, hostname, tag in ((1, "dc-01", "domain-controller"), (2, "test-01", "test"), (3, "plain-01", "public-ip")):
            await exposed_agent(sky, row_id, hostname)
            await tagged(sky, row_id, tag, "public-ip" if tag != "public-ip" else "internet-exposed")
        await follow_the_rules(sky)
        assert await verdicts(sky) == {
            "dc-01": ("P1", "Critical", None, "Critical"),
            "plain-01": ("P2", None, None, None),
            "test-01": ("P3", "Low", None, "Low"),
        }
        await sky.db.run(update(CriticalityRule).where(CriticalityRule.id == facing).values(enabled=True))
        await follow_the_rules(sky)
        assert (await verdicts(sky))["plain-01"] == ("P2", None, "Critical", "Critical")
        # What its other tag says counts instead.
        assert (await verdicts(sky))["test-01"] == ("P3", "Low", "Critical", "Critical")
        # The rule is changed, and the agents have its level until the job has run again.
        changed = update(CriticalityRule).where(CriticalityRule.id == facing)
        await sky.db.run(changed.values(tags=[{"key": "dmz", "value": ""}]))
        assert (await verdicts(sky))["plain-01"] == ("P1", "Critical", None, "Critical")

    run(scenario)


# --- what isn't known -------------------------------------------------------------------------------------


def test_ports_that_copilot_can_t_tell_about_are_counted(run):
    """The very ports that the list of services has as unknown, and those without an agent that counts."""

    async def scenario(sky):
        await office(sky)
        here = 1
        for number, links in ((1, ()), (2, (None,)), (3, ("clean",)), (4, ("clean", None)), (5, ("flawed", None)), (6, ("no data",))):
            its = await port(sky, here, number, 1)
            (matched,) = await sky.db.rows(fixes.AttackSurfaceAgentMatch, fixes.AttackSurfaceAgentMatch.service_id == its)
            for one in links:
                cves = ["CVE-2026-0004"] if one == "flawed" else []
                more = {"problem": "no_data"} if one == "no data" else {}
                await answers(sky, matched.id, one and await software(sky, 1, f"{one} {number}", *cves, **more))
        await sky.db.add(
            service(here, 7, state="gone", gone_at=NOW),
            service(await sky.db.add(asset("a.example.net", verdict=UNDECLARED_DOMAIN)), 443),
        )
        for codes in ("", "customer_codes=ACME", "customer_codes=GLOBEX"):
            answer = await sky.world.ok("GET", f"/fixes?{codes}")
            unknown = open_ports = 0
            for row in (await sky.world.ok("GET", f"/services?limit=200&{codes}"))["services"]:
                if row["asset"]["scope"] == "in_scope":
                    open_ports += 1
                    unknown += row["vulnerable"] not in ("listed", "none")
            assert (answer["open_ports"], answer["unknown_ports"]) == (open_ports, unknown)
        assert (open_ports, unknown) == (1, 0)
        everyone = await sky.world.ok("GET", "/fixes")
        # The one with a suggestion, and four of the six.
        assert (everyone["open_ports"], everyone["unknown_ports"]) == (11, 5)

    run(scenario)


def test_without_scores_the_severity_ranks(run):
    async def scenario(sky):
        await office(sky)
        # The job takes the stored ones away.
        await sky.db.run(update(fixes.AttackSurfaceAgentSoftware).values(epss=None))
        answer = await sky.world.ok("GET", "/fixes")
        assert answer["has_epss"] is False
        rows = {(called(row), row["customer_code"]): row for row in answer["fixes"]}
        nginx, theirs = rows["NGINX", "ACME"], rows["NGINX", "GLOBEX"]
        assert [(row["priority"], row["basis"], row["severity"], row["epss"]) for row in (nginx, theirs)] == [
            ("P3", "severity", "high", None),
            ("P2", "severity", "critical", None),
        ]
        assert cves(nginx) == ["CVE-2026-0002", "CVE-2026-0004"]

    run(scenario, scores=False)


def test_scores_that_can_t_be_read_now_still_count_as_the_job_stored_them(run):
    """So the list doesn't say that it goes by severity alone. But which of the vulnerabilities has the score isn't known then."""

    async def scenario(sky):
        await office(sky)
        await answers(sky, 1, await software(sky, 1, "Shop", *FLAWS))
        answer = await sky.world.ok("GET", "/fixes?kind=software")
        assert answer["has_epss"] is True
        assert [(row["customer_code"], called(row), row["priority"], row["basis"], row["epss"]) for row in answer["fixes"]] == [
            ("ACME", "Shop", "P1", "epss", 0.91),
            ("ACME", "NGINX", "P1", "epss", 0.91),
            ("GLOBEX", "NGINX", "P2", "epss", 0.02),
        ]
        shop = answer["fixes"][0]["software"]
        assert (shop["listed_by"], [one["epss"] for one in shop["listed"]]) == ("severity", [None] * 3)
        assert cves(answer["fixes"][0]) == ["CVE-2026-0001", "CVE-2026-0003", "CVE-2026-0002"]

    run(scenario, scores=False)


def test_cisa_s_list_counts_as_soon_as_copilot_has_it(run):
    """It isn't stored with the software, so no job has to run first."""
    exploited: Dict[str, bool] = {}

    async def scenario(sky):
        await office(sky)
        theirs = "kind=software&customer_codes=GLOBEX"
        assert [(row["priority"], row["basis"]) for row in await listed(sky, theirs)] == [("P2", "epss")]
        exploited["CVE-2026-0001"] = False
        assert [(row["priority"], row["basis"]) for row in await listed(sky, theirs)] == [("P1", "kev")]
        exploited.clear()
        assert [(row["priority"], row["basis"]) for row in await listed(sky, theirs)] == [("P2", "epss")]

    run(scenario, exploited=exploited)


@pytest.mark.parametrize("days, recent", [(0, True), (29, True), (30, False), (400, False)])
def test_an_old_list_still_counts_and_that_is_said(run, days, recent):
    async def scenario(sky):
        await sky.db.add(settings(), settings("GLOBEX"))
        # Nothing here could be on it.
        assert (await sky.world.ok("GET", "/fixes"))["has_kev"] is True
        its = await port(sky, await sky.db.add(asset(HERE)), 443, await sky.db.add(agent(1, "web-01")))
        await answers(sky, its, await software(sky, 1, "NGINX", "CVE-2026-0004"))
        answer = await sky.world.ok("GET", "/fixes")
        assert (answer["has_kev"], [row["basis"] for row in answer["fixes"]]) == (recent, ["kev"])

    run(scenario, exploited={"CVE-2026-0004": False}, released=NOW - days * DAY)


def test_without_cisa_s_list_the_score_ranks_and_that_is_said(run):
    async def scenario(sky):
        await office(sky)
        answer = await sky.world.ok("GET", "/fixes?kind=software")
        assert (answer["has_kev"], answer["has_epss"]) == (False, True)
        assert [(row["priority"], row["basis"], row["software"]["kev"]) for row in answer["fixes"]] == [
            ("P1", "epss", 0),
            ("P2", "epss", 0),
        ]

    run(scenario, exploited=None)


def test_nothing_to_fix(run):
    async def scenario(sky):
        answer = await sky.world.ok("GET", "/fixes", who="ana")
        assert (answer["fixes"], answer["total"], answer["open_ports"], answer["unknown_ports"]) == ([], 0, 0, 0)
        assert answer["priorities"] == dict.fromkeys(["P1", "P2", "P3", "P4", "P5"], 0)
        # There is nothing that goes by its severity for want of a score.
        assert (answer["unscanned_ports"], answer["has_epss"], answer["has_kev"]) == (0, True, True)
        await sky.db.add(settings())
        await expose(sky, await port(sky, await sky.db.add(asset(HERE)), 443), "weak_tls", "medium")
        assert (await sky.world.ok("GET", "/fixes", who="ana"))["has_epss"] is True

    run(scenario)


# --- looking for something --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "query, expected",
    [
        # An agent, one that is only suggested too, by any part of its name.
        ("q=WEB-", [("P1", "NGINX", "ACME"), ("P3", "weak_tls", "ACME")]),
        ("q=files-01", [("P2", "exposed_rdp", "ACME")]),
        # An address or a name: of one place, all of its row.
        (f"q={HERE}", [("P1", "NGINX", "ACME"), ("P3", "weak_tls", "ACME")]),
        ("q=WWW.example", [("P1", "NGINX", "ACME"), ("P3", "weak_tls", "ACME")]),
        (f"q={THERE}", [("P2", "exposed_rdp", "ACME")]),
        # What it is called: software, a vulnerability, or an exposure by its title.
        ("q=nginx", [("P1", "NGINX", "ACME"), ("P2", "NGINX", "GLOBEX")]),
        ("q=cve-2026-0002", [("P1", "NGINX", "ACME")]),
        ("q=CVE-2026-000", [("P1", "NGINX", "ACME"), ("P2", "NGINX", "GLOBEX")]),
        ("q=remote desktop", [("P2", "exposed_rdp", "ACME")]),
        ("q=100%25", []),
        ("q=_", []),
        # And of that, what else is asked for.
        ("q=web-&kind=exposure", [("P3", "weak_tls", "ACME")]),
        ("kind=software", [("P1", "NGINX", "ACME"), ("P2", "NGINX", "GLOBEX")]),
        ("priority=P1&priority=P3", [("P1", "NGINX", "ACME"), ("P3", "weak_tls", "ACME")]),
        # One of its addresses or names has that triage.
        ("triage=investigating", [("P1", "NGINX", "ACME"), ("P3", "weak_tls", "ACME")]),
        ("triage=expected&triage=not_ours", []),
        (
            "triage=untriaged&triage=expected&kind=exposure",
            [("P2", "exposed_rdp", "ACME"), ("P2", "exposed_database", "GLOBEX"), ("P3", "weak_tls", "ACME")],
        ),
        # And it is that one which is searched for, when there is a search.
        ("triage=investigating&q=www", [("P1", "NGINX", "ACME"), ("P3", "weak_tls", "ACME")]),
        (f"triage=investigating&q={HERE}", []),
        ("triage=investigating&q=web-01", [("P1", "NGINX", "ACME"), ("P3", "weak_tls", "ACME")]),
        ("triage=investigating&q=nginx", [("P1", "NGINX", "ACME")]),
        ("triage=investigating&q=cve-2026-0004", [("P1", "NGINX", "ACME")]),
        ("triage=investigating&q=encryption", [("P3", "weak_tls", "ACME")]),
        ("triage=investigating&q=files-01", []),
    ],
)
def test_what_is_looked_for_is_found(run, query, expected):
    async def scenario(sky):
        await office(sky)
        rows = await listed(sky, query)
        assert brief(rows) == expected
        # Whatever was found of it, a row is whole.
        assert {row["places_total"] for row in rows if (row["priority"], row["customer_code"]) != ("P2", "GLOBEX")} <= {1, 3}
        assert all(row["places_total"] == 3 for row in rows if called(row) == "weak_tls" or row["priority"] == "P1")

    run(scenario)


def test_a_whole_cve_is_that_one_only():
    """As the search itself takes it (``is_called``)."""
    cves = ("CVE-2026-0002", "CVE-2026-00021", "CVE-2026-0003")
    for part, expected in (("cve-2026-0002", cves[:1]), ("cve-2026-00021", cves[1:2]), ("cve-2026-000", cves), ("2026-0002", ())):
        assert tuple(cve for cve in cves if is_that_cve(cve, part)) == expected


def test_what_people_made_of_an_address_moves_nothing(run):
    """The row says it, and can be asked for by it. That one is expected to be there doesn't say so of what is wrong there."""

    async def scenario(sky):
        await sky.db.add(settings(), agent(1, "web-01"), agent(2, "web-02"))
        for at, triage in ((1, "accepted_risk"), (2, "untriaged")):
            its = await port(sky, await sky.db.add(asset(f"192.0.2.{at}", triage_status=triage)), 443, at)
            await answers(sky, at, await software(sky, at, "NGINX", "CVE-2026-0002"))
            await expose(sky, its, "weak_tls", "medium")

        async def rows(query: str = "") -> List[Any]:
            return [(row["priority"], where(row)[0][0], row["triage"]) for row in await listed(sky, query)]

        accepted, untriaged = ("192.0.2.1", {"accepted_risk": 1}), ("192.0.2.2", {"untriaged": 1})
        assert await rows() == [("P1", *accepted), ("P1", *untriaged), ("P3", *accepted), ("P3", *untriaged)]
        assert await rows("triage=accepted_risk") == [("P1", *accepted), ("P3", *accepted)]
        assert await rows("triage=untriaged&triage=investigating") == [("P1", *untriaged), ("P3", *untriaged)]

    run(scenario)


def test_what_nobody_scans_any_more_isn_t_in_the_list(run):
    """Its port stays open in CoPilot. It would never be seen to be fixed, and the answer says how many there are."""

    async def scenario(sky):
        await office(sky)
        everything = await sky.world.ok("GET", "/fixes")
        assert (everything["total"], everything["open_ports"], everything["unscanned_ports"]) == (5, 5, 0)
        # GLOBEX isn't a customer any more.
        theirs = update(AttackSurfaceAsset).where(AttackSurfaceAsset.customer_code == "GLOBEX")
        for days, there in ((21, True), (22, False)):
            await sky.db.run(theirs.values(last_checked_at=NOW - days * DAY))
            answer = await sky.world.ok("GET", "/fixes")
            assert {row["customer_code"] for row in answer["fixes"]} == ({"ACME", "GLOBEX"} if there else {"ACME"})
            assert (answer["open_ports"], answer["unscanned_ports"]) == ((5, 0) if there else (4, 1))
        nothing = await sky.world.ok("GET", "/fixes?customer_codes=GLOBEX")
        assert (nothing["total"], nothing["open_ports"], nothing["unknown_ports"], nothing["unscanned_ports"]) == (0, 0, 0, 1)
        # A port that only the weekly scan looks at, at an address that is scanned each night.
        v6 = update(AttackSurfaceService).where(AttackSurfaceService.asset_id == 2)
        for days, there in ((90, True), (91, False)):
            await sky.db.run(v6.values(last_seen_at=NOW - days * DAY))
            rows = await listed(sky, "customer_codes=ACME&q=web-01")
            assert [(HERE_V6, 443) in where(row) for row in rows] == [there] * 2
            assert [row["places_total"] for row in rows] == [3 if there else 2] * 2
        # Never looked at, as far as is known.
        await sky.db.run(update(AttackSurfaceAsset).values(last_checked_at=None))
        answer = await sky.world.ok("GET", "/fixes")
        assert (answer["total"], answer["open_ports"], answer["unknown_ports"], answer["unscanned_ports"]) == (0, 0, 0, 5)

    run(scenario)


def test_a_name_is_with_the_same_address_however_dns_orders_them(run):
    async def scenario(sky):
        await sky.db.add(settings())
        for at, order in enumerate(((HERE, THERE), (THERE, HERE)), 1):
            its = await port(sky, await sky.db.add(name(f"www{at}.example.com", *order)), 443)
            await expose(sky, its, "weak_tls", "medium")
        assert [where(row) for row in await listed(sky)] == [[("www1.example.com", 443), ("www2.example.com", 443)]]

    run(scenario)


def test_pages_and_counts(run):
    async def scenario(sky):
        await sky.db.add(settings())
        for at in range(1, 24):
            its = await port(sky, await sky.db.add(asset(f"192.0.2.{at}")), 443)
            await expose(sky, its, "weak_tls", "medium" if at % 2 else "low")
        whole = await sky.world.ok("GET", "/fixes?limit=200")
        assert whole["message"] == "23 thing(s) to fix"
        ids = [row["id"] for row in whole["fixes"]]
        pages = [await sky.world.ok("GET", f"/fixes?limit=10&offset={offset}") for offset in (0, 10, 20, 30)]
        assert [len(page["fixes"]) for page in pages] == [10, 10, 3, 0]
        assert [row["id"] for page in pages for row in page["fixes"]] == ids and len(set(ids)) == 23
        assert {page["total"] for page in pages} == {23}
        # What there is to pick from stays the same whatever is picked.
        some = await sky.world.ok("GET", "/fixes?priority=P4&limit=1")
        assert (some["total"], some["priorities"]) == (11, {"P1": 0, "P2": 0, "P3": 12, "P4": 11, "P5": 0})
        assert (await sky.world.ok("GET", "/fixes?q=192.0.2.1"))["priorities"]["P3"] == 6

    run(scenario)


@pytest.mark.parametrize("query", ["priority=P6", "kind=port", "triage=decided", "limit=201", "offset=-1", "sort=newest"])
def test_a_filter_that_isn_t_one_is_refused(run, query):
    async def scenario(sky):
        assert (await sky.world.get(f"/fixes?{query}")).status_code == 422

    run(scenario)


# --- whose it is ------------------------------------------------------------------------------------------


def test_everyone_sees_their_own_customers_only(run):
    async def scenario(sky):
        await office(sky)
        for who in ("ana", "rita", "demoted"):
            answer = await sky.world.ok("GET", "/fixes", who=who)
            assert brief(answer["fixes"]) == [("P1", "NGINX", "ACME"), ("P2", "exposed_rdp", "ACME"), ("P3", "weak_tls", "ACME")]
            assert (answer["open_ports"], answer["unknown_ports"], answer["priorities"]["P2"]) == (4, 1, 1)
            assert "GLOBEX" not in str(answer) and "their-01" not in str(answer)
            nothing = await sky.world.ok("GET", "/fixes?customer_codes=GLOBEX", who=who)
            assert (nothing["fixes"], nothing["open_ports"], sum(nothing["priorities"].values())) == ([], 0, 0)
            assert (nothing["has_epss"], nothing["has_kev"]) == (True, True)
        assert len(await listed(sky, who="talon-analyst")) == 5
        assert (await sky.world.get("/fixes", who="portal")).status_code == 403
        assert (await sky.world.call("GET", "/fixes", who=None)).status_code == 401

    run(scenario)


def test_an_agent_that_went_to_another_customer(run):
    """Before the jobs have run again: neither customer sees the other's."""

    async def scenario(sky):
        await office(sky)
        await sky.db.run(update(Agents).where(Agents.id.in_([1, 2])).values(customer_code="GLOBEX", criticality="Critical"))
        rows = await listed(sky, "customer_codes=ACME")
        assert brief(rows) == [("P2", "exposed_rdp", "ACME"), ("P3", "weak_tls", "ACME"), ("P3", "weak_tls", "ACME")]
        assert [where(row) for row in rows[1:]] == [[(HERE, 443), ("www.example.com", 443)], [(HERE_V6, 443)]]
        # One of them counted on its ports, and the other was only suggested.
        assert [(row["agents"], row["agents_total"]) for row in rows] == [([], 0)] * 3
        assert await listed(sky, "customer_codes=ACME&q=files-01") == []
        assert brief(await listed(sky, "customer_codes=GLOBEX")) == [("P2", "exposed_database", "GLOBEX"), ("P2", "NGINX", "GLOBEX")]
        answer = await sky.world.ok("GET", "/fixes?customer_codes=ACME")
        assert (answer["open_ports"], answer["unknown_ports"]) == (4, 4)

    run(scenario)


def test_what_isn_t_there_any_more(run):
    """A port that closed, an address that isn't the customer's, and an exposure that ended."""

    async def scenario(sky):
        ids = await office(sky)
        await sky.db.run(update(AttackSurfaceService).where(AttackSurfaceService.id == ids["https"]).values(state="gone", gone_at=NOW))
        await sky.db.run(update(AttackSurfaceFinding).where(AttackSurfaceFinding.service_id == ids["https"]).values(status="resolved"))
        assert (HERE, 443) not in [place for row in await listed(sky) for place in where(row)]
        rows = await listed(sky, "q=web-01")
        assert [(called(row), where(row), row["places_total"]) for row in rows] == [
            ("NGINX", [(HERE_V6, 443), ("www.example.com", 443)], 2),
            ("weak_tls", [(HERE_V6, 443), ("www.example.com", 443)], 2),
        ]
        await sky.db.run(update(AttackSurfaceAsset).where(AttackSurfaceAsset.value == "www.example.com").values(scope="dismissed"))
        assert [where(row) for row in await listed(sky, "q=web-01")] == [[(HERE_V6, 443)]] * 2
        await sky.db.run(update(AttackSurfaceAsset).values(scope="candidate"))
        answer = await sky.world.ok("GET", "/fixes")
        assert (answer["total"], answer["open_ports"], answer["unknown_ports"]) == (0, 0, 0)

    run(scenario)


# --- how much is read -------------------------------------------------------------------------------------


def test_a_long_list_takes_no_more_queries_than_a_short_one(run):
    async def scenario(sky):
        await office(sky)
        await rule(sky, "Internet-facing servers", "Critical", "internet-exposed")

        async def queries() -> int:
            sent: List[str] = []
            note = lambda _connection, _cursor, statement, *_: sent.append(statement)  # noqa: E731
            event.listen(sky.db.engine.sync_engine, "before_cursor_execute", note)
            try:
                await listed(sky, "limit=200")
            finally:
                event.remove(sky.db.engine.sync_engine, "before_cursor_execute", note)
            return len(sent)

        few = await queries()
        for row_id in range(100, 140):
            await exposed_agent(sky, row_id, f"more-{row_id}", criticality="High")
            (matched,) = (await sky.db.rows(fixes.AttackSurfaceAgentMatch))[-1:]
            await answers(sky, matched.id, await software(sky, row_id, "Shop", *FLAWS))
        assert await queries() == few

    run(scenario)


#: Everything that goes through a port's agents and their software.
THROUGH_AGENTS = (
    *("/fixes", "/fixes?q=web-01", "/fixes?q=CVE-2026-0002", "/findings?q=web-01", "/overview", "/services?sort=vulnerability"),
    *(f"/services?{query}" for query in ("agent=matched", "agent=suggested&agent=none", "hostname=web-01", "q=web-01", "q=CVE-2026-0002")),
    *(f"/services?vulnerable={known}" for known in ("critical", "any", "none", "unknown")),
)


def in_any_order(part: Any) -> List[Any]:
    """The tables of a FROM that MySQL may take in any order."""
    if not isinstance(part, Join):
        return [part]
    return [*in_any_order(part.left), *([] if part.isouter else in_any_order(part.right))]


def test_mysql_is_told_how_to_read_more_than_two_tables(run):
    """Left to choose, it can take one that a job has just filled for an empty one, and a page then takes minutes
    (``common.joined_as_written``). SQLite shows nothing of that, so this looks at what MySQL would be sent."""

    async def scenario(sky):
        await office(sky)
        sent: List[Any] = []
        event.listen(sky.db.engine.sync_engine, "before_execute", lambda _connection, statement, *_: sent.append(statement))
        for path in THROUGH_AGENTS:
            await sky.world.ok("GET", path)
        parts = [part for statement in sent for part in visitors.iterate(statement)]
        large = [part for part in parts if isinstance(part, Select) and len(sum(map(in_any_order, part.get_final_froms()), [])) > 2]
        assert len(large) > 20
        for part in large:
            assert str(part.compile(dialect=mysql.dialect())).startswith("SELECT STRAIGHT_JOIN")
        # And what is asked for each row of another table finds its own by their index.
        for_each = [str(part.compile(dialect=mysql.dialect())) for part in parts if isinstance(part, Exists)]
        through = [f"JOIN {table} " for table in ("agents", "attack_surface_match_software", "attack_surface_agent_software")]
        assert all(any(join in text for text in for_each) for join in through)
        for text in for_each:
            assert all(text.count(join) == text.count(f"{join}FORCE INDEX") for join in through)
        # MySQL refuses a query that names an index which isn't there.
        every = " ".join(str(statement.compile(dialect=mysql.dialect())) for statement in sent)
        named = set(re.findall(r"JOIN (\w+) FORCE INDEX \((\w+)\)", every))
        assert {table for table, _ in named} == {*(join.split()[1] for join in through), "attack_surface_agent_vulnerability"}
        for table, index in named:
            its = SQLModel.metadata.tables[table]
            assert index in {"PRIMARY", *(one.name for one in (*its.indexes, *its.constraints))}

    run(scenario)
