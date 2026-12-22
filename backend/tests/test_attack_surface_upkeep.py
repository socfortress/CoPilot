"""What CoPilot keeps in order by itself (#1468): deleting what is old, and the scan host's fact in Customer
Knowledge. On the harness of ``attack_surface_scan_support.py``.
"""

from datetime import datetime
from typing import Any
from typing import Dict
from typing import Optional

import pytest
from sqlalchemy import delete
from sqlalchemy import update

from app.attack_surface.models.attack_surface import AttackSurfaceEvent
from app.attack_surface.models.attack_surface import AttackSurfaceFinding
from app.attack_surface.services import results
from app.attack_surface.services import retention
from app.attack_surface.services import scan_window
from app.attack_surface.services import scope as scopes
from app.db.universal_models import CustomerKnowledgeItem
from tests.attack_surface_runner import SCANNER
from tests.attack_surface_scan_support import DAY
from tests.attack_surface_scan_support import HOUR
from tests.attack_surface_scan_support import MINUTE
from tests.attack_surface_scan_support import NOW
from tests.attack_surface_scan_support import Sky
from tests.attack_surface_scan_support import asset
from tests.attack_surface_scan_support import job
from tests.attack_surface_scan_support import run_scans
from tests.attack_surface_scan_support import service
from tests.test_attack_surface_nights import SEEDS
from tests.test_attack_surface_nights import company

OLD = NOW - 401 * DAY
RECENT = NOW - 399 * DAY


# --- deleting what is old ---------------------------------------------------------------------------------


async def apply(sky: Sky, now: datetime = NOW) -> int:
    async with sky.db.session() as session:
        return await retention.apply(session, now)


def finding(asset_id: int, service_id: int, status: str, resolved_at: Optional[datetime]) -> AttackSurfaceFinding:
    return AttackSurfaceFinding(
        customer_code="ACME",
        asset_id=asset_id,
        service_id=service_id,
        rule="exposed_rdp",
        dedupe_key=f"exposed_rdp:{service_id}",
        severity="high",
        evidence={},
        status=status,
        first_seen_at=OLD,
        opened_at=OLD,
        last_seen_at=OLD,
        resolved_at=resolved_at,
    )


def event(asset_id: int, recorded_at: datetime) -> AttackSurfaceEvent:
    row = {"kind": "asset_found", "observed_at": recorded_at, "recorded_at": recorded_at}
    return AttackSurfaceEvent(customer_code="ACME", asset_id=asset_id, **row)


def test_what_is_older_than_400_days_goes_and_a_dismissed_asset_stays(monkeypatch):
    dismissed = scopes.Verdict(scopes.DISMISSED, "declared_range", 100)
    seen = {"first_seen_at": OLD - DAY, "last_seen_at": OLD}

    async def scenario(sky):
        await sky.customer(*SEEDS)
        hosts: Dict[str, int] = {}
        for value, verdict, more in (
            ("192.0.2.1", None, {"last_seen_at": NOW}),
            ("192.0.2.2", None, {"gone_at": OLD}),
            ("192.0.2.3", None, {"gone_at": RECENT}),
            # In scope and not gone, it's still looked for, however long ago it was seen.
            ("192.0.2.4", None, {}),
            ("192.0.2.5", dismissed, {}),
            ("192.0.2.6", dismissed, {"gone_at": OLD}),
            ("203.0.113.1", scopes.OUTSIDE_RANGES, {}),
            ("203.0.113.2", scopes.OUTSIDE_RANGES, {"last_seen_at": RECENT}),
            ("203.0.113.3", scopes.OUTSIDE_RANGES, {"gone_at": OLD}),
        ):
            hosts[value] = await sky.db.add(asset(value, verdict, **{**seen, **more}))
        live = hosts["192.0.2.1"]
        ports = {
            port: await sky.db.add(service(live, port, first_seen_at=OLD, **more))
            for port, more in {
                22: {"last_seen_at": NOW},
                23: {"state": "gone", "gone_at": OLD},
                25: {"state": "gone", "gone_at": RECENT},
            }.items()
        }
        inside_a_dismissed = await sky.db.add(service(hosts["192.0.2.5"], 22, first_seen_at=OLD, last_seen_at=OLD))
        await sky.db.add(finding(live, ports[22], "open", None))
        await sky.db.add(finding(live, ports[25], "resolved", OLD))
        await sky.db.add(finding(hosts["192.0.2.5"], inside_a_dismissed, "resolved", RECENT))
        await sky.db.add(*(event(live, when) for when in (OLD, RECENT, NOW)), event(hosts["192.0.2.2"], NOW))
        await sky.db.add(
            *(
                job("scan", began=when, run_id=f"{status}{when:%y%m%d}", status=status)
                for when in (OLD, RECENT)
                for status in ("completed", "failed")
            ),
            job("scan", began=OLD, run_id="stuck", status="running"),
        )

        assert await apply(sky) > 0
        assert set(await sky.assets()) == {"192.0.2.1", "192.0.2.3", "192.0.2.4", "192.0.2.5", "192.0.2.6", "203.0.113.2"}
        assert set(await sky.ports("192.0.2.1")) == {22, 25} and set(await sky.ports("192.0.2.5")) == {22}
        found = await sky.db.rows(AttackSurfaceFinding)
        assert [(row.asset_id, row.status) for row in found] == [(live, "open"), (hosts["192.0.2.5"], "resolved")]
        # An asset takes its events along, recent ones too.
        assert [row.recorded_at for row in await sky.db.rows(AttackSurfaceEvent)] == [RECENT, NOW]
        kept = {(row.run_id, row.status) for row in await sky.jobs()}
        assert kept == {(f"completed{RECENT:%y%m%d}", "completed"), (f"failed{RECENT:%y%m%d}", "failed"), ("stuck", "running")}
        assert await apply(sky) == 0

    run_scans(scenario, monkeypatch)


def test_it_goes_in_batches_and_for_every_customer(monkeypatch):
    monkeypatch.setattr(retention, "BATCH", 3)

    async def scenario(sky):
        for code in ("ACME", "GLOBEX"):
            await sky.customer(code=code)
            await sky.db.add(*(asset(f"192.0.2.{last}", code=code, gone_at=OLD) for last in range(1, 9)))
            await sky.db.add(asset("192.0.2.100", code=code))
        assert await apply(sky) == 16
        assert [list(await sky.assets(code)) for code in ("ACME", "GLOBEX")] == [["192.0.2.100"]] * 2

    run_scans(scenario, monkeypatch)


def test_an_hours_work_is_cut_off_and_the_next_hour_goes_on(monkeypatch):
    async def scenario(sky):
        await sky.customer()
        await sky.db.add(*(asset(f"192.0.2.{last}", gone_at=OLD) for last in range(1, 6)))
        monkeypatch.setattr(retention, "SECONDS", 0)
        assert (await sky.tick())["deleted"] == 0 and len(await sky.assets()) == 5
        # Once an hour, not every minute.
        monkeypatch.setattr(retention, "SECONDS", 30)
        assert [(await sky.tick(minutes))["deleted"] for minutes in (1, 58, 1)] == [0, 0, 5]
        assert await sky.assets() == {}

    run_scans(scenario, monkeypatch)


def test_raw_results_go_after_30_days_and_their_scans_stay(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        first = await sky.night()
        second = await sky.night()
        assert len(sky.minio.objects) == len(first) + len(second) == 7
        # The first night's are 30 days old, and the second's aren't yet.
        later = second[0].queued_at + 30 * DAY
        assert await apply(sky, later) == len(first)
        assert set(sky.minio.objects) == {(job.result_bucket, job.result_object_key) for job in second}
        for row in await sky.jobs():
            old = row.id <= first[-1].id
            assert (row.status, row.summary is not None) == ("completed", True)
            kept = (row.result_bucket, row.result_object_key, row.result_file_size, row.result_file_hash)
            assert all(value is None for value in kept) if old else all(kept)

    run_scans(scenario, monkeypatch, company())


@pytest.mark.parametrize("trouble", ["refuses", "unreachable"])
def test_a_raw_result_that_cannot_be_deleted_is_tried_again_and_keeps_its_scan(trouble, monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        jobs = await sky.night()
        much_later = NOW + 500 * DAY
        if trouble == "refuses":
            sky.minio.problem = ConnectionError("no MinIO")
            assert len(await sky.jobs()) == len(jobs)
            await apply(sky, much_later)
            sky.minio.problem = None
        else:
            new_client = results.new_client

            async def unreachable() -> Any:
                raise ConnectionError("no MinIO")

            monkeypatch.setattr(results, "new_client", unreachable)
            with pytest.raises(ConnectionError):  # which the scheduler logs
                await apply(sky, much_later)
            monkeypatch.setattr(results, "new_client", new_client)
        # Only the scan knows where its raw result is.
        assert [row.result_object_key for row in await sky.jobs()] == [f"scans/{job.id}/result.ndjson" for job in jobs]
        await apply(sky, much_later)
        assert await sky.jobs() == [] and sky.minio.objects == {}

    run_scans(scenario, monkeypatch, company())


# --- the scan host in Customer Knowledge --------------------------------------------------------------------


async def facts(sky: Sky, code: str = "ACME") -> list:
    return await sky.db.rows(CustomerKnowledgeItem, CustomerKnowledgeItem.customer_code == code)


async def when(sky: Sky, code: str = "ACME") -> Optional[tuple]:
    """From when to when the fact says scans are expected."""
    found = await facts(sky, code)
    if not found:
        return None
    assert len(found) == 1 and found[0].value["source_cidrs"] == [f"{SCANNER}/32"]
    return datetime.fromisoformat(found[0].value["starts_at"]).replace(tzinfo=None), found[0].expires_at


TONIGHT = NOW.replace(hour=1) + DAY


def test_a_customers_facts_say_when_scans_come_from_where(monkeypatch):
    async def scenario(sky):
        sky.clock.now = NOW.replace(hour=12)
        await sky.customer(*SEEDS)
        assert (await sky.tick())["facts"] == 1
        # The next night, and an hour more: alerts come in late.
        assert await when(sky) == (TONIGHT, TONIGHT + 7 * HOUR)
        fact = (await facts(sky))[0]
        assert (fact.kind, fact.branch, fact.status, fact.source) == ("expected_activity", fact.branch, "approved", "attack_surface")
        assert (fact.note, fact.updated_by_username, fact.version) == (scan_window.NOTE, "external scanning", 1)
        assert fact.value["what"] == "scanner"
        # Nothing to write, minute after minute.
        assert [(await sky.tick())["facts"] for _ in range(3)] == [0, 0, 0]

        # The same all through the window, and for the hour after it. Then comes the next one.
        for moment in (TONIGHT, TONIGHT + 3 * HOUR, TONIGHT + 6 * HOUR + MINUTE, TONIGHT + 7 * HOUR - MINUTE):
            sky.clock.now = moment - MINUTE
            assert (await sky.tick())["facts"] == 0 and await when(sky) == (TONIGHT, TONIGHT + 7 * HOUR)
        sky.clock.now = TONIGHT + 7 * HOUR
        assert (await sky.tick())["facts"] == 1
        assert await when(sky) == (TONIGHT + DAY, TONIGHT + DAY + 7 * HOUR)
        assert await sky.world.audit() == []  # nobody decided anything

    run_scans(scenario, monkeypatch, company())


def test_the_weekend_is_one_window_with_the_nights_in_it(monkeypatch):
    async def scenario(sky):
        friday = datetime(2026, 12, 25, 22)
        await sky.customer(*SEEDS, weekly_enabled=True)
        sky.clock.now = friday - MINUTE
        await sky.tick()
        assert await when(sky) == (friday, friday + 49 * HOUR)
        sky.clock.now = friday + 5 * HOUR  # both windows are open
        await sky.tick()
        assert await when(sky) == (friday, friday + 49 * HOUR)

    run_scans(scenario, monkeypatch, company())


def test_what_someone_changes_about_the_fact_is_undone_within_a_minute(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.tick()
        before = (await facts(sky))[0]
        for change in (
            {"note": "mine"},
            {"expires_at": before.expires_at + DAY},
            {"value": {**before.value, "source_cidrs": ["203.0.113.9/32"]}},
        ):
            await sky.db.run(update(CustomerKnowledgeItem).values(**change))
            assert (await sky.tick())["facts"] == 1
            after = (await facts(sky))[0]
            assert (after.id, after.value, after.note, after.expires_at) == (before.id, before.value, before.note, before.expires_at)
        assert after.version == before.version + 3
        await sky.db.run(delete(CustomerKnowledgeItem))
        assert (await sky.tick())["facts"] == 1 and await when(sky) is not None

    run_scans(scenario, monkeypatch, company())


def test_the_fact_goes_when_the_customer_isnt_scanned_any_more(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.customer(*SEEDS, code="GLOBEX")
        # What the SOC recorded about the same kind of thing is its own.
        await sky.world.fact("expected_activity", {"what": "penetration_test", "source_cidrs": ["203.0.113.9/32"]})
        await sky.tick()
        assert (len(await facts(sky)), len(await facts(sky, "GLOBEX"))) == (2, 1)
        await sky.world.ok("PUT", "/global", {"scanning_enabled": False})
        assert (await sky.tick())["facts"] == 2
        assert [fact.source for fact in await facts(sky)] == ["soc"] and await facts(sky, "GLOBEX") == []

    run_scans(scenario, monkeypatch, company())


def test_a_scan_someone_starts_at_noon_is_expected_until_it_has_to_be_over(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.night()
        noon = NOW.replace(hour=12)
        sky.clock.now = noon
        await sky.world.ok("POST", "/ACME/scans", {"profile": "daily"})
        await sky.tick()
        # It may take as long as a night does.
        assert await when(sky) == (noon, noon + MINUTE + 7 * HOUR)
        for _ in range(12):
            await sky.tick(5)
        assert {job.status for job in await sky.jobs()} == {"completed"} and await when(sky) == (noon, noon + MINUTE + 7 * HOUR)
        # It stays until then, for the alerts, and the night after is next.
        sky.clock.now = noon + 8 * HOUR
        await sky.tick()
        assert await when(sky) == (TONIGHT, TONIGHT + 7 * HOUR)

    run_scans(scenario, monkeypatch, company())


def test_a_recheck_is_expected_for_an_hour(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.night()
        noon = NOW.replace(hour=12)
        sky.clock.now = noon
        await sky.world.ok("POST", f"/ACME/assets/{(await sky.asset('192.0.2.10')).id}/recheck", who="ana")
        await sky.tick()
        assert await when(sky) == (noon, noon + MINUTE + 2 * HOUR)

    run_scans(scenario, monkeypatch, company())


def test_without_the_scan_host_the_facts_stay_as_they_are(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.customer(*SEEDS, code="GLOBEX")
        await sky.tick()
        before = await when(sky)
        sky.runner.down = True
        sky.clock.now = TONIGHT + 8 * HOUR
        assert (await sky.tick())["facts"] == 0 and await when(sky) == before
        # But not for a customer that isn't scanned any more: nothing has to be asked for that.
        await sky.db.run(
            update(scan_window.AttackSurfaceSettings)
            .where(scan_window.AttackSurfaceSettings.customer_code == "GLOBEX")
            .values(enabled=False),
        )
        assert (await sky.tick())["facts"] == 1
        assert await facts(sky, "GLOBEX") == [] and await when(sky) == before
        sky.runner.down = False
        assert (await sky.tick())["facts"] == 1 and (await when(sky))[0] > before[0]

    run_scans(scenario, monkeypatch, company())


def test_a_scan_host_whose_address_nobody_told_has_no_fact(monkeypatch):
    async def scenario(sky):
        sky.runner.scanner = []
        await sky.customer(*SEEDS)
        assert (await sky.tick())["facts"] == 0 and await facts(sky) == []
        sky.runner.scanner = [SCANNER, "2001:db8::250"]
        assert (await sky.tick())["facts"] == 1
        assert set((await facts(sky))[0].value["source_cidrs"]) == {f"{SCANNER}/32", "2001:db8::250/128"}
        # It moves, and then nobody says where to.
        sky.runner.scanner = ["203.0.113.251"]
        await sky.tick()
        assert (await facts(sky))[0].value["source_cidrs"] == ["203.0.113.251/32"]
        sky.runner.scanner = []
        await sky.tick()
        assert await facts(sky) == []

    run_scans(scenario, monkeypatch, company())


def test_a_customer_with_as_many_facts_as_it_may_have_gets_no_other(monkeypatch):
    monkeypatch.setattr(scan_window, "MAX_FACTS", 1)

    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.world.fact("network_zone", {"cidr": "192.0.2.0/28", "zone": "dmz"})
        assert (await sky.tick())["facts"] == 0 and [fact.source for fact in await facts(sky)] == ["soc"]

    run_scans(scenario, monkeypatch, company())


def test_one_customers_trouble_keeps_nobody_elses_fact_from_being_right(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.customer(*SEEDS, code="GLOBEX")
        keep = scan_window._keep

        async def but_not_acme(session: Any, code: str, *args: Any) -> bool:
            if code == "ACME":
                raise RuntimeError("something about this one")
            return await keep(session, code, *args)

        monkeypatch.setattr(scan_window, "_keep", but_not_acme)
        assert (await sky.tick())["facts"] == 1
        assert await facts(sky) == [] and await when(sky, "GLOBEX") is not None

    run_scans(scenario, monkeypatch, company())
