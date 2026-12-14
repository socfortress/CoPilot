"""
The Wazuh ruleset adapter's reads that depend on how the manager answers (#1447, PR D), against canned API answers
(no network): analysisd's load messages after a restart, and the slow reads that must outlast the API's own timeout.

Both shapes were seen on wazuh/wazuh-manager:4.14.7 (tests/e2e/wazuh_rule_packs_e2e.py): analysisd logs its load
messages two seconds before the start time its stats give, and a listing of every rule with its details answered 500
after the API's 10 s request timeout until it was asked to wait.
"""

import asyncio
from typing import List
from typing import Optional

import pytest

from app.connectors.wazuh_manager.services import ruleset_api
from app.connectors.wazuh_manager.services.ruleset_api import MAX_LOG_ENTRIES
from app.connectors.wazuh_manager.services.ruleset_api import WazuhRulesetApi

STOP = "(1225): SIGNAL [(15)-(Terminated)] Received. Exit Cleaning..."
PARTIAL = "(7617): Signature ID '999998' was not found and will be ignored in the 'if_sid' option of rule '100101'."
DUPLICATED = "(7612): Rule ID '100300' is duplicated. Only the first occurrence will be considered."


def entry(timestamp: str, level: str, description: str) -> dict:
    return {"timestamp": timestamp, "tag": "wazuh-analysisd", "level": level, "description": f" {description}"}


def answer(items: List[dict], total: Optional[int] = None) -> dict:
    return {
        "success": True,
        "data": {"data": {"affected_items": items, "total_affected_items": len(items) if total is None else total}, "error": 0},
    }


# analysisd's log around a restart, newest first as the API sorts it (within one second, in the file's order)
RESTART = [
    entry("2026-12-14T20:22:18Z", "info", "(7200): Logtest started"),
    entry("2026-12-14T20:22:17Z", "info", "Total rules enabled: '8453'"),
    entry("2026-12-14T20:22:17Z", "info", "Started (pid: 2788)."),
    entry("2026-12-14T20:22:16Z", "warning", PARTIAL),  # the new process loading the ruleset
    entry("2026-12-14T20:21:51Z", "info", STOP),
    entry("2026-12-14T20:21:48Z", "warning", PARTIAL),  # the validation's `wazuh-analysisd -t`
    entry("2026-12-14T20:21:27Z", "warning", DUPLICATED),  # a logtest session the old process ran
    entry("2026-12-14T20:16:05Z", "info", "Started (pid: 1201)."),
]


class Logs(list):
    """The requests made, and the pages the manager answers by offset."""

    def __init__(self):
        super().__init__()
        self.pages = {}


@pytest.fixture
def requests_made(monkeypatch):
    made = Logs()

    async def get(endpoint, params=None, connector_name="Wazuh-Manager"):
        made.append((endpoint, dict(params or {})))
        return made.pages.get((params or {}).get("offset", 0), answer([]))

    monkeypatch.setattr(ruleset_api, "send_get_request", get)
    return made


def test_the_load_messages_after_a_restart_are_read_from_the_old_process_stop(requests_made):
    requests_made.pages[0] = answer(RESTART)
    lines = asyncio.run(WazuhRulesetApi().analysisd_warnings_since("manager", "2026-12-14T20:22:18+00:00", clustered=False))
    # Not the start time's (20:22:18): the load message came two seconds before it. Nor the old process's lines.
    assert lines == [f"WARNING: {PARTIAL}"]
    assert requests_made == [
        (
            "/manager/logs",
            {"tag": "wazuh-analysisd", "limit": MAX_LOG_ENTRIES, "offset": 0, "sort": "-timestamp", "wait_for_complete": "true"},
        ),
    ]


def test_a_cluster_node_s_log_is_its_own(requests_made):
    requests_made.pages[0] = answer(RESTART)
    assert asyncio.run(WazuhRulesetApi().analysisd_warnings_since("worker 1", "2026-12-14T20:22:18Z", clustered=True)) == [
        f"WARNING: {PARTIAL}",
    ]
    assert requests_made[0][0] == "/cluster/worker%201/logs"


def test_a_stop_is_looked_for_on_older_pages(requests_made):
    newest = [entry("2026-12-14T20:30:00Z", "info", "(7200): Logtest started")] * MAX_LOG_ENTRIES
    requests_made.pages[0] = answer(newest, total=MAX_LOG_ENTRIES + len(RESTART))
    requests_made.pages[MAX_LOG_ENTRIES] = answer(RESTART)
    lines = asyncio.run(WazuhRulesetApi().analysisd_warnings_since("manager", "2026-12-14T20:22:18Z", clustered=False))
    assert lines == [f"WARNING: {PARTIAL}"]
    assert [params["offset"] for _, params in requests_made] == [0, MAX_LOG_ENTRIES]


def test_a_log_without_the_stop_is_no_answer(requests_made):
    requests_made.pages[0] = answer([e for e in RESTART if STOP not in e["description"]])
    assert asyncio.run(WazuhRulesetApi().analysisd_warnings_since("manager", "2026-12-14T20:22:18Z", clustered=False)) is None


def test_a_later_stop_is_another_restart_s(requests_made):
    later = [entry("2026-12-14T20:40:00Z", "info", STOP), entry("2026-12-14T20:39:00Z", "warning", DUPLICATED)]
    requests_made.pages[0] = answer(later + RESTART)
    lines = asyncio.run(WazuhRulesetApi().analysisd_warnings_since("manager", "2026-12-14T20:22:18Z", clustered=False))
    assert lines == [f"WARNING: {DUPLICATED}", f"WARNING: {PARTIAL}"]


def test_an_unreadable_log_or_start_is_no_answer(requests_made, monkeypatch):
    assert asyncio.run(WazuhRulesetApi().analysisd_warnings_since("manager", "not a time", clustered=False)) is None

    async def failing(endpoint, params=None, connector_name="Wazuh-Manager"):
        return {"success": False, "message": "HTTP 500"}

    monkeypatch.setattr(ruleset_api, "send_get_request", failing)
    assert asyncio.run(WazuhRulesetApi().analysisd_warnings_since("manager", "2026-12-14T20:22:18Z", clustered=False)) is None


class _Session:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def test_every_call_but_the_restart_asks_the_manager_to_wait(monkeypatch):
    """
    The API answers 500 to a request that outlasts its own 10 s request_timeout: seen on GET /rules with details (13 s)
    and on GET /rules/files just after a restart (13 s). Every call the adapter makes says wait_for_complete, which every
    endpoint it uses declares; the restart's endpoints don't, and the API refuses a parameter its spec doesn't name.
    """
    sent = []
    listing = {"/rules/files": [{"filename": "100100-x.xml", "relative_dirname": "etc/rules"}], "/cluster/nodes": [{"name": "master"}]}
    listing["/lists/files"] = [{"filename": "audit-keys", "relative_dirname": "etc/lists"}]
    listing["/manager/configuration"] = [{"ruleset": {"rule_dir": ["ruleset/rules", "etc/rules"]}}]
    listing["/cluster/master/daemons/stats"] = [{"uptime": "2026-12-14T20:22:18+00:00"}]
    listing["/cluster/ruleset/synchronization"] = [{"name": "master", "synced": True}]
    listing["/rules"] = [{"id": 5700, "filename": "0095-sshd_rules.xml"}]
    listing["/cluster/master/logs"] = RESTART

    async def get(endpoint, params=None, connector_name="Wazuh-Manager"):
        sent.append(("GET", endpoint, dict(params or {})))
        if endpoint == "/cluster/configuration/validation":
            return {"success": True, "data": {"data": {"affected_items": [{"name": "master", "status": "OK"}], "total_failed_items": 0}}}
        return answer(listing.get(endpoint, []))

    async def put(endpoint, data=None, params=None, connector_name="Wazuh-Manager", **kwargs):
        sent.append(("PUT", endpoint, dict(params or {})))
        if endpoint == "/logtest":
            return {"success": True, "data": {"data": {"messages": ["WARNING: (7617): ..."], "token": "abc123"}, "error": 0}}
        return {"success": True, "data": {"error": 0}}

    async def delete(endpoint, params=None, connector_name="Wazuh-Manager"):
        sent.append(("DELETE", endpoint, dict(params or {})))
        return {"success": True, "data": {"error": 0}}

    async def cluster_status(connector_name="Wazuh-Manager"):
        return {"success": True, "data": {"data": {"enabled": "yes", "running": "yes"}}}

    class Response:
        status_code = 200
        headers = {"Content-Type": "application/xml"}
        content = b"<group/>"

    async def blocking(function, url, **kwargs):
        sent.append(("GET", url.removeprefix("https://manager:55000"), dict(kwargs["params"])))
        return Response()

    async def connector(name, session):
        return {"connector_url": "https://manager:55000"}

    async def headers(connector_name="Wazuh-Manager"):
        return {"Authorization": "Bearer t"}

    monkeypatch.setattr(ruleset_api, "send_get_request", get)
    monkeypatch.setattr(ruleset_api, "send_put_request", put)
    monkeypatch.setattr(ruleset_api, "send_delete_request", delete)
    monkeypatch.setattr(ruleset_api, "get_cluster_status", cluster_status)
    monkeypatch.setattr(ruleset_api, "run_blocking", blocking)
    monkeypatch.setattr(ruleset_api, "get_connector_info_from_db", connector)
    monkeypatch.setattr(ruleset_api, "create_wazuh_manager_client", headers)
    monkeypatch.setattr(ruleset_api, "AsyncSessionLocal", _Session)
    api = WazuhRulesetApi()

    async def every_call():
        assert await api.list_files("etc/rules") == ["100100-x.xml"]
        assert (await api.read("etc/rules", "100100-x.xml")).state == "ok"
        assert await api.write("etc/rules", "100100-x.xml", b"<group/>") is None
        assert await api.delete("etc/rules", "100100-x.xml") is None
        assert await api.nodes() == ["master"]
        assert await api.analysisd_starts() == {"master": "2026-12-14T20:22:18+00:00"}
        assert await api.ruleset_synced() is True
        assert await api.validate() == (True, "")
        assert (await api.logtest_load_messages())[0] == ["WARNING: (7617): ..."]
        assert await api.analysisd_warnings_since("master", "2026-12-14T20:22:18Z", clustered=True) == [f"WARNING: {PARTIAL}"]
        assert len(await api.rules()) == 1
        assert (await api.ruleset_config())["rule_dir"] == ["ruleset/rules", "etc/rules"]
        assert await api.cdb_lists() == ["etc/lists/audit-keys"]

    asyncio.run(every_call())
    assert {endpoint for _, endpoint, _ in sent} >= {
        "/rules/files",
        "/rules/files/100100-x.xml",
        "/cluster/nodes",
        "/cluster/master/daemons/stats",
        "/cluster/ruleset/synchronization",
        "/cluster/configuration/validation",
        "/logtest",
        "/logtest/sessions/abc123",
        "/cluster/master/logs",
        "/rules",
        "/manager/configuration",
        "/lists/files",
    }
    assert [(method, endpoint) for method, endpoint, params in sent if params.get("wait_for_complete") != "true"] == []
    raw = [params for _, endpoint, params in sent if endpoint == "/rules/files/100100-x.xml" and "raw" in params]
    assert raw == [{"raw": "true", "wait_for_complete": "true", "relative_dirname": "etc/rules"}]
