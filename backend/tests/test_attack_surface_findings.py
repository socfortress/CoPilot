"""Findings kept in step with the exposure rules (#1468): one row for ever, an event for every opening
and every end, and nothing changed by a rule that can't tell. In-memory SQLite."""

from datetime import datetime
from datetime import timedelta

from sqlalchemy import select

from app.attack_surface.models.attack_surface import AttackSurfaceAsset
from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.models.attack_surface import AttackSurfaceScan
from app.attack_surface.models.attack_surface import AttackSurfaceService
from app.attack_surface.services.findings import Seen
from app.attack_surface.services.findings import resolve_findings
from app.attack_surface.services.findings import review_service
from tests.attack_surface_support import run

FIRST = datetime(2026, 12, 1, 3)
NIGHT = timedelta(days=1)
#: How long after a scan saw something it is stored.
STORED_AFTER = timedelta(minutes=5)


async def port(world, number=3389, name="ms-wbt-server", **more):
    """An open port on an asset of ACME's."""
    seen = {"first_seen_at": FIRST, "last_seen_at": FIRST}
    scope = {"scope": "in_scope", "scope_reason": "declared_range", "confidence": 100, "discovery": {}}
    asset_id = await world.db.add(AttackSurfaceAsset(customer_code="ACME", kind="ip", value=f"192.0.2.{number % 250}", **scope, **seen))
    known = {"transport": "tcp", "state": "open", "name": name, "method": "probed", **seen, **more}
    return await world.db.add(AttackSurfaceService(asset_id=asset_id, customer_code="ACME", port=number, **known))


async def review(world, service_id, now, *, scripts=(), identified=True, baseline=False, **changes):
    """One night's review of a port, in a transaction of its own."""
    scan_id = await world.db.add(
        AttackSurfaceScan(customer_code="ACME", run_id="r", kind="scan", profile="daily", trigger_type="schedule", status="ingesting"),
    )
    async with world.db.session() as session:
        service = await session.get(AttackSurfaceService, service_id)
        for name, value in changes.items():
            setattr(service, name, value)
        query = select(AttackSurfaceFinding).where(AttackSurfaceFinding.service_id == service_id)
        stored = {finding.rule: finding for finding in (await session.execute(query)).scalars()}
        records = {script["id"]: script for script in scripts}
        await review_service(
            session,
            service,
            stored,
            records,
            Seen(now, now + STORED_AFTER),
            scan_id=scan_id,
            identified=identified,
            baseline=baseline,
        )
        await session.commit()
    return scan_id


async def findings(world):
    return {finding.rule: finding for finding in await world.db.rows(AttackSurfaceFinding)}


async def journal(world):
    return [(event.kind, event.detail, event.baseline) for event in await world.db.rows(AttackSurfaceEvent)]


def test_a_finding_opens_once_and_comes_back_as_the_same_row(monkeypatch):
    async def scenario(world):
        service_id = await port(world)
        scan_id = await review(world, service_id, FIRST, baseline=True)
        [opened] = await world.db.rows(AttackSurfaceFinding)
        assert (opened.rule, opened.severity, opened.status) == ("exposed_rdp", "high", "open")
        assert opened.dedupe_key == f"exposed_rdp:{opened.asset_id}:tcp/3389"
        assert opened.evidence == {"port": 3389}
        [event] = await world.db.rows(AttackSurfaceEvent)
        assert (event.scan_id, event.service_id, event.asset_id) == (scan_id, service_id, opened.asset_id)
        assert (event.observed_at, event.recorded_at) == (FIRST, FIRST + STORED_AFTER)

        # The next night it is still there: seen again, and no news.
        await review(world, service_id, FIRST + NIGHT, version="10.0")
        still = (await findings(world))["exposed_rdp"]
        assert still.evidence == {"port": 3389, "version": "10.0"}
        assert (still.first_seen_at, still.opened_at, still.last_seen_at) == (FIRST, FIRST, FIRST + NIGHT)

        # Something else answers there now, and then it is back.
        await review(world, service_id, FIRST + 2 * NIGHT, name="ssh", version=None)
        ended = (await findings(world))["exposed_rdp"]
        assert (ended.status, ended.resolved_at, ended.last_seen_at) == ("resolved", FIRST + 2 * NIGHT, FIRST + NIGHT)
        await review(world, service_id, FIRST + 3 * NIGHT, name="ms-wbt-server")
        back = (await findings(world))["exposed_rdp"]
        assert back.id == opened.id and back.status == "open" and back.resolved_at is None
        assert (back.first_seen_at, back.opened_at) == (FIRST, FIRST + 3 * NIGHT)

        about = {"rule": "exposed_rdp", "severity": "high"}
        assert await journal(world) == [
            ("finding_opened", about, True),
            ("finding_resolved", about, False),
            ("finding_opened", {**about, "returned": True}, False),
        ]

    run(scenario, monkeypatch)


def test_a_rule_that_cant_tell_changes_nothing(monkeypatch):
    async def scenario(world):
        def script(outcome, **more):
            return [{"id": "rdp-enum-encryption", "outcome": outcome, **more}]

        service_id = await port(world)
        without_nla = "Security layer\n  CredSSP (NLA): SUCCESS\n  Native RDP: SUCCESS"
        await review(world, service_id, FIRST, scripts=script("output", output=without_nla))
        assert set(await findings(world)) == {"exposed_rdp", "rdp_without_nla"}
        # The script failed, or never ran.
        for night, scripts in enumerate((script("failed", reason="timeout"), []), start=1):
            await review(world, service_id, FIRST + night * NIGHT, scripts=scripts)
            unsure = (await findings(world))["rdp_without_nla"]
            assert (unsure.status, unsure.last_seen_at) == ("open", FIRST)
        # It says so now.
        await review(world, service_id, FIRST + 3 * NIGHT, scripts=script("output", output="CredSSP (NLA): SUCCESS"))
        assert (await findings(world))["rdp_without_nla"].status == "resolved"

    run(scenario, monkeypatch)


def test_a_port_that_is_only_known_to_be_open_keeps_its_evidence(monkeypatch):
    async def scenario(world):
        service_id = await port(world)
        await review(world, service_id, FIRST, version="10.0")
        # Not identified this night, so what the rules see is what was stored, now with an older date.
        await review(world, service_id, FIRST + NIGHT, identified=False, method="table")
        kept = (await findings(world))["exposed_rdp"]
        assert (kept.severity, kept.evidence) == ("high", {"port": 3389, "version": "10.0"})
        assert kept.last_seen_at == FIRST + NIGHT

    run(scenario, monkeypatch)


def test_what_is_gone_ends_its_findings_and_no_others(monkeypatch):
    async def scenario(world):
        first, second = await port(world), await port(world, 23, "telnet")
        await review(world, first, FIRST)
        scan_id = await review(world, second, FIRST)
        async with world.db.session() as session:
            assert await resolve_findings(session, FIRST + NIGHT, AttackSurfaceFinding.service_id == second, scan_id=scan_id) == 1
            # A second time there is nothing left to end.
            assert await resolve_findings(session, FIRST + NIGHT, AttackSurfaceFinding.service_id == second) == 0
            await session.commit()
        found = await findings(world)
        assert (found["exposed_rdp"].status, found["exposed_telnet"].status) == ("open", "resolved")
        assert found["exposed_telnet"].resolved_at == FIRST + NIGHT
        last = (await world.db.rows(AttackSurfaceEvent))[-1]
        assert (last.kind, last.service_id, last.scan_id) == ("finding_resolved", second, scan_id)
        assert last.detail == {"rule": "exposed_telnet", "severity": "high"}

    run(scenario, monkeypatch)
