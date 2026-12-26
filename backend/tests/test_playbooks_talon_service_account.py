"""The Talon service account reads playbooks, never runs, decides or changes them.

CLAUDE.md asks every route that starts endpoint work to refuse the Talon service account
(``refuse_talon_service_account_dependency``): talon-analyst acts only through its own proposals and the
per-customer automation policy. A playbook run starts endpoint work, a decision runs a change, and a saved
playbook is what an analyst runs next, so every playbook route that changes something refuses it, while the
reads stay open. A new route that changes something fails here until it is classified.
"""

import types
from unittest.mock import AsyncMock

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.utils import AuthHandler
from app.connectors.talon.services import talon_service_account
from app.connectors.talon.services.talon_service_account import (
    refuse_talon_service_account_dependency,
)
from app.db.db_session import get_db
from app.playbooks.routes import playbooks as pr
from app.playbooks.routes.playbooks import playbooks_router

REFUSED = {
    ("POST", "/run"),
    ("POST", "/runs/{run_uuid}/post-summary"),
    ("POST", "/runs/{run_uuid}/nodes/{node_id:path}/approve"),
    ("POST", "/runs/{run_uuid}/nodes/{node_id:path}/deny"),
    ("POST", "/runs/{run_uuid}/nodes/{node_id:path}/respond"),
    ("POST", "/runs/{run_uuid}/nodes/{node_id:path}/withdraw"),
    ("POST", "/runs/{run_uuid}/cancel"),
    ("POST", "/runs/{run_uuid}/resume"),
    ("POST", "/runs/{run_uuid}/nodes/{node_id:path}/settle"),
    ("POST", "/runs/{run_uuid}/nodes/{node_id:path}/shuffle_outcome"),
    ("POST", "/library"),
    ("PUT", "/library/{item_id}"),
    ("DELETE", "/library/{item_id}"),
    ("POST", "/shuffle/library/{library_id}/activate"),
    ("POST", "/shuffle/library/{library_id}/deactivate"),
    # #1473: the template repos (a customer's repo pointer and its token, a test with that token, a refresh), and the
    # export, which stores nothing but reads every customer code and agent host name to clean the file: Talon needs none
    ("POST", "/export"),
    ("POST", "/template-sources/refresh"),
    ("POST", "/template-repos/test"),
    ("PUT", "/template-repos/{customer_code}"),
    ("DELETE", "/template-repos/{customer_code}"),
}

# POSTs that change nothing in CoPilot or on an endpoint: /validate creates no run and no audit row, and the
# credential re-check only re-reads Shuffle's credential list into the cached catalogue.
READS = {
    ("POST", "/validate"),
    ("POST", "/shuffle/credentials/recheck"),
}


def _routes():
    for route in playbooks_router.routes:
        for method in sorted(route.methods - {"HEAD"}):
            yield method, route.path, [dependency.dependency for dependency in route.dependencies]


def test_every_playbook_route_that_changes_something_refuses_the_service_account():
    refused = {(method, path) for method, path, dependencies in _routes() if refuse_talon_service_account_dependency in dependencies}
    assert refused == REFUSED


def test_every_route_that_isnt_a_get_is_classified():
    writes = {(method, path) for method, path, _ in _routes() if method != "GET"}
    assert READS <= writes
    assert writes - READS == REFUSED


def test_the_refusal_runs_after_the_scope_check():
    for method, path, dependencies in _routes():
        if (method, path) in REFUSED:
            assert dependencies.index(refuse_talon_service_account_dependency) > 0, (method, path)


@pytest.mark.parametrize("username, refused", [("talon-analyst", True), ("Talon-Analyst", True), ("ana", False)])
def test_over_http_the_service_account_is_refused_and_an_analyst_is_not(monkeypatch, username, refused):
    # The real refusal: the user comes from a real token, and no settings row means the default name.
    user = types.SimpleNamespace(id=7, role_id=2, username=username, disabled_at=None, must_change_password=False)
    monkeypatch.setattr(AuthHandler, "_resolve_user", AsyncMock(return_value=user))
    monkeypatch.setattr(talon_service_account, "settings_row", AsyncMock(return_value=None))

    async def _db():
        yield types.SimpleNamespace()

    api = FastAPI()
    api.include_router(pr.playbooks_router)
    api.dependency_overrides[pr._scope] = lambda: None
    api.dependency_overrides[get_db] = _db
    token = jwt.encode({"sub": username, "scopes": ["analyst"]}, AuthHandler().secret, algorithm="HS256")
    response = TestClient(api).post("/run", headers={"Authorization": f"Bearer {token}"})
    if refused:
        assert response.status_code == 403
        assert response.json()["detail"] == talon_service_account.REFUSED
    else:
        assert response.status_code == 422  # past the refusal: only the missing body stops it
