"""The facts the Playbooks pages show beside a playbook, an app and an alert.

Why a playbook is suggested for an alert, its last run (only one the caller may view, never a dry run), how many starter
templates use an app, and the alert's severity and opening time. In-memory SQLite, no network.
"""

import asyncio
import types
from datetime import datetime
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.asyncio import create_async_engine

from app.auth.models.users import RoleEnum
from app.playbooks.domain.nodes import APPS
from app.playbooks.domain.scenarios import template_fit_reason
from app.playbooks.models.runs import ResponsePlaybookRun
from app.playbooks.services import alert_context
from app.playbooks.services import library
from app.playbooks.services import run_access
from app.soc_management.models.sla import AlertSlaTracking

NOW = datetime(2026, 12, 23, 10, 42)
WINDOWS = ["scenario:windows"]


def _user(name, role):
    return types.SimpleNamespace(id=len(name), username=name, role_id=role.value)


ADMIN, ANALYST, RESPONDER = _user("root", RoleEnum.admin), _user("alice", RoleEnum.analyst), _user("robin", RoleEnum.responder)


def _with_db(tables, rows, call):
    async def _go():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            for table in tables:
                await conn.run_sync(table.__table__.create)
        async with AsyncSession(engine, expire_on_commit=False) as session:
            session.add_all(rows)
            await session.commit()
            result = await call(session)
        await engine.dispose()
        return result

    return asyncio.run(_go())


def _run(uuid, minutes_ago, **over):
    values = dict(
        run_uuid=uuid,
        playbook_id="7",
        created_by="alice",
        customer_code="acme",
        status="completed",
        created_at=NOW - timedelta(minutes=minutes_ago),
    )
    return ResponsePlaybookRun(**{**values, **over})


@pytest.fixture(autouse=True)
def customers(monkeypatch):
    """Everyone but the admin holds acme only."""
    monkeypatch.setattr(run_access.customer_access_handler, "get_user_accessible_customers", AsyncMock(return_value=["acme"]))

    async def _check(user, code, session):
        return code == "acme"

    monkeypatch.setattr(run_access.customer_access_handler, "check_customer_access", _check)


# --- why a playbook is suggested ---------------------------------------------------------------


@pytest.mark.parametrize(
    "tags, types_, alert_types, source, systems, expected",
    [
        (["scenario:email", "vendor:office365"], {"user"}, {"user"}, "office365", [], ("source", [])),
        (WINDOWS, {"host"}, {"host"}, "wazuh", ["Windows 11"], ("os", [])),
        (WINDOWS, {"host", "user", "ip"}, {"host", "user"}, "wazuh", [], ("entities", ["host", "user"])),
        (["scenario:general"], {"ip"}, {"host"}, "wazuh", [], (None, [])),
    ],
)
def test_the_strongest_reason_a_template_fits_is_the_one_given(tags, types_, alert_types, source, systems, expected):
    assert template_fit_reason(tags, types_, alert_types, source, systems) == expected


# --- the last run ------------------------------------------------------------------------------


def _last(user, rows, playbook_id="7"):
    run = _with_db([ResponsePlaybookRun], rows, lambda s: run_access.last_viewable_run(user, playbook_id, s))
    return run and run.run_uuid


def test_the_last_run_is_the_newest_real_one_of_that_playbook():
    def rows():
        return [_run("old", 90), _run("new", 30), _run("dry", 5, dry_run=True), _run("other", 1, playbook_id="8")]

    assert _last(ANALYST, rows()) == "new"
    assert _last(ANALYST, rows(), "template:x") is None


def test_the_last_run_is_only_one_the_caller_may_view():
    def rows():
        return [_run("mine", 90), _run("bob", 30, created_by="bob"), _run("globex", 5, created_by="bob", customer_code="globex")]

    assert _last(ADMIN, rows()) == "globex"
    assert _last(RESPONDER, rows()) == "bob"
    assert _last(ANALYST, rows()) == "mine"
    # a run the analyst launched for a customer they no longer hold is not theirs to see
    assert _last(ANALYST, [_run("lost", 1, customer_code="globex")]) is None


def test_the_detail_carries_the_last_run_and_survives_a_failed_read(monkeypatch):
    template = f"template:{library.STARTER_TEMPLATES[0]['slug']}"
    monkeypatch.setattr(library, "_reference_index", AsyncMock(return_value=[]))
    rows = [_run("r", 0, playbook_id=template, simulated=True)]
    detail = _with_db([ResponsePlaybookRun], rows, lambda s: library.get_library_detail(template, ANALYST, s))
    assert detail.last_run.model_dump() == {"at": "2026-12-23T10:42:00.000Z", "status": "completed", "simulated": True}
    monkeypatch.setattr(library, "last_viewable_run", AsyncMock(side_effect=RuntimeError("db")))
    assert asyncio.run(library.get_library_detail(template, ANALYST, None)).last_run is None


# --- the templates that use an app -------------------------------------------------------------


def test_an_app_counts_each_template_once():
    counts = library.template_counts()
    assert set(counts) <= set(APPS)
    assert 0 < counts["wazuh"] < len(library.STARTER_TEMPLATES)
    assert max(counts.values()) <= len(library.STARTER_TEMPLATES)


# --- the alert's opening time ------------------------------------------------------------------


@pytest.mark.parametrize("tracked, expected", [(True, "2026-12-23T10:42:00Z"), (False, None)])
def test_only_an_opening_copilot_saw_is_given(tracked, expected):
    row = AlertSlaTracking(alert_id=5, customer_code="acme", severity="High", opened_at=NOW, tracked=tracked)
    assert _with_db([AlertSlaTracking], [row], lambda s: alert_context._opened_at(5, s)) == expected


def test_an_opening_that_cannot_be_read_never_blocks_the_alert():
    assert asyncio.run(alert_context._opened_at(5, None)) is None
