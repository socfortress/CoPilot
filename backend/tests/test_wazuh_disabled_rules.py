"""Disabling a Wazuh rule through CoPilot, and the rule coming back by itself once its time is up (#1462).

Real routers on an in-memory database; the Wazuh manager's API replaced by ``FakeWazuh``, which answers as a 4.14.7
manager did; only token decoding and user lookup are replaced besides.

Pinned here:
- ``length_of_time`` is a whole number and a unit (5m to 365d) or ``indefinite``, stored in its short form; anything else
  is a 422 before the manager is asked, and an old free-text value reads as indefinite;
- each row records when it was disabled (the default used to be computed once, at import), in naive UTC;
- disabling a rule already disabled is a 409, and the manager isn't asked again;
- the list answers stored rows (it was a validation error as soon as one existed), with when each one comes back;
- the rule is changed in its own file, where that file is (``relative_dirname``), through paths that start with ``/``
  (the helpers add none: without it the request went to ``https://host:55000rules``) and as octet-stream (JSON was a
  415), and the manager (its cluster, if any) is restarted once;
- a built-in rule (``ruleset/``) is a 409 and nothing is written: Wazuh keeps it over any copy, and its API refuses to
  change its file; so is a rule defined in two files; enabling a built-in rule, or one the manager lists no more,
  writes nothing and drops its row; enabling a rule recorded twice puts back its oldest row's level and drops every row;
- the manager not answering, refusing the file, or naming a file without the rule is a 502 and nothing is recorded; a
  failed restart still records the rule, and says the change waits for the manager's next restart;
- the re-enable job puts every rule whose time is up back at its level, restarts the manager once for all of them, and
  only then deletes their rows; a rule it can't put back (one the manager lists no more included), or a restart that
  fails, keeps its row for the next run; a rule recorded twice goes back to the level it had before CoPilot first
  lowered it; a built-in rule's row is dropped with nothing written;
- the job is registered, admin-only in the scheduler routes, and never raises into APScheduler;
- while another change to the ruleset holds the manager (a rule pack deploy, #1447), a disable, an enable and a manager
  restart are a 409 and ask the manager nothing, and the job leaves every rule due for its next run.

Run with: cd backend && python -m pytest tests/test_wazuh_disabled_rules.py
"""

import asyncio
import copy
import os
from contextlib import contextmanager
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import patch

import pytest

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import httpx  # noqa: E402
import xmltodict  # noqa: E402
from fastapi import FastAPI  # noqa: E402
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
from app.connectors.wazuh_manager.services import rules as rules_service  # noqa: E402
from app.connectors.wazuh_manager.services.ruleset_transaction import (  # noqa: E402
    ruleset_lock,
)
from app.connectors.wazuh_manager.utils.disable_period import (  # noqa: E402
    canonical_period,
)
from app.connectors.wazuh_manager.utils.disable_period import expiry  # noqa: E402
from app.connectors.wazuh_manager.utils.disable_period import period_of  # noqa: E402
from app.db import named_lock  # noqa: E402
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


def call(scenario, seed=(), wazuh=None):
    """Runs ``scenario`` against the routes. With ``wazuh`` (a ``FakeWazuh``), the real rules service talks to it;
    without, ``disable_rule``/``enable_rule`` are mocks."""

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
        if wazuh is not None:
            manager = wazuh
            services = the_manager(wazuh)
        else:
            services = _mocked_services(manager)
        # The ruleset lock's named lock on the test database (SQLite: no named locks, one process)
        with patch.object(AuthHandler, "decode_token", lambda self, token: (token, SCOPES.get(token, []))), patch.object(
            AuthHandler,
            "_resolve_user",
            resolve_user,
        ), patch.object(named_lock, "new_session", factory), services:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                result = await scenario(client)
        rows = await _rows(factory)
        await engine.dispose()
        return result, rows, manager

    return asyncio.run(_inner())


@contextmanager
def _mocked_services(manager):
    with patch("app.connectors.wazuh_manager.routes.rules.disable_rule", manager.disable), patch(
        "app.connectors.wazuh_manager.routes.rules.enable_rule",
        manager.enable,
    ):
        yield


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


def test_nothing_changes_the_ruleset_while_another_change_holds_it():
    async def scenario(client):
        async with ruleset_lock("a deploy by admin"):
            return (
                await client.post(f"{BASE}/disable", json=disable_body(rule_id="100621"), headers=as_user("admin")),
                await client.post(f"{BASE}/enable", json={"rule_id": "100620", "reason_for_enabling": "fixed"}, headers=as_user("admin")),
                await client.post("/wazuh_manager/management/restart", headers=as_user("admin")),
            )

    answers, rows, manager = call(scenario, seed=[disabled("100620")])
    assert [a.status_code for a in answers] == [409, 409, 409]
    assert all("a deploy by admin" in a.json()["detail"] for a in answers)
    assert manager.disable.await_count == 0 and manager.enable.await_count == 0
    assert [row.rule_id for row in rows] == ["100620"]


# --- the manager's API ----------------------------------------------------------------------------------------------


def _answer(items):
    return {
        "success": True,
        "message": "Successfully retrieved data",
        "data": {
            "data": {"affected_items": items, "total_affected_items": len(items), "total_failed_items": 0, "failed_items": []},
            "error": 0,
        },
    }


def _group(group):
    rules = group["rule"]
    return {**group, "rule": [dict(rule) for rule in (rules if isinstance(rules, list) else [rules])]}


class FakeWazuh:
    """The Wazuh manager's API as CoPilot's helpers reach it, answering as a 4.14.7 manager did (#1462): rule files by
    directory, ``GET /rules``, ``GET``/``PUT /rules/files/{name}`` and restarts. Like the real one, it refuses a path
    without its leading slash (the helpers add none), a rule file sent as anything but octet-stream (415), and any write
    to Wazuh's own ``ruleset/`` (error 1210)."""

    def __init__(self, files, restart=None):
        self.files = {key: _group(group) for key, group in files.items()}
        self.requests = []
        self.uploads = []
        self.restarts = 0
        self.restart_answer = {"success": True, "message": "Successfully restarted service"} if restart is None else restart
        self.unreadable = set()  # rule ids the manager doesn't answer for
        self.ghosts = {}  # rule id -> (directory, file) the manager lists it in, without the file holding it
        self.refusal = None  # Wazuh's reason for refusing the next files

    async def get(self, endpoint, params=None, connector_name="Wazuh-Manager"):
        params = dict(params or {})
        self.requests.append(("GET", endpoint, params))
        if not endpoint.startswith("/"):
            return {"success": False, "message": f"Failed to send GET request to {endpoint} with error: Failed to parse"}
        if endpoint == "/rules":
            rule_id = params["rule_ids"]
            if rule_id in self.unreadable:
                return {"success": False, "message": "Failed to send GET request to /rules with error: Read timed out"}
            where = [(d, name) for (d, name), group in self.files.items() for rule in group["rule"] if rule["@id"] == rule_id]
            where += [self.ghosts[rule_id]] if rule_id in self.ghosts else []
            return _answer([{"id": int(rule_id), "filename": name, "relative_dirname": d, "status": "enabled"} for d, name in where])
        group = self.files.get((params.get("relative_dirname"), endpoint.removeprefix("/rules/files/")))
        return _answer([{"group": copy.deepcopy(group)}] if group else [])

    async def put(self, endpoint, data, params=None, xml_data=False, binary_data=False, connector_name="Wazuh-Manager", debug=False):
        params = dict(params or {})
        self.requests.append(("PUT", endpoint, params))
        if not endpoint.startswith("/"):
            return {"success": False, "message": f"Failed to send PUT request to {endpoint} with error: Failed to parse"}
        if not binary_data:
            detail = "Invalid Content-type (application/json), expected ['application/octet-stream']"
            return {"success": False, "status_code": 415, "message": f"HTTP error 415: {detail}", "error_detail": detail}
        directory, name = params.get("relative_dirname", "etc/rules"), endpoint.removeprefix("/rules/files/")
        refusal = "Uploading, updating or deleting default rules is not allowed." if directory.startswith("ruleset") else self.refusal
        if refusal:
            failed = {"error": {"code": 1210, "message": refusal}, "id": [f"{directory}/{name}"]}
            failure = {"affected_items": [], "total_affected_items": 0, "total_failed_items": 1, "failed_items": [failed]}
            return {"success": True, "message": "Successfully retrieved data", "data": {"data": failure, "error": 1}}
        xml = data.decode("utf-8")
        self.uploads.append((f"{directory}/{name}", xml))
        self.files[(directory, name)] = _group(xmltodict.parse(f"<root>{xml}</root>")["root"]["group"])
        return _answer([f"{directory}/{name}"])

    async def restart(self):
        self.restarts += 1
        return self.restart_answer

    def level(self, path, rule_id):
        directory, name = path.rsplit("/", 1)
        return next(rule["@level"] for rule in self.files[(directory, name)]["rule"] if rule["@id"] == rule_id)


@contextmanager
def the_manager(fake):
    with patch.object(rules_service, "send_get_request", fake.get), patch.object(rules_service, "send_put_request", fake.put), patch.object(
        rules_service,
        "restart_wazuh_manager_service",
        fake.restart,
    ), patch.object(disabled_rules, "restart_wazuh_manager_service", fake.restart):
        yield fake


def files():
    return {
        ("etc/rules", "local_rules.xml"): {
            "@name": "local,",
            "rule": [
                {"@id": "100620", "@level": "1", "description": "Noisy login"},
                {"@id": "100621", "@level": "1", "description": "Noisy logout"},
            ],
        },
        ("etc/rules", "sysmon.xml"): {"@name": "sysmon,", "rule": [{"@id": "100700", "@level": "1", "description": "Sysmon"}]},
        ("ruleset/rules", "0095-sshd_rules.xml"): {
            "@name": "syslog,sshd,",
            "rule": [{"@id": "5715", "@level": "3", "description": "sshd"}],
        },
    }


def custom_rule_at(level="5", directory="etc/rules", name="local_rules.xml", rule_id="100620"):
    return {(directory, name): {"@name": "local,", "rule": [{"@id": rule_id, "@level": level, "description": "Noisy login"}]}}


def test_the_fake_refuses_what_the_real_manager_refused():
    fake = FakeWazuh(custom_rule_at())

    async def shipped():
        return await fake.get("rules", params={"rule_ids": "100620"}), await fake.put("/rules/files/local_rules.xml", data="<group/>")

    no_slash, as_json = asyncio.run(shipped())
    assert no_slash["success"] is False and as_json["status_code"] == 415 and fake.uploads == []


def test_disabling_lowers_the_rule_in_its_own_file_and_restarts_once():
    fake = FakeWazuh(custom_rule_at("5"))

    async def scenario(client):
        return await client.post(f"{BASE}/disable", json=disable_body(), headers=as_user("admin"))

    res, rows, _ = call(scenario, wazuh=fake)
    assert res.status_code == 200 and res.json()["previous_level"] == "5"
    assert "etc/rules/local_rules.xml" in res.json()["message"]
    assert fake.requests == [
        ("GET", "/rules", {"rule_ids": "100620"}),
        ("GET", "/rules/files/local_rules.xml", {"relative_dirname": "etc/rules"}),
        ("PUT", "/rules/files/local_rules.xml", {"overwrite": "true", "relative_dirname": "etc/rules"}),
    ]
    assert fake.level("etc/rules/local_rules.xml", "100620") == "1" and fake.restarts == 1
    assert [(row.rule_id, row.previous_level) for row in rows] == [("100620", "5")]


def test_a_rule_in_another_custom_directory_is_written_back_there():
    fake = FakeWazuh(custom_rule_at("8", directory="etc/rules/socfortress", name="sf_rules.xml", rule_id="200100"))

    async def scenario(client):
        return await client.post(f"{BASE}/disable", json=disable_body(rule_id="200100"), headers=as_user("admin"))

    res, rows, _ = call(scenario, wazuh=fake)
    assert res.status_code == 200 and [path for path, _ in fake.uploads] == ["etc/rules/socfortress/sf_rules.xml"]
    assert ("etc/rules", "sf_rules.xml") not in fake.files and fake.level("etc/rules/socfortress/sf_rules.xml", "200100") == "1"


@pytest.mark.parametrize("with_old_copy", [False, True])
def test_a_built_in_rule_is_refused_and_nothing_is_written(with_old_copy):
    built_in = files()
    if with_old_copy:  # a copy of the whole built-in file, as CoPilot used to write: Wazuh ignores it
        built_in[("etc/rules", "0095-sshd_rules.xml")] = built_in[("ruleset/rules", "0095-sshd_rules.xml")]
    fake = FakeWazuh(built_in)

    async def scenario(client):
        return await client.post(f"{BASE}/disable", json=disable_body(rule_id="5715"), headers=as_user("admin"))

    res, rows, _ = call(scenario, wazuh=fake)
    assert res.status_code == 409
    detail = res.json()["detail"]
    assert "built-in" in detail and "ruleset/rules/0095-sshd_rules.xml" in detail and 'overwrite="yes"' in detail
    assert [method for method, _, _ in fake.requests] == ["GET"] and fake.uploads == [] and fake.restarts == 0 and rows == []


def test_a_rule_defined_in_two_files_is_refused():
    two = {**custom_rule_at("5"), **custom_rule_at("5", name="more_rules.xml")}
    fake = FakeWazuh(two)

    async def scenario(client):
        return await client.post(f"{BASE}/disable", json=disable_body(), headers=as_user("admin"))

    res, rows, _ = call(scenario, wazuh=fake)
    assert res.status_code == 409
    assert "etc/rules/local_rules.xml" in res.json()["detail"] and "etc/rules/more_rules.xml" in res.json()["detail"]
    assert fake.uploads == [] and fake.restarts == 0 and rows == []


def test_a_manager_that_does_not_answer_is_a_502_and_nothing_is_recorded():
    fake = FakeWazuh(custom_rule_at())
    fake.unreadable = {"100620"}

    async def scenario(client):
        return await client.post(f"{BASE}/disable", json=disable_body(), headers=as_user("admin"))

    res, rows, _ = call(scenario, wazuh=fake)
    assert res.status_code == 502 and res.json()["detail"] == "Could not read rule 100620 from the Wazuh manager."
    assert "timed out" not in res.text and fake.uploads == [] and rows == []


def test_a_file_the_manager_refuses_is_a_502_with_its_reason():
    fake = FakeWazuh(custom_rule_at())
    fake.refusal = "Error found in the XML"

    async def scenario(client):
        return await client.post(f"{BASE}/disable", json=disable_body(), headers=as_user("admin"))

    res, rows, _ = call(scenario, wazuh=fake)
    assert res.status_code == 502
    assert res.json()["detail"] == "The Wazuh manager did not accept the updated etc/rules/local_rules.xml. Wazuh: Error found in the XML"
    assert fake.restarts == 0 and rows == []


def test_a_file_without_the_rule_the_manager_names_is_a_502_and_nothing_is_written():
    fake = FakeWazuh(custom_rule_at())
    fake.ghosts = {"100650": ("etc/rules", "local_rules.xml")}

    async def scenario(client):
        return await client.post(f"{BASE}/disable", json=disable_body(rule_id="100650"), headers=as_user("admin"))

    res, rows, _ = call(scenario, wazuh=fake)
    assert res.status_code == 502 and "Nothing was changed" in res.json()["detail"]
    assert fake.uploads == [] and fake.restarts == 0 and rows == []


@pytest.mark.parametrize("answer", [{"success": False, "message": "Failed to restart"}, {}])
def test_a_failed_restart_still_records_the_rule_and_says_so(answer):
    fake = FakeWazuh(custom_rule_at("5"), restart=answer)

    async def scenario(client):
        return await client.post(f"{BASE}/disable", json=disable_body(), headers=as_user("admin"))

    res, rows, _ = call(scenario, wazuh=fake)
    assert res.status_code == 200 and "did not restart" in res.json()["message"]
    assert fake.level("etc/rules/local_rules.xml", "100620") == "1" and [row.rule_id for row in rows] == ["100620"]


def test_enabling_puts_the_level_back_in_its_file_and_deletes_the_row():
    fake = FakeWazuh(custom_rule_at("1"))

    async def scenario(client):
        return await client.post(f"{BASE}/enable", json={"rule_id": "100620", "reason_for_enabling": "fixed"}, headers=as_user("admin"))

    res, rows, _ = call(scenario, seed=[disabled("100620", previous_level="7")], wazuh=fake)
    assert res.status_code == 200 and rows == []
    assert fake.level("etc/rules/local_rules.xml", "100620") == "7" and fake.restarts == 1


def test_enabling_a_built_in_rule_writes_nothing_and_drops_its_row():
    fake = FakeWazuh(files())

    async def scenario(client):
        return await client.post(f"{BASE}/enable", json={"rule_id": "5715", "reason_for_enabling": "fixed"}, headers=as_user("admin"))

    res, rows, _ = call(scenario, seed=[disabled("5715", previous_level="3")], wazuh=fake)
    assert res.status_code == 200 and "nothing to put back" in res.json()["message"] and rows == []
    assert fake.uploads == [] and fake.restarts == 0


def test_enabling_a_rule_the_manager_lists_no_more_writes_nothing_and_drops_its_row():
    # The re-enable job keeps such a row (the rule may come back); an admin's enable is how it goes.
    fake = FakeWazuh(files())

    async def scenario(client):
        return await client.post(f"{BASE}/enable", json={"rule_id": "999999", "reason_for_enabling": "gone"}, headers=as_user("admin"))

    res, rows, _ = call(scenario, seed=[disabled("999999")], wazuh=fake)
    assert res.status_code == 200 and "lists no rule 999999" in res.json()["message"] and rows == []
    assert fake.uploads == [] and fake.restarts == 0


def test_enabling_a_rule_recorded_twice_puts_back_its_oldest_level_and_drops_every_row():
    fake = FakeWazuh(custom_rule_at("1"))
    seed = [
        disabled("100620", previous_level="5", row_id=1),
        disabled("100620", previous_level="1", date_disabled=NOW + timedelta(seconds=1), row_id=2),
    ]

    async def scenario(client):
        return await client.post(f"{BASE}/enable", json={"rule_id": "100620", "reason_for_enabling": "fixed"}, headers=as_user("admin"))

    res, rows, _ = call(scenario, seed=seed, wazuh=fake)
    assert res.status_code == 200 and rows == []
    assert fake.level("etc/rules/local_rules.xml", "100620") == "5" and len(fake.uploads) == 1 and fake.restarts == 1


# --- the re-enable job ----------------------------------------------------------------------------------------------


def run_job(seed, manager, now=NOW):
    async def _inner():
        engine, factory = await _factory()
        async with factory() as s:
            s.add_all(seed)
            await s.commit()
        with the_manager(manager), patch.object(named_lock, "new_session", factory):
            async with factory() as s:
                run = await disabled_rules.reenable_expired_rules(s, now=now)
        rows = await _rows(factory)
        await engine.dispose()
        return run, rows

    return asyncio.run(_inner())


AGO = NOW - timedelta(days=8)


def test_a_rule_whose_time_is_up_goes_back_to_its_level_and_loses_its_row():
    seed = [
        disabled("100620", length_of_time="7d", date_disabled=AGO),  # due
        disabled("100621", length_of_time="7d", date_disabled=NOW - timedelta(days=1)),  # not yet
        disabled("100700", length_of_time="indefinite", date_disabled=AGO - timedelta(days=300)),
        disabled("100701", length_of_time="until fixed", date_disabled=AGO - timedelta(days=300)),
    ]
    manager = FakeWazuh(files())
    run, rows = run_job(seed, manager)
    assert run.due == ["100620"] and run.reenabled == ["100620"] and run.failed == []
    assert [path for path, _ in manager.uploads] == ["etc/rules/local_rules.xml"]
    assert manager.level("etc/rules/local_rules.xml", "100620") == "5" and manager.level("etc/rules/local_rules.xml", "100621") == "1"
    assert manager.restarts == 1
    assert sorted(row.rule_id for row in rows) == ["100621", "100700", "100701"]


def test_the_job_leaves_every_rule_due_while_another_change_holds_the_ruleset():
    async def _inner():
        engine, factory = await _factory()
        async with factory() as s:
            s.add_all([disabled("100620", date_disabled=AGO), disabled("100700", date_disabled=AGO)])
            await s.commit()
        manager = FakeWazuh(files())
        with the_manager(manager), patch.object(named_lock, "new_session", factory):
            async with ruleset_lock("a deploy by admin"):
                async with factory() as s:
                    run = await disabled_rules.reenable_expired_rules(s, now=NOW)
        rows = await _rows(factory)
        await engine.dispose()
        return run, rows, manager

    run, rows, manager = asyncio.run(_inner())
    assert run.busy and run.reenabled == [] and sorted(run.failed) == ["100620", "100700"]
    assert sorted(row.rule_id for row in rows) == ["100620", "100700"]
    assert manager.uploads == [] and manager.restarts == 0


def test_every_rule_due_is_put_back_with_one_restart():
    seed = [disabled("100620", date_disabled=AGO, previous_level="5"), disabled("100700", date_disabled=AGO, previous_level="10")]
    manager = FakeWazuh(files())
    run, rows = run_job(seed, manager)
    assert sorted(run.reenabled) == ["100620", "100700"] and rows == []
    assert len(manager.uploads) == 2 and manager.restarts == 1
    assert manager.level("etc/rules/sysmon.xml", "100700") == "10"


def test_nothing_due_asks_the_manager_nothing():
    manager = FakeWazuh(files())
    run, rows = run_job([disabled("100620", date_disabled=NOW - timedelta(hours=1))], manager)
    assert run.due == [] and manager.requests == [] and manager.restarts == 0 and len(rows) == 1


def test_a_rule_that_cannot_be_put_back_keeps_its_row_and_the_others_go_on():
    seed = [
        disabled("100620", date_disabled=AGO),
        disabled("100621", date_disabled=AGO),  # the manager doesn't answer for it
        disabled("999998", date_disabled=AGO),  # listed in a file that doesn't hold it
        disabled("999999", date_disabled=AGO),  # the manager lists it no more: kept, for /rule/enable to drop
    ]
    manager = FakeWazuh(files())
    manager.unreadable = {"100621"}
    manager.ghosts = {"999998": ("etc/rules", "sysmon.xml")}
    run, rows = run_job(seed, manager)
    assert run.reenabled == ["100620"] and sorted(run.failed) == ["100621", "999998", "999999"]
    assert [path for path, _ in manager.uploads] == ["etc/rules/local_rules.xml"] and manager.restarts == 1
    assert sorted(row.rule_id for row in rows) == ["100621", "999998", "999999"]


@pytest.mark.parametrize("answer", [{"success": False, "message": "Failed to restart"}, None])
def test_a_restart_that_fails_keeps_every_row_for_the_next_run(answer):
    def seed():
        return [disabled("100620", date_disabled=AGO), disabled("100700", date_disabled=AGO)]

    manager = FakeWazuh(files(), restart=answer if answer is not None else {})
    if answer is None:  # no Wazuh-Manager connector: the restart answers None

        async def no_connector():
            manager.restarts += 1
            return None

        manager.restart = no_connector
    run, rows = run_job(seed(), manager)
    assert run.restart_failed and run.reenabled == [] and sorted(run.failed) == ["100620", "100700"]
    assert len(rows) == 2 and manager.restarts == 1

    # The next run, with the manager back: the same rows (the files already hold the level), restarted this time.
    again, rows = run_job(seed(), FakeWazuh(files()))
    assert sorted(again.reenabled) == ["100620", "100700"] and rows == []


def test_a_rule_recorded_twice_goes_back_to_the_level_it_had_before_copilot_first_lowered_it():
    seed = [
        disabled("100620", previous_level="5", date_disabled=AGO, row_id=1),
        disabled("100620", previous_level="1", date_disabled=AGO + timedelta(seconds=1), row_id=2),
    ]
    manager = FakeWazuh(files())
    run, rows = run_job(seed, manager)
    assert run.reenabled == ["100620"] and rows == []
    assert len(manager.uploads) == 1 and manager.level("etc/rules/local_rules.xml", "100620") == "5"


def test_a_built_in_rule_row_is_dropped_with_nothing_written():
    seed = [disabled("5715", previous_level="3", date_disabled=AGO), disabled("100620", date_disabled=AGO)]
    manager = FakeWazuh(files())
    run, rows = run_job(seed, manager)
    assert run.built_in == ["5715"] and run.reenabled == ["100620"] and rows == []
    assert [path for path, _ in manager.uploads] == ["etc/rules/local_rules.xml"] and manager.restarts == 1


def test_a_built_in_rule_alone_needs_no_restart_and_its_row_goes_even_when_a_restart_would_fail():
    manager = FakeWazuh(files(), restart={"success": False, "message": "Failed to restart"})
    run, rows = run_job([disabled("5715", previous_level="3", date_disabled=AGO)], manager)
    assert run.built_in == ["5715"] and not run.restart_failed and rows == []
    assert manager.uploads == [] and manager.restarts == 0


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
