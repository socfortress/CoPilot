"""E2E for the scans and the inventory (#1468) on real MySQL 8.0 and 8.4: migration b1468a0c1d2e, several backends
and people at once, and size. NOT collected by pytest: run by hand. It needs Docker, starts its own throwaway
servers on 127.0.0.1:13320 and removes them after (the helpers of ``agent_id_keys_mysql_e2e.py`` and
``automatic_tags_mysql_e2e.py``).

    cd backend && PYTHONPATH=$PWD ../.venv/bin/python tests/e2e/attack_surface_inventory_mysql_e2e.py

``mysql:8.0.46-debian`` has no arm64 build, so on Apple silicon it runs emulated: about 13 minutes there, against 5
for ``mysql:8.4.13``. ``E2E_SERVERS=8.4`` runs one server.

What it proves, with the real scheduler, ingests, routes and SQL. copilot-easm, the internet and MinIO are the unit
tests' fakes (``attack_surface_scan_support.py``), so no request leaves the machine:
- a start (``apply_migrations``) on the release before adds the five tables and touches no other, and what customers had
  set up stays; the models and the database agree; the downgrade drops the five tables only, and a new database gets
  them;
- the unit tests hold on MySQL: all of them run again on this server, those that stop CoPilot after every commit of a
  night included;
- three backends at once do the work of one: the same inventory, journal and jobs, no job handed over twice, never
  more than the scan host takes, and what is new told once;
- people at once: of decisions on one version, or scans started together, one goes through and the others are told so;
  a decision made while a scan is stored is never lost, and neither is anything the scan saw;
- customers deleted at any moment of a night: every deletion goes through, without a deadlock, and nothing is left in
  the database, at the scan host or in MinIO;
- names declared and taken back all through a night: every request goes through (once in a while a 409), a job sent a
  seed since taken back stops, and the next night has every scope as declared;
- how long the lists, the scheduler, an ingest, the clean-up and a deletion take with 20 customers and 22,000 assets,
  the statements they need, and how long they keep the backend's event loop busy.
"""

import asyncio
import gc
import json
import os
import random
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock
from unittest.mock import patch

from tests.e2e import agent_id_keys_mysql_e2e as mysql
from tests.e2e import automatic_tags_mysql_e2e as tags

SERVER = f"mysql+aiomysql://{mysql.APP['user']}:{mysql.APP['password']}@{mysql.APP['host']}:{mysql.APP['port']}"
os.environ["ATTACK_SURFACE_TEST_MYSQL"] = f"{SERVER}/{mysql.APP['database']}"  # before the harness is imported

check, query, fill_table = mysql.check, mysql.query, mysql.bulk

import pytest  # noqa: E402
from loguru import logger  # noqa: E402
from sqlalchemy import event  # noqa: E402

from app.attack_surface.models.attack_surface import AttackSurfaceAsset  # noqa: E402
from app.attack_surface.models.attack_surface import AttackSurfaceScan  # noqa: E402
from app.attack_surface.services import retention  # noqa: E402
from app.attack_surface.services import scans  # noqa: E402
from app.attack_surface.services import scheduler  # noqa: E402
from app.attack_surface.services.common import naive_now  # noqa: E402
from app.attack_surface.services.scope import follow_seeds  # noqa: E402
from app.attack_surface.utils import runs  # noqa: E402
from app.customers.routes import customers as customer_routes  # noqa: E402
from app.db.db_setup import apply_migrations  # noqa: E402
from app.db.universal_models import Customers  # noqa: E402
from tests.attack_surface_runner import Cert  # noqa: E402
from tests.attack_surface_runner import Net  # noqa: E402
from tests.attack_surface_runner import https  # noqa: E402
from tests.attack_surface_runner import port  # noqa: E402
from tests.attack_surface_runner import ssh  # noqa: E402
from tests.attack_surface_scan_support import DAY  # noqa: E402
from tests.attack_surface_scan_support import NOW  # noqa: E402
from tests.attack_surface_scan_support import WINDOWS  # noqa: E402
from tests.attack_surface_scan_support import run_scans  # noqa: E402

PREVIOUS = "a1468a0b1c2d"
#: Parents before their children.
NEW_TABLES = ("attack_surface_scan", "attack_surface_asset", "attack_surface_service", "attack_surface_event", "attack_surface_finding")
BACKEND = Path(__file__).resolve().parents[2]
#: Unit test processes at the same time, each on a schema of its own.
PROCESSES = 8


def deadlocks():
    """How many the server has broken up since it started."""
    return query("SELECT COUNT FROM information_schema.INNODB_METRICS WHERE NAME = 'lock_deadlocks'", who=mysql.ROOT)[0][0]


# -- several backends, and people, at once --


class Backends:
    """``Sky``'s minute, done by several backends at the same time, with the ingests beside them."""

    def __init__(self, sky, how_many, monkeypatch):
        self.sky, self.how_many, self.beside = sky, how_many, set()
        # One of them is always in a transaction while another asks the scan host.
        sky.runner.check = sky.minio.check = sky.world.internet.check = lambda: None
        monkeypatch.setattr(scans, "spawn", lambda work: self.beside.add(asyncio.create_task(work)))
        sky.tick, sky.settle = self.minute, self.settle

    async def minute(self, minutes=1):
        self.sky.clock.now += timedelta(minutes=minutes)
        did = await asyncio.gather(*(scheduler.run_tick() for _ in range(self.how_many)))
        await self.settle()
        return did

    async def settle(self):
        while self.beside:
            done, self.beside = self.beside, set()
            await asyncio.gather(*done)


def with_backends(how_many, scenario, net=None, run=run_scans):
    """``run_scans``, or what else starts from a ``Sky``, with so many backends, and what they logged that isn't just
    information. Answers both."""
    said = []
    sink = logger.add(lambda line: said.append(line.record["message"]), level="WARNING")
    try:
        with pytest.MonkeyPatch.context() as monkeypatch:

            async def crowded(given):
                Backends(getattr(given, "sky", given), how_many, monkeypatch)
                return await scenario(given)

            return run(crowded, monkeypatch, net), said
    finally:
        logger.remove(sink)


def codes_of(how_many, prefix="E2E"):
    return [f"{prefix}_{n:02}" for n in range(how_many)]


def premises(net, n, hosts=8):
    """What customer ``n`` has on the internet: a website, and hosts in a range of its own."""
    domain, base = f"c{n}.example.com", f"198.18.{n}."
    cert = Cert((f"www.{domain}", domain), serial=n)
    net.name(domain, f"{base}200")
    net.name(f"www.{domain}", f"{base}200", listed=["crtsh"])
    net.host(f"{base}200", {443: https(cert)})
    net.site(f"www.{domain}", f"{base}200", cert)
    for host in range(1, hosts + 1):
        net.host(f"{base}{host}", {22: ssh(), 3389: port("ms-wbt-server"), 8080: port("http", product="Jetty")})
    return domain, f"{base}0/25"


def changes(net, n, night):
    """Something of everything, a little of it every night."""
    domain, base = f"c{n}.example.com", f"198.18.{n}."
    renewed = Cert((f"www.{domain}", domain, f"new.{domain}"), expires=datetime(2028, 1, 1), serial=100 + night)
    if night == 3:  # the first miss of what is gone after the next
        del net.hosts[f"{base}1"], net.hosts[f"{base}2"].tcp[3389]
    if night == 4:
        net.name(f"new.{domain}", f"{base}201")
        net.host(f"{base}201", {6379: port("redis")})
        net.host(f"{base}200", {443: https(renewed)})
        net.site(f"www.{domain}", f"{base}200", renewed)
        net.host(f"{base}20", {5432: port("postgresql")})
        net.hosts[f"{base}3"].tcp[22] = ssh("9.9p2", "two")


async def move_in(sky, codes, **settings):
    """These customers, switched on, with what ``premises`` gave them as seeds."""
    await sky.db.add(*(Customers(customer_code=code, customer_name=code) for code in codes))
    for n, code in enumerate(codes):
        await sky.customer(f"c{n}.example.com", f"198.18.{n}.0/25", code=code, **settings)


def the_work_of(how_many, places):
    """Four nights of six customers. What is stored of each, what the scan host was asked, and what the SOC is told."""
    codes, net = codes_of(6), Net()
    for n in range(len(codes)):
        premises(net, n)

    async def scenario(sky):
        sky.runner.max_concurrent = places
        await move_in(sky, codes)
        for night in range(1, 5):
            for n in range(len(codes)):
                changes(net, n, night)
            await sky.night()
        jobs = await sky.jobs()
        stored = {
            code: (
                await sky.inventory(code),
                [
                    (job.request["plan"]["stage"], job.profile, job.status, job.error_code, job.queued_at, job.started_at, job.finished_at)
                    for job in jobs
                    if job.customer_code == code
                ],
            )
            for code in codes
        }
        told = Counter((event.customer_code, event.trigger.value, event.summary) for event in await sky.told())
        return stored, Counter(map(str, await sky.events(news=False))), jobs, len(sky.runner.sent), dict(sky.minio.objects), told

    return with_backends(how_many, scenario, net)


def several_backends():
    (alone, journal, _, _, _, news), said = the_work_of(1, places=10)
    before = deadlocks()
    (crowd, theirs, jobs, handed_over, kept, told), complaints = the_work_of(3, places=10)
    same = crowd == alone and theirs == journal
    details = f"{len(jobs)} jobs, {sum(journal.values())} events, {deadlocks() - before} deadlocks"
    check("three backends at once store what one does, and queue and end the same jobs", same, details)
    check("...without a complaint", said == complaints == [], str((said + complaints)[:3]))
    check("...no job is handed over twice", handed_over == len(jobs) == len({job.runner_job_id for job in jobs}), f"{handed_over} sent")
    check("...every raw result is kept once", len(kept) == len(jobs))
    once = told == news and set(told.values()) == {1} and len(told) == 2 * len(crowd)
    check("...and what is new is told once: every customer's services, and its exposures", once, f"{sum(told.values())} notifications")

    (_, _, jobs, handed_over, _, _), complaints = the_work_of(3, places=2)
    nights = Counter((job.customer_code, job.queued_at.date()) for job in jobs)
    done = {job.status for job in jobs} == {"completed"} and handed_over == len(jobs) and len(nights) == 24
    check("a scan host that takes two jobs gets everyone's done in a night", done and complaints == [], str(complaints[:3]))


async def at_once(sky, calls):
    """The sorted statuses of these calls, sent together."""
    return sorted(answer.status_code for answer in await asyncio.gather(*(sky.world.call(*call) for call in calls)))


def other_level(asset):
    return random.choice([level for level in ("Low", "Medium", "High", "Critical") if level != asset.criticality])


async def one_goes_through(sky, code, asset):
    """Ten times eight decisions on the version everyone has open."""
    rounds, path = [], f"/{code}/assets/{asset.id}"
    for n in range(10):
        [now] = await sky.db.rows(AttackSurfaceAsset, AttackSurfaceAsset.id == asset.id)
        version = {"expected_version": now.version}
        calls = [("PUT", f"{path}/triage", {**version, "status": "investigating", "assignee": None, "note": f"{n}.{k}"}) for k in range(4)]
        rounds.append(await at_once(sky, calls + [("PUT", f"{path}/criticality", {**version, "criticality": other_level(now)})] * 4))
    [now] = await sky.db.rows(AttackSurfaceAsset, AttackSurfaceAsset.id == asset.id)
    made = await sky.events("triage_changed", "criticality_changed")
    check(
        "eight decisions on one version at once: one goes through, the others are a 409",
        rounds == [[200] + [409] * 7] * 10,
        str(rounds[0]),
    )
    audited = [row for row in await sky.world.audit() if row.entity_id == str(asset.id)]
    check("...with one event and one audit row each", now.version - asset.version == len(made) == len(audited) == 10, f"{len(audited)}")


async def decided_meanwhile(sky, code, assets):
    """Four people who set criticalities for as long as a night lasts in which every host changed."""
    statuses, latest, over = Counter(), {}, asyncio.Event()

    async def decide():
        while not over.is_set():
            [asset] = await sky.db.rows(AttackSurfaceAsset, AttackSurfaceAsset.id == random.choice(assets).id)
            body = {"expected_version": asset.version, "criticality": other_level(asset)}
            answer = await sky.world.call("PUT", f"/{code}/assets/{asset.id}/criticality", body)
            statuses[answer.status_code] += 1
            if answer.status_code == 200 and asset.version >= latest.get(asset.value, (0,))[0]:
                latest[asset.value] = (asset.version, body["criticality"])

    for asset in assets:
        sky.net.hosts[asset.value].tcp[22] = ssh("9.9p2", "two")
    last, before = await sky.last_event(), deadlocks()
    people = [asyncio.create_task(decide()) for _ in range(4)]
    jobs = await sky.night()
    over.set()
    await asyncio.gather(*people)
    stored = await sky.assets(code)
    kept = all(stored[value].criticality == level for value, (_, level) in latest.items())
    versions = [service.version for asset in assets for service in [(await sky.ports(asset.value, code))[22]]]
    changed = await sky.events("service_changed", since=last)
    fine = {job.status for job in jobs} == {"completed"} and set(statuses) <= {200, 409} and statuses[200] > 50
    details = f"{dict(statuses)}, {deadlocks() - before} deadlocks"
    check("criticalities set all through a night: set, or a 409 when someone else was faster", fine, details)
    check("...none is lost, and nothing the scan saw is", kept and versions == ["9.9p2"] * len(assets) == [version for version in versions])
    check("...and every change is told once", len(changed) == len(assets), f"{len(changed)} of {len(assets)}")


def people_at_once():
    [code], net = codes_of(1), Net()
    premises(net, 0, hosts=100)

    async def scenario(sky):
        await move_in(sky, [code])
        for _ in range(2):
            await sky.night()
        assets = [
            asset for asset in (await sky.assets(code)).values() if 0 < int(asset.value.rpartition(".")[2].replace("com", "0")) <= 100
        ]
        await one_goes_through(sky, code, assets[0])
        levels = [
            ("PUT", f"/{code}/assets/{asset.id}/criticality", {"expected_version": 1, "criticality": "High"}) for asset in assets[1:41]
        ]
        statuses = await at_once(sky, levels)
        check("40 decisions on as many assets at once: all go through", statuses == [200] * 40, str(Counter(statuses)))

        statuses = await at_once(sky, [("POST", f"/{code}/scans", {"profile": "daily"})] * 8)
        check("a scan started eight times at once: started once", statuses == [200] + [409] * 7, str(statuses))
        statuses = await at_once(sky, [("POST", f"/{code}/assets/{assets[0].id}/recheck")] * 8)
        check("...and so is a check of one asset", statuses == [200] + [409] * 7, str(statuses))
        statuses = await at_once(sky, [("POST", f"/{code}/assets/{asset.id}/recheck") for asset in assets[1:9]])
        check("...while checks of different assets all are", statuses == [200] * 8, str(statuses))
        while any(job.status in runs.ACTIVE for job in await sky.jobs()):
            await sky.tick()
        ended = Counter((job.trigger_type, job.status) for job in await sky.jobs() if job.trigger_type != "schedule")
        check("...and all of them end", ended == {("manual", "completed"): 3, ("recheck", "completed"): 9}, str(dict(ended)))
        await decided_meanwhile(sky, code, assets)

    _, complaints = with_backends(3, scenario, net)
    check("...without a complaint", complaints == [], str(complaints[:3]))


async def gone(sky, code):
    """Through CoPilot's own deletion route."""
    async with sky.db.session() as session:
        try:
            await customer_routes.delete_customer(code, session)
            return "deleted"
        except Exception as e:  # noqa: BLE001 - counted
            return f"{type(e).__name__}: {e}"[:80]


def customers_deleted():
    """Every customer is deleted as soon as one of its jobs is queued, being handed over, running or being stored."""
    codes, net, outcomes, over = codes_of(24), Net(), Counter(), []
    for n in range(len(codes)):
        premises(net, n, hosts=4)

    async def leave(sky, code, status, tonight):
        its = (AttackSurfaceScan.customer_code == code, AttackSurfaceScan.status == status, AttackSurfaceScan.queued_at >= tonight)
        while not over and not await sky.jobs(*its):
            await asyncio.sleep(0.01)
        await asyncio.sleep(random.random() * 0.03)
        outcomes[await gone(sky, code)] += 1
        return status if not over else "late"

    async def scenario(sky):
        sky.runner.max_concurrent = 24
        await move_in(sky, codes)
        await sky.night()
        kept, before = len(sky.minio.objects), deadlocks()
        tonight = sky.clock.now = (sky.clock.now + DAY).replace(hour=1, minute=0)
        statuses = (runs.QUEUED, runs.STARTING, runs.RUNNING, runs.INGESTING)
        leaving = [asyncio.create_task(leave(sky, code, statuses[n % 4], tonight)) for n, code in enumerate(codes)]
        for _ in range(30):
            await sky.tick()
        over.append(True)
        moments = Counter(await asyncio.gather(*leaving))
        await sky.settle()
        met = deadlocks() - before
        for _ in range(5):
            await sky.tick()
        details = f"when a job was {dict(moments)}; {met} deadlocks"
        check(
            "24 customers deleted during a night: all are, without a deadlock",
            (outcomes, met) == ({"deleted": 24}, 0),
            f"{dict(outcomes)} {details}",
        )
        left = {
            table: rows
            for table in (*NEW_TABLES, "attack_surface_settings", "attack_surface_seed")
            if (rows := query(f"SELECT COUNT(*) FROM {table}")[0][0])
        }
        check("...and nothing is left in the database", left == {}, str(left))
        check("...nor at the scan host or in MinIO", (sky.runner.jobs, sky.minio.objects) == ({}, {}), f"{kept} raw results before")

    with patch.object(customer_routes, "on_customer_deleted", AsyncMock()):
        _, complaints = with_backends(3, scenario, net)
    check("...without a complaint", complaints == [], str(Counter(complaints).most_common(3)))


def seeds_changed():
    """People who declare names and take them back, all through a night."""
    codes, net, statuses = codes_of(4), Net(), Counter()
    others = [f"shop{k}.example.org" for k in range(12)]
    for n in range(len(codes)):
        domain, _ = premises(net, n, hosts=20)
        net.host(f"198.18.{n}.200", {443: https(Cert((domain, *others), serial=n))})
    for name in others:
        net.name(name, "198.19.0.1")

    async def scenario(sky):
        await move_in(sky, codes)
        for _ in range(2):
            await sky.night()
        over, declared = asyncio.Event(), {}

        async def change(code, name):
            seed_id = None
            while not over.is_set():
                if seed_id is None:
                    answer = await sky.world.call("POST", f"/{code}/seeds", {"kind": "host", "value": name})
                    seed_id = answer.json()["seed"]["id"] if answer.status_code == 200 else None
                else:
                    answer = await sky.world.call("DELETE", f"/{code}/seeds/{seed_id}")
                    seed_id = None if answer.status_code == 200 else seed_id
                statuses[answer.status_code] += 1
                await asyncio.sleep(0.1 + random.random() * 0.3)
            declared[code, name] = seed_id is not None

        before = deadlocks()
        people = [asyncio.create_task(change(code, name)) for code in codes for name in others]
        jobs = await sky.night()
        over.set()
        await asyncio.gather(*people)
        stopped = Counter(job.error_code for job in jobs if job.status != "completed")
        details = f"{dict(statuses)}, {deadlocks() - before} deadlocks; jobs stopped: {dict(stopped)}"
        # A deadlock's victim is a 409. The slower the machine, the longer the night, and the more is asked in it.
        fine = set(statuses) <= {200, 409} and statuses[409] * 500 <= statuses[200] and set(stopped) <= {scans.SCOPE_CHANGED}
        check("seeds added and removed all through a night: they are, or once in a while a 409", fine, details)
        await sky.night()
        wrong = []
        for code in codes:
            stored = await sky.assets(code)
            wrong += [name for name in others if (stored[name].scope == "in_scope") != declared[code, name]]
            async with sky.db.session() as session:
                wrong += [code] * await follow_seeds(session, code, naive_now())
        check("...and the next night has every scope as declared", wrong == [], f"{sum(declared.values())} of {len(declared)} declared")

    _, complaints = with_backends(3, scenario, net)
    check("...without a complaint", complaints == [], str(complaints[:3]))


# -- size --

SIZE = 20
#: Of each customer: addresses and names in scope, candidates, and assets someone dismissed.
ADDRESSES, NAMES, CANDIDATES, DISMISSED = 500, 500, 100, 10
EVENTS = 10
NIGHTS = 100
#: What is older than this goes when the clean-up runs.
OLD = NOW - retention.KEPT - DAY


def stock(codes):
    """What 100 nights would have left of these customers, written as the tables hold it. The ids are given:
    the tables start empty. Every third event and job is older than the clean-up keeps."""
    assets, services, findings, events, jobs = [], [], [], [], []
    when = lambda n: NOW - timedelta(days=(n * 7) % 600)  # noqa: E731
    for at, code in enumerate(codes):
        values = [("ip", f"198.{18 + n // 250}.{at}.{n % 250 + 1}", "in_scope") for n in range(ADDRESSES)]
        values += [("dns_domain", f"h{n}.c{at}.example.com", "in_scope") for n in range(NAMES)]
        values += [("dns_domain", f"shop{n}.c{at}.example.net", "candidate") for n in range(CANDIDATES)]
        values += [("dns_domain", f"isp{n}.c{at}.example.net", "dismissed") for n in range(DISMISSED)]
        for kind, value, scope in values:
            asset_id = len(assets) + 1
            reason = {"in_scope": "declared_range" if kind == "ip" else "declared_domain", "candidate": "undeclared_domain"}.get(
                scope,
                "outside_ranges",
            )
            assets.append(
                {
                    "id": asset_id,
                    "customer_code": code,
                    "kind": kind,
                    "value": value,
                    "scope": scope,
                    "scope_reason": reason,
                    "confidence": 90,
                    "discovery": json.dumps({"seed": None, "steps": []}),
                    "criticality": "High" if asset_id % 7 == 0 else None,
                    "first_seen_at": NOW - 300 * DAY,
                    "last_seen_at": NOW - DAY,
                    "last_check_result": "answered",
                    "dismissed_reason": "the ISP's" if scope == "dismissed" else None,
                },
            )
            for n in range(EVENTS):
                detail = json.dumps({"port": 22, "transport": "tcp", "name": "ssh"})
                events.append(
                    {"customer_code": code, "asset_id": asset_id, "kind": "service_found", "baseline": n == 0, "detail": detail}
                    | {"observed_at": when(len(events)), "recorded_at": when(len(events))},
                )
            if kind != "ip":
                continue
            for number, name, state in ((22, "ssh", "open"), (443, "http", "open"), (3389, "ms-wbt-server", "gone")):
                services.append(
                    {
                        "id": len(services) + 1,
                        "asset_id": asset_id,
                        "customer_code": code,
                        "transport": "tcp",
                        "port": number,
                        "state": state,
                        "name": name,
                        "tls_cert_sha256": f"{asset_id % 10:064x}" if number == 443 else None,
                        "first_seen_at": NOW - 300 * DAY,
                        "last_seen_at": NOW - DAY,
                        "gone_at": OLD if state == "gone" and asset_id % 2 else (NOW - 30 * DAY if state == "gone" else None),
                    },
                )
            if asset_id % 5 == 0:
                findings.append(
                    {
                        "customer_code": code,
                        "asset_id": asset_id,
                        "service_id": len(services) - 1,
                        "rule": "certificate_self_signed",
                        "dedupe_key": f"certificate_self_signed:{asset_id}:tcp/443",
                        "severity": "low",
                        "status": "open" if asset_id % 10 else "resolved",
                        "first_seen_at": NOW - 300 * DAY,
                        "opened_at": NOW - 300 * DAY,
                        "last_seen_at": NOW - DAY,
                        "resolved_at": OLD if asset_id % 10 == 0 else None,
                    },
                )
        for night in range(NIGHTS):
            for stage in ("discover", "scan", "probe"):
                queued = when(night * 3) + timedelta(hours=1)
                jobs.append(
                    {"customer_code": code, "run_id": f"{at:02}{night:030}", "kind": runs.KINDS[stage], "profile": "daily"}
                    | {"trigger_type": "schedule", "request": json.dumps({"plan": {"stage": stage, "then": []}}), "status": "completed"}
                    | {
                        "status_changed_at": queued,
                        "queued_at": queued,
                        "started_at": queued,
                        "finished_at": queued + timedelta(minutes=9),
                    },
                )
    for table, rows in (
        ("attack_surface_asset", assets),
        ("attack_surface_service", services),
        ("attack_surface_finding", findings),
        ("attack_surface_scan", jobs),
        ("attack_surface_event", events),
    ):
        for at in range(0, len(rows), 20000):
            fill_table(table, rows[at : at + 20000])
    return {"assets": len(assets), "services": len(services), "findings": len(findings), "events": len(events), "jobs": len(jobs)}


def size():
    codes = ["ACME", *codes_of(SIZE - 1, "E2E_SIZE")]

    async def scenario(sky):
        server = tags.Server()
        event.listen(sky.db.engine.sync_engine, "before_cursor_execute", server.count)
        try:
            await sky.db.add(*(Customers(customer_code=code, customer_name=code) for code in codes[1:]))
            for at, code in enumerate(codes):
                await sky.customer(f"c{at}.example.com", f"198.18.{at}.0/24", f"198.19.{at}.0/24", code=code, enabled=at == 0)
            begun = time.monotonic()
            made = stock(codes)
            print(f"  ({', '.join(f'{count:,} {name}' for name, count in made.items())}, written in {time.monotonic() - begun:.0f} s)")
            await lists(sky, server, codes)
            await clean_up(sky, server)
            await a_night(sky, server)
            await a_deletion(sky, server)
        finally:
            event.remove(sky.db.engine.sync_engine, "before_cursor_execute", server.count)
            await server.engine.dispose()

    with patch.object(customer_routes, "on_customer_deleted", AsyncMock()):
        _, complaints = with_backends(1, scenario)
    check("...without a complaint", complaints == [], str(complaints[:3]))


async def lists(sky, server, codes):
    async def ok(path, who="admin"):
        answer = await sky.world.call("GET", path, who=who)
        assert answer.status_code == 200, f"{path}: {answer.status_code} {answer.text[:300]}"
        return answer.json()

    def every(path, passed, within=5, who="admin"):
        return server.measured(f"{path} ({who})", lambda: ok(path, who), passed, within)

    in_scope = SIZE * (ADDRESSES + NAMES)
    await every("/overview", lambda found: [entry["addresses"] for entry in found["customers"][:SIZE]] == [ADDRESSES] * SIZE)
    await every("/assets", lambda found: found["total"] == in_scope and len(found["assets"]) == 50)
    await every("/assets?sort=criticality&criticality=High", lambda found: 0 < found["total"] < in_scope)
    await every("/assets?q=h49", lambda found: found["total"] == SIZE * 11)
    await every(f"/assets?sort=value&offset={in_scope - 50}", lambda found: len(found["assets"]) == 50)
    await every("/assets?scope=candidate&scope=dismissed", lambda found: found["total"] == SIZE * (CANDIDATES + DISMISSED))
    await every("/services?port=443", lambda found: found["total"] == SIZE * ADDRESSES)
    await every(f"/services?certificate={7:064x}", lambda found: found["total"] == SIZE * ADDRESSES // 10)
    await every("/findings", lambda found: found["total"] == SIZE * ADDRESSES // 10)
    middle = query("SELECT id FROM attack_surface_event ORDER BY id LIMIT 1 OFFSET 100000")[0][0]
    await every("/events", lambda found: len(found["events"]) == 50 and found["more"])
    newer = query("SELECT recorded_at FROM attack_surface_event WHERE id = %s", (middle,))[0][0]
    older = lambda found: [event["recorded_at"] <= f"{newer.isoformat()}Z" for event in found["events"]] == [True] * 50  # noqa: E731
    await every(f"/events?before={middle}&kind=service_found", older)
    await every("/scans", lambda found: len(found["runs"]) == 50 and found["more"])
    asset_id = query("SELECT id FROM attack_surface_asset WHERE customer_code = 'ACME' AND kind = 'ip' LIMIT 1")[0][0]
    await every(f"/ACME/assets/{asset_id}", lambda found: len(found["asset"]["services"]) == 3)
    await every("/assets", lambda found: found["total"] == ADDRESSES + NAMES, who="ana")
    await every("/overview", lambda found: len(found["customers"]) == 1, who="ana")


async def a_night(sky, server):
    """ACME's first night among them, of the 1,000 assets that are already stored. Every address answers as it did. The
    event loop's figure includes the fake scan host, which builds its results in this process (about 100 ms at a time);
    what the test itself holds is frozen, so the garbage collector's passes over it (another 200 ms) don't count."""
    retention._last = later = NOW.replace(hour=12)  # the clean-up has its own measurement
    at_rest = lambda: scheduler.run_tick(now=later)  # noqa: E731
    await server.measured("a minute of the scheduler with nothing to do", at_rest, lambda did: did["queued"] == 0, within=5)
    check("...in a few statements", server.statements < 40, f"{server.statements}")
    for n in range(ADDRESSES):
        sky.net.host(f"198.{18 + n // 250}.0.{n % 250 + 1}", {22: ssh(), 443: port("http")})
    for n in range(NAMES):
        sky.net.name(f"h{n}.c0.example.com", f"198.{18 + n // 250}.0.{n % 250 + 1}")
    before = await sky.last_event()
    gc.collect()
    gc.freeze()
    try:
        jobs = await server.measured(
            "a night of 1,000 assets",
            sky.night,
            lambda jobs: {job.status for job in jobs} == {"completed"},
            within=300,
        )
    finally:
        gc.unfreeze()
    stored = query("SELECT COUNT(*) FROM attack_surface_asset WHERE customer_code = 'ACME' AND last_scan_id IS NOT NULL")[0][0]
    check("...which stores every asset", stored >= ADDRESSES, f"{stored}; {[(job.kind, job.finished_at) for job in jobs]}")
    news = query("SELECT kind, COUNT(*) FROM attack_surface_event WHERE id > %s AND NOT baseline GROUP BY kind", (before,))
    print(f"  (what it told: {dict(news)})")


async def clean_up(sky, server):
    old = (
        ("event", "recorded_at < %s"),
        ("scan", "queued_at < %s"),
        ("finding", "status = 'resolved' AND resolved_at < %s"),
        ("service", "state = 'gone' AND gone_at < %s"),
    )
    before = NOW - retention.KEPT

    def counted():
        return {table: query(f"SELECT COUNT(*) FROM attack_surface_{table} WHERE {where}", (before,))[0][0] for table, where in old}

    due = counted()
    retention._last = None
    async with sky.db.session() as session:
        deleted = await server.measured(
            f"the clean-up of what is older than 400 days: {', '.join(f'{count:,} {table}s' for table, count in due.items())}",
            lambda: retention.apply_hourly(session, NOW),
            lambda deleted: deleted == sum(due.values()) and set(counted().values()) == {0},
            within=retention.SECONDS + 10,
        )
    print(f"  ({deleted:,} rows deleted in an hour's turn)")


async def a_deletion(sky, server):
    code = "E2E_SIZE_05"
    async with sky.db.session() as session:
        deletion = await server.measured(
            "deleting a customer with 1,110 assets",
            lambda: customer_routes.delete_customer(code, session),
            lambda answer: answer.success,
            within=30,
        )
    gone = query("SELECT COUNT(*) FROM attack_surface_asset WHERE customer_code = %s", (code,))[0][0]
    check("...which takes everything of it along", gone == 0 and deletion.success)


# -- the unit tests --


def schemas(how_many):
    """Empty copies of the schema at the head, as ``t0``, ``t1``..., for the copilot user. Their tables have no files of
    their own: every test empties them, and MySQL would make each file again, up to a second a table on a busy disk."""
    script = "mysqldump --no-data copilot > /tmp/schema.sql && mysql -e 'SET GLOBAL innodb_file_per_table = OFF'"
    for n in range(how_many):
        script += f" && mysql -e 'DROP DATABASE IF EXISTS t{n}; CREATE DATABASE t{n}; GRANT ALL ON t{n}.* TO copilot'"
        script += f" && mysql --init-command='SET SESSION foreign_key_checks = 0' t{n} < /tmp/schema.sql"
    script += " && mysql -e 'SET GLOBAL innodb_file_per_table = ON'"
    made = subprocess.run(
        ["docker", "exec", "-e", f"MYSQL_PWD={mysql.ROOT['password']}", "-e", "MYSQL_USER=root", mysql.CONTAINER, "sh", "-c", script],
        capture_output=True,
        text=True,
    )
    assert made.returncode == 0, made.stderr[-500:]


def the_unit_tests(which="test_attack_surface_*.py"):
    """Every attack surface unit test again, on this server: PROCESSES at once, each on a copy of the schema."""
    files = sorted(str(path.relative_to(BACKEND)) for path in (BACKEND / "tests").glob(which))
    # As the unit tests run: no database but their own.
    env = {**os.environ, "MYSQL_URL": "127.0.0.1:1", "MYSQL_USER": "none", "MYSQL_PASSWORD": "none", "MYSQL_ROOT_PASSWORD": "none"}
    pytest_ = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "addopts="]
    listed = subprocess.run([*pytest_, "--collect-only", *files], cwd=BACKEND, env=env, capture_output=True, text=True).stdout
    ids = [line.removeprefix("backend/") for line in listed.splitlines() if "::" in line]
    schemas(PROCESSES)
    begun, failed, codes = time.monotonic(), [], []
    with tempfile.TemporaryDirectory() as folder:
        running = []
        for n in range(PROCESSES):
            Path(folder, f"{n}.args").write_text("\n".join(ids[n::PROCESSES]))
            output = open(Path(folder, f"{n}.txt"), "w")
            own = {**env, "ATTACK_SURFACE_TEST_MYSQL": f"{SERVER}/t{n}"}
            running.append(
                (
                    subprocess.Popen([*pytest_, f"@{folder}/{n}.args"], cwd=BACKEND, env=own, stdout=output, stderr=subprocess.STDOUT),
                    output,
                ),
            )
        for process, output in running:
            codes.append(process.wait())
            output.close()
            failed += [line for line in Path(output.name).read_text().splitlines() if line.startswith(("FAILED", "ERROR"))]
    details = f"{time.monotonic() - begun:.0f} s, {PROCESSES} processes; {failed[:5]}"
    check(f"the {len(ids)} attack surface unit tests pass on this server too", ids and codes == [0] * PROCESSES and not failed, details)


# -- the migration --


def agree():
    return tags.new_tables(set(NEW_TABLES)) == set(NEW_TABLES) and tags.model_differences(set(NEW_TABLES)) == []


def set_up(code):
    """What a customer had set up before this release."""
    fill_table("customers", [{"customer_code": code, "customer_name": code}])
    windows = json.dumps(WINDOWS)
    fill_table("attack_surface_settings", [{"customer_code": code, "enabled": 1, "acknowledged_text_version": 1, "windows": windows}])
    fill_table("attack_surface_seed", [{"customer_code": code, "kind": "domain", "value": "example.com", "source": "manual"}])
    fill_table("attack_surface_exclusion", [{"customer_code": code, "kind": "name", "target": "fragile.example.com", "reason": "fragile"}])


def setups():
    return [query(f"SELECT * FROM {table}") for table in ("attack_surface_settings", "attack_surface_seed", "attack_surface_exclusion")]


def migration():
    mysql.alembic("upgrade", PREVIOUS)
    set_up("E2E_SET_UP")
    before, kept = tags.tables(), setups()
    begun = time.monotonic()
    apply_migrations()
    seconds, after = time.monotonic() - begun, tags.tables()
    check("a start on the release before adds the five tables", agree(), f"{seconds:.1f} s; {tags.model_differences(set(NEW_TABLES))}")
    check(
        "...touches no other, and what customers had set up stays",
        {name: after.get(name) for name in before} == before and setups() == kept,
    )
    apply_migrations()
    check("a second start changes nothing", tags.tables() == after)
    fill_table("attack_surface_scan", [{"customer_code": "E2E_SET_UP", "run_id": "r" * 32, "kind": "scan", "profile": "daily"} | QUEUED])
    mysql.alembic("downgrade", PREVIOUS)
    check("the downgrade drops the five tables and no other, with rows in them", tags.tables() == before and setups() == kept)
    apply_migrations()
    query("DELETE FROM customers WHERE customer_code = 'E2E_SET_UP'")


QUEUED = {"trigger_type": "schedule", "request": "{}", "status": "queued", "status_changed_at": NOW, "queued_at": NOW}


def a_new_database():
    query("DROP DATABASE copilot", who=mysql.ROOT)
    query("CREATE DATABASE copilot", who=mysql.ROOT)
    apply_migrations()
    check("a new database gets the same", agree())


# -- the server --


def scenarios():
    several_backends()
    people_at_once()
    customers_deleted()
    seeds_changed()
    size()


def main():
    for image, platform in mysql.SERVERS:
        print(f"\n{image}{' (emulated)' if platform else ''}")
        try:
            mysql.start(image, platform)
            migration()
            the_unit_tests()
            scenarios()
            a_new_database()
        finally:
            mysql.stop()
    failed = [label for label, passed in mysql.results if not passed]
    print(f"\n{len(mysql.results) - len(failed)} passed, {len(failed)} failed")
    sys.exit(1 if failed or not mysql.results else 0)


if __name__ == "__main__":
    main()
