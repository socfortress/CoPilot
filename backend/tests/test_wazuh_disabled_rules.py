"""Disabling a Wazuh rule through CoPilot, and the rule coming back by itself once its time is up (#1462).

Real routers on an in-memory database, the Wazuh manager replaced; only token decoding and user lookup are replaced.

Pinned here:
- ``length_of_time`` is a whole number and a unit (5m to 365d) or ``indefinite``, stored in its short form; anything else
  is a 422 before the manager is asked, and an old free-text value reads as indefinite;
- each row records when it was disabled (the default used to be computed once, at import), in naive UTC;
- disabling a rule already disabled is a 409, and the manager isn't asked again;
- the list answers stored rows (it was a validation error as soon as one existed), with when each one comes back;
- the re-enable job puts every rule whose time is up back at its level, restarts the manager once for all of them, and
  only then deletes their rows; a rule it can't put back, or a restart that fails, keeps its row for the next run; a
  rule recorded twice goes back to the level it had before CoPilot first lowered it;
- the job is registered, admin-only in the scheduler routes, and never raises into APScheduler.

Run with: cd backend && python -m pytest tests/test_wazuh_disabled_rules.py
"""

import asyncio
import os
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import patch

import pytest

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import httpx  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402
from sqlmodel import select  # noqa: E402

from app.auth.utils import AuthHandler  # noqa: E402
from app.connectors.wazuh_manager.models import rules as rules_model  # noqa: E402
from app.connectors.wazuh_manager.models.rules import DisabledRule  # noqa: E402
from app.connectors.wazuh_manager.schema.rules import RuleDisableResponse  # noqa: E402
from app.connectors.wazuh_manager.schema.rules import RuleEnableResponse  # noqa: E402
from app.connectors.wazuh_manager.services import disabled_rules  # noqa: E402
from app.connectors.wazuh_manager.utils.disable_period import (  # noqa: E402
    canonical_period,
)
from app.connectors.wazuh_manager.utils.disable_period import expiry  # noqa: E402
from app.connectors.wazuh_manager.utils.disable_period import period_of  # noqa: E402
from app.db.db_session import get_db  # noqa: E402

NOW = datetime(2026, 12, 14, 12, 0, 0)
USERS = {"admin": SimpleNamespace(id=1, username="admin", role_id=1), "ana": SimpleNamespace(id=2, username="ana", role_id=2)}
SCOPES = {"admin": ["admin"], "ana": ["analyst"]}
BASE = "/wazuh_manager/rule"


def disabled(rule_id, *, previous_level="5", length_of_time="7d", date_disabled=NOW, row_id=None):
    return DisabledRule(
        id=row_id,
        rule_id=rule_id,
        previous_level=previous_level,
        new_level="1",
        reason_for_disabling="noisy",
        length_of_time=length_of_time,
        date_disabled=date_disabled,
        disabled_by="admin",
    )


async def _factory():
    engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: SQLModel.metadata.create_all(c, tables=[DisabledRule.__table__]))
    return engine, async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _rows(factory):
    async with factory() as s:
        return (await s.execute(select(DisabledRule).order_by(DisabledRule.id))).scalars().all()


# --- length_of_time -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "given,stored",
    [
        ("7d", "7d"),
        ("7 days", "7d"),
        (" 12H ", "12h"),
        ("30 minutes", "30m"),
        ("5m", "5m"),
        ("1 day", "1d"),
        ("2 weeks", "2w"),
        ("0007d", "7d"),
        ("365d", "365d"),
        ("8760h", "8760h"),
        ("52w", "52w"),
        ("Indefinite", "indefinite"),
    ],
)
def test_a_length_of_time_is_stored_in_its_short_form(given, stored):
    assert canonical_period(given) == stored


@pytest.mark.parametrize(
    "given",
    ["", "   ", "7", "d", "4m", "0d", "366d", "53w", "1.5d", "-1d", "7 dayz", "seven days", "1d 2h", "1234567m", "١d", None, 7],
)
def test_anything_else_is_refused(given):
    with pytest.raises(ValueError):
        canonical_period(given)


def test_an_old_free_text_value_reads_as_indefinite():
    assert period_of("7d") == timedelta(days=7) and period_of("90m") == timedelta(minutes=90)
    assert period_of("indefinite") is None and period_of("until the vendor fixes it") is None and period_of(None) is None
    assert expiry(NOW, "2w") == NOW + timedelta(weeks=2)
    assert expiry(NOW, "indefinite") is None and expiry(NOW, "a while") is None and expiry(None, "7d") is None


# --- the time a rule is disabled ----------------------------------------------------------------------------------


def test_each_row_records_when_it_was_disabled_in_naive_utc(monkeypatch):
    moments = iter([datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc), datetime(2026, 12, 14, 7, 30, tzinfo=timezone(timedelta(hours=-5)))])
    monkeypatch.setattr(rules_model, "now_utc", lambda: next(moments))
    first = DisabledRule(rule_id="1", previous_level="5", new_level="1", reason_for_disabling="r", length_of_time="1d", disabled_by="a")
    second = DisabledRule(rule_id="2", previous_level="5", new_level="1", reason_for_disabling="r", length_of_time="1d", disabled_by="a")
    assert first.date_disabled == datetime(2026, 12, 14, 9, 0) and second.date_disabled == datetime(2026, 12, 14, 12, 30)
    assert first.date_disabled.tzinfo is None and second.date_disabled.tzinfo is None


# --- the routes ---------------------------------------------------------------------------------------------------


def call(scenario, seed=()):
    async def _inner():
        engine, factory = await _factory()
        async with factory() as s:
            s.add_all(seed)
            await s.commit()
        from app.routers import wazuh_manager

        app = FastAPI()
        app.include_router(wazuh_manager.router)

        async def _session():
            async with factory() as session:
                yield session

        app.dependency_overrides[get_db] = _session

        async def resolve_user(self, request, username):
            return USERS.get(username)

        manager = SimpleNamespace(
            disable=AsyncMock(return_value=RuleDisableResponse(previous_level="5", message="Rule 100620 disabled", success=True)),
            enable=AsyncMock(return_value=RuleEnableResponse(message="Rule 100620 enabled", success=True)),
        )
        with patch.object(AuthHandler, "decode_token", lambda self, token: (token, SCOPES.get(token, []))), patch.object(
            AuthHandler,
            "_resolve_user",
            resolve_user,
        ), patch("app.connectors.wazuh_manager.routes.rules.disable_rule", manager.disable), patch(
            "app.connectors.wazuh_manager.routes.rules.enable_rule",
            manager.enable,
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                result = await scenario(client)
        rows = await _rows(factory)
        await engine.dispose()
        return result, rows, manager

    return asyncio.run(_inner())


def as_user(name):
    return {"Authorization": f"Bearer {name}"}


def disable_body(rule_id="100620", length_of_time="7 days"):
    return {"rule_id": rule_id, "reason_for_disabling": "noisy", "length_of_time": length_of_time}


def test_disabling_stores_the_rule_with_its_level_when_and_for_how_long():
    before = datetime.now(timezone.utc).replace(tzinfo=None)

    async def scenario(client):
        return await client.post(f"{BASE}/disable", json=disable_body(), headers=as_user("admin"))

    res, rows, manager = call(scenario)
    after = datetime.now(timezone.utc).replace(tzinfo=None)
    assert res.status_code == 200 and res.json()["previous_level"] == "5"
    assert manager.disable.await_count == 1
    (row,) = rows
    assert (row.rule_id, row.previous_level, row.new_level, row.length_of_time, row.disabled_by) == ("100620", "5", "1", "7d", "admin")
    assert before <= row.date_disabled <= after


def test_disabling_a_rule_already_disabled_is_a_conflict_and_asks_the_manager_nothing():
    async def scenario(client):
        return await client.post(f"{BASE}/disable", json=disable_body(), headers=as_user("admin"))

    res, rows, manager = call(scenario, seed=[disabled("100620")])
    assert res.status_code == 409 and res.json()["detail"] == "Rule is already disabled"
    assert manager.disable.await_count == 0 and len(rows) == 1


def test_a_length_of_time_that_is_no_period_is_refused_before_the_manager_is_asked():
    async def scenario(client):
        return [
            await client.post(f"{BASE}/disable", json=disable_body(length_of_time=value), headers=as_user("admin"))
            for value in ("forever", "2m", "400d", "")
        ]

    responses, rows, manager = call(scenario)
    assert [r.status_code for r in responses] == [422, 422, 422, 422]
    assert manager.disable.await_count == 0 and rows == []


def test_indefinite_is_stored_as_it_is():
    async def scenario(client):
        return await client.post(f"{BASE}/disable", json=disable_body(length_of_time="INDEFINITE"), headers=as_user("admin"))

    res, rows, _ = call(scenario)
    assert res.status_code == 200 and [row.length_of_time for row in rows] == ["indefinite"]


def test_the_list_answers_stored_rows_with_when_each_comes_back():
    async def scenario(client):
        return await client.get(f"{BASE}/disabled", headers=as_user("admin"))

    seed = [disabled("100620"), disabled("100621", length_of_time="indefinite"), disabled("100622", length_of_time="until fixed")]
    res, _, _ = call(scenario, seed=seed)
    assert res.status_code == 200
    listed = {item["rule_id"]: item for item in res.json()["disabled_rules"]}
    assert listed["100620"]["date_disabled"] == "2026-12-14T12:00:00"
    assert listed["100620"]["expires_at"] == "2026-12-21T12:00:00"
    assert listed["100621"]["expires_at"] is None and listed["100622"]["expires_at"] is None
    assert listed["100622"]["length_of_time"] == "until fixed"


def test_enabling_puts_the_level_back_and_deletes_the_row():
    async def scenario(client):
        return await client.post(f"{BASE}/enable", json={"rule_id": "100620", "reason_for_enabling": "fixed"}, headers=as_user("admin"))

    res, rows, manager = call(scenario, seed=[disabled("100620", previous_level="7")])
    assert res.status_code == 200 and rows == []
    assert manager.enable.await_args.args[1] == "7"


def test_the_routes_are_an_admins():
    async def scenario(client):
        return [
            await client.post(f"{BASE}/disable", json=disable_body(), headers=as_user("ana")),
            await client.get(f"{BASE}/disabled", headers=as_user("ana")),
            await client.post(f"{BASE}/enable", json={"rule_id": "100620", "reason_for_enabling": "x"}, headers=as_user("ana")),
        ]

    responses, rows, manager = call(scenario, seed=[disabled("100620")])
    assert all(r.status_code in (401, 403) for r in responses)
    assert manager.disable.await_count == 0 and manager.enable.await_count == 0 and len(rows) == 1


# --- the re-enable job ----------------------------------------------------------------------------------------------


class FakeManager:
    """The manager's rule files as the rules service reads them (``rules/files/{name}``'s ``group``), its uploads and
    its restarts."""

    def __init__(self, files, restart=None):
        self.files = files
        self.uploads = []
        self.restarts = 0
        self.restart_answer = restart if restart is not None else {"success": True, "message": "Successfully restarted service"}
        self.broken = set()

    async def fetch(self, rule_id):
        if rule_id in self.broken:
            raise HTTPException(status_code=502, detail="Wazuh did not answer")
        for name, group in self.files.items():
            if any(rule["@id"] == rule_id for rule in group["rule"]):
                return name, {"@name": group["@name"], "rule": [dict(rule) for rule in group["rule"]]}
        return "missing.xml", {"@name": "other,", "rule": [{"@id": "1", "@level": "3"}]}

    async def upload(self, filename, xml):
        self.uploads.append((filename, xml))

    async def restart(self):
        self.restarts += 1
        return self.restart_answer


def run_job(seed, manager, now=NOW):
    async def _inner():
        engine, factory = await _factory()
        async with factory() as s:
            s.add_all(seed)
            await s.commit()
        with patch.object(disabled_rules, "fetch_filename_and_content", manager.fetch), patch.object(
            disabled_rules,
            "upload_updated_rule",
            manager.upload,
        ), patch.object(disabled_rules, "restart_service", manager.restart):
            async with factory() as s:
                run = await disabled_rules.reenable_expired_rules(s, now=now)
        rows = await _rows(factory)
        await engine.dispose()
        return run, rows

    return asyncio.run(_inner())


def files():
    return {
        "local_rules.xml": {"@name": "local,", "rule": [{"@id": "100620", "@level": "1"}, {"@id": "100621", "@level": "1"}]},
        "sysmon.xml": {"@name": "sysmon,", "rule": [{"@id": "100700", "@level": "1"}]},
    }


AGO = NOW - timedelta(days=8)


def test_a_rule_whose_time_is_up_goes_back_to_its_level_and_loses_its_row():
    seed = [
        disabled("100620", length_of_time="7d", date_disabled=AGO),  # due
        disabled("100621", length_of_time="7d", date_disabled=NOW - timedelta(days=1)),  # not yet
        disabled("100700", length_of_time="indefinite", date_disabled=AGO - timedelta(days=300)),
        disabled("100701", length_of_time="until fixed", date_disabled=AGO - timedelta(days=300)),
    ]
    manager = FakeManager(files())
    run, rows = run_job(seed, manager)
    assert run.due == ["100620"] and run.reenabled == ["100620"] and run.failed == []
    ((filename, xml),) = manager.uploads
    assert filename == "local_rules.xml" and '<rule id="100620" level="5">' in xml and '<rule id="100621" level="1">' in xml
    assert manager.restarts == 1
    assert sorted(row.rule_id for row in rows) == ["100621", "100700", "100701"]


def test_every_rule_due_is_put_back_with_one_restart():
    seed = [disabled("100620", date_disabled=AGO, previous_level="5"), disabled("100700", date_disabled=AGO, previous_level="10")]
    manager = FakeManager(files())
    run, rows = run_job(seed, manager)
    assert sorted(run.reenabled) == ["100620", "100700"] and rows == []
    assert len(manager.uploads) == 2 and manager.restarts == 1
    assert '<rule id="100700" level="10">' in dict(manager.uploads)["sysmon.xml"]


def test_nothing_due_asks_the_manager_nothing():
    manager = FakeManager(files())
    run, rows = run_job([disabled("100620", date_disabled=NOW - timedelta(hours=1))], manager)
    assert run.due == [] and manager.uploads == [] and manager.restarts == 0 and len(rows) == 1


def test_a_rule_that_cannot_be_put_back_keeps_its_row_and_the_others_go_on():
    seed = [
        disabled("100620", date_disabled=AGO),
        disabled("100621", date_disabled=AGO),
        disabled("999999", date_disabled=AGO),  # the manager's file for it no longer holds it
    ]
    manager = FakeManager(files())
    manager.broken = {"100621"}
    run, rows = run_job(seed, manager)
    assert run.reenabled == ["100620"] and sorted(run.failed) == ["100621", "999999"]
    assert [filename for filename, _ in manager.uploads] == ["local_rules.xml"] and manager.restarts == 1
    assert sorted(row.rule_id for row in rows) == ["100621", "999999"]


@pytest.mark.parametrize("answer", [{"success": False, "message": "Failed to restart"}, None])
def test_a_restart_that_fails_keeps_every_row_for_the_next_run(answer):
    def seed():
        return [disabled("100620", date_disabled=AGO), disabled("100700", date_disabled=AGO)]

    manager = FakeManager(files(), restart=answer if answer is not None else {})
    if answer is None:  # no Wazuh-Manager connector: restart_service answers None

        async def no_connector():
            manager.restarts += 1
            return None

        manager.restart = no_connector
    run, rows = run_job(seed(), manager)
    assert run.restart_failed and run.reenabled == [] and sorted(run.failed) == ["100620", "100700"]
    assert len(rows) == 2 and manager.restarts == 1

    # The next run, with the manager back: the same rows (the files already hold the level), restarted this time.
    again, rows = run_job(seed(), FakeManager(files()))
    assert sorted(again.reenabled) == ["100620", "100700"] and rows == []


def test_a_rule_recorded_twice_goes_back_to_the_level_it_had_before_copilot_first_lowered_it():
    seed = [
        disabled("100620", previous_level="5", date_disabled=AGO, row_id=1),
        disabled("100620", previous_level="1", date_disabled=AGO + timedelta(seconds=1), row_id=2),
    ]
    manager = FakeManager(files())
    run, rows = run_job(seed, manager)
    assert run.reenabled == ["100620"] and rows == []
    ((_, xml),) = manager.uploads
    assert '<rule id="100620" level="5">' in xml


def test_the_job_is_registered_and_admin_only():
    from app.schedulers import scheduler
    from app.schedulers.routes.scheduler import ADMIN_ONLY_JOBS
    from app.schedulers.services.reenable_expired_wazuh_rules import JOB_ID
    from app.schedulers.services.reenable_expired_wazuh_rules import (
        reenable_expired_wazuh_rules,
    )
    from tests.test_scheduler_job_registration import _known_job_ids

    assert JOB_ID in _known_job_ids() and JOB_ID in ADMIN_ONLY_JOBS
    assert scheduler.get_function_by_name(JOB_ID) is reenable_expired_wazuh_rules


def test_a_failed_run_raises_nothing():
    from app.db import named_lock
    from app.schedulers.services import reenable_expired_wazuh_rules as job

    async def _inner():
        engine, factory = await _factory()
        failing = AsyncMock(side_effect=RuntimeError("database gone"))
        with patch.object(named_lock, "new_session", factory), patch.object(job, "async_engine", engine), patch.object(
            job,
            "reenable_expired_rules",
            failing,
        ):
            await job.reenable_expired_wazuh_rules()
        await engine.dispose()
        return failing.await_count

    assert asyncio.run(_inner()) == 1
