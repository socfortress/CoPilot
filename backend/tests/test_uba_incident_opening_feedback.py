"""One linked UBA opening can close while its merged incident and the other openings stay untriaged."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from soc_management_support import Db
from soc_management_support import add_alert

from app.connectors.uba.routes import uba as routes
from app.connectors.uba.schema.uba import UbaOpeningFalsePositiveRequest
from app.connectors.uba.schema.uba import UbaResponse
from app.connectors.uba.utils.universal import UbaRequestError
from app.incidents.middleware.tag_access import tag_access_handler
from app.incidents.models import Alert
from app.incidents.models import AlertContext
from app.incidents.models import Asset

ANALYST = SimpleNamespace(id=1, username="analyst", role_id=2)
BODY = UbaOpeningFalsePositiveRequest(opening_id="second", reason="EXPECTED_ACTIVITY", note="Scheduled inventory")


async def add_opening(db, incident, opening_id):
    context = AlertContext(source="uba", context={"uba_alert_id": opening_id})
    db.add(
        Asset(
            alert_linked=incident.id,
            customer_code=incident.customer_code,
            asset_name="host",
            index_name="wazuh-example",
            index_id=f"doc-{opening_id}",
            alert_context=context,
        ),
    )
    await db.commit()
    return context.id


def test_close_second_opening_does_not_publish_a_verdict_for_its_siblings(monkeypatch):
    async def scenario():
        db = await Db().create()
        audit = AsyncMock()
        monkeypatch.setattr(routes, "record_audit_event", audit)
        monkeypatch.setattr(tag_access_handler, "check_alert_tag_access", AsyncMock(return_value=True))
        try:
            async with db.session() as s:
                incident = await add_alert(s, source="uba")
                await add_opening(s, incident, "first")
                selected = await add_opening(s, incident, "second")
                openings = {key: dict(id=key, tenant_id="ACME", copilot_alert_id=incident.id, verdict=None) for key in ("first", "second")}

                endpoint = "/v1/tenants/ACME/alerts/second"

                async def upstream(method, path, **kwargs):
                    if method == "GET":
                        assert path == endpoint
                        return {"alert": openings["second"]}
                    assert (method, path, kwargs["actor"]) == ("POST", f"{endpoint}/feedback", "analyst")
                    assert kwargs["json"] == {
                        "verdict": "FALSE_POSITIVE",
                        "reason": BODY.reason.value,
                        "note": BODY.note,
                        "suppress": False,
                        "suppress_days": 30,
                    }
                    openings["second"]["verdict"] = kwargs["json"]["verdict"]
                    return {"verdict": "FALSE_POSITIVE", "suppressed_rules": [], "suppressed_until": None}

                transport = AsyncMock(side_effect=upstream)
                monkeypatch.setattr(routes.svc, "uba_request", transport)
                result = await routes.close_incident_opening("ACME", incident.id, selected, BODY, MagicMock(), ANALYST, s)
                assert result.model_extra["uba_alert_id"] == "second" and not result.model_extra["suppressed_rules"]
                assert openings["second"]["verdict"] == "FALSE_POSITIVE" and openings["first"]["verdict"] is None
                # Re-reading after success prevents a retry creating another feedback record.
                with pytest.raises(HTTPException) as duplicate:
                    await routes.close_incident_opening("ACME", incident.id, selected, BODY, MagicMock(), ANALYST, s)
                assert duplicate.value.status_code == 409
                assert [call.args[0] for call in transport.await_args_list] == ["GET", "POST", "GET"]
                audit.assert_awaited_once()
                assert audit.await_args.kwargs["entity_id"] == "second"
                assert audit.await_args.kwargs["new_value"]["suppress"] is False

            async with db.session() as s:
                parent = await s.get(Alert, incident.id)
                await add_opening(s, parent, "future")
                # The UBA verdict poller reads this field for every delivery on the incident.
                assert parent.verdict is None and parent.status == "OPEN"
        finally:
            await db.dispose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("tag", 403),
        ("tenant", 404),
        ("source", 404),
        ("foreign_context", 404),
        ("legacy", 404),
        ("parent_verdict", 409),
        ("relinked", 409),
        ("other_backlink", 409),
        ("other_tenant_detail", 409),
        ("other_opening", 409),
        ("prior_verdict", 409),
        ("upstream_down", 502),
        ("upstream_write_failed", 502),
    ],
)
def test_refused_closure_cannot_fall_back_to_an_incident_verdict(monkeypatch, case, expected):
    async def scenario():
        db = await Db().create()
        send = AsyncMock()
        if case == "upstream_write_failed":
            send.side_effect = UbaRequestError("unreachable", "UBA unavailable", 502)
        audit = AsyncMock()
        monkeypatch.setattr(routes.svc, "submit_feedback", send)
        monkeypatch.setattr(routes, "record_audit_event", audit)
        tag_access = AsyncMock(return_value=case != "tag")
        monkeypatch.setattr(tag_access_handler, "check_alert_tag_access", tag_access)
        try:
            async with db.session() as s:
                parent = await add_alert(
                    s,
                    source="wazuh" if case == "source" else "uba",
                    verdict="TRUE_POSITIVE" if case == "parent_verdict" else None,
                )
                owner = await add_alert(s, source="uba") if case == "foreign_context" else parent
                ctx = await add_opening(s, owner, None if case == "legacy" else "one")
                detail = dict(
                    id="other" if case == "other_opening" else "one",
                    tenant_id="OTHER" if case == "other_tenant_detail" else "ACME",
                    copilot_alert_id=parent.id + 1 if case == "other_backlink" else parent.id,
                    verdict="TRUE_POSITIVE" if case == "prior_verdict" else None,
                )
                read = AsyncMock(return_value=UbaResponse(alert=detail))
                if case == "upstream_down":
                    read.side_effect = UbaRequestError("unreachable", "UBA unavailable", 502)
                monkeypatch.setattr(routes.svc, "get_alert", read)
                body = BODY.model_copy(update={"opening_id": "old" if case == "relinked" else "one"})
                params = ("OTHER" if case == "tenant" else "ACME", parent.id, ctx, body, MagicMock(), ANALYST, s)
                if case in {"upstream_down", "upstream_write_failed"}:
                    result = await routes.close_incident_opening(*params)
                    assert result.status_code == expected
                else:
                    with pytest.raises(HTTPException) as caught:
                        await routes.close_incident_opening(*params)
                    assert caught.value.status_code == expected
                tag_access.assert_awaited_once()
                if case in {"tag", "tenant", "source", "foreign_context", "legacy", "parent_verdict", "relinked"}:
                    read.assert_not_awaited()
                if case == "upstream_write_failed":
                    send.assert_awaited_once()
                    assert parent.verdict is None
                else:
                    send.assert_not_awaited()
                audit.assert_not_awaited()
        finally:
            await db.dispose()

    asyncio.run(scenario())


@pytest.mark.parametrize("fields", [{}, {"reason": "NOT_A_REASON"}, {"reason": "OTHER", "suppress": True}])
def test_opening_closure_requires_a_valid_reason_and_cannot_enable_suppression(fields):
    with pytest.raises(ValidationError):
        UbaOpeningFalsePositiveRequest(opening_id="one", **fields)
