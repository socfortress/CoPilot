r"""Which folder __INSTALLDIRNAME__ stands for in a customer's paths (#1444, services/sysmon_install_dir.py).

What is pinned here:
* the model and migration e1444a0b1c2d agree: a new table, one row per customer, the FK cascades, the noise
  statistics' old hint is copied in and its column dropped (never INSTANT on MySQL), and the downgrade puts it back;
* the order: the customer's own install folder, then SYSMON_INSTALL_DIR_NAME, then the customer code, each only when
  the installer would accept it as a folder name; an ignored one is said, never echoed;
* setting it: trimmed, empty clears, a fixed 400 for anything else (never the value), 404 for an unknown customer (case
  included), audited only when it changes, cascades with the customer;
* the routes: GET and PUT /api/sysmon_config/install-dir/{code}, admin only, not taken for a customer code, no other key
  accepted in the body;
* the noise statistics send the customer's folder and this CoPilot's as __INSTALLDIRNAME__, and show where it comes from.

No network: SQLite for the tables, MinIO and the indexer are fakes (tests/sysmon_stats_support.py).

Run with: cd backend && python -m pytest tests/test_sysmon_install_dir.py
"""
import asyncio
import importlib.util
import inspect
import json
import os
from datetime import datetime
from datetime import timezone
from pathlib import Path

import pytest

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

import sqlalchemy as sa  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402
from pydantic import ValidationError  # noqa: E402
from sqlalchemy import delete  # noqa: E402
from sqlalchemy import select  # noqa: E402

import app.active_response.routes.sysmon_config as routes  # noqa: E402
from app.active_response.schema.sysmon_config import InstallDirSource  # noqa: E402
from app.active_response.schema.sysmon_config import (  # noqa: E402
    SysmonInstallDirUpdate,
)
from app.active_response.services import sysmon_install_dir as install_dirs  # noqa: E402
from app.active_response.services.sysmon_stats import runner  # noqa: E402
from app.active_response.services.sysmon_stats import status as stats_status  # noqa: E402
from app.audit.models.audit import AuditAction  # noqa: E402
from app.db.universal_models import Customers  # noqa: E402
from app.db.universal_models import SysmonConfigCustomerSettings  # noqa: E402
from app.db.universal_models import SysmonStatsCustomerSettings  # noqa: E402
from tests.sysmon_stats_support import DAY_MS  # noqa: E402
from tests.sysmon_stats_support import Sysmonsync  # noqa: E402
from tests.sysmon_stats_support import World  # noqa: E402
from tests.sysmon_stats_support import alert  # noqa: E402
from tests.sysmon_stats_support import ms  # noqa: E402

ENV = install_dirs.INSTALL_DIR_ENV
ADMIN = type("U", (), {"id": 7, "username": "alice", "role_id": 1})()
MIGRATION = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "e1444a0b1c2d_add_sysmon_config_customer_settings.py"
NOW = datetime(2026, 11, 25, 0, 30, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _no_deployment_install_dir(monkeypatch):
    """The .env loaded at import may set this CoPilot's install folder: every test here starts without one."""
    monkeypatch.delenv(ENV, raising=False)


def run(coro):
    return asyncio.run(coro)


def _updates(audit_rows):
    return [r for r in audit_rows if r.action == AuditAction.SYSMON_INSTALL_DIR_UPDATE.value]


def _as_dict(value):
    return json.loads(value) if isinstance(value, str) else value


# --------------------------------------------------------------------------------------------------------------------
# The model and migration e1444a0b1c2d
# --------------------------------------------------------------------------------------------------------------------


class _Op:
    """Records what a migration asks alembic for, on a dialect of the test's choosing."""

    def __init__(self, dialect):
        self.dialect = dialect
        self.calls = []

    def get_bind(self):
        return type("Bind", (), {"dialect": type("Dialect", (), {"name": self.dialect})()})()

    def create_table(self, name, *items):
        self.calls.append(("create_table", name, items))

    def create_index(self, name, table, columns, unique=False):
        self.calls.append(("create_index", name, table, tuple(columns), unique))

    def execute(self, sql):
        self.calls.append(("execute", str(sql)))

    def drop_column(self, table, column):
        self.calls.append(("drop_column", table, column))

    def add_column(self, table, column):
        self.calls.append(("add_column", table, column.name))

    def drop_table(self, name):
        self.calls.append(("drop_table", name))


def _migration(dialect="mysql"):
    spec = importlib.util.spec_from_file_location("_e1444", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.op = _Op(dialect)
    return module


def test_the_migration_matches_the_model_and_hangs_off_the_previous_head():
    module = _migration()
    assert (module.revision, module.down_revision) == ("e1444a0b1c2d", "a1316d3e4f5a")
    module.upgrade()
    ((_, name, items),) = [c for c in module.op.calls if c[0] == "create_table"]
    table = SysmonConfigCustomerSettings.__table__
    assert name == table.name == "sysmon_config_customer_settings"
    columns = [i for i in items if isinstance(i, sa.Column)]
    assert {c.name for c in columns} == {c.name for c in table.columns}
    for column in columns:
        assert column.nullable == table.columns[column.name].nullable or column.primary_key, column.name
    assert table.columns["install_dir_name"].type.length == 64
    (fk,) = [i for i in items if isinstance(i, sa.ForeignKeyConstraint)]
    assert fk.ondelete == "CASCADE" and [e.target_fullname for e in fk.elements] == ["customers.customer_code"]
    (model_fk,) = table.foreign_keys
    assert model_fk.ondelete == "CASCADE"
    assert ("create_index", "ix_sysmon_config_customer_settings_customer_code", name, ("customer_code",), True) in module.op.calls
    assert table.columns["customer_code"].unique and table.columns["customer_code"].index


def test_the_migration_moves_the_noise_statistics_hint_in_place():
    module = _migration("mysql")
    module.upgrade()
    statements = [c[1] for c in module.op.calls if c[0] == "execute"]
    copy, drop = statements
    assert copy.startswith("INSERT INTO sysmon_config_customer_settings (customer_code, install_dir_name, updated_at, updated_by)")
    assert "FROM sysmon_stats_customer_settings WHERE install_dir_name IS NOT NULL AND install_dir_name <> ''" in copy
    # In place, never INSTANT (withdrawn with MySQL 8.0.29), and after the copy
    assert drop == "ALTER TABLE sysmon_stats_customer_settings DROP COLUMN install_dir_name, ALGORITHM=INPLACE"
    assert "install_dir_name" not in SysmonStatsCustomerSettings.__table__.columns


def test_the_downgrade_puts_the_hint_back_where_it_was():
    module = _migration("mysql")
    module.downgrade()
    kinds = [c[0] for c in module.op.calls]
    assert kinds == ["execute", "execute", "execute", "drop_table"]
    add, update, insert = [c[1] for c in module.op.calls if c[0] == "execute"]
    assert add == "ALTER TABLE sysmon_stats_customer_settings ADD COLUMN install_dir_name VARCHAR(64) NULL, ALGORITHM=INPLACE"
    assert update.startswith("UPDATE sysmon_stats_customer_settings SET install_dir_name = (SELECT c.install_dir_name")
    # A customer without a stats row shared; the row it gets shares too
    assert "SELECT c.customer_code, 1, c.install_dir_name" in insert and "NOT EXISTS" in insert
    assert module.op.calls[-1] == ("drop_table", "sysmon_config_customer_settings")


def test_other_databases_get_alembics_plain_column_changes():
    module = _migration("sqlite")
    module.upgrade()
    module.downgrade()
    assert ("drop_column", "sysmon_stats_customer_settings", "install_dir_name") in module.op.calls
    assert ("add_column", "sysmon_stats_customer_settings", "install_dir_name") in module.op.calls
    assert not any("ALGORITHM" in c[1] for c in module.op.calls if c[0] == "execute")


# --------------------------------------------------------------------------------------------------------------------
# Which folder
# --------------------------------------------------------------------------------------------------------------------


def test_the_customers_own_folder_comes_first(monkeypatch):
    monkeypatch.setenv(ENV, "msp-edr")
    found = install_dirs.resolve("acme", "acme-legacy")
    assert (found.name, found.source, found.customer_value, found.deployment_value) == ("acme-legacy", "customer", "acme-legacy", "msp-edr")
    assert found.warnings == []


def test_this_copilots_folder_comes_before_the_code(monkeypatch):
    monkeypatch.setenv(ENV, "  msp-edr\n")
    found = install_dirs.resolve("acme", None)
    assert (found.name, found.source, found.deployment_value) == ("msp-edr", InstallDirSource.DEPLOYMENT, "msp-edr")


def test_the_code_is_the_last_resort():
    found = install_dirs.resolve("acme", None)
    assert (found.name, found.source, found.customer_value, found.deployment_value) == ("acme", "customer_code", None, None)


def test_nothing_usable_leaves_the_placeholder():
    found = install_dirs.resolve("acme corp", None)
    assert (found.name, found.source) == (None, None)
    assert "placeholders stay in" in install_dirs.describe("acme corp", found)


@pytest.mark.parametrize("value", ["msp edr", "..", "x" * 65, "__INSTALLDIRNAME__", "msp/edr", "mspé"])
def test_a_setting_the_installer_would_refuse_is_ignored_said_and_never_echoed(monkeypatch, value):
    monkeypatch.setenv(ENV, value)
    found = install_dirs.resolve("acme", value)
    assert (found.name, found.source) == ("acme", "customer_code")
    assert found.customer_value == value and found.deployment_value is None
    deployment, customer = found.warnings
    assert deployment.startswith("SYSMON_INSTALL_DIR_NAME is set, but") and customer.startswith("This customer's install folder")
    assert all(value not in warning for warning in found.warnings)


def test_an_empty_setting_is_no_setting(monkeypatch):
    monkeypatch.setenv(ENV, "   ")
    found = install_dirs.resolve("acme", "")
    assert (found.name, found.source, found.customer_value, found.warnings) == ("acme", "customer_code", None, [])


@pytest.mark.parametrize(
    "customer_value, env, expected",
    [
        ("own", "msp", "its own install folder, own"),
        (None, "msp", "this CoPilot's install folder, msp (SYSMON_INSTALL_DIR_NAME)"),
        (None, None, "its customer code, acme"),
    ],
)
def test_describe_says_where_the_folder_comes_from(monkeypatch, customer_value, env, expected):
    if env:
        monkeypatch.setenv(ENV, env)
    assert expected in install_dirs.describe("acme", install_dirs.resolve("acme", customer_value))


# --------------------------------------------------------------------------------------------------------------------
# Setting a customer's own folder
# --------------------------------------------------------------------------------------------------------------------


async def _world(monkeypatch, customers=None):
    world = World(monkeypatch)
    await world.setup(customers or {"contoso": "Contoso Ltd", "northwind": "Northwind"})
    return world


async def _set(world, code, value):
    async with world.db.session() as session:
        return await install_dirs.set_customer_install_dir(session, code, value, actor=ADMIN)


async def _stored(world, code):
    async with world.db.session() as session:
        return (
            (await session.execute(select(SysmonConfigCustomerSettings).where(SysmonConfigCustomerSettings.customer_code == code)))
            .scalars()
            .first()
        )


def test_set_change_and_clear_are_stored_and_audited(monkeypatch, audit_rows):
    async def scenario():
        world = await _world(monkeypatch)
        first = await _set(world, "contoso", "  zeta-edr ")
        row = await _stored(world, "contoso")
        second = await _set(world, "contoso", "omega-edr")
        cleared = await _set(world, "contoso", "")
        return first, row, second, cleared, await _stored(world, "contoso")

    first, row, second, cleared, kept_row = run(scenario())
    assert first[1] is True and (first[0].name, first[0].source) == ("zeta-edr", "customer")
    assert row.install_dir_name == "zeta-edr" and row.updated_by == 7 and row.updated_at is not None
    assert second[0].name == "omega-edr"
    assert cleared[1] is True and (cleared[0].name, cleared[0].source, cleared[0].customer_value) == ("contoso", "customer_code", None)
    assert kept_row is not None and kept_row.install_dir_name is None
    rows = _updates(audit_rows)
    assert [(_as_dict(r.old_value), _as_dict(r.new_value)) for r in rows] == [
        ({"install_dir_name": None}, {"install_dir_name": "zeta-edr"}),
        ({"install_dir_name": "zeta-edr"}, {"install_dir_name": "omega-edr"}),
        ({"install_dir_name": "omega-edr"}, {"install_dir_name": None}),
    ]
    assert {(r.customer_code, r.entity_type, r.entity_id, r.actor_username, r.actor_user_id) for r in rows} == {
        ("contoso", "sysmon_config_customer", "contoso", "alice", 7),
    }


def test_a_save_that_changes_nothing_writes_and_audits_nothing(monkeypatch, audit_rows):
    async def scenario():
        world = await _world(monkeypatch)
        unset = await _set(world, "contoso", None)
        await _set(world, "contoso", "zeta-edr")
        again = await _set(world, "contoso", "zeta-edr")
        return unset, again, await _stored(world, "northwind")

    unset, again, never_set = run(scenario())
    assert unset[1] is False and again[1] is False and again[0].name == "zeta-edr"
    assert never_set is None
    assert len(_updates(audit_rows)) == 1


@pytest.mark.parametrize("value", ["zeta edr", ".", "..", "x" * 65, "__INSTALLDIRNAME__", "a\\b", "C:\\Program Files\\x", "ze\nta"])
def test_a_folder_the_installer_would_refuse_is_a_fixed_400(monkeypatch, audit_rows, value):
    async def scenario():
        world = await _world(monkeypatch)
        with pytest.raises(HTTPException) as exc:
            await _set(world, "contoso", value)
        return exc.value, await _stored(world, "contoso")

    error, row = run(scenario())
    # The one fixed text, whatever was sent: the value is never echoed
    assert error.status_code == 400 and error.detail == install_dirs.REFUSED
    assert row is None and _updates(audit_rows) == []


@pytest.mark.parametrize("code", ["nobody", "Contoso", "CONTOSO"])
def test_an_unknown_customer_is_a_404(monkeypatch, audit_rows, code):
    async def scenario():
        world = await _world(monkeypatch)
        with pytest.raises(HTTPException) as exc:
            await _set(world, code, "zeta-edr")
        return exc.value

    error = run(scenario())
    assert (error.status_code, error.detail) == (404, "Customer not found")
    assert _updates(audit_rows) == []


def test_the_row_cascades_with_the_customer(monkeypatch):
    async def scenario():
        world = await _world(monkeypatch)
        await _set(world, "contoso", "zeta-edr")
        async with world.db.session() as session:
            # The database's own cascade (SQLite with foreign keys on), as a customer deletion leaves it to MySQL
            await session.execute(delete(Customers).where(Customers.customer_code == "contoso"))
            await session.commit()
        return await _stored(world, "contoso")

    assert run(scenario()) is None


def test_a_bulk_read_leaves_out_customers_without_a_folder(monkeypatch):
    async def scenario():
        world = await _world(monkeypatch)
        await _set(world, "contoso", "zeta-edr")
        await _set(world, "northwind", "nw-edr")
        await _set(world, "northwind", None)
        async with world.db.session() as session:
            return await install_dirs.read_customer_values(session)

    assert run(scenario()) == {"contoso": "zeta-edr"}


# --------------------------------------------------------------------------------------------------------------------
# The routes
# --------------------------------------------------------------------------------------------------------------------

BASE = "/api/sysmon_config/install-dir"


def _app():
    import copilot

    return copilot.app


def _resolve(method, path):
    from starlette.routing import Match

    scope = {"type": "http", "method": method, "path": path, "root_path": "", "query_string": b"", "headers": []}
    for route in _app().router.routes:
        match, _ = route.matches(scope)
        if match == Match.FULL:
            return getattr(route, "endpoint", None)
    return None


def _required_scopes(dependant) -> set:
    scopes = set(getattr(dependant, "own_oauth_scopes", None) or [])
    for dependency in dependant.dependencies:
        if dependency.call is not None:
            try:
                required = inspect.getclosurevars(dependency.call).nonlocals.get("required_scopes")
            except TypeError:
                required = None
            if isinstance(required, tuple):
                scopes |= set(required)
        scopes |= _required_scopes(dependency)
    return scopes


def test_the_routes_are_not_taken_for_a_customer_code():
    assert _resolve("GET", f"{BASE}/acme") is routes.get_sysmon_install_dir
    assert _resolve("PUT", f"{BASE}/acme") is routes.put_sysmon_install_dir
    assert _resolve("GET", "/api/sysmon_config/acme") is routes.get_customer_sysmon_config


@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_the_routes_are_admin_only_and_check_the_customer(method):
    (route,) = [r for r in _app().routes if isinstance(r, APIRoute) and r.path == f"{BASE}/{{customer_code}}" and method in r.methods]
    assert _required_scopes(route.dependant) == {"admin"}
    from app.middleware.customer_access import verify_customer_code_access

    assert verify_customer_code_access in [d.call for d in route.dependant.dependencies]


def test_the_body_takes_only_the_folder():
    assert SysmonInstallDirUpdate(install_dir_name=None).install_dir_name is None
    with pytest.raises(ValidationError):
        SysmonInstallDirUpdate()  # null clears it; leaving it out is not "clear"
    with pytest.raises(ValidationError):
        SysmonInstallDirUpdate(install_dir_name="zeta-edr", customer_code="northwind")


def test_get_and_put_through_the_routes(monkeypatch, audit_rows):
    monkeypatch.setenv(ENV, "msp-edr")

    async def scenario():
        world = await _world(monkeypatch)
        async with world.db.session() as session:
            before = await routes.get_sysmon_install_dir("contoso", session=session)
        async with world.db.session() as session:
            put = await routes.put_sysmon_install_dir(
                "contoso",
                SysmonInstallDirUpdate(install_dir_name="zeta-edr"),
                request=None,
                current_user=ADMIN,
                session=session,
            )
        async with world.db.session() as session:
            same = await routes.put_sysmon_install_dir(
                "contoso",
                SysmonInstallDirUpdate(install_dir_name="zeta-edr"),
                request=None,
                current_user=ADMIN,
                session=session,
            )
        async with world.db.session() as session:
            with pytest.raises(HTTPException) as missing:
                await routes.get_sysmon_install_dir("nobody", session=session)
        return before, put, same, missing.value

    before, put, same, missing = run(scenario())
    assert before.install_dir.model_dump() == {
        "customer_code": "contoso",
        "install_dir": "msp-edr",
        "source": InstallDirSource.DEPLOYMENT,
        "customer_value": None,
        "deployment_value": "msp-edr",
        "warnings": [],
    }
    assert "this CoPilot's install folder, msp-edr" in before.message
    assert put.changed is True and (put.install_dir.install_dir, put.install_dir.source) == ("zeta-edr", "customer")
    assert "Stored configs are not changed" in put.message
    assert same.changed is False and same.message.startswith("Nothing changed.")
    assert missing.status_code == 404
    assert len(_updates(audit_rows)) == 1


# --------------------------------------------------------------------------------------------------------------------
# The noise statistics
# --------------------------------------------------------------------------------------------------------------------


def chainsaw_docs(label, folder, monday="2026-11-16"):
    """Chainsaw, run from the EDR's install folder, on 5 endpoints every day of the week."""
    docs = []
    start = ms(f"{monday}T09:00:00")
    for i in range(5):
        for day in range(7):
            docs.append(
                alert(
                    eid=1,
                    ts=start + day * DAY_MS + i,
                    agent=f"{label}-{i:03d}",
                    label=label,
                    Image=f"C:\\Program Files\\{folder}\\chainsaw\\chainsaw.exe",
                    ParentImage="C:\\Windows\\System32\\svchost.exe",
                    User="NT AUTHORITY\\SYSTEM",
                    RuleName="-",
                ),
            )
    return docs


def test_reports_send_the_customers_folder_and_this_copilots_as_the_placeholder(monkeypatch):
    """Before #1444 a folder that was neither the code nor the noise statistics' hint, nor found in a stored config,
    went out as logged: an MSP's own name in every customer's report."""
    world = World(monkeypatch, chainsaw_docs("contoso", "zeta-edr") + chainsaw_docs("northwind", "msp-edr"))
    monkeypatch.setenv(ENV, "msp-edr")
    service = Sysmonsync()

    async def scenario():
        await world.setup({"contoso": "Contoso Ltd", "northwind": "Northwind Traders"})
        await _set(world, "contoso", "zeta-edr")
        async with world.db.session() as session:
            result = await runner.run_tick(session, now=NOW, transport=service.transport)
        async with world.db.session() as session:
            status = await stats_status.get_status(session, now=NOW)
        return result, status

    result, status = run(scenario())
    assert sorted(c.customer_code for c in result.customers) == ["contoso", "northwind"]
    bodies = [json.loads(r.content) for r in service.reports()]
    assert len(bodies) == 2
    for body in bodies:
        images = {p["fields"].get("Image") for p in body["patterns"] if p["event_id"] == 1}
        assert images == {"C:\\Program Files\\__INSTALLDIRNAME__\\chainsaw\\chainsaw.exe"}
        text = json.dumps(body)
        assert "zeta-edr" not in text and "msp-edr" not in text
    shown = {c.customer_code: (c.install_dir_name, c.install_dir, c.install_dir_source) for c in status.customers}
    assert shown == {
        "contoso": ("zeta-edr", "zeta-edr", InstallDirSource.CUSTOMER),
        "northwind": (None, "msp-edr", InstallDirSource.DEPLOYMENT),
    }


def test_the_status_shows_the_code_when_nothing_is_set(monkeypatch):
    async def scenario():
        world = await _world(monkeypatch, {"contoso": "Contoso Ltd"})
        async with world.db.session() as session:
            return await stats_status.get_status(session, now=NOW)

    (customer,) = run(scenario()).customers
    assert (customer.install_dir_name, customer.install_dir, customer.install_dir_source) == (None, "contoso", "customer_code")
