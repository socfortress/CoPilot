"""Regression coverage for UBA openings on a shared incident."""

import asyncio
import json
import os
from unittest.mock import AsyncMock
from unittest.mock import Mock

import pytest
from soc_management_support import Db
from soc_management_support import add_alert
from sqlalchemy import event
from sqlalchemy import func
from sqlalchemy import inspect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import SQLModel

from app.db.universal_models import Agents
from app.db.universal_models import Customers
from app.incidents.models import Alert
from app.incidents.models import AlertContext
from app.incidents.models import Asset
from app.incidents.schema.incident_alert import CreateAlertRequest
from app.incidents.schema.incident_alert import CreatedAlertPayload
from app.incidents.schema.incident_alert import FieldNames
from app.incidents.schema.incident_alert import GenericAlertModel
from app.incidents.services import incident_alert
from app.incidents.services.db_operations import get_alert_by_id

FIRST = "11111111-1111-5111-8111-111111111111"
SECOND = "22222222-2222-5222-8222-222222222222"
TITLE = "UBA risk alert: test-host"


def document(index, doc_id, opening, timestamp, *, score=None, source="uba"):
    fields = dict(syslog_type=source, agent_labels_customer="ACME", host_name="test-host", title=TITLE, timestamp=timestamp)
    if opening:
        fields["uba_alert_id"] = opening
    if score is not None:
        fields["uba_opening_score"] = score
    return GenericAlertModel(index=index, id=doc_id, version=1, source=fields, syslog_type=source)


@pytest.fixture
def deliver(monkeypatch):
    """Use the production manual-create path, with the indexer and source configuration supplied locally."""
    read_document = AsyncMock()
    monkeypatch.setattr(incident_alert, "get_single_alert_details", read_document)
    monkeypatch.setattr(incident_alert, "add_alert_to_document", AsyncMock())
    monkeypatch.setattr(incident_alert, "validate_syslog_type_source", AsyncMock())
    monkeypatch.setattr(incident_alert, "is_customer_code_valid", AsyncMock())
    fields = FieldNames(
        field_names=["uba_opening_score"],
        asset_name="host_name",
        timefield_name="timestamp",
        alert_title_name="title",
        ioc_field_names=[],
    )
    monkeypatch.setattr(incident_alert, "get_all_field_names", AsyncMock(return_value=fields))

    async def deliver_one(db, doc):
        read_document.return_value = doc
        async with db.session() as session:
            return await incident_alert.create_alert(CreateAlertRequest(index_name=doc.index, alert_id=doc.id), session)

    return deliver_one


def test_merged_openings_are_selectable_once_each_after_retries(deliver):
    async def scenario():
        db = await Db().create()
        try:
            first = document("wazuh_acme_1", "doc-1", FIRST, "2026-11-30T15:50:11Z")
            score = json.dumps(
                dict(prior_risk=268.5818, added_points=0.0195, opening_risk=268.6013, trigger_rule_id="wazuh:111144", top_contributors=[]),
            )
            second = document("wazuh_acme_2", "doc-2", SECOND, "2026-12-01T16:16:53Z", score=score)
            async with db.session() as s:
                incident = await add_alert(s, name=TITLE, source="uba")
            # The first opening predates score snapshots. Delivery may retry the same document
            # or resolve the same UBA UUID in another index.
            for doc in (first, second, second, second.model_copy(update={"index": "wazuh-acme_3", "id": "copy"}), first):
                assert await deliver(db, doc) == incident.id

            async with db.session() as s:
                detail = await get_alert_by_id(incident.id, s)
                assert len(detail.assets) == 2
                assert len({a.alert_context_id for a in detail.assets}) == 2
                sources = {}
                for asset in detail.assets:
                    context = (await s.get(AlertContext, asset.alert_context_id)).context
                    sources[context["uba_alert_id"]] = (asset.index_name, asset.index_id, context.get("uba_opening_score"))
                assert sources == {FIRST: (first.index, first.id, None), SECOND: (second.index, second.id, second.source.uba_opening_score)}
                assert await s.scalar(select(func.count()).select_from(AlertContext)) == 2
                stored = await s.get(Alert, incident.id)
                assert stored.alert_creation_time.isoformat() == "2026-12-01T16:16:53"
        finally:
            await db.dispose()

    asyncio.run(scenario())


def test_retry_repairs_legacy_context_by_exact_index_and_document(deliver):
    async def scenario():
        db = await Db().create()
        try:
            old = document("wazuh-acme_1", "shared-id", None, "2026-11-30T15:50:11Z")
            async with db.session() as s:
                incident = await add_alert(s, name=TITLE, source="uba")
                context = AlertContext(source="uba", context={"legacy": True})
                s.add(
                    Asset(
                        alert_linked=incident.id,
                        asset_name="test-host",
                        customer_code="ACME",
                        index_name=old.index,
                        index_id=old.id,
                        alert_context=context,
                    ),
                )
                await s.commit()
                legacy_id = context.id
            assert await deliver(db, old) == incident.id
            assert await deliver(db, document(old.index, old.id, FIRST, old.source.timestamp)) == incident.id
            # Different original index, same index-local document ID, no UBA UUID available.
            other = old.model_copy(update={"index": "wazuh_acme_2"})
            assert await deliver(db, other) == incident.id
            assert await deliver(db, other) == incident.id
            async with db.session() as s:
                assert (await s.get(AlertContext, legacy_id)).context == {"legacy": True, "uba_alert_id": FIRST}
                assert await s.scalar(select(func.count()).select_from(Asset)) == 2
        finally:
            await db.dispose()

    asyncio.run(scenario())


def test_other_sources_keep_grouping_by_asset(deliver):
    async def scenario():
        db = await Db().create()
        try:
            async with db.session() as s:
                incident = await add_alert(s, name=TITLE, source="wazuh")
            for n in (1, 2):
                doc = document("wazuh-acme", f"doc-{n}", None, "2026-12-01T16:16:53Z", source="wazuh")
                assert await deliver(db, doc) == incident.id
            async with db.session() as s:
                assert await s.scalar(select(func.count()).select_from(Asset)) == 1
                assert await s.scalar(select(func.count()).select_from(AlertContext)) == 1
        finally:
            await db.dispose()

    asyncio.run(scenario())


def test_first_opening_and_its_retry_are_scoped_to_the_uba_incident(deliver, monkeypatch):
    monkeypatch.setattr(incident_alert.SlaLifecycleRecorder, "alert_opened", AsyncMock())
    monkeypatch.setattr(incident_alert, "handle_customer_notifications", AsyncMock())
    monkeypatch.setattr(incident_alert, "handle_talon_investigation", AsyncMock())
    monkeypatch.setattr(incident_alert, "emit", Mock())
    notify = Mock()
    monkeypatch.setattr(incident_alert, "notify_alert_created", notify)

    async def scenario():
        db = await Db().create()
        try:
            async with db.session() as s:
                other_tenant = await add_alert(s, name=TITLE, source="uba", customer="OTHER")
                other_source = await add_alert(s, name=TITLE, source="wazuh")
            first = document("wazuh-acme", "doc-1", FIRST, "2026-11-30T15:50:11Z")
            incident_id = await deliver(db, first)
            assert incident_id not in (other_tenant.id, other_source.id)
            assert await deliver(db, first) == incident_id
            notify.assert_called_once_with(incident_id)
            async with db.session() as s:
                asset = (await s.scalars(select(Asset))).one()
                assert (asset.alert_linked, asset.customer_code) == (incident_id, "ACME")
                assert (await s.get(AlertContext, asset.alert_context_id)).context["uba_alert_id"] == FIRST
        finally:
            await db.dispose()

    asyncio.run(scenario())


def test_failed_link_rolls_back_the_context_before_the_indexer_is_acknowledged(deliver):
    def fail_link(mapper, connection, target):
        raise RuntimeError("source link failed")

    async def scenario():
        db = await Db().create()
        try:
            async with db.session() as s:
                incident = await add_alert(s, name=TITLE, source="uba")
            first = document("wazuh_acme", "doc-1", FIRST, "2026-11-30T15:50:11Z")
            event.listen(Asset, "before_insert", fail_link)
            try:
                with pytest.raises(RuntimeError, match="source link failed"):
                    await deliver(db, first)
            finally:
                event.remove(Asset, "before_insert", fail_link)
            incident_alert.add_alert_to_document.assert_not_awaited()
            async with db.session() as s:
                assert await s.scalar(select(func.count()).select_from(AlertContext)) == 0
            assert await deliver(db, first) == incident.id
            incident_alert.add_alert_to_document.assert_awaited_once()
        finally:
            await db.dispose()

    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv("UBA_MERGE_TEST_MYSQL_URL"), reason="requires an empty disposable MySQL database")
def test_mysql_concurrent_retries_on_two_incidents(monkeypatch):
    """SQLite ignores FOR UPDATE. Set UBA_MERGE_TEST_MYSQL_URL to a mysql+aiomysql scratch database for this test."""
    monkeypatch.setattr(incident_alert, "retrieve_agent_details_from_db", AsyncMock(return_value=None))
    tables = [Customers.__table__, Agents.__table__, Alert.__table__, AlertContext.__table__, Asset.__table__]

    def create_tables(conn):
        assert not inspect(conn).get_table_names(), "the merge test requires an empty database"
        SQLModel.metadata.create_all(conn, tables=tables)

    async def scenario():
        engine = create_async_engine(os.environ["UBA_MERGE_TEST_MYSQL_URL"], isolation_level="REPEATABLE READ")
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with engine.begin() as conn:
                await conn.run_sync(create_tables)
            try:
                async with factory() as s:
                    parents = [await add_alert(s, name=name, source="uba") for name in ("host-a", "host-b")]
                barrier = asyncio.Barrier(8)

                async def deliver_copy(n):
                    incident = parents[n % 2]
                    async with factory() as s:
                        # Each delivery has already read the source configuration in its own transaction.
                        await s.execute(select(Asset.id).where(Asset.alert_linked == incident.id))
                        await barrier.wait()
                        payload = CreatedAlertPayload(
                            source="uba",
                            asset_payload=incident.alert_name,
                            alert_title_payload=incident.alert_name,
                            timefield_payload="2026-12-01T16:16:53Z",
                            alert_context_payload={"uba_alert_id": str(n % 4)},
                            index_name="wazuh_acme",
                            index_id=f"delivery-{n}",
                        )
                        await incident_alert.add_asset_to_copilot_alert(payload, incident.id, "ACME", s)

                async with asyncio.TaskGroup() as deliveries:
                    for n in range(8):
                        deliveries.create_task(deliver_copy(n))
                async with factory() as s:
                    rows = (await s.execute(select(Asset.alert_linked, AlertContext.context).join(AlertContext))).all()
                    assert sorted((aid, ctx["uba_alert_id"]) for aid, ctx in rows) == sorted((parents[n % 2].id, str(n)) for n in range(4))
            finally:
                async with engine.begin() as conn:
                    await conn.run_sync(lambda c: SQLModel.metadata.drop_all(c, tables=tables))
        finally:
            await engine.dispose()

    asyncio.run(scenario())
