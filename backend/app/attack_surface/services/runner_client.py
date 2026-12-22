"""CoPilot's client for copilot-easm, the external attack surface runner (``easm-runner/``, #1468).

The runner's API is ``easm-runner/runner/main.py`` (its README, "API" and "The result"): a bearer
token (``EASM_RUNNER_TOKEN``, the same value in both containers' environment), JSON answers, errors
as ``{"detail": <fixed text>, "code": <code>}``, and a job's result as NDJSON: a summary line, then
one record a line. Like copilot-prowler's client, this one:

- sends nothing without a token of at least 32 characters, never follows a redirect, ignores the
  host's proxy settings (the token must not travel through one), verifies TLS when the URL is
  https, and asks for and accepts only uncompressed bodies: httpx inflates a compressed body with no
  limit, before any cap on what was read could apply;
- reads every body raw and capped, and turns every failure into a ``RunnerError`` with a reason of
  CoPilot's and, when the runner gave one, the runner's code (and for a refused request the fields
  and kinds of problem it named: never values). A runner's 401 is never a CoPilot 401 (the frontend
  would log the analyst out): routes answer 502;
- copies a job's and the health answer's fields one by one, each checked. A result is read only when
  its summary names the schema this CoPilot knows (a runner writing another version is refused, never
  half read); its records are handed on as parsed JSON objects for the ingest to read field by field,
  since they hold what scanned hosts sent.

The runner belongs on a host of its own (its README, "Where to run it"), so ``EASM_RUNNER_URL``
usually names another machine, and the token crosses the network: over TLS or a private link.

``TRANSPORT`` is for the unit tests (an ``httpx.MockTransport``); it is None in a deployment.
"""

import asyncio
import ipaddress
import json
import os
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from typing import Any
from typing import AsyncIterator
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple
from urllib.parse import urlsplit

import httpx

from app.attack_surface.utils.jobs import DEFAULT_SOURCES
from app.attack_surface.utils.jobs import KINDS
from app.attack_surface.utils.jobs import OPT_IN_SOURCES
from app.attack_surface.utils.jobs import PROFILES

URL_ENV = "EASM_RUNNER_URL"
TOKEN_ENV = "EASM_RUNNER_TOKEN"
DEFAULT_URL = "http://copilot-easm:8080"
MIN_TOKEN_LENGTH = 32
#: The result format this CoPilot reads (the runner's ``runner.SCHEMA``).
SCHEMA = "copilot-easm.result.v1"

CONNECT_TIMEOUT = 10.0
READ_TIMEOUT = 30.0
#: Between two chunks of a result.
RESULT_READ_TIMEOUT = 120.0

MAX_JSON_BYTES = 1 << 20
#: A scan's summary lists its chunks and passes (at most 272 chunks).
MAX_SUMMARY_BYTES = 16 << 20
#: One record: a host's ports with their scripts' output and data, much of it chosen by the host. A
#: longer line is skipped and counted, never held in memory whole.
MAX_RECORD_BYTES = 16 << 20
#: Records read before the event loop gets a turn: lines already in hand (a fast network, a local runner)
#: would otherwise be read without ever waiting, and every other request with them.
RECORDS_PER_TURN = 100

# What the runner's values look like. Use fullmatch: ``$`` also matches before a final newline.
JOB_ID = re.compile(r"^[0-9a-f]{32}$")
#: The runner's error, warning and problem codes, and a progress step's name.
CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
VERSION = re.compile(r"^[0-9][0-9A-Za-z.+-]{0,31}$")
#: A field the runner names in a refusal: ``targets.3``, ``options.max_rate``.
FIELD = re.compile(r"^[A-Za-z0-9_.]{1,200}$")
TIMESTAMP = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
#: The runner's own rule for its user agent: printable ASCII without quotes or backslashes.
USER_AGENT = re.compile(r"^[\x21\x23-\x5b\x5d-\x7e](?:[\x20\x21\x23-\x5b\x5d-\x7e]{0,254}[\x21\x23-\x5b\x5d-\x7e])?$")

JOB_STATUSES = ("running", "completed", "partial", "failed", "cancelled")
#: The statuses whose job has a result to read.
RESULT_STATUSES = ("completed", "partial")
RAW_MODES = ("capability", "root")
TOOLS = ("subfinder", "dnsx", "cdncheck", "httpx", "tlsx")
MAX_WARNINGS = 100
MAX_FIELDS = 50
MAX_PUBLIC_ADDRESSES = 16

#: Set by the unit tests only.
TRANSPORT: Optional[httpx.AsyncBaseTransport] = None

#: What CoPilot says for each reason. Fixed texts: never a URL, a token or the runner's body.
REASONS = {
    "not_configured": "EASM_RUNNER_TOKEN is missing from CoPilot's .env, or shorter than 32 characters.",
    "bad_url": "EASM_RUNNER_URL must be an http(s) URL with a host and nothing else (no user, query or fragment).",
    "unreachable": "CoPilot couldn't reach copilot-easm.",
    "timeout": "copilot-easm didn't answer in time.",
    "token_rejected": "copilot-easm refused CoPilot's EASM_RUNNER_TOKEN: both need the same value.",
    "runner_not_configured": "copilot-easm has no EASM_RUNNER_TOKEN of at least 32 characters, so it accepts no requests.",
    "busy": "copilot-easm is already running as many jobs as it may.",
    "full": "copilot-easm is holding as many finished jobs as it may.",
    "not_found": "copilot-easm doesn't hold that job.",
    "not_ready": "That job has no result yet.",
    "refused": "copilot-easm refused the request.",
    "wrong_schema": "copilot-easm writes results in a version this CoPilot can't read: upgrade them together.",
    "bad_response": "copilot-easm's answer couldn't be read.",
}

#: The runner's codes for a request it refuses (its ``errors.MESSAGES``, with ``JOB_ERRORS``).
REQUEST_CODES = (
    "not_configured",
    "unauthorized",
    "invalid_request",
    "refused_target",
    "too_many_targets",
    "busy",
    "too_many_jobs",
    "not_found",
    "not_ready",
)
#: The codes a job ends with, and what CoPilot says for each.
JOB_ERRORS = {
    "no_raw_socket": 'Nmap couldn\'t open a raw socket for its SYN or UDP scan: the runner needs NET_RAW (its README, "Nmap").',
    "nmap_failed": "Nmap stopped with an error.",
    "tool_failed": "A discovery or probe tool stopped with an error.",
    "output_invalid": "A tool's output couldn't be read.",
    "timeout": "The job ran past its time limit and was stopped.",
    "cancelled": "The job was cancelled.",
    "internal": "The runner failed unexpectedly.",
}
#: The warnings in the runner's health, and what CoPilot says for each. Another code is shown as it is.
HEALTH_WARNINGS = {
    "nmap_older_than_tested": "The runner's Nmap is older than the versions CoPilot was tested with.",
    "nmap_untested_version": "The runner's Nmap is a version CoPilot hasn't been tested with.",
    "plain_nmap_has_capabilities": "The runner's plain nmap carries file capabilities: only nmap-raw should.",
}


class RunnerError(Exception):
    """copilot-easm couldn't do what was asked. ``reason`` is CoPilot's (a key of ``REASONS``);
    ``code`` is the runner's own error code, when it answered with one, and ``fields`` the fields and
    kinds of problem a refusal named (``{"field": "targets.3", "problem": "not_public"}``)."""

    def __init__(
        self,
        reason: str,
        *,
        status: Optional[int] = None,
        code: Optional[str] = None,
        fields: Optional[List[Dict[str, str]]] = None,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status
        self.code = code
        self.fields = fields or []

    @property
    def message(self) -> str:
        return REASONS.get(self.reason, REASONS["bad_response"])


@dataclass
class RunnerJob:
    """A runner job as CoPilot reads it (``Job.public()`` in the runner). Times are naive UTC."""

    job_id: str
    kind: str
    profile: Optional[str]
    status: str
    created_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    timeout_seconds: Optional[int] = None
    records: int = 0
    #: ``step`` (a pass or tool), and for a scan ``chunk``, ``chunks``, ``family`` and ``percent``.
    progress: Dict[str, Any] = field(default_factory=dict)
    #: What went wrong without ending the job, by code, with how often.
    warnings: Dict[str, int] = field(default_factory=dict)
    error_code: Optional[str] = None

    @property
    def finished(self) -> bool:
        return self.status != "running"

    @property
    def has_result(self) -> bool:
        return self.status in RESULT_STATUSES


@dataclass
class RunnerHealth:
    """The runner's ``/v1/health``, field by field."""

    runner_version: Optional[str]
    schema: Optional[str]
    nmap_version: Optional[str]
    raw_mode: Optional[str]
    tools: Dict[str, str]
    warnings: List[str]
    profiles: List[str]
    packet_budget: Optional[int]
    max_concurrent: Optional[int]
    process_rate: Optional[int]
    running: int
    jobs: int
    user_agent: Optional[str]
    public_addresses: List[str]
    default_sources: List[str]
    opt_in_sources: List[str]

    @property
    def schema_supported(self) -> bool:
        """Whether this CoPilot can read the runner's results: never start a job otherwise."""
        return self.schema == SCHEMA


def _clean_url(raw: str) -> Optional[str]:
    try:
        parts = urlsplit(raw)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        return None
    return raw.rstrip("/")


def _int(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 2**31 else None


def parse_version(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and VERSION.fullmatch(value) else None


def parse_time(value: Any) -> Optional[datetime]:
    """The runner's UTC time (``2026-12-18T01:02:03Z``) as CoPilot stores times: naive UTC."""
    if not isinstance(value, str) or not TIMESTAMP.fullmatch(value):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None


def _codes(values: Any, limit: int) -> List[str]:
    return [value for value in (values if isinstance(values, list) else [])[:limit] if isinstance(value, str) and CODE.fullmatch(value)]


def parse_warnings(values: Any) -> Dict[str, int]:
    found: Dict[str, int] = {}
    for entry in (values if isinstance(values, list) else [])[:MAX_WARNINGS]:
        if isinstance(entry, dict) and isinstance(entry.get("code"), str) and CODE.fullmatch(entry["code"]):
            count = _int(entry.get("count"))
            if count:
                found[entry["code"]] = count
    return found


def _progress(value: Any) -> Dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    progress: Dict[str, Any] = {}
    step = value.get("step")
    if isinstance(step, str) and CODE.fullmatch(step):
        progress["step"] = step
    for key in ("chunk", "chunks"):
        number = _int(value.get(key))
        if number is not None:
            progress[key] = number
    if value.get("family") in (4, 6) and not isinstance(value.get("family"), bool):
        progress["family"] = value["family"]
    percent = value.get("percent")
    if isinstance(percent, (int, float)) and not isinstance(percent, bool) and 0 <= percent <= 100:
        progress["percent"] = round(float(percent), 1)
    return progress


def _fields(values: Any) -> List[Dict[str, str]]:
    fields = []
    for entry in (values if isinstance(values, list) else [])[:MAX_FIELDS]:
        if isinstance(entry, dict):
            name, problem = entry.get("field"), entry.get("problem")
            if isinstance(name, str) and FIELD.fullmatch(name) and isinstance(problem, str) and CODE.fullmatch(problem):
                fields.append({"field": name, "problem": problem})
    return fields


def _addresses(values: Any) -> List[str]:
    found = []
    for value in (values if isinstance(values, list) else [])[:MAX_PUBLIC_ADDRESSES]:
        try:
            found.append(str(ipaddress.ip_address(value)))
        except ValueError:
            continue
    return found


def parse_job(data: Any) -> RunnerJob:
    if not isinstance(data, dict):
        raise RunnerError("bad_response")
    job_id, kind, status, profile = data.get("job_id"), data.get("kind"), data.get("status"), data.get("profile")
    if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id) or kind not in KINDS or status not in JOB_STATUSES:
        raise RunnerError("bad_response")
    if (profile not in PROFILES) if kind == "scan" else (profile is not None):
        raise RunnerError("bad_response")
    error = data.get("error") if isinstance(data.get("error"), dict) else {}
    code = error.get("code")
    return RunnerJob(
        job_id=job_id,
        kind=kind,
        profile=profile,
        status=status,
        created_at=parse_time(data.get("created_at")),
        started_at=parse_time(data.get("started_at")),
        finished_at=parse_time(data.get("finished_at")),
        timeout_seconds=_int(data.get("timeout_seconds")),
        records=_int(data.get("records")) or 0,
        progress=_progress(data.get("progress")),
        warnings=parse_warnings(data.get("warnings")),
        error_code=code if isinstance(code, str) and CODE.fullmatch(code) else None,
    )


def parse_health(data: Any) -> RunnerHealth:
    if not isinstance(data, dict) or data.get("status") != "ok":
        raise RunnerError("bad_response")
    nmap = data.get("nmap") if isinstance(data.get("nmap"), dict) else {}
    tools = data.get("tools") if isinstance(data.get("tools"), dict) else {}
    sources = data.get("sources") if isinstance(data.get("sources"), dict) else {}
    schema = data.get("schema")
    user_agent = data.get("user_agent")
    return RunnerHealth(
        runner_version=parse_version(data.get("runner_version")),
        schema=schema if isinstance(schema, str) and len(schema) <= 64 else None,
        nmap_version=parse_version(nmap.get("version")),
        raw_mode=nmap.get("raw_mode") if nmap.get("raw_mode") in RAW_MODES else None,
        tools={tool: tools[tool] for tool in TOOLS if parse_version(tools.get(tool)) or tools.get(tool) == "unknown"},
        warnings=_codes(data.get("warnings"), 20),
        profiles=[profile for profile in PROFILES if profile in _codes(data.get("profiles"), 10)],
        packet_budget=_int(data.get("packet_budget")),
        max_concurrent=_int(data.get("max_concurrent")),
        process_rate=_int(data.get("process_rate")),
        running=_int(data.get("running")) or 0,
        jobs=_int(data.get("jobs")) or 0,
        user_agent=user_agent if isinstance(user_agent, str) and USER_AGENT.fullmatch(user_agent) else None,
        public_addresses=_addresses(data.get("public_addresses")),
        default_sources=[source for source in _codes(sources.get("default"), 20) if source in DEFAULT_SOURCES + OPT_IN_SOURCES],
        opt_in_sources=[source for source in _codes(sources.get("opt_in"), 20) if source in DEFAULT_SOURCES + OPT_IN_SOURCES],
    )


def _json_object(line: bytes) -> Optional[Dict[str, Any]]:
    try:
        value = json.loads(line)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def parse_summary(line: Any, job_id: str) -> Dict[str, Any]:
    """A result's first line, checked: the schema this CoPilot reads, the job asked for, a status with
    a result and a count of records. The kind's own details are handed on as they are."""
    summary = _json_object(line) if isinstance(line, bytes) else None
    if summary is None:
        raise RunnerError("bad_response")
    schema = summary.get("schema")
    if schema != SCHEMA:
        raise RunnerError("wrong_schema" if isinstance(schema, str) and schema.startswith("copilot-easm.result.") else "bad_response")
    if (
        summary.get("type") != "summary"
        or summary.get("job_id") != job_id
        or summary.get("status") not in RESULT_STATUSES
        or _int(summary.get("records")) is None
    ):
        raise RunnerError("bad_response")
    return summary


async def raw_chunks(response: httpx.Response) -> AsyncIterator[bytes]:
    """The body's raw bytes. A response already read into memory (an in-process transport's, never
    a network one's) is its content, which for an identity body is the raw bytes."""
    if response.is_stream_consumed:
        yield response.content
        return
    async for chunk in response.aiter_raw():
        yield chunk


#: What ``_LineReader.line`` returns for a line longer than its limit.
OVERSIZED = object()


class _LineReader:
    """A body's lines, each at most ``limit`` bytes. A longer line is skipped to its end without being
    held (``OVERSIZED``); a blank line is passed over."""

    def __init__(self, chunks: AsyncIterator[bytes]) -> None:
        self._chunks = chunks
        self._buffer = bytearray()
        # How far the buffer is known to hold no newline.
        self._searched = 0
        self._done = False

    async def line(self, limit: int) -> Any:
        """The next line's bytes, ``OVERSIZED``, or None at the end of the body."""
        skipping = False
        while True:
            index = self._buffer.find(b"\n", self._searched)
            if index >= 0:
                line = bytes(self._buffer[:index])
                del self._buffer[: index + 1]
                self._searched = 0
                if skipping or len(line) > limit:
                    return OVERSIZED
                if line.strip():
                    return line
                continue
            if len(self._buffer) > limit:
                skipping = True
                self._buffer.clear()
            self._searched = len(self._buffer)
            if self._done:
                rest = bytes(self._buffer)
                self._buffer.clear()
                self._searched = 0
                if skipping:
                    return OVERSIZED
                return rest if rest.strip() else None
            try:
                chunk = await self._chunks.__anext__()
            except StopAsyncIteration:
                self._done = True
                continue
            self._buffer.extend(chunk)


class RunnerResult:
    """A job's result: its checked ``summary``, then its records, read one at a time with
    ``records()``. A record longer than ``MAX_RECORD_BYTES`` is skipped and counted in ``skipped``.
    Once the last line is read, the records read and skipped must add up to the summary's count:
    a result cut short ends with a ``bad_response``, so its scan is never taken for complete."""

    def __init__(self, summary: Dict[str, Any], reader: _LineReader) -> None:
        self.summary = summary
        self.status: str = summary["status"]
        self.expected: int = summary["records"]
        self.read = 0
        self.skipped = 0
        self._reader = reader

    async def records(self) -> AsyncIterator[Dict[str, Any]]:
        while True:
            line = await self._reader.line(MAX_RECORD_BYTES)
            if line is None:
                break
            if line is OVERSIZED:
                self.skipped += 1
                continue
            record = _json_object(line)
            if record is None or not isinstance(record.get("type"), str) or record["type"] == "summary":
                raise RunnerError("bad_response")
            self.read += 1
            if self.read % RECORDS_PER_TURN == 0:
                await asyncio.sleep(0)
            yield record
        if self.read + self.skipped != self.expected:
            raise RunnerError("bad_response")


def _from_env() -> Tuple[Optional[str], Optional[str]]:
    """The runner's URL and token as configured; None for one that can't be used or isn't there."""
    url = _clean_url((os.environ.get(URL_ENV) or "").strip() or DEFAULT_URL)
    return url, (os.environ.get(TOKEN_ENV) or "").strip() or None


def _problem(base_url: Optional[str], token: Optional[str]) -> Optional[str]:
    """Why nothing can be sent, as a reason, or None."""
    if not base_url:
        return "bad_url"
    return None if token and len(token) >= MIN_TOKEN_LENGTH else "not_configured"


def runner_configured() -> bool:
    """Whether this CoPilot has a runner to send jobs to, by its settings alone: nothing is asked."""
    return _problem(*_from_env()) is None


class RunnerClient:
    """One client per request or job tick: ``async with RunnerClient.from_env() as runner: ...``."""

    def __init__(self, base_url: Optional[str], token: Optional[str], transport: Optional[httpx.AsyncBaseTransport] = None) -> None:
        self.base_url = base_url
        self.token = token
        headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
        if self.problem() is None:
            headers["Authorization"] = f"Bearer {token}"
        self._client = httpx.AsyncClient(
            base_url=base_url or "http://invalid",
            headers=headers,
            timeout=httpx.Timeout(READ_TIMEOUT, connect=CONNECT_TIMEOUT),
            transport=transport,
            trust_env=False,
            follow_redirects=False,
        )

    @classmethod
    def from_env(cls) -> "RunnerClient":
        return cls(*_from_env(), transport=TRANSPORT)

    def problem(self) -> Optional[str]:
        """Why nothing can be sent, as a reason, or None."""
        return _problem(self.base_url, self.token)

    async def __aenter__(self) -> "RunnerClient":
        return self

    async def __aexit__(self, *exc) -> None:
        await self._client.aclose()

    # --- plumbing ------------------------------------------------------------------------------

    def _ensure_configured(self) -> None:
        problem = self.problem()
        if problem:
            raise RunnerError(problem)

    @staticmethod
    def _check_encoding(response: httpx.Response) -> None:
        encoding = response.headers.get("content-encoding", "identity").strip().lower()
        if encoding not in ("", "identity"):
            raise RunnerError("bad_response", status=response.status_code)

    @classmethod
    async def _read(cls, response: httpx.Response, max_bytes: int) -> bytes:
        cls._check_encoding(response)
        body = bytearray()
        async for chunk in raw_chunks(response):
            body.extend(chunk)
            if len(body) > max_bytes:
                raise RunnerError("bad_response", status=response.status_code)
        return bytes(body)

    @staticmethod
    def _error_for(status: int, body: bytes) -> RunnerError:
        data = _json_object(body) if body else None
        code = data.get("code") if data else None
        code = code if isinstance(code, str) and CODE.fullmatch(code) else None
        fields = _fields(data.get("fields")) if data else []
        if status == 401:
            return RunnerError("token_rejected", status=status, code=code)
        if status == 503 and code == "not_configured":
            return RunnerError("runner_not_configured", status=status, code=code)
        if status == 429:
            return RunnerError("full" if code == "too_many_jobs" else "busy", status=status, code=code)
        if status == 404:
            return RunnerError("not_found", status=status, code=code)
        if status == 409 and code == "not_ready":
            return RunnerError("not_ready", status=status, code=code)
        if status in (400, 409, 422):
            return RunnerError("refused", status=status, code=code, fields=fields)
        return RunnerError("bad_response", status=status, code=code)

    async def _request(self, method: str, path: str, *, body: Optional[Dict[str, Any]] = None) -> Any:
        self._ensure_configured()
        try:
            async with self._client.stream(method, path, json=body) as response:
                content = await self._read(response, MAX_JSON_BYTES)
                status = response.status_code
        except httpx.TimeoutException as error:
            raise RunnerError("timeout") from error
        except httpx.HTTPError as error:
            raise RunnerError("unreachable") from error
        if not 200 <= status < 300:
            raise self._error_for(status, content)
        if status == 204 or not content:
            return None
        data = _json_object(content)
        if data is None:
            raise RunnerError("bad_response", status=status)
        return data

    @staticmethod
    def _job_path(job_id: str, suffix: str = "") -> str:
        if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id):
            raise RunnerError("not_found")
        return f"/v1/jobs/{job_id}{suffix}"

    # --- the API -------------------------------------------------------------------------------

    async def health(self) -> RunnerHealth:
        return parse_health(await self._request("GET", "/v1/health"))

    async def start_job(self, payload: Dict[str, Any]) -> RunnerJob:
        """Start a job (``app.attack_surface.utils.jobs`` builds the body). The runner checks it again
        and refuses a target that isn't public with a ``refused`` naming the field."""
        job = parse_job(await self._request("POST", "/v1/jobs", body=payload))
        if job.kind != payload.get("kind"):
            raise RunnerError("bad_response")
        return job

    async def job(self, job_id: str) -> RunnerJob:
        job = parse_job(await self._request("GET", self._job_path(job_id)))
        if job.job_id != job_id:
            raise RunnerError("bad_response")
        return job

    @asynccontextmanager
    async def raw_result(self, job_id: str) -> AsyncIterator[AsyncIterator[bytes]]:
        """A finished job's result (``completed`` or ``partial``; else ``not_ready``) as the bytes the
        runner wrote."""
        path = self._job_path(job_id, "/result")
        self._ensure_configured()
        timeout = httpx.Timeout(RESULT_READ_TIMEOUT, connect=CONNECT_TIMEOUT)
        try:
            async with self._client.stream("GET", path, timeout=timeout) as response:
                if response.status_code != 200:
                    raise self._error_for(response.status_code, await self._read(response, MAX_JSON_BYTES))
                self._check_encoding(response)
                yield raw_chunks(response).__aiter__()
        except httpx.TimeoutException as error:
            raise RunnerError("timeout") from error
        except httpx.HTTPError as error:
            raise RunnerError("unreachable") from error

    @asynccontextmanager
    async def result(self, job_id: str) -> AsyncIterator[RunnerResult]:
        """A finished job's result, read as the caller goes: ``async with runner.result(job_id) as result:
        async for record in result.records()``."""
        async with self.raw_result(job_id) as chunks:
            reader = _LineReader(chunks)
            summary = parse_summary(await reader.line(MAX_SUMMARY_BYTES), job_id)
            yield RunnerResult(summary, reader)

    async def delete_job(self, job_id: str) -> None:
        """Stop the job if it runs, and delete everything it left. A job the runner doesn't hold (it
        restarted, or deleted it after ``EASM_JOB_TTL_SECONDS``) is already gone."""
        try:
            await self._request("DELETE", self._job_path(job_id))
        except RunnerError as error:
            if error.reason != "not_found":
                raise
