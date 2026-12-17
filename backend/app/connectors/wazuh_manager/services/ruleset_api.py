"""
The Wazuh manager's ruleset as CoPilot reads and changes it, behind one adapter (``WazuhRulesetApi``) so the ruleset
transaction and its callers can run against a fake manager in tests.

- Rule and decoder files of the manager's own directories (``etc/rules``, ``etc/decoders``), read exactly
  (``raw=true``, never through ``send_get_request``, which decodes the body as text) and written as
  ``application/octet-stream`` with ``relative_dirname`` (Wazuh 4.6 and later; JSON is a 415). A file the manager lists
  but can't serve reads as an error, never as absent.
- The checks around a change: the cluster's ruleset sync, the configuration validation (every daemon's ``-t``), a
  logtest session's load messages (a new session loads the ruleset from disk, so it reads files nobody restarted on),
  analysisd's start time per node, and the manager's log.
- The restart (the whole cluster when there is one).

Wazuh's answers are summarised into plain values here: callers never see an envelope.
"""

import asyncio
import json
import re
from dataclasses import dataclass
from datetime import datetime
from datetime import timezone
from typing import Dict
from typing import List
from typing import Optional
from typing import Set
from typing import Tuple
from urllib.parse import quote

import requests
from loguru import logger

from app.blocking import run_blocking
from app.connectors.utils import get_connector_info_from_db
from app.connectors.wazuh_manager.utils.universal import WAZUH_REQUEST_TIMEOUT
from app.connectors.wazuh_manager.utils.universal import create_wazuh_manager_client
from app.connectors.wazuh_manager.utils.universal import get_cluster_status
from app.connectors.wazuh_manager.utils.universal import invalidate_wazuh_token_cache
from app.connectors.wazuh_manager.utils.universal import restart_wazuh_manager_service
from app.connectors.wazuh_manager.utils.universal import send_delete_request
from app.connectors.wazuh_manager.utils.universal import send_get_request
from app.connectors.wazuh_manager.utils.universal import send_put_request
from app.db.db_session import AsyncSessionLocal

CONNECTOR = "Wazuh-Manager"
STANDALONE = "manager"  # the one node's name when there is no cluster
RULES_DIR = "etc/rules"
DECODERS_DIR = "etc/decoders"
FILE_ENDPOINTS = {RULES_DIR: "/rules/files", DECODERS_DIR: "/decoders/files"}
# What CoPilot ever writes or deletes: a plain file name in one of the two directories above
FILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.xml$")
MISSING_CODES = frozenset({1006, 1415, 1503})  # no such path, rules file, decoders file
PAGE = 500
MAX_LISTED = 5000  # files per directory
RULES_PAGE = 100000
# The fields of GET /rules a preview reads: where each rule is, whether it loads, and what it hangs on
RULE_FIELDS = (
    "id,filename,relative_dirname,status,level,groups,description,"
    "details.if_sid,details.if_group,details.if_matched_sid,details.if_matched_group"
)
LOGTEST_EVENT = {"event": "CoPilot ruleset check", "log_format": "syslog", "location": "copilot-ruleset-check"}
MAX_LOG_ENTRIES = 500
LOG_PAGES = 4  # analysisd's newest 2,000 lines: a restart's are among them unless the manager logs a flood
STOPPED = "(1225): SIGNAL"  # analysisd's last line when a restart stops it (SIGNAL_RECV, error_messages.h)
REPORTED_LEVELS = ("warning", "error", "critical")
# The API answers 500 ("Timeout executing API request") to a request that outlasts its own request_timeout (10 s by
# default). Every call here but the restart and the version asks it to wait instead (every endpoint used declares the
# parameter; the restart's doesn't, and the API refuses a parameter its spec doesn't name): listing every rule with its
# details or the rule files, or a logtest session loading the whole ruleset, can take longer on a large ruleset or a
# busy manager (13 s on 4.14.7's 4,513 stock rules under emulation, just after a restart). The connector's own timeout
# (WAZUH_REQUEST_TIMEOUT, 60 s) still bounds the wait.
WAIT = {"wait_for_complete": "true"}


class RulesetApiError(Exception):
    """The manager couldn't be read where an answer is required."""


@dataclass(frozen=True)
class RawRead:
    state: str  # "ok", "missing" or "error"
    content: Optional[bytes] = None
    detail: str = ""


def checked_file(directory: str, name: str) -> str:
    """The API path of a file CoPilot may write or delete; ValueError for anything else."""
    if directory not in FILE_ENDPOINTS or not FILE_NAME.fullmatch(name or ""):
        raise ValueError(f"{directory}/{name} isn't a rule or decoder file CoPilot writes")
    return f"{FILE_ENDPOINTS[directory]}/{name}"


def _envelope_codes(body: bytes) -> Set[int]:
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return set()
    if not isinstance(data, dict):
        return set()
    codes = {data["code"]} if isinstance(data.get("code"), int) else set()
    failed = (data.get("data") or {}).get("failed_items") if isinstance(data.get("data"), dict) else None
    for item in failed or []:
        code = ((item or {}).get("error") or {}).get("code") if isinstance(item, dict) else None
        if isinstance(code, int):
            codes.add(code)
    return codes


def wazuh_ok(response: Optional[dict]) -> bool:
    """A helper's answer that is a success, envelope included (Wazuh answers some failures with HTTP 200)."""
    if not response or not response.get("success"):
        return False
    data = response.get("data") or {}
    return not (isinstance(data, dict) and data.get("error") not in (None, 0))


def wazuh_message(response: Optional[dict]) -> str:
    if not response:
        return "no response"
    data = response.get("data") or {}
    if isinstance(data, dict):
        failed = (data.get("data") or {}).get("failed_items") if isinstance(data.get("data"), dict) else None
        for item in failed or []:
            error = (item or {}).get("error") if isinstance(item, dict) else None
            if isinstance(error, dict) and error.get("message"):
                return str(error["message"])[:500]
        if data.get("message"):
            return str(data["message"])[:500]
    return str(response.get("message", "unknown error"))[:500]


def _items(response: Optional[dict]) -> List[dict]:
    data = ((response or {}).get("data") or {}).get("data") or {}
    items = data.get("affected_items") if isinstance(data, dict) else None
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def _total(response: Optional[dict]) -> Optional[int]:
    data = ((response or {}).get("data") or {}).get("data") or {}
    total = data.get("total_affected_items") if isinstance(data, dict) else None
    return total if isinstance(total, int) else None


async def read_raw(endpoint: str, params: Optional[dict] = None, connector_name: str = CONNECTOR) -> RawRead:
    """Exact bytes from the Wazuh API (``raw=true``); a JSON envelope naming a missing file is "missing"."""
    async with AsyncSessionLocal() as session:
        attributes = await get_connector_info_from_db(connector_name, session)
    if not attributes or not attributes.get("connector_url"):
        return RawRead("error", detail="no Wazuh-Manager connector")
    query = {"raw": "true", **WAIT}
    query.update(params or {})
    for attempt in (1, 2):
        headers = await create_wazuh_manager_client(connector_name)
        if not headers:
            return RawRead("error", detail="cannot authenticate to the Wazuh API")
        try:
            response = await run_blocking(
                requests.get,
                f"{attributes['connector_url']}{endpoint}",
                headers=dict(headers),
                params=query,
                verify=False,
                timeout=WAZUH_REQUEST_TIMEOUT,
            )
        except Exception as e:  # noqa: BLE001 - a read failure, never an absence
            return RawRead("error", detail=f"request failed ({type(e).__name__})")
        if response.status_code == 401 and attempt == 1:
            await invalidate_wazuh_token_cache(connector_name)
            continue
        if response.status_code == 200 and not response.headers.get("Content-Type", "").startswith("application/json"):
            return RawRead("ok", content=response.content)
        codes = _envelope_codes(response.content)
        if codes & MISSING_CODES:
            return RawRead("missing")
        return RawRead("error", detail=f"HTTP {response.status_code}, Wazuh error codes {sorted(codes) or 'none'}")
    return RawRead("error", detail="authentication failed twice")


async def validate_configuration(cluster: Optional[bool] = None) -> Tuple[Optional[bool], str]:
    """
    Whether the manager accepts its configuration and ruleset (every daemon's ``-t``): ``(True, "")``, ``(False, why)``
    when it says they are invalid, ``(None, why)`` when the check itself couldn't run. CLUSTER: True asks every node
    (``/cluster/configuration/validation``), False only the node the API runs on, None asks the manager which applies.

    Rule load warnings (a duplicated ID, a missing parent) pass this check: a logtest session reports them.
    """
    if cluster is None:
        cluster = await cluster_enabled()
    endpoint = "/cluster/configuration/validation" if cluster else "/manager/configuration/validation"
    # `-t` of every daemon can outlast the API's own 10 s request timeout on a large ruleset
    response = await send_get_request(endpoint=endpoint, params=WAIT, connector_name=CONNECTOR)
    if not response or not response.get("success"):
        return None, f"the validation request failed ({(response or {}).get('message', 'no response')})"
    data = (response.get("data") or {}).get("data") or {}
    if data.get("total_failed_items", 0) or data.get("failed_items"):
        return False, f"invalid: {data.get('failed_items')}"
    statuses = {item.get("status") for item in data.get("affected_items", []) if isinstance(item, dict)}
    if not statuses:
        return None, "the manager answered the validation with no node"
    if statuses != {"OK"}:
        return False, f"invalid: {data.get('affected_items')}"
    return True, ""


async def cluster_enabled() -> Optional[bool]:
    response = await get_cluster_status(CONNECTOR)
    enabled = ((response.get("data") or {}).get("data") or {}).get("enabled") if response and response.get("success") else None
    return {"yes": True, "no": False}.get(enabled) if isinstance(enabled, str) else None


def parse_time(text: object) -> Optional[datetime]:
    """An aware UTC time from the manager's ISO texts ("…Z" or "…+00:00"); None for anything else."""
    if not isinstance(text, str) or not text:
        return None
    try:
        moment = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment.astimezone(timezone.utc) if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


class WazuhRulesetApi:
    """The real manager, through the Wazuh-Manager connector."""

    async def list_files(self, directory: str) -> List[str]:
        """The file names in one of the manager's own directories. RulesetApiError when they can't be listed."""
        names: List[str] = []
        offset = 0
        while offset < MAX_LISTED:
            response = await send_get_request(
                endpoint=FILE_ENDPOINTS[directory],
                params={"relative_dirname": directory, "limit": PAGE, "offset": offset, **WAIT},
                connector_name=CONNECTOR,
            )
            total = _total(response)
            if not response or not response.get("success") or total is None:
                raise RulesetApiError(f"the Wazuh API didn't list {directory}")
            items = _items(response)
            names += [i["filename"] for i in items if i.get("relative_dirname") == directory and isinstance(i.get("filename"), str)]
            offset += len(items)
            if not items or offset >= total:
                break
        return names

    async def read(self, directory: str, name: str) -> RawRead:
        try:
            endpoint = checked_file(directory, name)
        except ValueError as e:
            return RawRead("error", detail=str(e))
        return await read_raw(endpoint, {"relative_dirname": directory})

    async def write(self, directory: str, name: str, content: bytes) -> Optional[str]:
        """None once the manager has accepted the file, else its reason."""
        response = await send_put_request(
            endpoint=checked_file(directory, name),
            data=content,
            params={"overwrite": "true", "relative_dirname": directory, **WAIT},
            binary_data=True,
            connector_name=CONNECTOR,
        )
        return None if wazuh_ok(response) else wazuh_message(response)

    async def delete(self, directory: str, name: str) -> Optional[str]:
        response = await send_delete_request(
            endpoint=checked_file(directory, name),
            params={"relative_dirname": directory, **WAIT},
            connector_name=CONNECTOR,
        )
        return None if wazuh_ok(response) else wazuh_message(response)

    async def version(self) -> Optional[str]:
        response = await send_get_request(endpoint="/", connector_name=CONNECTOR)
        version = ((response.get("data") or {}).get("data") or {}).get("api_version") if response and response.get("success") else None
        return version if isinstance(version, str) and len(version) <= 32 else None

    async def cluster_enabled(self) -> Optional[bool]:
        return await cluster_enabled()

    async def nodes(self) -> Optional[List[str]]:
        """Every node's name ("manager" alone when there is no cluster), or None when the manager couldn't say."""
        enabled = await cluster_enabled()
        if enabled is None:
            return None
        if not enabled:
            return [STANDALONE]
        listing = await send_get_request(endpoint="/cluster/nodes", params=WAIT, connector_name=CONNECTOR)
        names = [str(i["name"]) for i in _items(listing) if i.get("name")] if listing and listing.get("success") else []
        return sorted(names) or None

    async def analysisd_starts(self) -> Optional[Dict[str, str]]:
        """``{node: analysisd's start time}`` for every node, or None when any is unreadable."""
        enabled = await cluster_enabled()
        if enabled is None:
            return None
        nodes = await self.nodes() if enabled else [STANDALONE]
        if not nodes:
            return None
        starts: Dict[str, str] = {}
        for node in nodes:
            endpoint = f"/cluster/{quote(node, safe='')}/daemons/stats" if enabled else "/manager/daemons/stats"
            response = await send_get_request(
                endpoint=endpoint,
                params={"daemons_list": "wazuh-analysisd", **WAIT},
                connector_name=CONNECTOR,
            )
            items = _items(response) if response and response.get("success") else []
            if not items or not items[0].get("uptime"):
                return None
            starts[node] = str(items[0]["uptime"])
        return starts

    async def ruleset_synced(self) -> Optional[bool]:
        """Clustered: whether every node holds the master's rule and decoder files; None when it couldn't be read."""
        response = await send_get_request(endpoint="/cluster/ruleset/synchronization", params=WAIT, connector_name=CONNECTOR)
        items = _items(response)
        if not response or not response.get("success") or not items:
            return None
        return all(item.get("synced") for item in items)

    async def validate(self) -> Tuple[Optional[bool], str]:
        return await validate_configuration()

    async def restart(self) -> Tuple[bool, str]:
        response = await restart_wazuh_manager_service()
        return bool(response and response.get("success")), str((response or {}).get("message") or "no response")[:500]

    async def logtest_load_messages(self) -> Tuple[Optional[List[str]], str]:
        """
        The messages of a new logtest session, which loads decoders, lists and rules from disk as analysisd would at a
        restart (7612 duplicated IDs, 7617/7619 missing parents, 7610 if_group, 7616 lists…). The session is closed.
        (None, why) when no session could be opened.
        """
        response = await send_put_request(endpoint="/logtest", data=json.dumps(LOGTEST_EVENT), params=WAIT, connector_name=CONNECTOR)
        body = (response or {}).get("data") or {}
        data = body.get("data") if isinstance(body, dict) else None
        if not response or not response.get("success") or not isinstance(data, dict):
            return None, wazuh_message(response)
        messages = [str(m) for m in data.get("messages") or [] if isinstance(m, str)]
        token = data.get("token")
        if isinstance(token, str) and re.fullmatch(r"[0-9A-Za-z]{1,64}", token):
            closed = await send_delete_request(endpoint=f"/logtest/sessions/{token}", params=WAIT, connector_name=CONNECTOR)
            if not wazuh_ok(closed):
                logger.warning("Wazuh ruleset check: the logtest session couldn't be closed; the manager ends it when it expires")
        return messages, ""

    async def analysisd_warnings_since(self, node: str, since: str, clustered: bool) -> Optional[List[str]]:
        """
        analysisd's warnings and errors on NODE since the process before the one started at SINCE stopped: what it
        logged loading the ruleset at that start, and since, newest first ("WARNING: (7617): ..."). None when its log
        can't be read, or doesn't hold that stop.

        Not "since SINCE": analysisd loads the ruleset, and logs its load messages, before the start time its stats
        give (two seconds before, on 4.14.7). Nor since the restart was asked for: the manager's clock isn't CoPilot's.
        The old process's last line ("(1225): SIGNAL [(15)-(Terminated)] Received. Exit Cleaning...") is on the
        manager's clock and comes after everything it logged, the logtest sessions it ran included (their load messages
        are logged under its tag too).
        """
        moment = parse_time(since)
        if moment is None:
            return None
        endpoint = f"/cluster/{quote(node, safe='')}/logs" if clustered else "/manager/logs"
        entries: List[Tuple[datetime, str, str]] = []
        stopped: Optional[datetime] = None
        for page in range(LOG_PAGES):
            response = await send_get_request(
                endpoint=endpoint,
                params={
                    "tag": "wazuh-analysisd",
                    "limit": MAX_LOG_ENTRIES,
                    "offset": page * MAX_LOG_ENTRIES,
                    "sort": "-timestamp",
                    **WAIT,
                },
                connector_name=CONNECTOR,
            )
            if not response or not response.get("success"):
                return None
            items = _items(response)
            for entry in items:
                when, text = parse_time(entry.get("timestamp")), entry.get("description")
                if when is None or not isinstance(text, str):
                    continue
                entries.append((when, str(entry.get("level") or ""), text.strip()))
                if STOPPED in text and when <= moment and (stopped is None or when > stopped):
                    stopped = when
            if stopped is not None or len(items) < MAX_LOG_ENTRIES:
                break
        if stopped is None:
            return None
        return [f"{level.upper()}: {text}" for when, level, text in entries if when >= stopped and level.lower() in REPORTED_LEVELS]

    async def rules(self) -> List[dict]:
        """Every rule the manager lists (stock and its own), with where it is and what it hangs on."""
        rules: List[dict] = []
        offset = 0
        while True:
            response = await send_get_request(
                endpoint="/rules",
                params={"limit": RULES_PAGE, "offset": offset, "select": RULE_FIELDS, **WAIT},
                connector_name=CONNECTOR,
            )
            total = _total(response)
            if not response or not response.get("success") or total is None:
                raise RulesetApiError("the Wazuh API didn't list its rules")
            items = _items(response)
            rules += items
            offset += len(items)
            if not items or offset >= total:
                return rules

    async def ruleset_config(self) -> Optional[dict]:
        """ossec.conf's ``<ruleset>``: rule_dir (in load order), rule_exclude, decoder_dir, decoder_exclude, list."""
        response = await send_get_request(
            endpoint="/manager/configuration",
            params={"section": "ruleset", **WAIT},
            connector_name=CONNECTOR,
        )
        items = _items(response) if response and response.get("success") else []
        ruleset = items[0].get("ruleset") if items else None
        return ruleset if isinstance(ruleset, dict) else None

    async def cdb_lists(self) -> Optional[List[str]]:
        """Every CDB list file the manager holds, as ``etc/lists/...`` paths."""
        paths: List[str] = []
        offset = 0
        while offset < MAX_LISTED:
            response = await send_get_request(
                endpoint="/lists/files",
                params={"limit": PAGE, "offset": offset, **WAIT},
                connector_name=CONNECTOR,
            )
            total = _total(response)
            if not response or not response.get("success") or total is None:
                return None
            items = _items(response)
            paths += [f"{i['relative_dirname']}/{i['filename']}" for i in items if i.get("relative_dirname") and i.get("filename")]
            offset += len(items)
            if not items or offset >= total:
                break
        return paths


async def gather_limited(coroutines, limit: int):
    """asyncio.gather with at most LIMIT running at once."""
    semaphore = asyncio.Semaphore(limit)

    async def run(coroutine):
        async with semaphore:
            return await coroutine

    return await asyncio.gather(*(run(c) for c in coroutines))
