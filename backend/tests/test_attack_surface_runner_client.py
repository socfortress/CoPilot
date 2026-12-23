"""CoPilot's client for copilot-easm, the external attack surface runner (#1468).

Pinned here: nothing is sent without a token of at least 32 characters or to a URL with a user,
query or fragment; every runner failure becomes a reason of CoPilot's (a runner's 401 is
``token_rejected``, never passed on), and a refusal keeps only the fields and kinds of problem it
named; a compressed body is refused before it is inflated; bodies are capped; a job id that isn't
the runner's shape never reaches a URL; answers are copied field by field; a result is read only in
the schema CoPilot knows, its records one line at a time whatever the chunks, an oversized record
skipped and counted, and a result cut short is never taken for complete.
"""

import asyncio
import gzip
import json

import httpx
import pytest

from app.attack_surface.services import runner_client
from app.attack_surface.services.runner_client import RunnerClient
from app.attack_surface.services.runner_client import RunnerError

TOKEN = "k" * 32
JOB_ID = "0123456789abcdef0123456789abcdef"
OTHER_JOB_ID = "fedcba9876543210fedcba9876543210"


def client(handler, token=TOKEN, url="http://runner.test") -> RunnerClient:
    return RunnerClient(url, token, transport=httpx.MockTransport(handler))


def call(coroutine_factory, handler, **kwargs):
    async def inner():
        async with client(handler, **kwargs) as runner:
            return await coroutine_factory(runner)

    return asyncio.run(inner())


def reason(coroutine_factory, handler, **kwargs) -> RunnerError:
    with pytest.raises(RunnerError) as error:
        call(coroutine_factory, handler, **kwargs)
    return error.value


def job_answer(**changes):
    answer = {
        "job_id": JOB_ID,
        "kind": "scan",
        "profile": "daily",
        "status": "running",
        "created_at": "2026-12-18T01:02:03Z",
        "started_at": "2026-12-18T01:02:04Z",
        "finished_at": None,
        "timeout_seconds": 172800,
        "progress": {"chunk": 2, "chunks": 3, "family": 4, "step": "syn", "percent": 41.27},
        "records": 12,
        "warnings": [{"code": "too_many_open_ports", "count": 1}],
        "error": None,
    }
    answer.update(changes)
    return answer


def summary(**changes):
    line = {
        "schema": runner_client.SCHEMA,
        "type": "summary",
        "job_id": JOB_ID,
        "kind": "scan",
        "profile": "daily",
        "status": "completed",
        "runner_version": "0.1.0",
        "records": 2,
        "warnings": [],
        "error": None,
        "counts": {"hosts_up": 1},
    }
    line.update(changes)
    return line


def ndjson(*lines) -> bytes:
    return b"".join((json.dumps(line).encode() if not isinstance(line, bytes) else line) + b"\n" for line in lines)


HOST = {"type": "host", "address": "203.0.113.10", "family": 4, "state": "up", "ports": []}
NAME = {"type": "name", "name": "www.example.com", "resolved": True}


def chunked(data: bytes, size: int, fail: Exception = None):
    async def chunks():
        for start in range(0, len(data), size):
            yield data[start : start + size]
        if fail is not None:
            raise fail

    return chunks()


def read_result(handler, job_id=JOB_ID):
    async def inner(runner):
        async with runner.result(job_id) as result:
            records = [record async for record in result.records()]
        return result, records

    return call(inner, handler)


# --- Configuration -------------------------------------------------------------------------------


def test_nothing_is_sent_without_a_long_enough_token():
    sent = []
    error = reason(lambda r: r.health(), lambda request: sent.append(request) or httpx.Response(200), token="short")
    assert error.reason == "not_configured" and sent == []


@pytest.mark.parametrize("url", ["ftp://runner", "http://user:pass@runner", "http://runner?x=1", "http://runner#f", "runner:8080", ""])
def test_a_runner_url_with_more_than_a_host_is_refused(url, monkeypatch):
    monkeypatch.setenv(runner_client.URL_ENV, url)
    monkeypatch.setenv(runner_client.TOKEN_ENV, TOKEN)
    found = RunnerClient.from_env()
    if url:
        assert found.problem() == "bad_url"
    else:
        assert found.base_url == runner_client.DEFAULT_URL  # unset: the compose service
        assert found.problem() is None
    assert runner_client.runner_configured() is (found.problem() is None)
    asyncio.run(found.__aexit__(None, None, None))


@pytest.mark.parametrize(("token", "configured"), [(TOKEN, True), (f" {TOKEN} ", True), ("short", False), ("", False)])
def test_a_runner_is_configured_once_it_has_a_long_enough_token(token, configured, monkeypatch):
    monkeypatch.delenv(runner_client.URL_ENV, raising=False)
    monkeypatch.setenv(runner_client.TOKEN_ENV, token)
    assert runner_client.runner_configured() is configured


def test_the_token_is_sent_and_bodies_are_asked_for_uncompressed():
    seen = {}

    def handler(request):
        seen.update(request.headers)
        seen["url"] = str(request.url)
        return httpx.Response(200, json=job_answer())

    call(lambda r: r.job(JOB_ID), handler, url="https://scanner.example.net:8443/easm/")
    assert seen["authorization"] == f"Bearer {TOKEN}"
    assert seen["accept-encoding"] == "identity"
    assert seen["url"] == f"https://scanner.example.net:8443/easm/v1/jobs/{JOB_ID}"


# --- Failures ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "code", "expected"),
    [
        (401, "unauthorized", "token_rejected"),
        (503, "not_configured", "runner_not_configured"),
        (503, None, "bad_response"),
        (429, "busy", "busy"),
        (429, "too_many_jobs", "full"),
        (404, "not_found", "not_found"),
        (409, "not_ready", "not_ready"),
        (409, None, "refused"),
        (422, "refused_target", "refused"),
        (422, "too_many_targets", "refused"),
        (400, "invalid_request", "refused"),
        (500, "internal", "bad_response"),
        (502, None, "bad_response"),
        (302, None, "bad_response"),
    ],
)
def test_every_runner_failure_has_a_reason_of_copilot_s(status, code, expected):
    def handler(request):
        headers = {"location": "http://elsewhere.test/"} if status == 302 else {}
        return httpx.Response(status, json={"detail": "x", "code": code} if code else None, headers=headers)

    error = reason(lambda r: r.job(JOB_ID), handler)
    assert error.reason == expected and error.code == code and error.status == status
    assert error.message == runner_client.REASONS[expected]


def test_a_refusal_keeps_only_well_formed_fields_and_problems():
    fields = [
        {"field": "targets.3", "problem": "not_public"},
        {"field": "options.max_rate", "problem": "less_than_equal"},
        {"field": "targets.0 or 203.0.113.9", "problem": "not_public"},
        {"field": "targets.1", "problem": "Not a public address: 10.0.0.1"},
        {"field": "targets.2"},
        "targets.4",
    ] + [{"field": f"targets.{n}", "problem": "not_public"} for n in range(100)]
    error = reason(
        lambda r: r.start_job({"kind": "scan"}),
        lambda request: httpx.Response(422, json={"code": "refused_target", "fields": fields}),
    )
    assert error.reason == "refused" and error.code == "refused_target"
    assert error.fields[:2] == [
        {"field": "targets.3", "problem": "not_public"},
        {"field": "options.max_rate", "problem": "less_than_equal"},
    ]
    assert all(" " not in entry["field"] for entry in error.fields)
    assert len(error.fields) <= runner_client.MAX_FIELDS


@pytest.mark.parametrize("failure", [httpx.ConnectError("no route"), httpx.ConnectTimeout("slow"), httpx.ReadTimeout("slow")])
def test_a_runner_that_doesnt_answer_is_unreachable_or_slow(failure):
    def handler(request):
        raise failure

    error = reason(lambda r: r.health(), handler)
    assert error.reason == ("timeout" if isinstance(failure, httpx.TimeoutException) else "unreachable")


def test_a_compressed_body_is_refused_before_it_is_inflated():
    bomb = gzip.compress(json.dumps(job_answer()).encode())
    error = reason(lambda r: r.job(JOB_ID), lambda request: httpx.Response(200, content=bomb, headers={"content-encoding": "gzip"}))
    assert error.reason == "bad_response"


def test_a_body_over_its_cap_is_refused(monkeypatch):
    monkeypatch.setattr(runner_client, "MAX_JSON_BYTES", 64)
    error = reason(lambda r: r.job(JOB_ID), lambda request: httpx.Response(200, json=job_answer()))
    assert error.reason == "bad_response"


@pytest.mark.parametrize("job_id", ["../health", "ABCDEF0123456789ABCDEF0123456789", "0123", "", JOB_ID + "\n", None])
def test_a_job_id_that_isnt_the_runners_never_reaches_a_url(job_id):
    sent = []
    error = reason(lambda r: r.job(job_id), lambda request: sent.append(request) or httpx.Response(200, json=job_answer()))
    assert error.reason == "not_found" and sent == []


# --- Jobs ----------------------------------------------------------------------------------------


def test_a_job_is_read_field_by_field():
    answer = job_answer(
        progress={"chunk": 2, "chunks": 3, "family": 4, "step": "syn", "percent": 41.27, "note": "<b>x</b>"},
        warnings=[{"code": "too_many_open_ports", "count": 1}, {"code": "Bad Code", "count": 3}, {"code": "names_capped", "count": 0}],
        extra={"anything": True},
    )
    job = call(lambda r: r.job(JOB_ID), lambda request: httpx.Response(200, json=answer))
    assert (job.job_id, job.kind, job.profile, job.status) == (JOB_ID, "scan", "daily", "running")
    assert job.created_at.isoformat() == "2026-12-18T01:02:03" and job.created_at.tzinfo is None
    assert job.finished_at is None and job.timeout_seconds == 172800 and job.records == 12
    assert job.progress == {"step": "syn", "chunk": 2, "chunks": 3, "family": 4, "percent": 41.3}
    assert job.warnings == {"too_many_open_ports": 1}
    assert not job.finished and not job.has_result


@pytest.mark.parametrize(
    "changes",
    [
        {"job_id": OTHER_JOB_ID},
        {"job_id": "x"},
        {"kind": "exploit"},
        {"status": "done"},
        {"profile": "hourly"},
        {"profile": None},
        {"kind": "probe", "profile": "daily"},
    ],
)
def test_a_job_answer_out_of_shape_is_a_bad_response(changes):
    error = reason(lambda r: r.job(JOB_ID), lambda request: httpx.Response(200, json=job_answer(**changes)))
    assert error.reason == "bad_response"


def test_a_failed_job_carries_its_code():
    answer = job_answer(status="failed", error={"code": "no_raw_socket", "message": "whatever the runner says"})
    job = call(lambda r: r.job(JOB_ID), lambda request: httpx.Response(200, json=answer))
    assert job.finished and not job.has_result and job.error_code == "no_raw_socket"
    assert job.error_code in runner_client.JOB_ERRORS


def test_starting_a_job_posts_the_body_and_checks_the_answer():
    seen = {}

    def handler(request):
        seen["method"], seen["path"], seen["body"] = request.method, request.url.path, json.loads(request.content)
        return httpx.Response(202, json=job_answer(kind="discover", profile=None))

    body = {"kind": "discover", "domains": ["example.com"]}
    job = call(lambda r: r.start_job(body), handler)
    assert seen == {"method": "POST", "path": "/v1/jobs", "body": body} and job.kind == "discover"
    error = reason(lambda r: r.start_job({"kind": "scan"}), handler)
    assert error.reason == "bad_response"


@pytest.mark.parametrize(("status", "raises"), [(204, False), (404, False), (500, True)])
def test_deleting_a_job_the_runner_no_longer_holds_is_done(status, raises):
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        return httpx.Response(status, json={"detail": "x", "code": "not_found"} if status == 404 else None)

    if raises:
        assert reason(lambda r: r.delete_job(JOB_ID), handler).reason == "bad_response"
    else:
        assert call(lambda r: r.delete_job(JOB_ID), handler) is None
    assert seen == [("DELETE", f"/v1/jobs/{JOB_ID}")]


# --- Health --------------------------------------------------------------------------------------


def health_answer(**changes):
    answer = {
        "status": "ok",
        "runner_version": "0.1.0",
        "schema": runner_client.SCHEMA,
        "nmap": {"version": "7.993", "raw_mode": "capability"},
        "tools": {"subfinder": "2.17.0", "dnsx": "1.3.1", "cdncheck": "1.4.0", "httpx": "1.13.1", "tlsx": "unknown", "evil": "1.0"},
        "warnings": ["nmap_untested_version"],
        "profiles": ["daily", "weekly", "udp"],
        "packet_budget": 300,
        "max_concurrent": 2,
        "process_rate": 150,
        "running": 1,
        "jobs": 3,
        "user_agent": "CoPilot-EASM/0.1.0 (authorised external attack surface scan)",
        "public_addresses": ["203.0.113.250", "2001:db8::250", "not an address"],
        "resolvers": ["192.0.2.53"],
        "sources": {"default": ["crtsh", "scanmalware", "commoncrawl"], "opt_in": ["rapiddns", "anubis", "thc", "crtname", "shodanct"]},
    }
    answer.update(changes)
    return answer


def test_health_is_read_field_by_field():
    health = call(lambda r: r.health(), lambda request: httpx.Response(200, json=health_answer()))
    assert health.schema_supported and health.runner_version == "0.1.0"
    assert (health.nmap_version, health.raw_mode) == ("7.993", "capability")
    assert health.tools == {"subfinder": "2.17.0", "dnsx": "1.3.1", "cdncheck": "1.4.0", "httpx": "1.13.1", "tlsx": "unknown"}
    assert health.warnings == ["nmap_untested_version"] and health.warnings[0] in runner_client.HEALTH_WARNINGS
    assert health.profiles == ["daily", "weekly", "udp"]
    assert (health.packet_budget, health.max_concurrent, health.process_rate, health.running, health.jobs) == (300, 2, 150, 1, 3)
    assert health.public_addresses == ["203.0.113.250", "2001:db8::250"]
    assert health.default_sources == ["crtsh", "scanmalware", "commoncrawl"]
    assert health.opt_in_sources == ["rapiddns", "anubis", "thc", "crtname"]


@pytest.mark.parametrize(
    ("changes", "check"),
    [
        ({"schema": "copilot-easm.result.v2"}, lambda h: not h.schema_supported),
        ({"nmap": {"version": "7.993; rm -rf /", "raw_mode": "setuid"}}, lambda h: h.nmap_version is None and h.raw_mode is None),
        ({"user_agent": 'Bad "agent"\n'}, lambda h: h.user_agent is None),
        ({"warnings": ["Nmap is old!", "plain_nmap_has_capabilities"]}, lambda h: h.warnings == ["plain_nmap_has_capabilities"]),
        ({"running": -1, "jobs": True}, lambda h: h.running == 0 and h.jobs == 0),
    ],
)
def test_health_drops_what_isnt_in_shape(changes, check):
    assert check(call(lambda r: r.health(), lambda request: httpx.Response(200, json=health_answer(**changes))))


def test_a_value_with_a_final_newline_isnt_in_shape():
    """A pattern's ``$`` also matches just before a final newline."""
    started = reason(lambda r: r.start_job({"kind": "scan"}), lambda request: httpx.Response(202, json=job_answer(job_id=JOB_ID + "\n")))
    assert started.reason == "bad_response"
    answer = job_answer(
        status="failed",
        error={"code": "timeout\n"},
        warnings=[{"code": "names_capped\n", "count": 1}],
        progress={"step": "syn\n"},
    )
    job = call(lambda r: r.job(JOB_ID), lambda request: httpx.Response(200, json=answer))
    assert job.error_code is None and job.warnings == {} and job.progress == {}
    answer = health_answer(runner_version="0.1.0\n", user_agent="CoPilot-EASM/0.1.0\n", warnings=["nmap_untested_version\n"])
    health = call(lambda r: r.health(), lambda request: httpx.Response(200, json=answer))
    assert health.runner_version is None and health.user_agent is None and health.warnings == []


def test_a_health_answer_that_isnt_ok_is_a_bad_response():
    error = reason(lambda r: r.health(), lambda request: httpx.Response(200, json=health_answer(status="starting")))
    assert error.reason == "bad_response"


# --- Results -------------------------------------------------------------------------------------


@pytest.mark.parametrize("size", [1, 7, 64, 1 << 20])
def test_a_result_is_its_summary_then_its_records_whatever_the_chunks(size):
    body = ndjson(summary(), HOST, b"", NAME)

    def handler(request):
        assert request.url.path == f"/v1/jobs/{JOB_ID}/result"
        return httpx.Response(200, content=chunked(body, size), headers={"content-type": "application/x-ndjson"})

    result, records = read_result(handler)
    assert result.summary["counts"] == {"hosts_up": 1} and result.status == "completed"
    assert records == [HOST, NAME]
    assert (result.read, result.skipped, result.expected) == (2, 0, 2)


def test_a_long_result_in_hand_gives_the_event_loop_a_turn_now_and_then():
    """A result already read whole (a fast network, a local runner) never waits for its lines: without a turn
    every 100 records, nothing else in the backend would run until the last one."""
    body = ndjson(summary(records=250), *[HOST] * 250)
    read, seen = [], []

    async def inner(runner):
        async def watch():
            while True:
                seen.append(len(read))
                await asyncio.sleep(0)

        watcher = asyncio.create_task(watch())
        await asyncio.sleep(0)
        async with runner.result(JOB_ID) as result:
            async for record in result.records():
                read.append(record)
        watcher.cancel()

    call(inner, lambda request: httpx.Response(200, content=chunked(body, len(body))))
    assert len(read) == 250
    assert {99, 199} <= set(seen) and not {n for n in seen if 0 < n < 250} - {99, 199}


def test_a_last_record_without_its_newline_is_read():
    body = ndjson(summary(), HOST) + json.dumps(NAME).encode()
    _, records = read_result(lambda request: httpx.Response(200, content=chunked(body, 5)))
    assert records == [HOST, NAME]


def test_an_oversized_record_is_skipped_and_counted_never_held(monkeypatch):
    monkeypatch.setattr(runner_client, "MAX_RECORD_BYTES", 256)
    huge = {"type": "host", "address": "203.0.113.11", "ports": ["x" * 2000]}
    body = ndjson(summary(records=3), HOST, huge, NAME)
    result, records = read_result(lambda request: httpx.Response(200, content=chunked(body, 100)))
    assert records == [HOST, NAME]
    assert (result.read, result.skipped) == (2, 1)


def test_an_oversized_last_record_without_its_newline_is_skipped(monkeypatch):
    monkeypatch.setattr(runner_client, "MAX_RECORD_BYTES", 256)
    body = ndjson(summary(), HOST) + json.dumps({"type": "host", "pad": "x" * 2000}).encode()
    result, records = read_result(lambda request: httpx.Response(200, content=chunked(body, 64)))
    assert records == [HOST] and result.skipped == 1


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (ndjson(summary(records=3), HOST, NAME), "bad_response"),  # cut short
        (ndjson(summary(records=1), HOST, NAME), "bad_response"),  # more than it said
        (ndjson(summary(), HOST, b"not json"), "bad_response"),
        (ndjson(summary(), HOST, ["a", "list"]), "bad_response"),
        (ndjson(summary(), HOST, {"no": "type"}), "bad_response"),
        (ndjson(summary(), HOST, summary()), "bad_response"),
        (ndjson(summary(schema="copilot-easm.result.v2"), HOST, NAME), "wrong_schema"),
        (ndjson(summary(schema="something-else"), HOST, NAME), "bad_response"),
        (ndjson(summary(job_id=OTHER_JOB_ID), HOST, NAME), "bad_response"),
        (ndjson(summary(type="host"), HOST, NAME), "bad_response"),
        (ndjson(summary(status="failed"), HOST, NAME), "bad_response"),
        (ndjson(summary(records=-1)), "bad_response"),
        (b"", "bad_response"),
    ],
)
def test_a_result_that_isnt_whole_or_in_shape_is_never_taken_for_complete(body, expected):
    error = reason(lambda r: _drain(r), lambda request: httpx.Response(200, content=chunked(body, 9)))
    assert error.reason == expected


async def _drain(runner):
    async with runner.result(JOB_ID) as result:
        return [record async for record in result.records()]


def test_a_summary_over_its_cap_is_a_bad_response(monkeypatch):
    monkeypatch.setattr(runner_client, "MAX_SUMMARY_BYTES", 128)
    body = ndjson(summary(passes=["x" * 500]), HOST, NAME)
    assert reason(_drain, lambda request: httpx.Response(200, content=chunked(body, 50))).reason == "bad_response"


@pytest.mark.parametrize(("failure", "expected"), [(httpx.ReadError("reset"), "unreachable"), (httpx.ReadTimeout("slow"), "timeout")])
def test_a_result_that_breaks_off_is_unreachable_or_slow(failure, expected):
    body = ndjson(summary(), HOST, NAME)
    error = reason(_drain, lambda request: httpx.Response(200, content=chunked(body[: len(body) - 30], 16, fail=failure)))
    assert error.reason == expected


@pytest.mark.parametrize(("status", "code", "expected"), [(409, "not_ready", "not_ready"), (404, "not_found", "not_found")])
def test_a_result_the_runner_cant_give_says_why(status, code, expected):
    error = reason(_drain, lambda request: httpx.Response(status, json={"detail": "x", "code": code}))
    assert error.reason == expected


def test_a_compressed_result_is_refused():
    body = gzip.compress(ndjson(summary(), HOST, NAME))
    error = reason(_drain, lambda request: httpx.Response(200, content=body, headers={"content-encoding": "gzip"}))
    assert error.reason == "bad_response"


def test_a_long_record_in_small_chunks_is_read_in_linear_time():
    big = {"type": "host", "address": "203.0.113.12", "ports": ["p" * 100] * 20000}
    body = ndjson(summary(records=1), big)
    _, records = read_result(lambda request: httpx.Response(200, content=chunked(body, 512)))
    assert records == [big]
