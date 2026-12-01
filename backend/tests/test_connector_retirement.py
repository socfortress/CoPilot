"""Retired connectors' rows are deleted at startup, and that can't stop CoPilot from starting (#1392).

`add_connectors_if_not_exist` only inserts, so a connector dropped from `get_connectors_list` keeps its
row until it is named in `delete_connectors_list`. Alert Creation Provisioning left the seed list in
February 2024 (#149) and stayed on older deployments' Connectors page; it is retired now.

The deletion runs through the real startup function (`db_setup.delete_connectors`) on an in-memory SQLite
with foreign keys enforced, the way MySQL enforces them. `connectorhistory.connector_id` is NOT NULL with
a plain foreign key, so the old ORM delete of a connector with history rows failed, and startup with it.

No network. Run with: cd backend && python -m pytest tests/test_connector_retirement.py
"""

import asyncio
import os
from datetime import datetime

import pytest
from sqlalchemy import event
from sqlalchemy import select
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

from app.connectors import cache as connector_cache  # noqa: E402
from app.connectors.models import ConnectorHistory  # noqa: E402
from app.connectors.models import Connectors  # noqa: E402
from app.connectors.services import get_connector_service  # noqa: E402
from app.db import db_populate  # noqa: E402
from app.db.db_populate import delete_connectors_list  # noqa: E402
from app.db.db_populate import get_connectors_list  # noqa: E402
from app.db.db_setup import delete_connectors  # noqa: E402

RETIRED = "Alert Creation Provisioning"


def _engine():
    engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine.sync_engine, "connect")
    def _foreign_keys(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


def _connector(name):
    return Connectors(
        connector_name=name,
        connector_type="3",
        connector_url="http://127.1.1.1",
        connector_last_updated=datetime(2024, 1, 10, 12, 0, 0),
        connector_configured=True,
        connector_verified=False,
    )


async def _seed(engine, history):
    """One row per name, each with ``history[name]`` history rows. Answers the ids by name."""
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda c: SQLModel.metadata.create_all(c, tables=[Connectors.__table__, ConnectorHistory.__table__]),
        )
    ids = {}
    async with AsyncSession(engine) as session:
        for name, count in history.items():
            row = _connector(name)
            session.add(row)
            await session.flush()
            ids[name] = row.id
            for n in range(count):
                session.add(
                    ConnectorHistory(
                        connector_id=row.id,
                        change_timestamp=datetime(2024, 1, 10, 12, n, 0),
                        change_description=f"change {n}",
                    ),
                )
        await session.commit()
    return ids


async def _left(engine):
    """The connector names left, and how many history rows each still has."""
    async with AsyncSession(engine) as session:
        names = (await session.execute(select(Connectors.id, Connectors.connector_name))).all()
        history = (await session.execute(select(ConnectorHistory.connector_id))).scalars().all()
    return {name: history.count(connector_id) for connector_id, name in names}


@pytest.fixture(autouse=True)
def _clean_cache():
    connector_cache.invalidate_all()
    yield
    connector_cache.invalidate_all()


def test_alert_creation_provisioning_is_retired():
    assert RETIRED in delete_connectors_list()


def test_no_connector_is_both_seeded_and_retired():
    """Startup would insert it and delete it again at every start."""
    seeded = {connector["connector_name"] for connector in get_connectors_list()}
    assert not seeded & set(delete_connectors_list())


def test_nothing_checks_the_retired_connector_any_more():
    assert get_connector_service(RETIRED) is None


def test_startup_deletes_retired_rows_with_their_history_and_keeps_the_rest():
    async def run():
        engine = _engine()
        await _seed(engine, {RETIRED: 2, "Cortex": 0, "Graylog": 1, "Talon": 0})
        await delete_connectors(engine)
        left = await _left(engine)
        await engine.dispose()
        return left

    assert asyncio.run(run()) == {"Graylog": 1, "Talon": 0}


def test_a_second_start_has_nothing_to_delete():
    async def run():
        engine = _engine()
        await _seed(engine, {RETIRED: 1, "Graylog": 0})
        await delete_connectors(engine)
        await delete_connectors(engine)
        left = await _left(engine)
        await engine.dispose()
        return left

    assert asyncio.run(run()) == {"Graylog": 0}


def test_a_failure_is_logged_and_never_stops_startup(monkeypatch):
    """Nothing is deleted when anything fails: the rows stay until the next start."""

    async def run():
        engine = _engine()
        await _seed(engine, {RETIRED: 1, "Graylog": 0})
        async with engine.begin() as conn:
            # Any failure will do; a history table that can't be written to is one.
            await conn.execute(
                text("CREATE TRIGGER no_history_deletes BEFORE DELETE ON connectorhistory BEGIN SELECT RAISE(ABORT, 'refused'); END"),
            )
        await delete_connectors(engine)
        left = await _left(engine)
        await engine.dispose()
        return left

    warnings = []
    monkeypatch.setattr(db_populate.logger, "warning", lambda message, *args, **kwargs: warnings.append(message))

    assert asyncio.run(run()) == {RETIRED: 1, "Graylog": 0}
    assert len(warnings) == 1 and "retired connectors" in warnings[0]


def test_the_connector_cache_forgets_what_was_deleted(monkeypatch):
    calls = []
    original = connector_cache.invalidate_all

    def spy():
        calls.append(True)
        original()

    monkeypatch.setattr(db_populate.connector_cache, "invalidate_all", spy)

    async def run(history):
        engine = _engine()
        await _seed(engine, history)
        await delete_connectors(engine)
        await engine.dispose()

    asyncio.run(run({"Graylog": 0}))
    assert calls == [], "nothing was deleted, so nothing cached changed"
    asyncio.run(run({RETIRED: 0, "Graylog": 0}))
    assert calls == [True]
