"""What people decide about an asset, and the scans they start and stop (#1468): the real router on a real
in-memory database, with a runner that scans an invented internet.

Pinned here:
- a decision is made for the version its caller read, stored with who and when, noted in the journal and audited,
  all in one transaction. One that changes nothing writes nothing;
- an assignee is a SOC user who can see the customer;
- a dismissed asset isn't scanned any more and its findings end; restored, the seeds say whose it is;
- a scan, a re-check and their end are asked for in the customer's own order, and refused in words.
"""

from typing import Any
from typing import Dict
from typing import List

import pytest
from sqlalchemy import update
from sqlalchemy.exc import OperationalError

from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.models.attack_surface import AttackSurfaceSeed
from app.attack_surface.schema.inventory import NO_REASON
from app.attack_surface.services import decisions
from app.attack_surface.services import runner_client
from app.attack_surface.services import scans
from app.attack_surface.services import scope as scopes
from app.auth.models.users import User
from app.time_utils import now_utc
from tests.attack_surface_scan_support import DAY
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import Sky
from tests.attack_surface_scan_support import asset
from tests.attack_surface_scan_support import exclusion
from tests.attack_surface_scan_support import job
from tests.attack_surface_scan_support import name
from tests.attack_surface_scan_support import run_scans
from tests.attack_surface_scan_support import settings
from tests.test_attack_surface_nights import SEEDS
from tests.test_attack_surface_nights import company

HOST = "192.0.2.10"
TRIAGE = {"status": "investigating", "assignee": "rita", "note": "who runs this?"}


async def decided(sky: Sky) -> List[Any]:
    """What the journal says people did."""
    rows = await sky.db.rows(AttackSurfaceEvent, AttackSurfaceEvent.scan_id.is_(None))
    return [(row.kind, row.actor_username, row.detail) for row in rows]


async def audited(sky: Sky) -> List[Any]:
    return [(row.action, row.actor_username, row.old_value, row.new_value) for row in await sky.world.audit()]


# --- triage and criticality -------------------------------------------------------------------------


def test_triage_is_stored_with_who_and_when(monkeypatch):
    async def scenario(sky):
        await sky.db.add(settings(), asset(HOST))
        found = (await sky.world.ok("PUT", "/ACME/assets/1/triage", {**TRIAGE, "expected_version": 1}, "ana"))["asset"]
        assert (found["triage_status"], found["triage_assignee"], found["triage_note"]) == ("investigating", "rita", "who runs this?")
        assert (found["triage_by_username"], found["triage_at"], found["version"]) == ("ana", "2026-12-21T03:00:00Z", 2)
        untriaged = {"status": "untriaged", "assignee": None}
        after = {"status": "investigating", "assignee": "rita"}
        assert await decided(sky) == [("triage_changed", "ana", {"before": untriaged, "after": after, "note": "who runs this?"})]
        assert await audited(sky) == [
            (
                "attack_surface.asset_triage",
                "ana",
                {"value": HOST, **untriaged, "note": None},
                {"value": HOST, **after, "note": "who runs this?"},
            ),
        ]

        # Saving the same again writes nothing, and the version read before is too old for anything else.
        before = await sky.world.written()
        await sky.world.ok("PUT", "/ACME/assets/1/triage", {**TRIAGE, "expected_version": 2}, "rita")
        assert await sky.world.written() == before
        stale = {**TRIAGE, "status": "expected", "expected_version": 1}
        await sky.world.refused(409, decisions.STALE, "PUT", "/ACME/assets/1/triage", stale, "rita")

        # A responder's change; the note stays as it is, so the journal doesn't repeat it.
        await sky.world.ok("PUT", "/ACME/assets/1/triage", {**TRIAGE, "status": "expected", "assignee": " ", "expected_version": 2}, "rita")
        row = await sky.asset(HOST)
        assert (row.triage_status, row.triage_assignee, row.triage_by_username, row.version) == ("expected", None, "rita", 3)
        assert (await decided(sky))[-1] == ("triage_changed", "rita", {"before": after, "after": {"status": "expected", "assignee": None}})

    run_scans(scenario, monkeypatch)


def test_an_assignee_is_a_soc_user_who_can_see_the_customer(monkeypatch):
    async def scenario(sky):
        await sky.db.add(User(id=20, username="gone", password="x" * 8, email="g@example.com", role_id=1, disabled_at=now_utc()))
        await sky.db.add(User(id=21, username="theirs", password="x" * 8, email="t@example.com", role_id=2))
        await sky.db.add(settings(), asset(HOST))
        for who in ("portal", "nobody", "gone", "theirs"):
            body = {**TRIAGE, "assignee": who, "expected_version": 1}
            await sky.world.refused(422, decisions.BAD_ASSIGNEE, "PUT", "/ACME/assets/1/triage", body)
        for version, who in enumerate(("admin", "ana", "rita"), 1):
            saved = await sky.world.ok("PUT", "/ACME/assets/1/triage", {**TRIAGE, "assignee": who, "expected_version": version})
            assert saved["asset"]["triage_assignee"] == who

        # Whoever has it already may keep it, whatever became of them.
        await sky.db.run(update(User).where(User.username == "rita").values(disabled_at=now_utc()))
        await sky.world.ok("PUT", "/ACME/assets/1/triage", {**TRIAGE, "note": "asked again", "expected_version": 4})
        assert (await sky.asset(HOST)).triage_note == "asked again"

    run_scans(scenario, monkeypatch)


@pytest.mark.parametrize(
    "change",
    [
        {"status": "done"},
        {"note": "<b>theirs</b>"},
        {"note": "x" * 501},
        {"note": ...},
        {"assignee": ...},
        {"expected_version": ...},
        {"expected_version": 0},
        {"expected_version": "1"},
        {"severity": "high"},
    ],
)
def test_a_triage_that_isn_t_one_is_a_422(change, monkeypatch):
    async def scenario(sky):
        await sky.db.add(settings(), asset(HOST))
        body = {name: value for name, value in {**TRIAGE, "expected_version": 1, **change}.items() if value is not ...}
        before = await sky.world.written()
        assert (await sky.world.call("PUT", "/ACME/assets/1/triage", body)).status_code == 422
        assert await sky.world.written() == before

    run_scans(scenario, monkeypatch)


def test_criticality_is_stored_with_who_and_when(monkeypatch):
    async def scenario(sky):
        await sky.db.add(settings(), asset(HOST))
        found = (await sky.world.ok("PUT", "/ACME/assets/1/criticality", {"criticality": "high", "expected_version": 1}, "ana"))["asset"]
        assert (found["criticality"], found["criticality_by_username"], found["criticality_at"]) == ("High", "ana", "2026-12-21T03:00:00Z")
        before = await sky.world.written()
        await sky.world.ok("PUT", "/ACME/assets/1/criticality", {"criticality": "High", "expected_version": 2}, "ana")
        assert await sky.world.written() == before
        await sky.world.refused(409, decisions.STALE, "PUT", "/ACME/assets/1/criticality", {"criticality": None, "expected_version": 1})
        assert (await sky.world.call("PUT", "/ACME/assets/1/criticality", {"expected_version": 2})).status_code == 422
        await sky.world.ok("PUT", "/ACME/assets/1/criticality", {"criticality": None, "expected_version": 2})
        assert await decided(sky) == [
            ("criticality_changed", "ana", {"before": None, "after": "High"}),
            ("criticality_changed", "admin", {"before": "High", "after": None}),
        ]
        assert (await audited(sky))[0] == (
            "attack_surface.asset_criticality",
            "ana",
            {"value": HOST, "criticality": None},
            {"value": HOST, "criticality": "High"},
        )

    run_scans(scenario, monkeypatch)


# --- dismissing -------------------------------------------------------------------------------------


def test_a_dismissed_asset_is_left_alone_until_someone_restores_it(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        host = await sky.asset(HOST)
        path, last = f"/ACME/assets/{host.id}", await sky.last_event()
        assert set(await sky.findings()) == {("exposed_rdp", f"{HOST}:3389")}

        body = {"reason": " the ISP's   router ", "expected_version": host.version}
        found = (await sky.world.ok("POST", f"{path}/dismiss", body))["asset"]
        assert (found["scope"], found["scope_reason"], found["confidence"]) == ("dismissed", "declared_range", 100)
        assert (found["dismissed_reason"], found["dismissed_by_username"]) == ("the ISP's router", "admin")
        assert found["dismissed_at"] is not None and found["version"] == host.version + 1
        # Nothing about it needs anyone's attention any more.
        assert await sky.findings() == {}
        before, after = {"scope": "in_scope", "reason": "declared_range"}, {"scope": "dismissed", "reason": "declared_range"}
        assert await sky.events(since=last) == [
            ("scope_changed", HOST, None, {"before": before, "after": after, "note": "the ISP's router"}),
            ("finding_resolved", HOST, 3389, {"rule": "exposed_rdp", "severity": "high"}),
        ]
        assert {actor for _, actor, _ in await decided(sky)} == {"admin"}
        await sky.world.refused(409, decisions.ALREADY_DISMISSED, "POST", f"{path}/dismiss", {**body, "expected_version": found["version"]})

        # Two nights later nobody has looked at it, and neither a scan nor a seed brought it back.
        await sky.world.ok("POST", "/ACME/seeds", {"kind": "domain", "value": "example.org"})
        sent = len(sky.runner.sent)
        for _ in range(2):
            await sky.night()
        assert all(f"{HOST}/32" in scan["exclude"] for scan in sky.runner.sent[sent:] if scan["kind"] == "scan")
        row = await sky.asset(HOST)
        assert (row.scope, row.last_checked_at, row.version) == ("dismissed", host.last_checked_at, found["version"])

        found = (await sky.world.ok("POST", f"{path}/restore", {"expected_version": row.version}))["asset"]
        assert (found["scope"], found["scope_reason"], found["dismissed_reason"], found["dismissed_at"]) == (
            "in_scope",
            "declared_range",
            None,
            None,
        )
        assert (await sky.events("scope_changed"))[-1][3] == {"before": after, "after": before}
        assert (await audited(sky))[-1] == (
            "attack_surface.asset_restore",
            "admin",
            {"value": HOST, **after, "note": "the ISP's router"},
            {"value": HOST, **before},
        )
        await sky.world.refused(409, decisions.NOT_DISMISSED, "POST", f"{path}/restore", {"expected_version": found["version"]})
        # Its next scan finds again what is wrong with it.
        await sky.night()
        assert set(await sky.findings()) == {("exposed_rdp", f"{HOST}:3389")}
        assert (await sky.events("finding_opened"))[-1][3] == {"rule": "exposed_rdp", "severity": "high", "returned": True}

    run_scans(scenario, monkeypatch, company())


def test_a_restored_asset_is_whose_the_seeds_say_now(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        dismissed = {
            "192.0.2.10": scopes.DECLARED_RANGE,
            "www.example.com": scopes.DECLARED_DOMAIN,
            "partner.example.net": scopes.UNDECLARED_DOMAIN,
            "203.0.113.9": scopes.OUTSIDE_RANGES,
            "203.0.113.10": scopes.SEED_REMOVED,
        }
        await sky.db.add(*(asset(value, verdict._replace(scope="dismissed")) for value, verdict in dismissed.items()))
        # An address outside the ranges that a name leads to by now.
        await sky.db.add(asset("198.51.100.20", scopes.Verdict("dismissed", "outside_ranges", 40), network={"names": ["www.example.com"]}))
        await sky.db.run(AttackSurfaceSeed.__table__.delete().where(AttackSurfaceSeed.kind == "range"))
        for value, row in (await sky.assets()).items():
            await sky.world.ok("POST", f"/ACME/assets/{row.id}/restore", {"expected_version": 1})
        assert {value: (row.scope, row.scope_reason, row.confidence) for value, row in (await sky.assets()).items()} == {
            "192.0.2.10": scopes.SEED_REMOVED,  # its range isn't declared any more
            "www.example.com": scopes.DECLARED_DOMAIN,
            "partner.example.net": scopes.UNDECLARED_DOMAIN,
            "203.0.113.9": scopes.OUTSIDE_RANGES,
            "203.0.113.10": scopes.SEED_REMOVED,
            "198.51.100.20": scopes.RESOLVED,
        }

    run_scans(scenario, monkeypatch)


@pytest.mark.parametrize("reason", ["", "  ", None, "<script>", "x" * 501])
def test_a_dismissal_needs_a_reason(reason, monkeypatch):
    async def scenario(sky):
        await sky.db.add(settings(), asset(HOST))
        refused = await sky.world.call("POST", "/ACME/assets/1/dismiss", {"reason": reason, "expected_version": 1})
        assert refused.status_code == 422 and (await sky.asset(HOST)).scope == "in_scope"
        if reason is not None and not reason.strip():
            assert NO_REASON in refused.json()["message"]
        assert (await sky.world.call("POST", "/ACME/assets/1/dismiss", {"expected_version": 1})).status_code == 422

    run_scans(scenario, monkeypatch)


# --- together or not at all -------------------------------------------------------------------------


def decisions_about(row: int) -> Dict[str, Any]:
    return {
        f"PUT /ACME/assets/{row}/triage": {**TRIAGE, "expected_version": 1},
        f"PUT /ACME/assets/{row}/criticality": {"criticality": "Low", "expected_version": 1},
        f"POST /ACME/assets/{row}/dismiss": {"reason": "not theirs", "expected_version": 1},
        f"POST /ACME/assets/{row + 1}/restore": {"expected_version": 1},
    }


def test_no_decision_is_stored_without_its_audit_row(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.db.add(asset(HOST))
        await sky.db.add(asset("192.0.2.11", scopes.Verdict("dismissed", "declared_range", 100)))
        await sky.db.add(job("scan", "running", runner_job_id="0" * 32))
        before = await sky.world.written()

        async def fails(session, events):
            raise RuntimeError("the audit log is full")

        monkeypatch.setattr(decisions, "add_audit_events", fails)
        monkeypatch.setattr(scans, "add_audit_events", fails)
        calls = {
            **decisions_about(1),
            "POST /ACME/scans": {"profile": "weekly"},
            "POST /ACME/scans/1/cancel": None,
            "POST /ACME/assets/1/recheck": None,
        }
        for call, body in calls.items():
            with pytest.raises(RuntimeError):
                await sky.world.call(*call.split(), body)
        assert await sky.world.written() == before and sky.runner.asked == []

    run_scans(scenario, monkeypatch)


@pytest.mark.parametrize("number", [1205, 1213])
def test_a_decision_that_can_t_get_the_row_says_to_try_again(number, monkeypatch):
    async def scenario(sky):
        await sky.db.add(settings(), asset(HOST))
        await sky.db.add(asset("192.0.2.11", scopes.Verdict("dismissed", "declared_range", 100)))

        async def held(session, events):
            raise OperationalError("INSERT", {}, Exception(number, "another transaction"))

        monkeypatch.setattr(decisions, "add_events", held)
        for call, body in decisions_about(1).items():
            await sky.world.refused(409, decisions.BUSY, *call.split(), body)

    run_scans(scenario, monkeypatch)


# --- scans ------------------------------------------------------------------------------------------


def test_an_admin_scans_a_customer_outside_its_window(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        sky.clock.now = NOW.replace(hour=12)
        answer = await sky.world.ok("POST", "/ACME/scans", {"profile": "weekly"})
        queued = answer["scan"]
        # The first one is a sample, whatever was asked for.
        assert (queued["profile"], queued["stage"], queued["status"], queued["trigger_type"]) == ("sample", "discover", "queued", "manual")
        assert (queued["requested_by_username"], answer["message"]) == ("admin", "Scan queued")
        assert await audited(sky) == [("attack_surface.scan_start", "admin", None, {"profile": "sample", "run_id": queued["run_id"]})]
        await sky.world.refused(409, scans.UNDER_WAY, "POST", "/ACME/scans", {"profile": "udp"})
        for _ in range(12):
            await sky.tick(5)
        assert {job.status for job in await sky.jobs()} == {"completed"} and len({job.run_id for job in await sky.jobs()}) == 1
        # The next one is what is asked for.
        assert (await sky.world.ok("POST", "/ACME/scans", {"profile": "udp"}))["scan"]["profile"] == "udp"
        assert (await sky.world.ok("POST", "/ACME/scans", {"profile": "daily"}))["scan"]["profile"] == "daily"
        assert (await sky.world.call("POST", "/ACME/scans", {"profile": "sample"})).status_code == 422

    run_scans(scenario, monkeypatch, company())


def test_why_a_scan_can_t_start_is_said(monkeypatch):
    async def scenario(sky):
        start = ("POST", "/ACME/scans", {"profile": "daily"})
        await sky.world.refused(409, scans.BLOCKED["customer_off"], *start)
        await sky.db.add(settings())
        await sky.world.refused(409, scans.NOTHING_TO_SCAN, *start)
        await sky.db.add(asset(HOST))
        await sky.world.ok("PUT", "/global", {"scanning_enabled": False})
        for call in (start, ("POST", "/ACME/assets/1/recheck")):
            await sky.world.refused(409, scans.BLOCKED["deployment_off"], *call)
        await sky.world.ok("PUT", "/global", {"scanning_enabled": True})
        monkeypatch.delenv(runner_client.TOKEN_ENV)
        for call in (start, ("POST", "/ACME/assets/1/recheck")):
            await sky.world.refused(409, scans.NO_RUNNER, *call)

    run_scans(scenario, monkeypatch)


def test_an_analyst_has_a_fix_checked(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        for _ in range(2):
            await sky.night()
        host = await sky.asset(HOST)
        path = f"/ACME/assets/{host.id}"
        sky.clock.now = sky.clock.now.replace(hour=12)
        sky.net.hosts[HOST].tcp.pop(3389)
        queued = (await sky.world.ok("POST", f"{path}/recheck", who="ana"))["scan"]
        assert (queued["trigger_type"], queued["recheck_asset_id"], queued["status"]) == ("recheck", host.id, "queued")
        assert (await audited(sky))[-1] == ("attack_surface.asset_recheck", "ana", None, {"value": HOST, "scan_id": queued["id"]})
        await sky.world.refused(409, scans.CHECKING, "POST", f"{path}/recheck", who="rita")
        for attempt in range(2):
            for _ in range(6):
                await sky.tick(5)
            found = (await sky.world.ok("GET", path, who="ana"))["asset"]
            assert found["last_recheck"]["status"] == "completed" and found["last_recheck"]["stage"] == "scan"
            # Twice in a row is enough when someone asks.
            assert found["open_findings"]["high"] == 1 - attempt
            if not attempt:
                await sky.world.ok("POST", f"{path}/recheck", who="ana")
        assert [row["state"] for row in found["services"]] == ["open", "gone"]
        assert sky.runner.bodies("scan")[-1]["targets"] == [f"{HOST}/32"]

    run_scans(scenario, monkeypatch, company())


def test_what_can_t_be_checked(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.db.add(exclusion("192.0.2.5/32"))
        rows = {
            "candidate": asset("partner.example.net", scopes.UNDECLARED_DOMAIN),
            "dismissed": asset("192.0.2.3", scopes.Verdict("dismissed", "declared_range", 100)),
            "a content network's": asset("192.0.2.4", edge="cdn"),
            "excluded": asset("192.0.2.5"),
        }
        for row in rows.values():
            await sky.db.add(row)
            await sky.world.refused(409, scans.NOTHING_TO_CHECK, "POST", f"/ACME/assets/{row.id}/recheck", who="ana")
        # A name that led nowhere, and one that is gone, may be back.
        for row in (name("old.example.com"), name("gone.example.com", gone_at=NOW - DAY)):
            await sky.db.add(row)
            await sky.world.ok("POST", f"/ACME/assets/{row.id}/recheck", who="ana")

    run_scans(scenario, monkeypatch)


# --- stopping ---------------------------------------------------------------------------------------


def test_an_analyst_stops_a_scan(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.night()
        before = len(await sky.jobs())
        sky.clock.now = NOW.replace(hour=1) + DAY
        for _ in range(3):
            await sky.tick(5)
        discover, running = (await sky.jobs())[before:]
        assert (running.kind, running.status) == ("scan", "running") and len(sky.runner.jobs) == 1
        path = f"/ACME/scans/{running.id}/cancel"
        answer = await sky.world.ok("POST", path, who="ana")
        assert (answer["message"], answer["scan"]["status"], answer["scan"]["error"]) == (
            "Scan cancelled",
            "cancelled",
            "The job was cancelled.",
        )
        assert sky.runner.jobs == {}
        assert (await audited(sky))[-1] == ("attack_surface.scan_cancel", "ana", {"status": "running"}, None)
        await sky.world.refused(409, scans.ENDED, "POST", path, who="ana")
        await sky.world.refused(409, scans.ENDED, "POST", f"/ACME/scans/{discover.id}/cancel", who="ana")
        # That was the whole run, and this window's.
        for _ in range(30):
            await sky.tick(5)
        assert len(await sky.jobs()) == running.id

    run_scans(scenario, monkeypatch, company())


def test_a_scan_is_being_stopped_until_the_runner_says_so(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.tick()
        running = (await sky.jobs())[0]
        assert running.status == "running"
        sky.runner.down = True
        path = f"/ACME/scans/{running.id}/cancel"
        answer = await sky.world.ok("POST", path)
        assert (answer["message"], answer["scan"]["status"], answer["scan"]["stopping"]) == ("Stopping the scan", "running", True)
        # Asking again is no second decision.
        assert (await sky.world.ok("POST", path, who="ana"))["scan"]["stopping"] is True
        assert [action for action, *_ in await audited(sky)] == ["attack_surface.scan_cancel"]
        sky.runner.down = False
        await sky.tick()
        stopped = (await sky.world.ok("GET", f"/ACME/scans/{running.id}"))["scan"]
        assert (stopped["status"], stopped["stopping"], sky.runner.jobs) == ("cancelled", False, {})

    run_scans(scenario, monkeypatch, company())


def test_results_that_are_being_stored_are_kept(monkeypatch):
    async def scenario(sky):
        await sky.db.add(settings(), job("scan", "ingesting", runner_job_id="0" * 32), job("scan", "queued", run_id="next"))
        await sky.world.refused(409, scans.STORING, "POST", "/ACME/scans/1/cancel")
        assert (await sky.world.ok("POST", "/ACME/scans/2/cancel"))["scan"]["status"] == "cancelled"
        assert sky.runner.asked == []  # it never had that one

    run_scans(scenario, monkeypatch)
