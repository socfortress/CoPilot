"""A customer that leaves (#1468): what its deletion takes along beyond the database, and that a decommissioned
one isn't scanned any more. Through CoPilot's own deletion route, on the harness of
``attack_surface_scan_support.py``.
"""

from types import SimpleNamespace
from typing import Any
from typing import List
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import delete
from sqlmodel import SQLModel

from app.attack_surface.services import offboarding
from app.attack_surface.services import results
from app.attack_surface.services import scans
from app.attack_surface.services.settings import NOT_CONFIRMED
from app.audit.models.audit import AuditAction
from app.auth.models.users import UserCustomerAccess
from app.customers.routes import customers
from tests.attack_surface_scan_support import DAY
from tests.attack_surface_scan_support import HOUR
from tests.attack_surface_scan_support import Sky
from tests.attack_surface_scan_support import run_scans
from tests.test_attack_surface_nights import SEEDS
from tests.test_attack_surface_nights import company
from tests.test_attack_surface_switches import TONIGHT
from tests.test_attack_surface_switches import nightfall
from tests.test_attack_surface_switches import row
from tests.test_attack_surface_switches import two_companies
from tests.test_attack_surface_switches import until
from tests.test_attack_surface_switches import while_it_is_read
from tests.test_attack_surface_trouble import at


@pytest.fixture(autouse=True)
def no_sysmon_reports(monkeypatch):
    """The deletion's other hook, which has tests of its own."""
    monkeypatch.setattr(customers, "on_customer_deleted", AsyncMock())


@pytest.fixture
def warnings(monkeypatch) -> List[str]:
    """What the scans' code logs that isn't just information."""
    said: List[str] = []
    logger = SimpleNamespace(warning=said.append, error=said.append, info=lambda _: None)
    for module in (scans, results, offboarding):
        monkeypatch.setattr(module, "logger", logger)
    return said


async def delete_customer(sky: Sky, assigned: bool = False) -> None:
    """An admin deletes ACME."""
    async with sky.db.engine.begin() as connection:
        for name in ("agents", "agent_datastore", "customersmeta"):
            await connection.run_sync(lambda c, table=SQLModel.metadata.tables[name]: table.create(c, checkfirst=True))
    if not assigned:
        await sky.db.run(delete(UserCustomerAccess).where(UserCustomerAccess.customer_code == "ACME"))
    async with sky.db.session() as session:
        await customers.delete_customer("ACME", session)


async def what_is_left(sky: Sky) -> List[Any]:
    """In the database, at the runner and in MinIO."""
    stored = [name for name, rows in (await sky.world.written()).items() if rows and name not in ("attack_surface_global", "audit_log")]
    return [*stored, *sky.runner.jobs, *sky.minio.objects]


def test_a_deleted_customers_scans_are_stopped_and_their_results_deleted(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.customer("198.51.100.128/28", code="GLOBEX")
        await nightfall(sky, "ACME", "GLOBEX")
        job, other = await until(sky, "scan"), await until(sky, "scan", code="GLOBEX")
        assert set(sky.runner.jobs) == {job.runner_job_id, other.runner_job_id}
        kept = await sky.jobs(scans.AttackSurfaceScan.customer_code == "GLOBEX", scans.AttackSurfaceScan.result_object_key.is_not(None))
        theirs = {(row.result_bucket, row.result_object_key) for row in kept}
        assert theirs and theirs < set(sky.minio.objects)

        await delete_customer(sky)
        await sky.settle()
        assert set(sky.runner.jobs) == {other.runner_job_id}
        assert set(sky.minio.objects) == theirs
        assert {row.customer_code for row in await sky.jobs()} == {"GLOBEX"} and await sky.assets() == {}
        # The other customer's night goes on, and the next one comes.
        await sky.between(sky.clock.now, TONIGHT + 6 * HOUR, minutes=5)
        assert (await row(sky, other)).status == "completed"
        assert {(job.customer_code, job.status) for job in await sky.night()} == {("GLOBEX", "completed")}

    run_scans(scenario, monkeypatch, two_companies())


def test_a_refused_deletion_stops_nothing(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)
        job = await until(sky, "scan")
        kept = dict(sky.minio.objects)
        with pytest.raises(HTTPException) as refused:
            await delete_customer(sky, assigned=True)
        await sky.settle()
        assert refused.value.status_code == 400
        assert set(sky.runner.jobs) == {job.runner_job_id} and sky.minio.objects == kept
        await sky.between(sky.clock.now, TONIGHT + 6 * HOUR, minutes=5)
        assert (await row(sky, job)).status == "completed"

    run_scans(scenario, monkeypatch, company())


def test_a_customer_can_be_deleted_while_a_job_is_handed_over(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)

        async def deleted(request: httpx.Request) -> httpx.Response:
            sky.runner.instead = None
            await delete_customer(sky)
            return sky.runner._answer(request)

        sky.runner.instead = lambda request: deleted(request) if at(request, "POST", "/v1/jobs") else None
        await sky.tick()
        assert sky.runner.instead is None and await what_is_left(sky) == []

    run_scans(scenario, monkeypatch, company())


def test_a_customer_can_be_deleted_while_results_are_stored(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)
        sky.runner.instead = while_it_is_read(sky, "scan", lambda: delete_customer(sky))
        for _ in range(60):
            await sky.tick()
        assert sky.runner.instead is None and await what_is_left(sky) == []

    run_scans(scenario, monkeypatch, company())


def test_a_customer_can_be_deleted_while_a_raw_result_is_copied(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)
        put = sky.minio.put_object

        async def deleted(*args: Any, **more: Any) -> None:
            monkeypatch.setattr(sky.minio, "put_object", put)
            await delete_customer(sky)
            await put(*args, **more)

        monkeypatch.setattr(sky.minio, "put_object", deleted)
        for _ in range(10):
            await sky.tick()
        assert sky.minio.put_object == put and await what_is_left(sky) == []

    run_scans(scenario, monkeypatch, company())


def test_a_deletion_never_waits_for_a_scan_host_or_minio(monkeypatch, warnings):
    """The log then names what is left, for someone to stop it on the scan host."""

    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)
        job = await until(sky, "scan")
        kept = tuple(sky.minio.objects)
        sky.runner.down, sky.minio.problem = True, ConnectionError("no MinIO")
        await delete_customer(sky)
        assert await sky.jobs() == [] and warnings == []
        await sky.settle()
        assert any(job.runner_job_id in line for line in warnings) and all(any(key in line for line in warnings) for _, key in kept)

    run_scans(scenario, monkeypatch, company())


def test_a_deletion_goes_through_without_minio_at_all(monkeypatch, warnings):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await sky.night()

        async def unreachable() -> None:
            raise ConnectionError("no MinIO")

        monkeypatch.setattr(results, "new_client", unreachable)
        await delete_customer(sky)
        await sky.settle()
        assert await sky.jobs() == [] and warnings == [
            "Attack surface: a deleted customer's scan results couldn't be removed (ConnectionError)",
        ]

    run_scans(scenario, monkeypatch, company())


def test_a_customer_that_was_never_scanned_is_deleted_without_asking_anyone(monkeypatch):
    async def scenario(sky):
        await delete_customer(sky)
        assert sky._spawned == [] and sky.runner.asked == []

    run_scans(scenario, monkeypatch)


def test_a_decommissioned_customer_is_not_scanned_any_more(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS)
        await nightfall(sky)
        job = await until(sky, "scan")
        before = (await sky.world.ok("GET", "/ACME/settings"))["settings"]
        await offboarding.on_customer_decommissioned("ACME")

        now = await sky.world.ok("GET", "/ACME/settings")
        assert (now["settings"]["enabled"], now["settings"]["acknowledgement"], now["blocked_by"]) == (False, None, ["customer_off"])
        assert (now["settings"]["version"], now["settings"]["updated_by_username"]) == (before["version"] + 1, "system")
        entry = (await sky.world.audit())[-1]
        assert (entry.action, entry.customer_code) == (AuditAction.ATTACK_SURFACE_SETTINGS_UPDATE, "ACME")
        assert (entry.actor_user_id, entry.actor_username, entry.details) == (None, "system", "Customer decommissioned")
        assert (entry.old_value["enabled"], entry.new_value["enabled"]) == (True, False)

        await sky.tick()
        assert ((await row(sky, job)).status, (await row(sky, job)).error_code) == ("cancelled", "switched_off")
        assert sky.runner.jobs == {} and await sky.between(sky.clock.now, TONIGHT + 3 * DAY) == []
        # Should it come back, its approval has to be confirmed again.
        body = {
            name: value
            for name, value in now["settings"].items()
            if name in ("extra_ports", "max_rate", "windows") or name.endswith("_enabled")
        }
        body = {**body, "ssl_enum_ciphers": False, "enabled": True, "expected_version": now["settings"]["version"]}
        await sky.world.refused(422, NOT_CONFIRMED, "PUT", "/ACME/settings", body)

    run_scans(scenario, monkeypatch, company())


def test_there_is_nothing_to_switch_off_for_a_customer_that_is_not_scanned(monkeypatch):
    async def scenario(sky):
        await sky.customer(*SEEDS, enabled=False)
        before = await sky.world.written()
        for code in ("ACME", "GLOBEX", "NOBODY"):
            await offboarding.on_customer_decommissioned(code)
        assert await sky.world.written() == before

    run_scans(scenario, monkeypatch)


def test_decommissioning_goes_on_when_the_switch_cannot_be_set(monkeypatch, warnings):
    def broken() -> None:
        raise RuntimeError("no database")

    async def scenario(sky):
        monkeypatch.setattr(scans, "new_session", broken)
        await offboarding.on_customer_decommissioned("ACME")
        assert warnings == ["Attack surface: scanning couldn't be switched off for a decommissioned customer (RuntimeError)"]

    run_scans(scenario, monkeypatch)
