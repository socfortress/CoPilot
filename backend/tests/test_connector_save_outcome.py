"""Saving a connector says what the check after the save found (#1392).

Both write routes, the settings PUT and the file upload, have always checked the connection after
saving (`verify_connector_by_id`). They threw the result away: the PUT answered the connector as it was
before the check, the upload "File uploaded successfully", and the dialog said "successfully configured"
whether the new URL or key worked or not. Now each answers the state the check left and why.

No database, no network: the services are stubbed and the route functions called directly.
Run with: cd backend && python -m pytest tests/test_connector_save_outcome.py
"""

import asyncio
import io
import os
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

from app.connectors import routes  # noqa: E402
from app.connectors.schema import ConnectorListResponse  # noqa: E402
from app.connectors.schema import ConnectorResponse  # noqa: E402
from app.connectors.schema import UpdateConnector  # noqa: E402
from app.connectors.services import ConnectorServices  # noqa: E402


def _saved(verified=True):
    """The connector as `update_connector_by_id` answers it: read before the check runs."""
    return ConnectorResponse(
        id=3,
        connector_name="Graylog",
        connector_type="5.0.7",
        connector_url="http://graylog:9000",
        connector_last_updated=datetime(2026, 12, 1, 9, 0, 0),
        connector_configured=True,
        connector_verified=verified,
        connector_enabled=False,
        connector_accepts_host_only=False,
        connector_accepts_api_key=False,
        connector_accepts_username_password=True,
        connector_accepts_file=False,
        connector_accepts_extra_data=False,
    )


@pytest.fixture
def services(monkeypatch):
    calls = {"verify": 0, "audit": 0}
    state = {"saved": _saved(), "verification": {"connectionSuccessful": True, "message": "ok"}}

    async def update_connector_by_id(connector_id, connector, session):
        return state["saved"]

    async def verify_connector_by_id(connector_id, session):
        calls["verify"] += 1
        return state["verification"]

    async def save_file(file, connector_id, session):
        return True

    async def record_audit_event(**kwargs):
        calls["audit"] += 1

    monkeypatch.setattr(ConnectorServices, "update_connector_by_id", update_connector_by_id)
    monkeypatch.setattr(ConnectorServices, "verify_connector_by_id", verify_connector_by_id)
    monkeypatch.setattr(ConnectorServices, "save_file", save_file)
    monkeypatch.setattr(routes, "record_audit_event", record_audit_event)
    return SimpleNamespace(calls=calls, state=state)


def _put():
    body = UpdateConnector(connector_url="http://graylog:9000", connector_username="admin", connector_password="secret")
    user = SimpleNamespace(id=1, username="admin")
    answer = asyncio.run(routes.update_connector(3, body, request=None, current_user=user, session=None))
    # What FastAPI would send: the route's response model applied to the answer.
    return ConnectorListResponse.model_validate(answer)


# ── the outcome, worded ──────────────────────────────────────────────────────


def test_a_passing_check_reads_verified():
    assert ConnectorServices.save_outcome({"connectionSuccessful": True, "message": "Graylog connection successful"}) == (
        True,
        "Connector saved and verified.",
    )


def test_a_failing_check_says_why():
    verified, message = ConnectorServices.save_outcome({"connectionSuccessful": False, "message": "401 Unauthorized"})

    assert verified is False
    assert message == "Connector saved, but the check failed: 401 Unauthorized"


def test_a_failing_check_without_a_reason_still_says_it_failed():
    assert ConnectorServices.save_outcome({"connectionSuccessful": False, "message": ""}) == (
        False,
        "Connector saved, but the check failed.",
    )


def test_a_check_that_could_not_run_is_not_a_pass():
    """`verify_connector_by_id` answers None when the connector has no check, or the check raised."""
    assert ConnectorServices.save_outcome(None) == (False, "Connector saved, but CoPilot could not check it.")


# ── the PUT ──────────────────────────────────────────────────────────────────


def test_the_put_answers_what_the_check_left(services):
    services.state["saved"] = _saved(verified=True)
    services.state["verification"] = {"connectionSuccessful": False, "message": "Connection refused"}

    answer = _put()

    assert answer.connector.connector_verified is False, "the PUT answered the state from before the check"
    assert answer.message == "Connector saved, but the check failed: Connection refused"
    assert answer.success is True
    assert services.calls == {"verify": 1, "audit": 1}


def test_the_put_reads_verified_once_the_check_passes(services):
    services.state["saved"] = _saved(verified=False)

    answer = _put()

    assert answer.connector.connector_verified is True
    assert answer.message == "Connector saved and verified."


def test_a_failed_save_is_a_fixed_500_and_nothing_is_checked(services):
    """`update_connector_by_id` returns its exception rather than raising it."""
    services.state["saved"] = Exception("Failed to update connector: (pymysql.err.OperationalError) secret detail")

    with pytest.raises(HTTPException) as refused:
        _put()

    assert refused.value.status_code == 500
    assert refused.value.detail == "Failed to update the connector"
    assert services.calls == {"verify": 0, "audit": 0}


def test_an_unknown_connector_is_still_a_404(services):
    services.state["saved"] = None

    with pytest.raises(HTTPException) as refused:
        _put()

    assert refused.value.status_code == 404
    assert services.calls["verify"] == 0


# ── the file upload (Velociraptor's API config) ──────────────────────────────


def _upload():
    file = SimpleNamespace(filename="api.config.yaml", file=io.BytesIO(b"api: config"))
    return asyncio.run(routes.upload_yaml_file("5", file=file, session=None))


def test_the_upload_answers_what_the_check_found(services):
    services.state["verification"] = {"connectionSuccessful": False, "message": "certificate verify failed"}

    assert _upload() == {
        "success": True,
        "message": "Connector saved, but the check failed: certificate verify failed",
        "connector_verified": False,
    }


def test_the_upload_reads_verified_once_the_check_passes(services):
    assert _upload() == {"success": True, "message": "Connector saved and verified.", "connector_verified": True}
