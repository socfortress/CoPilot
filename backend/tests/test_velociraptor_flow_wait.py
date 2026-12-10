"""Waiting for a Velociraptor flow (found live 2026-12-07).

``watch_flow_completion`` used to await the next ``System.Flow.Completion`` event for the flow. A flow that finished
before that watch began (``Linux.Proc.Modules`` finishes in ~0.1 s) was missed: CoPilot waited the whole
``VELOCIRAPTOR_FLOW_TIMEOUT`` and reported "did not answer in time" although the results were there. With the client id
it now reads the flow's own state (once at once, then every ``FLOW_STATE_POLL_SECONDS``). No network: the gRPC call is
replaced by a recorder.
"""
import asyncio
import pathlib
import re

import pytest


def _service():
    from app.connectors.velociraptor.utils.universal import UniversalService

    svc = UniversalService.__new__(UniversalService)
    calls = []

    def execute_query(vql, org_id="root", timeout=None, env=None):
        calls.append({"vql": vql, "org_id": org_id, "timeout": timeout, "env": dict(env or {})})
        return {"success": True, "message": "ok", "results": [{"FlowId": (env or {}).get("FlowId"), "State": "FINISHED"}]}

    svc.execute_query = execute_query
    return svc, calls


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_with_a_client_id_the_flows_state_is_read_not_an_event_awaited():
    async def go():
        from app.connectors.velociraptor.utils import universal

        svc, calls = _service()
        result = svc.watch_flow_completion("F.DCB9K1RAP9L8U", "root", client_id="C.c4e8798fbab1d9c6")
        return universal, calls, result

    universal, calls, result = _run(go())
    assert result["success"] is True
    (call,) = calls
    assert call["vql"] == universal.VQL_FLOW_FINISHED
    assert call["env"] == {"ClientId": "C.c4e8798fbab1d9c6", "FlowId": "F.DCB9K1RAP9L8U"}
    assert call["timeout"] == universal.FLOW_TIMEOUT_SECONDS
    vql = universal.VQL_FLOW_FINISHED
    # an immediate read of the state first, then the periodic one, both on FINISHED or ERROR, one row
    assert vql.index("a={SELECT * FROM flows(client_id=ClientId, flow_id=FlowId)") < vql.index("clock(period=")
    assert vql.count("state =~ 'FINISHED|ERROR'") == 2 and vql.endswith("LIMIT 1")
    assert "watch_monitoring" not in vql
    # values travel as query variables, never in the query text
    assert "C.c4e8798fbab1d9c6" not in vql and "F.DCB9K1RAP9L8U" not in vql


def test_without_a_client_id_the_old_watch_is_kept():
    async def go():
        svc, calls = _service()
        svc.watch_flow_completion("F.DCB9K1RAP9L8U", "root", timeout=7)
        return calls

    (call,) = _run(go())
    assert "watch_monitoring(artifact='System.Flow.Completion')" in call["vql"]
    assert call["env"] == {"TargetFlowId": "F.DCB9K1RAP9L8U"} and call["timeout"] == 7


def test_a_malformed_client_id_is_refused_before_any_query():
    async def go():
        svc, calls = _service()
        with pytest.raises(Exception):
            svc.watch_flow_completion("F.DCB9K1RAP9L8U", "root", client_id="C.x'); DROP")
        return calls

    assert _run(go()) == []


def test_the_async_wrapper_passes_the_client_id_through():
    async def go():
        svc, calls = _service()
        await svc.watch_flow_completion_async("F.DCB9K1RAP9L8U", org_id="root", client_id="C.c4e8798fbab1d9c6")
        return calls

    (call,) = _run(go())
    assert call["env"]["ClientId"] == "C.c4e8798fbab1d9c6"


def test_every_caller_waits_with_its_client_id():
    # collect, the playbooks' start-then-finish collection, command and quarantine: each passes the client it started on.
    src = (pathlib.Path(__file__).resolve().parents[1] / "app/connectors/velociraptor/services/artifacts.py").read_text("utf-8")
    calls = re.findall(r"watch_flow_completion_async\((.*?)\)", src, re.S)
    assert len(calls) == 4, calls
    for call in calls:
        assert "client_id=" in call and "velociraptor_id" in call, call


# --- the opt-in ERROR check on quarantine (PB-13) ------------------------------------------------------------------


def _quarantine_with_state(monkeypatch, state, opt_in):
    from app.connectors.velociraptor.schema.artifacts import QuarantineBody
    from app.connectors.velociraptor.services import artifacts

    calls = []

    class FakeService:
        async def execute_query_async(self, query, org_id="root", env=None, timeout=None):
            calls.append("start")
            return {"success": True, "results": [{"Flow": {"flow_id": "F.ABC123"}}]}

        async def watch_flow_completion_async(self, flow_id, org_id="root", timeout=None, client_id=None):
            calls.append("wait")
            return {"success": True, "message": "ok", "results": [{"FlowId": flow_id, "State": state}]}

        async def read_collection_results_async(self, client_id, flow_id, org_id="root", artifact=None):
            calls.append("read")
            return {"success": True, "message": "Successfully executed query", "results": []}

    async def create(_name):
        return FakeService()

    monkeypatch.setattr(artifacts.UniversalService, "create", staticmethod(create))
    monkeypatch.setattr(artifacts, "extract_flow_id", lambda flow: "F.ABC123")
    body = QuarantineBody(
        hostname="ws-01",
        action="quarantine",
        artifact_name="Windows.Remediation.Quarantine",
        velociraptor_id="C.c4e8798fbab1d9c6",
        velociraptor_org="root",
    )

    async def go():
        token = artifacts.FAIL_ON_FLOW_ERROR.set(True) if opt_in else None
        try:
            return await artifacts.quarantine_host(body)
        finally:
            if token is not None:
                artifacts.FAIL_ON_FLOW_ERROR.reset(token)

    return go, calls


def test_flow_ended_in_error_reads_the_state_row():
    from app.connectors.velociraptor.services.artifacts import flow_ended_in_error

    assert flow_ended_in_error({"results": [{"FlowId": "F.A", "State": "ERROR"}]}) is True
    assert flow_ended_in_error({"results": [{"FlowId": "F.A", "State": "error"}]}) is True
    assert flow_ended_in_error({"results": [{"FlowId": "F.A", "State": "FINISHED"}]}) is False
    # the old event watch's rows, an empty answer and junk never read as an error
    assert flow_ended_in_error({"results": [{"FlowId": "F.A", "Timestamp": 1}]}) is False
    assert flow_ended_in_error({"results": []}) is False
    assert flow_ended_in_error(None) is False
    assert flow_ended_in_error({"results": ["ERROR"]}) is False


def test_quarantine_switch_is_off_by_default_so_every_existing_caller_answers_as_before(monkeypatch):
    from app.connectors.velociraptor.services import artifacts

    assert artifacts.FAIL_ON_FLOW_ERROR.get() is False
    go, calls = _quarantine_with_state(monkeypatch, "ERROR", opt_in=False)
    resp = _run(go())
    assert resp.success is True and calls == ["start", "wait", "read"]


def test_quarantine_opted_in_fails_a_flow_that_ended_in_error(monkeypatch):
    from fastapi import HTTPException

    go, calls = _quarantine_with_state(monkeypatch, "ERROR", opt_in=True)
    with pytest.raises(HTTPException) as err:
        _run(go())
    assert "ended in ERROR" in str(err.value.detail)
    assert calls == ["start", "wait"]  # its results are never read as a success


def test_quarantine_opted_in_still_succeeds_on_a_finished_flow(monkeypatch):
    go, calls = _quarantine_with_state(monkeypatch, "FINISHED", opt_in=True)
    resp = _run(go())
    assert resp.success is True and calls == ["start", "wait", "read"]


def test_the_switch_is_off_again_in_the_same_task_after_an_opted_in_playbook_call(monkeypatch):
    # Checked inside the coroutine that set it: asyncio.run copies the context, so a check after it would always pass.
    import types

    from app.connectors.velociraptor.routes import artifacts as velo_routes
    from app.connectors.velociraptor.services import artifacts
    from app.playbooks.domain import nodes as N

    seen = []

    async def _host(ctx, hostname):
        return types.SimpleNamespace(hostname=hostname, velociraptor_org="root", customer_code="acme", os="Windows 11")

    async def _route(body, request, user, session):
        seen.append(artifacts.FAIL_ON_FLOW_ERROR.get())
        return types.SimpleNamespace(model_dump=lambda: {"success": True, "results": []})

    monkeypatch.delenv("PLAYBOOKS_SIMULATE_ENDPOINTS", raising=False)
    monkeypatch.setattr(N, "require_host", _host)
    monkeypatch.setattr(velo_routes, "quarantine", _route)

    async def go():
        ctx = N.NodeContext(user=types.SimpleNamespace(id=1, username="admin", role_id=1), session=None, customer_code="acme")
        before = artifacts.FAIL_ON_FLOW_ERROR.get()
        await N._run_velociraptor_quarantine(ctx, {"hostname": "WIN-01", "action": "quarantine"})
        return before, artifacts.FAIL_ON_FLOW_ERROR.get()

    assert _run(go()) == (False, False) and seen == [True]


# --- which clients get the state wait (review 2026-12-09) ----------------------------------------------------------


def test_the_state_wait_is_used_only_where_flows_matches_the_held_id():
    from app.connectors.velociraptor.utils.universal import reads_flow_state

    assert reads_flow_state("C.c4e8798fbab1d9c6", "root") and reads_flow_state("C.c4e8798fbab1d9c6", None)
    assert reads_flow_state("C.c4e8798fbab1d9c6-O1234ABCD", "O1234ABCD")  # the suffixed form Velociraptor matches
    # an unsuffixed id outside the root org: flows() would not match it, so the event wait is kept
    assert not reads_flow_state("C.c4e8798fbab1d9c6", "O1234ABCD")
    assert not reads_flow_state(None, "root") and not reads_flow_state("", "root")


def test_an_unsuffixed_client_in_another_org_keeps_the_event_wait():
    async def go():
        from app.connectors.velociraptor.utils import universal

        svc, calls = _service()
        svc.watch_flow_completion("F.DCB9K1RAP9L8U", "O1234ABCD", client_id="C.c4e8798fbab1d9c6")
        svc.watch_flow_completion("F.DCB9K1RAP9L8U", "O1234ABCD", client_id="C.c4e8798fbab1d9c6-O1234ABCD")
        return universal, calls

    universal, calls = _run(go())
    assert "watch_monitoring(" in calls[0]["vql"] and calls[0]["env"] == {"TargetFlowId": "F.DCB9K1RAP9L8U"}
    assert calls[1]["vql"] == universal.VQL_FLOW_FINISHED and calls[1]["env"]["ClientId"] == "C.c4e8798fbab1d9c6-O1234ABCD"
