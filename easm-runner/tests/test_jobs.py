"""The job manager on its own, with stand-in runners instead of tools."""

import asyncio
import json
import os
import time
from types import SimpleNamespace

import pytest

from runner.errors import RunnerError
from runner.jobs import JobFailure
from runner.jobs import JobManager
from runner.jobs import JobStatus
from runner.jobs import prepare_work_dir
from runner.models import ProbeRequest
from runner.models import ScanRequest
from runner.pd_output import web_record
from runner.probe import ProbeJob
from tests.support import make_settings
from tests.support import make_toolchain


def scan_request(**fields):
    return ScanRequest(kind="scan", profile="daily", targets=fields.pop("targets", ["192.0.2.10"]), **fields)


async def finished(manager, job, timeout=5):
    deadline = time.monotonic() + timeout
    while job.status is JobStatus.RUNNING:
        if time.monotonic() > deadline:
            raise AssertionError("job never finished")
        await asyncio.sleep(0.01)


def manager_with(tmp_path, runner, **changes):
    settings = make_settings(tmp_path, **changes)
    return JobManager(settings, make_toolchain(settings), {"scan": runner})


def run(coroutine):
    return asyncio.run(coroutine)


def test_a_job_that_finishes_some_units_before_failing_is_partial(tmp_path):
    async def runner(ctx, _request):
        ctx.write({"type": "host", "address": "192.0.2.10"})
        ctx.unit_done()
        ctx.write({"type": "host", "address": "192.0.2.11"})
        raise JobFailure("nmap_failed")

    async def main():
        manager = manager_with(tmp_path, runner)
        await manager.startup()
        job = await manager.start(scan_request())
        await finished(manager, job)
        lines = manager.result_path(job).read_text().splitlines()
        await manager.shutdown()
        return job, lines

    job, lines = run(main())
    assert (job.status, job.error_code) == (JobStatus.PARTIAL, "nmap_failed")
    summary = json.loads(lines[0])
    assert (summary["status"], summary["error"]["code"]) == ("partial", "nmap_failed")
    # A partial result is exactly its finished units: the record written after the last one is left out.
    assert [json.loads(line)["address"] for line in lines[1:]] == ["192.0.2.10"]
    assert summary["records"] == job.records == 1


def test_a_job_that_fails_before_any_unit_has_no_result(tmp_path):
    async def runner(_ctx, _request):
        raise JobFailure("tool_failed")

    async def main():
        manager = manager_with(tmp_path, runner)
        await manager.startup()
        job = await manager.start(scan_request())
        await finished(manager, job)
        with pytest.raises(RunnerError) as refused:
            manager.with_result(job.id)
        await manager.shutdown()
        return job, refused.value

    job, refused = run(main())
    assert (job.status, job.error_code) == (JobStatus.FAILED, "tool_failed")
    assert (refused.status_code, refused.code) == (409, "not_ready")
    assert not (job.dir / "result.ndjson").exists()


def test_an_unexpected_error_ends_the_job_as_internal(tmp_path, caplog):
    async def runner(_ctx, _request):
        raise KeyError("192.0.2.10 secret detail")

    async def main():
        manager = manager_with(tmp_path, runner)
        await manager.startup()
        job = await manager.start(scan_request())
        await finished(manager, job)
        await manager.shutdown()
        return job

    job = run(main())
    assert (job.status, job.error_code) == (JobStatus.FAILED, "internal")
    # The log names the error's class, never its text.
    assert "secret detail" not in caplog.text
    assert "KeyError" in caplog.text


def test_a_job_past_its_time_is_stopped(tmp_path):
    async def runner(ctx, _request):
        ctx.write({"type": "host"})
        ctx.unit_done()
        await asyncio.sleep(60)

    async def main():
        manager = manager_with(tmp_path, runner, scan_timeout=1)
        await manager.startup()
        job = await manager.start(scan_request())
        await finished(manager, job)
        await manager.shutdown()
        return job

    job = run(main())
    assert (job.status, job.error_code) == (JobStatus.PARTIAL, "timeout")


def test_finished_jobs_are_forgotten_after_their_ttl(tmp_path):
    async def runner(_ctx, _request):
        return None

    async def main():
        manager = manager_with(tmp_path, runner, job_ttl=300)
        await manager.startup()
        job = await manager.start(scan_request())
        await finished(manager, job)
        kept = await manager.reap(job.finished_monotonic + 299)
        reaped = await manager.reap(job.finished_monotonic + 300)
        await manager.shutdown()
        return job, kept, reaped, manager

    job, kept, reaped, manager = run(main())
    assert (kept, reaped) == (0, 1)
    assert job.id not in manager.jobs
    assert not job.dir.exists()


def test_shutdown_cancels_running_jobs(tmp_path):
    async def runner(_ctx, _request):
        await asyncio.sleep(60)

    async def main():
        manager = manager_with(tmp_path, runner)
        await manager.startup()
        job = await manager.start(scan_request())
        await asyncio.sleep(0.05)
        await manager.shutdown()
        return job

    job = run(main())
    assert (job.status, job.error_code) == (JobStatus.CANCELLED, "cancelled")


def test_the_work_directory_is_emptied_of_the_runners_own_entries_only(tmp_path):
    work = tmp_path / "work"
    (work / ("a" * 32) / "home").mkdir(parents=True)
    (work / ("b" * 32)).write_text("x")
    (work / "keep-me").mkdir()
    (work / "notes.txt").write_text("x")
    prepare_work_dir(work)
    assert sorted(entry.name for entry in work.iterdir()) == ["keep-me", "notes.txt"]
    assert oct(os.stat(work).st_mode & 0o777) == "0o700"


def test_a_work_directory_the_runner_cant_use_stops_it_with_a_reason(tmp_path, caplog):
    blocked = tmp_path / "work"
    blocked.write_text("a file where the directory should be")
    manager = manager_with(tmp_path, None, work_dir=blocked)
    with pytest.raises(OSError):
        asyncio.run(manager.startup())
    assert "EASM_WORK_DIR=/tmp/easm" in caplog.text


def test_job_files_are_private(tmp_path):
    async def runner(ctx, _request):
        path = ctx.write_lines("targets", ["192.0.2.10"])
        assert oct(os.stat(path).st_mode & 0o777) == "0o600"
        assert path.parent.name == "in"
        assert path.name == "targets-1.txt"
        for folder in ("home", "in", "out"):
            assert oct(os.stat(ctx.job.dir / folder).st_mode & 0o777) == "0o700"

    async def main():
        manager = manager_with(tmp_path, runner)
        await manager.startup()
        job = await manager.start(scan_request())
        await finished(manager, job)
        await manager.shutdown()
        return job

    job = run(main())
    assert job.status is JobStatus.COMPLETED, job.error_code


def test_a_result_path_outside_the_work_directory_is_refused(tmp_path):
    settings = make_settings(tmp_path)
    manager = JobManager(settings, make_toolchain(settings), {})
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "result.ndjson").write_text("{}")
    settings.work_dir.mkdir()
    os.symlink(outside, settings.work_dir / ("c" * 32))
    job = SimpleNamespace(id="c" * 32)
    with pytest.raises(RunnerError):
        manager.result_path(job)


def probe_job(targets, http_ports):
    written = []
    request = ProbeRequest(kind="probe", targets=targets, http_ports=http_ports, tls_ports=[])
    ctx = SimpleNamespace(toolchain=SimpleNamespace(tools={}), write=written.append)
    return ProbeJob(ctx, request), written


def test_web_records_are_one_per_name_and_asked_for_port():
    job, written = probe_job([{"name": "www.example.com", "addresses": ["192.0.2.10"]}], [80, 443])
    www, moved = "www.example.com", "moved.example.com"
    httpx = [
        # 443's plain-HTTP fallback, reported as port 80, before port 80's own answer.
        {**web_record(www, 80, "timeout")},
        {**web_record(www, 80, "ok"), "status_code": 200},
        {**web_record(www, 8443, "ok")},
        {**web_record(moved, 80, "not_allowed")},
        {**web_record("other.example.com", 443, "ok")},
    ]
    every = {(name, port) for name in (www, moved) for port in (80, 443)}

    def said():
        return [(record["name"], record["port"], record["status"]) for record in written]

    # A name that led nowhere httpx may connect to is left to be asked again, on every port.
    assert job.write_web(httpx, every) == {(moved, 80), (moved, 443)}
    assert said() == [(www, 80, "ok"), (www, 443, "no_answer")]
    assert job.counts == {"web": 2, "web_ok": 1, "tls": 0, "tls_ok": 0}

    # The last look says what it says.
    written.clear()
    assert job.write_web(httpx, every, last=True) == set()
    assert said() == [(www, 80, "ok"), (moved, 80, "not_allowed"), (moved, 443, "not_allowed"), (www, 443, "no_answer")]


def test_a_name_that_led_elsewhere_on_one_port_only_is_asked_again_on_that_port():
    job, written = probe_job([{"name": "files.example.com", "addresses": ["192.0.2.10"]}], [80, 443])
    files = "files.example.com"
    httpx = [{**web_record(files, 443, "ok")}, {**web_record(files, 80, "not_allowed")}]
    assert job.write_web(httpx, {(files, 80), (files, 443)}) == {(files, 80)}
    assert [(record["port"], record["status"]) for record in written] == [(443, "ok")]
