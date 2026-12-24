"""What a run found new, told to the SOC (#1468, ``services/news.py``): from the scheduler's ticks to the
notifications in the outbox. On the harness of ``attack_surface_scan_support.py``.

What becomes of them there is in ``test_attack_surface_notifications.py``.
"""

from typing import Any
from typing import Awaitable
from typing import Callable
from typing import Dict
from typing import List
from typing import Tuple

import pytest
from loguru import logger
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import OperationalError

from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.services import news
from app.attack_surface.services import scope as scopes
from app.attack_surface.services.exposure import RULES
from app.attack_surface.utils import runs
from app.notifications.schema.events import NotificationEvent
from app.notifications.services import outbox
from app.notifications.services.event_builders import MAX_LISTED_NEWS
from app.notifications.services.notifications import _format_default_body
from tests.attack_surface_runner import Cert
from tests.attack_surface_runner import Ending
from tests.attack_surface_runner import guessed
from tests.attack_surface_runner import port
from tests.attack_surface_runner import ssh
from tests.attack_surface_scan_support import HOUR
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import Sky
from tests.attack_surface_scan_support import asset
from tests.attack_surface_scan_support import job
from tests.attack_surface_scan_support import run_scans
from tests.attack_surface_scan_support import service
from tests.attack_surface_scan_support import settings
from tests.test_attack_surface_inventory import finding
from tests.test_attack_surface_inventory import journal
from tests.test_attack_surface_nights import SEEDS
from tests.test_attack_surface_nights import company

SERVICES, EXPOSURES = "attack_surface_new_services", "attack_surface_new_exposures"
HOST, NEW = "192.0.2.10", "192.0.2.12"


def block(event: NotificationEvent) -> Dict[str, Any]:
    return event.context["attack_surface"]


def ports(event: NotificationEvent) -> List[Tuple[str, int]]:
    """What a notification names: ``(asset, port)``."""
    return [(entry["asset"], entry["port"]) for entry in (*block(event)["services"], *block(event)["exposures"])]


def told(events: List[NotificationEvent]) -> List[Any]:
    return [(event.trigger.value, ports(event)) for event in events]


async def moved_in(sky: Sky, *seeds: str) -> None:
    """A customer whose first scans are over."""
    await sky.customer(*(seeds or SEEDS))
    for _ in range(2):
        await sky.night()


def meanwhile(sky: Sky, stage: str, act: Callable[[AttackSurfaceScan], Awaitable[Any]]) -> None:
    """Do something once, while a job of this stage runs."""
    tick, waiting = sky.tick, [act]

    async def and_then(minutes: float = 1) -> Dict[str, int]:
        did = await tick(minutes)
        for running in await sky.jobs(AttackSurfaceScan.status == runs.RUNNING):
            if running.request["plan"]["stage"] == stage and waiting:
                await waiting.pop()(running)
        return did

    sky.tick = and_then  # type: ignore[method-assign]


# --- a night's news --------------------------------------------------------------------------------------


def test_what_a_night_found_new_is_told_once_its_run_is_over(monkeypatch):
    monkeypatch.setenv("COPILOT_URL", "https://copilot.example.com/")

    async def scenario(sky):
        await moved_in(sky)
        await sky.night()
        # Nobody had looked before the first two nights, and the third saw nothing new.
        assert await sky.told() == []

        sky.net.host(NEW, {3389: port("ms-wbt-server"), 5432: guessed("postgresql")})
        sky.net.hosts[HOST].tcp[8080] = port("http", product="Jetty")
        tick, by_then = sky.tick, []

        async def counted(minutes):
            await tick(minutes)
            by_then.append(len(await sky.told()))

        sky.tick = counted
        jobs = await sky.night()
        assert [job.kind for job in jobs] == ["discover", "scan", "probe"]
        assert set(by_then[:-1]) == {0} and by_then[-1] == 2
        services, exposures = await sky.told()
        assert (sky.kicked, sky.emitted) == ([services, exposures], [])

        async def place(value, number, returned=False):
            found, its = await sky.asset(value), (await sky.ports(value))[number]
            where = {"asset": value, "asset_kind": "ip", "asset_id": found.id, "service_id": its.id, "port": number, "transport": "tcp"}
            return {**where, "returned": returned, "seen_at": f"{jobs[1].started_at.isoformat()}Z"}

        run = {"customer_code": "ACME", "run_id": jobs[0].run_id, "scan_id": jobs[-1].id, "profile": "daily"}
        run |= {"started": "schedule", "started_by": None, "found_by": "the daily scan"}
        page = "https://copilot.example.com/attack-surface?customer=ACME"
        assert block(services) == {
            **run,
            "count": 3,
            "asset_count": 2,
            "severities": {},
            "services": [
                {**await place(HOST, 8080), "name": "http"},
                {**await place(NEW, 3389), "name": "ms-wbt-server"},
                # Nmap has only the port's number for this one.
                {**await place(NEW, 5432), "name": None},
            ],
            "exposures": [],
            "page_url": f"{page}&tab=changes",
        }
        assert block(exposures) == {
            **run,
            "count": 2,
            "asset_count": 1,
            "severities": {"High": 1, "Medium": 1},
            "services": [],
            "exposures": [
                {
                    **await place(NEW, number),
                    "rule": rule,
                    "title": RULES[rule].title,
                    "severity": severity,
                    "remediation": RULES[rule].remediation,
                    "identified": severity == "High",
                }
                for number, rule, severity in ((3389, "exposed_rdp", "High"), (5432, "exposed_database", "Medium"))
            ],
            # All of it is on one asset, which opens over the page.
            "page_url": f"{page}&tab=exposures&asset={(await sky.asset(NEW)).id}",
        }
        for event, kind, severity in ((services, "services", "Medium"), (exposures, "exposures", "High")):
            assert (event.customer_code, event.severity.value, event.link_url) == ("ACME", severity, block(event)["page_url"])
            assert (event.entity_type, event.entity_id) == ("attack_surface_scan", jobs[-1].id)
            assert event.dedupe_key == f"attack_surface:{kind}:{jobs[0].run_id}"
            assert (event.actor_username, event.assignee_username) == (None, None)
        assert [(event.subject, event.summary) for event in (services, exposures)] == [
            ("Attack surface: 3 new services on 2 assets (ACME)", "The daily scan found 3 newly open ports on 2 assets."),
            (f"Attack surface: 2 new exposures on {NEW} (ACME)", f"The daily scan found 2 new exposures on {NEW}: 1 High, 1 Medium."),
        ]

        await sky.night()
        assert len(await sky.told()) == 2

    run_scans(scenario, monkeypatch, company())


def test_a_port_that_came_back_is_open_again(monkeypatch):
    async def scenario(sky):
        await moved_in(sky)
        listening = sky.net.hosts[HOST].tcp.pop(3389)
        for _ in range(2):
            await sky.night()
        assert (await sky.ports(HOST))[3389].state == "gone" and await sky.told() == []
        sky.net.hosts[HOST].tcp[3389] = listening
        await sky.night()
        services, exposures = await sky.told()
        assert [entry["returned"] for entry in (*block(services)["services"], *block(exposures)["exposures"])] == [True, True]
        assert services.subject == f"Attack surface: port 3389/tcp is open again on {HOST} (ACME)"
        assert exposures.subject == f"Attack surface: Remote Desktop is open to the internet on {HOST} (ACME)"
        assert (services.link_url, block(services)["page_url"]) == (None, None)  # CoPilot doesn't know its address here

    run_scans(scenario, monkeypatch, company())


def test_a_message_names_the_worst_and_counts_the_rest(monkeypatch):
    async def scenario(sky):
        await moved_in(sky, "198.51.100.0/27")
        for last in range(1, 26):
            sky.net.host(f"198.51.100.{last}", {3389: port("ms-wbt-server") if last > 22 else guessed("ms-wbt-server")})
        await sky.night()
        services, exposures = await sky.told()
        assert (len(ports(services)), block(services)["count"], block(services)["asset_count"]) == (MAX_LISTED_NEWS, 25, 25)
        assert (len(ports(exposures)), block(exposures)["count"], block(exposures)["asset_count"]) == (MAX_LISTED_NEWS, 25, 25)
        assert ports(exposures)[:4] == [(f"198.51.100.{last}", 3389) for last in (23, 24, 25, 1)]
        assert list(block(exposures)["severities"].items()) == [("High", 3), ("Medium", 22)] and exposures.severity.value == "High"
        assert exposures.summary == "The daily scan found 25 new exposures on 25 assets: 3 High, 22 Medium."
        assert all("\n\nAnd 5 more." in _format_default_body(event) for event in (services, exposures))

    run_scans(scenario, monkeypatch)


def test_each_customer_is_told_about_its_own(monkeypatch):
    async def scenario(sky):
        await sky.customer("198.51.100.32/28", code="GLOBEX")
        await moved_in(sky)
        sky.net.host(NEW, {5900: port("vnc")})
        sky.net.host("198.51.100.33", {23: port("telnet")})
        await sky.night()
        assert sorted((event.customer_code, *told([event])[0]) for event in await sky.told()) == [
            ("ACME", EXPOSURES, [(NEW, 5900)]),
            ("ACME", SERVICES, [(NEW, 5900)]),
            ("GLOBEX", EXPOSURES, [("198.51.100.33", 23)]),
            ("GLOBEX", SERVICES, [("198.51.100.33", 23)]),
        ]

    run_scans(scenario, monkeypatch, company())


def test_who_asked_for_the_scan_is_said(monkeypatch):
    async def scenario(sky):
        await moved_in(sky)
        sky.clock.now = sky.clock.now.replace(hour=12)
        sky.net.hosts[HOST].tcp[8080] = port("http")
        await sky.world.ok("POST", "/ACME/scans", {"profile": "daily"})
        for _ in range(10):
            await sky.tick(5)
        sky.net.hosts[HOST].tcp[23] = port("telnet")
        await sky.world.ok("POST", f"/ACME/assets/{(await sky.asset(HOST)).id}/recheck", who="ana")
        for _ in range(8):
            await sky.tick(5)
        opened = "port 23/tcp: Telnet is open to the internet"
        assert [(event.actor_username, event.summary) for event in await sky.told()] == [
            ("admin", f"The daily scan admin started found port 8080/tcp open on {HOST}."),
            ("ana", f"The check ana asked for found port 23/tcp open on {HOST}."),
            ("ana", f"The check ana asked for found a new exposure on {HOST}, {opened}."),
        ]

    run_scans(scenario, monkeypatch, company())


def test_nothing_a_scanned_host_wrote_goes_out(monkeypatch):
    theirs = "WRITTEN-BY-THEM"

    async def scenario(sky):
        await moved_in(sky)
        said = {"product": theirs, "version": theirs, "hostname": theirs, "extrainfo": theirs}
        sky.net.host(NEW, {3389: port("ms-wbt-server", **said), 8080: port(f"<b>{theirs}</b>", **said)})
        expired = Cert((f"{theirs}.example.org", "shop.example.com"), expires=NOW)
        sky.net.name("shop.example.com", "198.51.100.30", listed=["crtsh"])
        sky.net.site("shop.example.com", "198.51.100.30", expired, title=theirs, server=theirs)
        await sky.night()
        services, exposures = await sky.told()
        assert {8080, 3389, 443} <= {number for _, number in ports(services)}
        assert {entry["rule"] for entry in block(exposures)["exposures"]} >= {"exposed_rdp", "certificate_expired"}
        # It is stored, and shown on CoPilot's own pages.
        stored = [str(row.evidence) for row in await sky.db.rows(AttackSurfaceFinding)]
        assert any(theirs in evidence for evidence in stored) and (await sky.ports(NEW))[3389].product == theirs
        for event in (services, exposures):
            assert theirs not in event.model_dump_json() and theirs not in _format_default_body(event)

    run_scans(scenario, monkeypatch, company())


# --- what is news ----------------------------------------------------------------------------------------


def test_only_what_is_new_and_still_there_is_told(monkeypatch):
    async def scenario(sky):
        tonight = job("probe")
        await sky.db.add(settings(), settings("GLOBEX"), job("scan"), tonight, job("scan", run_id="last night"))
        await sky.db.add(job("scan", code="GLOBEX"))
        dismissed = scopes.Verdict(scopes.DISMISSED, "declared_range", 100)

        async def opened(value, scan_id=1, code="ACME", verdict=None, state="open", status="open", **said):
            asset_id = await sky.db.add(asset(value, verdict, code))
            service_id = await sky.db.add(service(asset_id, 3389, code, state=state, name="ms-wbt-server", method="probed"))
            its = {"service_id": service_id, "scan_id": scan_id, "code": code, **said}
            await sky.db.add(
                finding(asset_id, service_id, "exposed_rdp", "high", code, status=status),
                finding(asset_id, service_id, "rdp_without_nla", "high", code),  # open since long ago
                journal(asset_id, "service_found", detail={"port": 3389}, **its),
                journal(asset_id, "finding_opened", detail={"rule": "exposed_rdp", "severity": "high"}, **its),
                # What happened to it otherwise isn't an opening.
                journal(asset_id, "service_changed", **{**its, "baseline": False}),
            )

        await opened("192.0.2.1")
        await opened("192.0.2.2", scan_id=2)  # by the job that ends the run
        await opened("192.0.2.3", baseline=True)  # a first look's find
        await opened("192.0.2.4", verdict=dismissed)
        await opened("192.0.2.5", state="gone", status="resolved")
        await opened("192.0.2.6", status="resolved")
        await opened("192.0.2.7", scan_id=3)  # another run's
        await opened("198.51.100.9", scan_id=4, code="GLOBEX")  # another customer's, were its run's id the same
        async with sky.db.session() as session:
            services, exposures = await news.queue(session, tonight)
            await session.commit()
        assert [services.queued, exposures.queued] == [True, True]
        assert ports(services.event) == [("192.0.2.1", 3389), ("192.0.2.2", 3389), ("192.0.2.6", 3389)]
        assert ports(exposures.event) == [("192.0.2.1", 3389), ("192.0.2.2", 3389)]
        assert (block(services.event)["count"], block(exposures.event)["count"]) == (3, 2)

    run_scans(scenario, monkeypatch)


@pytest.mark.parametrize(
    "name, method, told_as",
    [
        ("ssh", "probed", "ssh"),
        ("ms-wbt-server", "table", None),
        ("tcpwrapped", "probed", None),
        ("unknown", "probed", None),
        (None, None, None),
        ("https", None, "https"),  # a web probe says no method
        ("<b>ssh</b>", "probed", None),
        ("ssh\n", "probed", None),
        ("a" * 65, "probed", None),
    ],
)
def test_a_services_name_is_a_plain_word_or_none(name, method, told_as):
    assert news._name(service(1, 22, name=name, method=method)) == told_as


def test_what_was_dealt_with_while_the_run_went_on_isnt_told(monkeypatch):
    async def scenario(sky):
        await moved_in(sky)
        sky.net.host(NEW, {3389: port("ms-wbt-server")})
        sky.net.hosts[HOST].tcp[5900] = port("vnc")

        async def dismiss(_job):
            found = await sky.asset(NEW)
            body = {"reason": "a test machine", "expected_version": found.version}
            await sky.world.ok("POST", f"/ACME/assets/{found.id}/dismiss", body)

        meanwhile(sky, "probe", dismiss)
        await sky.night()
        assert told(await sky.told()) == [(SERVICES, [(HOST, 5900)]), (EXPOSURES, [(HOST, 5900)])]

    run_scans(scenario, monkeypatch, company())


# --- when a run doesn't end well -------------------------------------------------------------------------


@pytest.mark.parametrize("ending", ["it failed", "someone stopped it", "scanning was switched off"])
def test_a_run_that_ends_early_tells_what_it_had_stored(ending, monkeypatch):
    async def scenario(sky):
        await moved_in(sky)
        sky.net.host(NEW, {3389: port("ms-wbt-server")})
        if ending == "it failed":
            sky.runner.endings["probe"] = [Ending("failed", "tool_failed")]
        elif ending == "someone stopped it":
            meanwhile(sky, "probe", lambda running: sky.world.ok("POST", f"/ACME/scans/{running.id}/cancel", who="ana"))
        else:
            meanwhile(sky, "probe", lambda _running: sky.world.ok("PUT", "/global", {"scanning_enabled": False}))
        jobs = await sky.night()
        assert (jobs[-1].kind, jobs[-1].status) == ("probe", "failed" if ending == "it failed" else "cancelled")
        assert told(await sky.told()) == [(SERVICES, [(NEW, 3389)]), (EXPOSURES, [(NEW, 3389)])]
        assert {event.entity_id for event in sky.kicked} == {jobs[-1].id}

    run_scans(scenario, monkeypatch, company())


def test_news_the_outbox_refuses_is_sent_without_it(monkeypatch):
    async def scenario(sky):
        await moved_in(sky)
        sky.net.host(NEW, {3389: port("ms-wbt-server")})

        async def refuses(event, session):
            raise RuntimeError("no room")

        monkeypatch.setattr(outbox, "_add", refuses)
        jobs = await sky.night()
        assert jobs[-1].status == "completed" and (await sky.told(), sky.kicked) == ([], [])
        assert told(sky.emitted) == [(SERVICES, [(NEW, 3389)]), (EXPOSURES, [(NEW, 3389)])]

    run_scans(scenario, monkeypatch, company())


@pytest.mark.parametrize("problem", ["a bug", "a database error"])
def test_a_run_ends_even_when_its_news_cant_be_read(problem, monkeypatch):
    said: List[str] = []

    async def scenario(sky):
        await moved_in(sky)
        sky.net.host(NEW, {3389: port("ms-wbt-server")})

        async def unreadable(session, _job):
            if problem == "a bug":
                raise KeyError("what a host wrote")
            await session.execute(text("SELECT 'what a host wrote' FROM nowhere"))

        monkeypatch.setattr(news, "_new_services", unreadable)
        sink = logger.add(lambda line: said.append(line.record["message"]), level="ERROR")
        try:
            jobs = await sky.night()
        finally:
            logger.remove(sink)
        assert {job.status for job in jobs} == {"completed"}
        assert told(await sky.told()) == [(EXPOSURES, [(NEW, 3389)])]
        kind = "KeyError" if problem == "a bug" else ("ProgrammingError" if sky.db.engine.dialect.name == "mysql" else "OperationalError")
        assert said == [f"Attack surface: what run {jobs[0].run_id} found new couldn't be told ({kind})"]

    run_scans(scenario, monkeypatch, company())


@pytest.mark.parametrize("lost", ["while it is read", "while it is queued"])
def test_a_lost_transaction_ends_nothing_and_is_told_once_after_all(lost, monkeypatch):
    async def scenario(sky):
        await moved_in(sky)
        sky.net.host(NEW, {3389: port("ms-wbt-server")})
        module, name = (news, "_new_exposures") if lost == "while it is read" else (outbox, "_add")
        works, times = getattr(module, name), []

        async def at_first(*args):
            times.append(sky.clock.now)
            if len(times) == 1:
                if lost == "while it is read":
                    raise DBAPIError("SELECT", {}, Exception(2013, "Lost connection"), connection_invalidated=True)
                raise OperationalError("INSERT", {}, Exception(1213, "Deadlock found"))
            return await works(*args)

        monkeypatch.setattr(module, name, at_first)
        jobs = await sky.night()
        assert {job.status for job in jobs} == {"completed"} and times[1] - times[0] < HOUR
        assert told(await sky.told()) == [(SERVICES, [(NEW, 3389)]), (EXPOSURES, [(NEW, 3389)])]
        assert sky.kicked == await sky.told() and sky.emitted == []

    run_scans(scenario, monkeypatch, company())


def test_a_changed_service_isnt_a_new_one(monkeypatch):
    async def scenario(sky):
        await moved_in(sky)
        sky.net.hosts[HOST].tcp[22] = ssh("9.9p2")
        await sky.night()
        assert [event[0] for event in await sky.events()] == ["service_changed"] and await sky.told() == []

    run_scans(scenario, monkeypatch, company())
