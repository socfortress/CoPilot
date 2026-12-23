"""Jobs: admission, their files, their life and their end.

Jobs live in memory. The runner is a single process (uvicorn's default of one worker),
and a restart forgets its jobs and empties its work directory: the backend then gets a
404 for the job and marks the scan lost. Each job runs one tool process at a time, so
``EASM_MAX_CONCURRENT`` jobs share the packet budget evenly (runner/profiles.py).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import time
import uuid
from collections.abc import Awaitable
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from datetime import timezone
from enum import Enum
from pathlib import Path

from runner import SCHEMA
from runner import __version__
from runner import addresses
from runner.errors import MESSAGES
from runner.errors import RunnerError
from runner.layout import HOME_DIR
from runner.layout import IN_DIR
from runner.layout import JOB_ID
from runner.layout import OUT_DIR
from runner.layout import RECORDS_FILE
from runner.layout import RESULT_FILE
from runner.models import DiscoverRequest
from runner.models import JobRequest
from runner.models import ProbeRequest
from runner.models import ScanRequest
from runner.process import run as run_process
from runner.process import terminate
from runner.settings import Settings
from runner.toolchain import Toolchain
from runner.toolchain import tool_env

logger = logging.getLogger("easm_runner")

# What the runner itself creates in its work directory. Anything else there is left alone,
# so a work directory set to the wrong path is never emptied.
OWN_ENTRY = re.compile(r"^[0-9a-f]{32}$")
REAP_INTERVAL_SECONDS = 60
MAX_IPV4_ADDRESSES = 65536
MAX_IPV6_ADDRESSES = 4096
MAX_REVERSE_ADDRESSES = 4096
COPY_CHUNK = 1024 * 1024


class JobStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    # Stopped early (its time limit, or a later step failing) after some of it finished:
    # what finished is in the result, and the summary says what didn't.
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


WITH_RESULT = (JobStatus.COMPLETED, JobStatus.PARTIAL)


class JobFailure(Exception):
    """A step failed in a way that ends the job. ``code`` is one of errors.MESSAGES."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _now() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime | None) -> str | None:
    return value.isoformat(timespec="seconds").replace("+00:00", "Z") if value else None


def stamp() -> str:
    """The time now, as results write it."""
    return iso(_now())


@dataclass
class Job:
    id: str
    kind: str
    profile: str | None
    dir: Path
    timeout: int
    created_at: datetime = field(default_factory=_now)
    status: JobStatus = JobStatus.RUNNING
    started_at: datetime | None = None
    finished_at: datetime | None = None
    finished_monotonic: float | None = None
    error_code: str | None = None
    # Things that went wrong without ending the job, by code, with how often.
    warnings: dict[str, int] = field(default_factory=dict)
    progress: dict = field(default_factory=dict)
    # Units finished and written (a scan's chunks; a probe's HTTP step and each TLS group;
    # a discovery, whole): a job stopped later is partial.
    units_done: int = 0
    records: int = 0
    process: asyncio.subprocess.Process | None = None
    task: asyncio.Task | None = None
    cancel_requested: bool = False

    def public(self) -> dict:
        error = {"code": self.error_code, "message": MESSAGES[self.error_code]} if self.error_code else None
        return {
            "job_id": self.id,
            "kind": self.kind,
            "profile": self.profile,
            "status": self.status.value,
            "created_at": iso(self.created_at),
            "started_at": iso(self.started_at),
            "finished_at": iso(self.finished_at),
            "timeout_seconds": self.timeout,
            "progress": self.progress or None,
            "records": self.records,
            "warnings": [{"code": code, "count": count} for code, count in sorted(self.warnings.items())],
            "error": error,
        }


def remove_tree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


def prepare_work_dir(work_dir: Path) -> None:
    work_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(work_dir, 0o700)
    for entry in work_dir.iterdir():
        if not OWN_ENTRY.match(entry.name):
            continue
        if entry.is_dir() and not entry.is_symlink():
            remove_tree(entry)
        else:
            entry.unlink(missing_ok=True)


def _create_job_dir(job: Job) -> None:
    os.mkdir(job.dir, 0o700)
    for name in (HOME_DIR, IN_DIR, OUT_DIR):
        os.mkdir(job.dir / name, 0o700)


class JobContext:
    """What a job's steps use: its files, its tools, its records, its progress."""

    def __init__(self, manager: JobManager, job: Job, plan: addresses.Plan | None = None) -> None:
        self.manager = manager
        self.settings = manager.settings
        self.toolchain = manager.toolchain
        self.job = job
        # A scan's addresses, checked and counted at admission.
        self.plan = plan
        # The kind's own summary fields, kept up to date so a stopped job still has them.
        self.details: dict = {}
        self._records = open(job.dir / RECORDS_FILE, "wb")  # noqa: SIM115 - closed in close()
        # Where the records of the last finished unit end, and how many there are.
        self._kept = (0, 0)
        self._files = 0

    @property
    def home(self) -> Path:
        return self.job.dir / HOME_DIR

    def path(self, folder: str, prefix: str, suffix: str) -> Path:
        """A new file name in the job's `folder` (in/ or out/): built from a counter, never from request text."""
        self._files += 1
        return self.job.dir / folder / f"{prefix}-{self._files}{suffix}"

    def write_lines(self, prefix: str, lines) -> Path:
        path = self.path(IN_DIR, prefix, ".txt")
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            for line in lines:
                handle.write(f"{line}\n")
        return path

    def env(self, *, proxies: bool = False) -> dict[str, str]:
        env = tool_env(self.settings, str(self.home))
        if proxies:
            env.update(self.settings.passthrough_env)
        return env

    async def run(
        self,
        argv: list[str],
        *,
        feed: Callable[[str], None],
        stdout_path: Path | None = None,
        proxies: bool = False,
    ) -> int | None:
        if self.job.cancel_requested:
            raise asyncio.CancelledError
        try:
            return await run_process(
                argv,
                env=self.env(proxies=proxies),
                cwd=self.job.dir,
                feed=feed,
                stdout_path=stdout_path,
                on_start=self._started,
            )
        except OSError as error:
            logger.error("job %s: %s could not be started (%s)", self.job.id, os.path.basename(argv[0]), type(error).__name__)
            raise JobFailure("internal") from None
        finally:
            self.job.process = None

    def _started(self, process: asyncio.subprocess.Process) -> None:
        self.job.process = process

    def warn(self, code: str) -> None:
        self.job.warnings[code] = self.job.warnings.get(code, 0) + 1

    def set_progress(self, **fields) -> None:
        self.job.progress = {key: value for key, value in fields.items() if value is not None}

    def write(self, record: dict) -> None:
        self._records.write((json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
        self.job.records += 1

    def unit_done(self) -> None:
        self._records.flush()
        self._kept = (self._records.tell(), self.job.records)
        self.job.units_done += 1

    def close(self, *, finished_units_only: bool = False) -> None:
        """Close the records file. A job stopped early keeps only its finished units' records."""
        if finished_units_only and not self._records.closed:
            self._records.flush()
            self._records.truncate(self._kept[0])
            self.job.records = self._kept[1]
        self._records.close()


KindRunner = Callable[[JobContext, JobRequest], Awaitable[None]]


def _write_result(job: Job, summary: dict) -> None:
    """The summary line, then every record (records.ndjson ends at the last finished unit)."""
    result = job.dir / RESULT_FILE
    records = job.dir / RECORDS_FILE
    descriptor = os.open(result, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write((json.dumps(summary, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
        with open(records, "rb") as source:
            shutil.copyfileobj(source, handle, COPY_CHUNK)


def _clean_job_dir(job: Job) -> None:
    for name in (HOME_DIR, IN_DIR, OUT_DIR):
        remove_tree(job.dir / name)
    (job.dir / RECORDS_FILE).unlink(missing_ok=True)


class JobManager:
    def __init__(self, settings: Settings, toolchain: Toolchain | None = None, runners: dict[str, KindRunner] | None = None) -> None:
        self.settings = settings
        self.toolchain = toolchain
        self.jobs: dict[str, Job] = {}
        self.runners = runners or {}
        self._admission = asyncio.Lock()
        self._reaper: asyncio.Task | None = None
        self._allow = addresses.allowed_networks(settings.test_public_networks)

    async def startup(self) -> None:
        try:
            await asyncio.to_thread(prepare_work_dir, self.settings.work_dir)
        except OSError as error:
            # Root without CAP_FOWNER and CAP_DAC_OVERRIDE can't use the image's /work, which
            # belongs to the easm user.
            logger.error(
                "the runner can't start: its work directory %s is not usable by this user (%s). Running as root "
                "with only NET_RAW? Set EASM_WORK_DIR=/tmp/easm (README, 'no-new-privileges').",
                self.settings.work_dir,
                type(error).__name__,
            )
            raise
        self._reaper = asyncio.create_task(self._reap_forever(), name="reaper")

    async def shutdown(self) -> None:
        if self._reaper:
            self._reaper.cancel()
        for job in list(self.jobs.values()):
            if job.status is JobStatus.RUNNING:
                job.cancel_requested = True
        tasks = [job.task for job in self.jobs.values() if job.task and not job.task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self._reaper:
            await asyncio.gather(self._reaper, return_exceptions=True)

    def active_count(self) -> int:
        return sum(1 for job in self.jobs.values() if job.status is JobStatus.RUNNING)

    def get(self, job_id: str) -> Job:
        job = self.jobs.get(job_id) if JOB_ID.fullmatch(job_id) else None
        if job is None:
            raise RunnerError(404, "not_found")
        return job

    def with_result(self, job_id: str) -> Job:
        job = self.get(job_id)
        if job.status not in WITH_RESULT:
            raise RunnerError(409, "not_ready")
        return job

    def result_path(self, job: Job) -> Path:
        """The job's result file, built from the work directory and the job's own id (never a
        request's text), and resolved to make sure it lies inside the work directory."""
        base = os.path.realpath(self.settings.work_dir)
        target = os.path.realpath(os.path.join(base, os.path.basename(job.id), RESULT_FILE))
        if os.path.commonpath([base, target]) != base or not os.path.isfile(target):
            raise RunnerError(404, "not_found")
        return Path(target)

    # --- Checks before admission ----------------------------------------------------

    def _refused(self, fields: list[dict]) -> None:
        if fields:
            raise RunnerError(422, "refused_target", fields=fields[:50])

    def check(self, request: JobRequest) -> addresses.Plan | None:
        """Refuse a request whose addresses aren't public or are too many. Returns a scan's plan."""
        allow = self._allow
        if isinstance(request, ScanRequest):
            targets = [addresses.parse_network(target) for target in request.targets]
            self._refused(
                [
                    {"field": f"targets.{index}", "problem": "not_public"}
                    for index, target in enumerate(targets)
                    if not addresses.is_public(target, allow)
                ],
            )
            plan = addresses.Plan(targets, [addresses.exclusion(text) for text in request.exclude])
            if plan.count(4) > MAX_IPV4_ADDRESSES or plan.count(6) > MAX_IPV6_ADDRESSES:
                raise RunnerError(422, "too_many_targets")
            if plan.count() == 0:
                raise RunnerError(422, "invalid_request", fields=[{"field": "exclude", "problem": "nothing_left"}])
            return plan
        if isinstance(request, DiscoverRequest):
            reverse = [addresses.parse_network(target) for target in request.reverse]
            self._refused(
                [
                    {"field": f"reverse.{index}", "problem": "not_public"}
                    for index, target in enumerate(reverse)
                    if not addresses.is_public(target, allow)
                ],
            )
            if addresses.Plan(reverse).count() > MAX_REVERSE_ADDRESSES:
                raise RunnerError(422, "too_many_targets")
            return None
        if isinstance(request, ProbeRequest):
            fields = []
            for index, target in enumerate(request.targets):
                for position, text in enumerate(target.addresses):
                    network = addresses.parse_network(text)
                    if not addresses.is_public(network, allow):
                        fields.append({"field": f"targets.{index}.addresses.{position}", "problem": "not_public"})
            self._refused(fields)
            return None
        raise RunnerError(422, "invalid_request")

    def _timeout(self, request: JobRequest) -> int:
        chosen = request.options.timeout_seconds
        if isinstance(request, ScanRequest):
            return chosen or self.settings.scan_timeout
        if isinstance(request, DiscoverRequest):
            return chosen or self.settings.discover_timeout
        return chosen or self.settings.probe_timeout

    # --- A job's life ---------------------------------------------------------------

    async def start(self, request: JobRequest) -> Job:
        plan = self.check(request)
        async with self._admission:
            if self.active_count() >= self.settings.max_concurrent:
                raise RunnerError(429, "busy")
            if len(self.jobs) >= self.settings.max_jobs:
                raise RunnerError(429, "too_many_jobs")
            job_id = uuid.uuid4().hex
            job = Job(
                id=job_id,
                kind=request.kind,
                profile=getattr(request, "profile", None),
                dir=self.settings.work_dir / job_id,
                timeout=self._timeout(request),
            )
            try:
                _create_job_dir(job)
            except OSError as error:
                remove_tree(job.dir)
                logger.error("job %s: its directory could not be created (%s)", job.id, type(error).__name__)
                raise RunnerError(500, "internal") from None
            self.jobs[job.id] = job
            job.task = asyncio.create_task(self._run(job, request, plan), name=f"job-{job.id}")
        return job

    async def delete(self, job_id: str) -> None:
        """Cancel the job if it is still running, then forget it and delete its files."""
        job = self.get(job_id)
        if job.status is JobStatus.RUNNING:
            job.cancel_requested = True
            if job.task and not job.task.done():
                job.task.cancel()
                await asyncio.gather(job.task, return_exceptions=True)
        self.jobs.pop(job.id, None)
        await asyncio.to_thread(remove_tree, job.dir)

    async def reap(self, now: float | None = None) -> int:
        """Forget finished jobs older than EASM_JOB_TTL_SECONDS and delete their files."""
        now = time.monotonic() if now is None else now
        expired = [
            job
            for job in self.jobs.values()
            if job.status is not JobStatus.RUNNING
            and job.finished_monotonic is not None
            and now - job.finished_monotonic >= self.settings.job_ttl
        ]
        for job in expired:
            self.jobs.pop(job.id, None)
            await asyncio.to_thread(remove_tree, job.dir)
        return len(expired)

    async def _reap_forever(self) -> None:
        while True:
            await asyncio.sleep(REAP_INTERVAL_SECONDS)
            try:
                await self.reap()
            except Exception as error:  # noqa: BLE001 - the reaper must outlive one bad pass
                logger.error("reaper: %s", type(error).__name__)

    def _finish(self, job: Job, status: JobStatus, code: str | None) -> None:
        if job.status is not JobStatus.RUNNING:
            return
        job.status = status
        job.error_code = code
        job.finished_at = _now()
        job.finished_monotonic = time.monotonic()
        job.progress = {}
        logger.info("job %s: %s%s", job.id, status.value, f" ({code})" if code else "")

    def _summary(self, job: Job, context: JobContext, status: JobStatus, code: str | None) -> dict:
        return {
            "schema": SCHEMA,
            "type": "summary",
            "job_id": job.id,
            "kind": job.kind,
            "profile": job.profile,
            "status": status.value,
            "runner_version": __version__,
            "started_at": iso(job.started_at),
            "finished_at": stamp(),
            "records": job.records,
            "warnings": [{"code": key, "count": count} for key, count in sorted(job.warnings.items())],
            "error": {"code": code, "message": MESSAGES[code]} if code else None,
            **context.details,
        }

    async def _run(self, job: Job, request: JobRequest, plan: addresses.Plan | None) -> None:
        job.started_at = _now()
        context = JobContext(self, job, plan)
        status, code = JobStatus.COMPLETED, None
        try:
            try:
                await asyncio.wait_for(self.runners[job.kind](context, request), job.timeout)
            except TimeoutError:
                status, code = (JobStatus.PARTIAL if job.units_done else JobStatus.FAILED), "timeout"
            except JobFailure as failure:
                status, code = (JobStatus.PARTIAL if job.units_done else JobStatus.FAILED), failure.code
            context.close(finished_units_only=status is not JobStatus.COMPLETED)
            if status in WITH_RESULT:
                await asyncio.to_thread(_write_result, job, self._summary(job, context, status, code))
            # Before the job reads as finished: its tools' files are gone once it says so.
            await asyncio.to_thread(_clean_job_dir, job)
            self._finish(job, status, code)
        except asyncio.CancelledError:
            context.close()
            self._finish(job, JobStatus.CANCELLED, "cancelled")
            raise
        except Exception as error:  # noqa: BLE001 - a job must always end in a final state
            logger.error("job %s: runner error (%s)", job.id, type(error).__name__)
            context.close()
            if job.process is not None:
                await terminate(job.process)
            self._finish(job, JobStatus.FAILED, "internal")
        finally:
            await asyncio.to_thread(_clean_job_dir, job)
