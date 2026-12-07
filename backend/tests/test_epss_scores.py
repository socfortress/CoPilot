"""The EPSS scores CoPilot keeps (#1424), and the two lookups that answer from them.

Pinned here:
- a pull counts only when it is complete: every page of one day, as many scores as FIRST says it has.
  A page that fails, a total that changes mid-pull, another day's rows, a score that isn't one or a
  day still being published leave the scores as they were, and store nothing;
- FIRST is asked by date, newest first, for days CoPilot doesn't have; a day that isn't out is one request;
- a restart, and another replica, read the file in MinIO instead of asking FIRST;
- MinIO being down costs nothing but that: the scores in memory stay;
- a CVE EPSS doesn't know has no score, which isn't 0;
- ``EPSS_ENABLED=false`` asks nobody anything.

No network: FIRST is an httpx MockTransport, MinIO a dict.

Run with: cd backend && python -m pytest tests/test_epss_scores.py
"""

import asyncio
import os
from datetime import date
from types import SimpleNamespace

import httpx
import pytest
from miniopy_async.error import S3Error

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

from app.schedulers.services.refresh_epss_scores import (  # noqa: E402
    refresh_epss_scores,
)
from app.threat_intel.schema.epss import EpssThreatIntelRequest  # noqa: E402
from app.threat_intel.services import epss  # noqa: E402
from app.threat_intel.services import epss_scores as svc  # noqa: E402

READ_IF_CHANGED = svc._read_if_changed  # conftest replaces it: here MinIO is fake, so the real one runs
TODAY = date(2026, 12, 6)


def scores_of(count: int, start: int = 1):
    """CVE-2024-0001 → 0.00001, CVE-2024-0002 → 0.00002, …"""
    return [(f"CVE-2024-{n:04d}", n / 100_000, n / 100_000) for n in range(start, start + count)]


class First:
    """FIRST's API: days of scores, 10 a page here."""

    def __init__(self, **days):
        self.days = {day.replace("_", "-").lstrip("d"): rows for day, rows in days.items()}
        self.asked = []
        self.change = lambda request, body: None

    def handle(self, request: httpx.Request) -> httpx.Response:
        params = request.url.params
        day, offset, limit = params["date"], int(params["offset"]), int(params["limit"])
        self.asked.append((day, offset))
        if not self.days.get(day):
            return httpx.Response(422, json={"status-code": 422, "message": "listNoResults"})
        rows = self.days[day]
        page = [{"cve": cve, "epss": f"{e:.9f}", "percentile": f"{p:.9f}", "date": day} for cve, e, p in rows[offset : offset + limit]]
        body = {"status-code": 200, "total": len(rows), "data": page}
        answer = self.change(request, body)
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=body)


class Minio:
    """The one file CoPilot keeps, behind miniopy_async's client."""

    def __init__(self):
        self.files = {}
        self.reads = 0
        self.down = False

    async def session(self):
        if self.down:
            raise ConnectionRefusedError("minio:9000")
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def bucket(self, name):
        await self.session()

    async def stat_object(self, bucket, name):
        if name not in self.files:
            raise S3Error("NoSuchBucket", "The specified bucket does not exist", name, "r", "h", SimpleNamespace())
        return SimpleNamespace(etag=str(len(self.files[name])) + self.files[name][-8:].hex())

    async def get_object(self, bucket, name):
        self.reads += 1

        async def read():
            return self.files[name]

        return SimpleNamespace(read=read, close=lambda: None)

    async def put_object(self, bucket, name, data, length, content_type):
        self.files[name] = data.read()
        assert len(self.files[name]) == length
        return await self.stat_object(bucket, name)


@pytest.fixture
def minio(monkeypatch):
    store = Minio()
    monkeypatch.setattr(svc, "_read_if_changed", READ_IF_CHANGED)
    monkeypatch.setattr(svc, "create_session", store.session)
    monkeypatch.setattr(svc, "create_bucket_if_not_exists", store.bucket)
    monkeypatch.setattr(svc, "PAGE_SIZE", 10)
    monkeypatch.setattr(svc, "MIN_SCORES", 20)
    monkeypatch.setattr(svc, "RETRY_WAITS", (0, 0))
    monkeypatch.setattr(svc, "_today", lambda: TODAY)
    monkeypatch.delenv(svc.ENABLED_ENV, raising=False)
    return store


@pytest.fixture
def first(monkeypatch):
    api = First(d2026_12_06=scores_of(25))
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(api.handle), **kw))
    return api


def run(scenario):
    return asyncio.run(scenario)


def restart():
    """Another process: nothing in memory."""
    svc.forget()


# --- one day's scores -----------------------------------------------------------------------------


def test_a_score_is_looked_up_by_cve_and_an_unknown_cve_has_none():
    scores = svc.EpssScores(
        "2026-12-06",
        {svc.cve_key(cve): (e, p) for cve, e, p in [("CVE-2021-44228", 0.99999, 1.0), ("CVE-2024-0001", 0.0, 0.1)]},
    )
    assert scores.get("CVE-2021-44228") == svc.EpssScore(0.99999, 1.0)
    assert scores.get("CVE-2024-0001").epss == 0.0  # known, and 0
    for unknown in ("CVE-2021-44229", "CVE-2029-0001", "GHSA-xxxx", "", None, "cve-2021-44228 "):
        assert scores.get(unknown) is None
    assert (scores.get("CVE-2021-44228").epss_text, scores.get("CVE-2024-0001").percentile_text) == ("0.999990000", "0.100000000")


def test_five_decimals_survive_the_32_bit_arrays_and_the_file():
    rows = {svc.cve_key(f"CVE-2024-{n}"): (n / 100_000, 1 - n / 100_000) for n in range(10_000, 100_000, 7)}
    kept = svc.EpssScores("2026-12-06", rows)
    again = svc.EpssScores.from_file(kept.to_file())
    assert (again.day, len(again)) == ("2026-12-06", len(rows))
    for key, (score, percentile) in rows.items():
        cve = f"CVE-2024-{key % 10**8}"
        assert kept.get(cve) == again.get(cve) == svc.EpssScore(round(score, 5), round(percentile, 5))


def test_a_long_cve_number_keeps_its_own_score():
    rows = {
        svc.cve_key(cve): (score, score)
        for cve, score in [("CVE-2026-0123", 0.1), ("CVE-2026-123", 0.9), ("CVE-2026-1000123", 0.2)]
        if svc.cve_key(cve)
    }
    again = svc.EpssScores.from_file(svc.EpssScores("2026-12-06", rows).to_file())
    assert (again.get("CVE-2026-0123").epss, again.get("CVE-2026-1000123").epss, again.get("CVE-2026-123")) == (0.1, 0.2, None)


# --- a pull ---------------------------------------------------------------------------------------


def test_a_pull_reads_every_page_of_the_day_and_keeps_it(first, minio):
    async def scenario():
        assert await svc.current() is None
        assert await svc.refresh() == "2026-12-06"
        return await svc.current()

    scores = run(scenario())
    assert (scores.day, len(scores), scores.get("CVE-2024-0025").epss) == ("2026-12-06", 25, 0.00025)
    assert first.asked == [("2026-12-06", 0), ("2026-12-06", 10), ("2026-12-06", 20)]
    assert list(minio.files) == [svc.OBJECT]


def test_a_day_already_held_is_not_asked_for_and_a_new_one_is_one_question(first, minio):
    async def scenario():
        await svc.refresh()
        first.asked.clear()
        assert await svc.refresh() is None
        assert first.asked == []
        svc._today = lambda: date(2026, 12, 7)
        assert await svc.refresh() is None  # not out yet
        assert first.asked == [("2026-12-07", 0)]
        first.days["2026-12-07"] = scores_of(26)
        assert await svc.refresh() == "2026-12-07"
        return await svc.current()

    assert len(run(scenario())) == 26


def test_without_any_scores_the_newest_published_day_is_taken(first, minio):
    first.days = {"2026-12-04": scores_of(22), "2026-12-03": scores_of(21)}
    assert run(svc.refresh()) == "2026-12-04"
    assert first.asked[:2] == [("2026-12-06", 0), ("2026-12-05", 0)]


def test_a_page_that_fails_once_is_asked_for_again(first, minio):
    failed = []

    def change(request, body):
        if request.url.params["offset"] == "10" and not failed:
            failed.append(1)
            return httpx.Response(502, text="Bad Gateway")

    first.change = change
    assert run(svc.refresh()) == "2026-12-06"
    assert first.asked.count(("2026-12-06", 10)) == 2


def _fails(request, body):
    return httpx.Response(502, text="Bad Gateway") if request.url.params["offset"] == "10" else None


def _republished(request, body):
    body["total"] += int(request.url.params["offset"])


def _another_day(request, body):
    body["data"][-1]["date"] = "2026-12-05"


def _not_a_score(request, body):
    body["data"][0]["epss"] = "nan"


def _repeats(request, body):
    if request.url.params["offset"] == "10":
        body["data"] = [{**row, "cve": "CVE-2024-0001"} for row in body["data"]]


def _stops(request, body):
    return httpx.Response(422, json={}) if request.url.params["offset"] == "20" else None


def _empty(request, body):
    if request.url.params["offset"] == "20":
        body["data"] = []


@pytest.mark.parametrize("change", [_fails, _republished, _another_day, _not_a_score, _repeats, _stops, _empty])
def test_an_incomplete_pull_changes_nothing(first, minio, change):
    async def scenario():
        await svc.refresh()
        held, stored = await svc.current(), dict(minio.files)
        svc._today = lambda: date(2026, 12, 7)
        first.days["2026-12-07"], first.change = scores_of(25, start=100), change
        with pytest.raises(svc.EpssPullError):
            await svc.refresh()
        assert await svc.current() is held and minio.files == stored
        await refresh_epss_scores()  # the job logs it and lives
        first.change = lambda request, body: None
        assert await svc.refresh() == "2026-12-07"

    run(scenario())


def test_a_day_still_being_published_waits(first, minio):
    first.days = {"2026-12-06": scores_of(19), "2026-12-05": scores_of(24)}
    assert run(svc.refresh()) == "2026-12-05"


# --- the stored file ------------------------------------------------------------------------------


def test_a_restart_reads_minio_and_asks_first_nothing(first, minio):
    run(svc.refresh())
    restart()
    first.asked.clear()

    async def scenario():
        scores = await svc.current()
        assert await svc.refresh() is None
        return scores

    assert run(scenario()).get("CVE-2024-0007").epss == 0.00007
    assert first.asked == [] and minio.reads == 1


def test_another_replicas_newer_file_is_taken_and_the_same_one_isnt_read_again(first, minio, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(svc, "_clock", lambda: clock[0])

    async def scenario():
        await svc.refresh()
        clock[0] += svc.CHECK_SECONDS + 1
        assert len(await svc.current()) == 25 and minio.reads == 0  # the file this process wrote
        newer = svc.EpssScores("2026-12-07", {svc.cve_key(cve): (e, p) for cve, e, p in scores_of(30)})
        minio.files[svc.OBJECT] = newer.to_file()
        assert len(await svc.current()) == 25  # looked a moment ago
        clock[0] += svc.CHECK_SECONDS + 1
        return await svc.current()

    assert (run(scenario()).day, minio.reads) == ("2026-12-07", 1)


def test_minio_down_keeps_the_scores_in_memory(first, minio, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(svc, "_clock", lambda: clock[0])

    async def scenario():
        minio.down = True
        assert await svc.refresh() == "2026-12-06"  # used, though it couldn't be stored
        clock[0] += svc.CHECK_SECONDS + 1
        return await svc.current()

    assert len(run(scenario())) == 25 and minio.files == {}


@pytest.mark.parametrize("content", [b"not gzip", b""])
def test_a_file_that_isnt_one_is_no_scores(first, minio, content):
    minio.files[svc.OBJECT] = content
    assert run(svc.current()) is None


def test_switched_off_asks_nobody(first, minio, monkeypatch):
    run(svc.refresh())
    first.asked.clear()
    monkeypatch.setenv(svc.ENABLED_ENV, "false")

    async def scenario():
        assert await svc.current() is None and await svc.refresh() is None
        assert await epss.collect_epss_scores(["CVE-2024-0001"]) == {}
        return await epss.collect_epss_score(EpssThreatIntelRequest(cve="CVE-2024-0001"))

    answer = run(scenario())
    assert answer.success and answer.data == [] and "EPSS_ENABLED" in answer.message
    assert first.asked == []


# --- the lookups ----------------------------------------------------------------------------------


def test_the_lookups_answer_from_the_kept_scores(first, minio):
    async def scenario():
        await svc.refresh()
        first.asked.clear()
        one = await epss.collect_epss_score(EpssThreatIntelRequest(cve="cve-2024-0003, CVE-2024-9999,CVE-2024-0004"))
        return one, await epss.collect_epss_scores(["CVE-2024-0002", "CVE-2024-9999", None, "GHSA-1"])

    one, many = run(scenario())
    assert [(row.cve, row.epss, row.percentile, row.date) for row in one.data] == [
        ("CVE-2024-0003", "0.000030000", "0.000030000", "2026-12-06"),
        ("CVE-2024-0004", "0.000040000", "0.000040000", "2026-12-06"),
    ]
    assert many == {"CVE-2024-0002": "0.000020000"}
    assert first.asked == []  # FIRST isn't told which CVEs a deployment has
