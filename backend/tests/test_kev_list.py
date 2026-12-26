"""CISA's list of known exploited vulnerabilities, as CoPilot keeps it (#1468).

Pinned here:
- CISA is asked for the list only if it changed, by its date: its server sends all of it for an ETag that it knows;
- what isn't the list, or isn't all of it, changes nothing, and neither does an earlier one from a server that is behind;
- an entry that can't be read costs that entry only;
- a restart and another replica read the file in MinIO, and MinIO being down costs nothing but that. An older file that it
  brings back is replaced at the next run;
- ``KEV_ENABLED=false`` asks nobody anything.

No network: CISA is an httpx MockTransport, MinIO a dict.

Run with: cd backend && python -m pytest tests/test_kev_list.py
"""

import asyncio
import json
from datetime import date
from datetime import datetime
from datetime import timedelta
from email.utils import format_datetime
from email.utils import parsedate_to_datetime

import httpx
import pytest
from loguru import logger

from app.schedulers.services.refresh_kev_list import refresh_kev_list
from app.threat_intel.services import kept_file
from app.threat_intel.services import kev_list as svc
from tests.kept_file_support import fake_minio

MONDAY = "2026-12-21T17:48:01.4745Z"
WEDNESDAY = "2026-12-23T17:48:01.4745Z"


def entry(cve, added="2026-12-01", ransomware="Unknown", **more):
    return {"cveID": cve, "dateAdded": added, "knownRansomwareCampaignUse": ransomware, "vendorProject": "Example", "cwes": [], **more}


def published(released=MONDAY, *more, count=20):
    """The file as CISA lays it out."""
    listed = [*more, *(entry(f"CVE-2024-{n:04d}") for n in range(1, count + 1))]
    return {
        "title": "CISA Catalog",
        "catalogVersion": "2026.12.21",
        "dateReleased": released,
        "count": len(listed),
        "vulnerabilities": listed,
    }


class Cisa:
    """www.cisa.gov, which goes by the date of a request and not by its ETag."""

    def __init__(self):
        self.asked = []
        self.answer = None
        self.publish(published())

    def publish(self, body):
        self.content = json.dumps(body).encode()
        released = body.get("dateReleased") if isinstance(body, dict) else None
        self.changed = format_datetime(datetime.fromisoformat(released or MONDAY) + timedelta(seconds=3), usegmt=True)

    def handle(self, request):
        since = request.headers.get("if-modified-since")
        self.asked.append((str(request.url), since))
        assert request.headers["accept-encoding"] == "identity"
        if self.answer:
            return self.answer()
        if since and parsedate_to_datetime(self.changed) <= parsedate_to_datetime(since):
            return httpx.Response(304, headers={"last-modified": self.changed})
        return httpx.Response(200, content=self.content, headers={"last-modified": self.changed, "etag": '"1eb564"'})


@pytest.fixture
def minio(monkeypatch):
    monkeypatch.setattr(svc, "MIN_ENTRIES", 20)
    monkeypatch.delenv(svc.ENABLED_ENV, raising=False)
    return fake_minio(monkeypatch)


@pytest.fixture
def cisa(monkeypatch):
    server, real = Cisa(), httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(**{**kw, "transport": httpx.MockTransport(server.handle)}))
    return server


def run(scenario):
    return asyncio.run(scenario)


def refreshed():
    """What a run took, by its day."""
    newest = run(svc.refresh())
    return newest and newest.released.day


# --- the file ---------------------------------------------------------------------------------------------


def test_what_copilot_reads_in_the_list(minio):
    listed = [entry("CVE-2021-44228", "2021-12-10", "Known"), entry("CVE-2026-1000123", "2026-12-23")]
    known = svc.read_list(json.dumps(published(WEDNESDAY, *listed)).encode())
    assert known.released == datetime(2026, 12, 23, 17, 48, 1, 474500)
    assert known.entries["CVE-2021-44228"] == (date(2021, 12, 10), True)
    assert known.entries["CVE-2026-1000123"] == (date(2026, 12, 23), False)
    assert "CVE-2021-44229" not in known.entries and len(known.entries) == 22


@pytest.mark.parametrize(
    "broken",
    [
        entry("CVE-2021"),
        entry("CVE-2021-44228 "),
        entry("GHSA-1234"),
        entry(None),
        entry("CVE-2021-44228", "soon"),
        entry("CVE-2021-44228", None),
        {"cve": "CVE-2021-44228"},
        "CVE-2021-44228",
        None,
    ],
)
def test_an_entry_that_can_t_be_read_costs_that_entry_only(minio, broken):
    known = svc.read_list(json.dumps(published(MONDAY, broken)).encode())
    assert len(known.entries) == 20 and "CVE-2021-44228" not in known.entries


@pytest.mark.parametrize(
    "ransomware, used",
    [("Known", True), ("Unknown", False), (None, False), ("", False)],
)
def test_only_what_cisa_knows_of_ransomware_counts(minio, ransomware, used):
    known = svc.read_list(json.dumps(published(MONDAY, entry("CVE-2021-44228", ransomware=ransomware))).encode())
    assert known.entries["CVE-2021-44228"].ransomware is used


def test_a_list_that_is_far_too_short_isn_t_all_of_it():
    assert len(svc.read_list(json.dumps(published(count=1500)).encode()).entries) == 1500
    with pytest.raises(ValueError, match="only 1499"):
        svc.read_list(json.dumps(published(count=1499)).encode())


def test_how_old_the_list_can_be():
    known = svc.KevList(datetime(2026, 12, 1), {})
    assert known.is_recent(datetime(2026, 12, 30, 23, 59)) and not known.is_recent(datetime(2026, 12, 31))


# --- getting it -------------------------------------------------------------------------------------------


def test_the_list_is_asked_for_once_and_again_only_when_it_changed(cisa, minio):
    async def scenario():
        first = await svc.refresh()
        assert (len(first.entries), await svc.current()) == (20, first)
        assert await svc.refresh() is None and await svc.refresh() is None
        cisa.publish(published(WEDNESDAY, entry("CVE-2026-0001")))
        assert (await svc.refresh()).released.day == 23
        return await svc.current()

    assert "CVE-2026-0001" in run(scenario()).entries
    changed = ["Mon, 21 Dec 2026 17:48:04 GMT"] * 3
    assert cisa.asked == [(svc.LIST_URL, since) for since in (None, *changed)]
    assert minio.files == {svc.OBJECT: cisa.content}


def test_an_earlier_list_from_a_server_that_is_behind_isn_t_taken(cisa, minio):
    async def scenario():
        cisa.publish(published(WEDNESDAY, entry("CVE-2026-0001")))
        await svc.refresh()
        cisa.publish(published(MONDAY))
        cisa.changed = "Thu, 24 Dec 2026 00:00:00 GMT"  # so that this server sends it
        assert await svc.refresh() is None
        return await svc.current()

    assert "CVE-2026-0001" in run(scenario()).entries
    assert b"CVE-2026-0001" in minio.files[svc.OBJECT]


def failing(problem):
    def answer():
        raise problem

    return answer


def answering(status, content=b"", **headers):
    """An answer as it comes over the network: httpx unpacks one that it is given whole."""
    named = {name.replace("_", "-"): value for name, value in headers.items()}
    return lambda: httpx.Response(status, stream=httpx.ByteStream(content), headers=named)


def saying(body):
    return answering(200, json.dumps(body).encode())


@pytest.mark.parametrize(
    "answer, why",
    [
        (answering(503), "HTTP 503"),
        (answering(403, b"<h1>Access denied</h1>"), "HTTP 403"),
        (answering(304), "HTTP 304"),  # to a request that named no date
        (answering(200, b"<h1>Sign in to the network</h1>"), "isn't its list"),
        (answering(200), "isn't its list"),
        (answering(200, b"\xff\xfe"), "isn't its list"),
        (saying([]), "isn't its list"),
        (saying({"vulnerabilities": []}), "isn't its list"),
        (saying(published(released=None)), "isn't its list"),
        (saying(published(released="yesterday")), "isn't its list"),
        (saying({**published(), "vulnerabilities": 7}), "isn't its list"),
        (saying(published(count=19)), "only 19 vulnerabilities"),
        (saying(published(released="2062-12-23T17:48:01Z")), "dated 2062-12-23"),
        (answering(200, b"{}", content_encoding="gzip, gzip"), "refused (compressed)"),
        (answering(200, b"{}", content_length=str(svc.MAX_BYTES + 1)), "refused (too_large)"),
        (answering(302, location="https://elsewhere.example.com/"), "refused (off_origin)"),
        (failing(httpx.ConnectError("no route")), "ConnectError"),
        (failing(httpx.ReadTimeout("slow")), "ReadTimeout"),
    ],
)
def test_what_isn_t_the_list_changes_nothing(cisa, minio, answer, why):
    async def scenario(held):
        if held:
            await svc.refresh()
            svc._changed = None
        cisa.answer = answer
        with pytest.raises(svc.KevPullError) as refused:
            await svc.refresh()
        assert why in str(refused.value)
        return await svc.current()

    assert len(run(scenario(held=True)).entries) == 20 and len(minio.files) == 1
    minio.files.clear()
    svc.forget()
    assert run(scenario(held=False)) is None and minio.files == {}


def test_the_job_says_what_went_wrong_and_never_raises(cisa, minio):
    said = []
    sink = logger.add(lambda message: said.append(str(message)), format="{level} {message}")
    try:
        cisa.answer = answering(503)
        run(refresh_kev_list())
        cisa.answer = failing(RuntimeError("a bug"))
        run(refresh_kev_list())
        cisa.answer = None
        run(refresh_kev_list())
        run(refresh_kev_list())
    finally:
        logger.remove(sink)
    assert [line.split()[0] for line in said] == ["WARNING", "ERROR", "INFO"]
    assert "HTTP 503" in said[0] and "KEV_ENABLED=false" in said[0] and "of 2026-12-21 is in use: 20" in said[2]


# --- keeping it -------------------------------------------------------------------------------------------


def test_a_restart_reads_minio_and_asks_cisa_for_all_of_it_once(cisa, minio):
    assert refreshed() == 21
    svc.forget()
    cisa.asked.clear()

    async def scenario():
        known = await svc.current()
        assert cisa.asked == []
        assert await svc.refresh() is None and await svc.refresh() is None
        return known

    assert len(run(scenario()).entries) == 20
    assert [since for _, since in cisa.asked] == [None, "Mon, 21 Dec 2026 17:48:04 GMT"]


def test_another_replica_s_newer_list_is_taken(cisa, minio, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(kept_file, "_clock", lambda: clock[0])

    async def scenario():
        await svc.refresh()
        minio.files[svc.OBJECT] = json.dumps(published(WEDNESDAY, entry("CVE-2026-0001"))).encode()
        assert len((await svc.current()).entries) == 20  # looked a moment ago
        clock[0] += kept_file.CHECK_SECONDS + 1
        return await svc.current()

    assert "CVE-2026-0001" in run(scenario()).entries


def test_minio_down_keeps_the_list_in_memory(cisa, minio, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(kept_file, "_clock", lambda: clock[0])

    async def scenario():
        minio.down = True
        assert len((await svc.refresh()).entries) == 20  # used, though it couldn't be stored
        clock[0] += kept_file.CHECK_SECONDS + 1
        return await svc.current()

    assert len(run(scenario()).entries) == 20 and minio.files == {}


def test_an_older_list_that_minio_brings_back_is_replaced_at_the_next_run(cisa, minio, monkeypatch):
    """MinIO was down when CoPilot started, and couldn't store the list that CISA gave."""
    clock = [1000.0]
    monkeypatch.setattr(kept_file, "_clock", lambda: clock[0])
    minio.files[svc.OBJECT] = json.dumps(published(MONDAY)).encode()
    cisa.publish(published(WEDNESDAY, entry("CVE-2026-0001")))

    async def scenario():
        minio.down = True
        assert (await svc.refresh()).released.day == 23
        minio.down = False
        clock[0] += kept_file.CHECK_SECONDS + 1
        assert (await svc.current()).released.day == 21
        assert (await svc.refresh()).released.day == 23
        assert await svc.refresh() is None
        return await svc.current()

    assert "CVE-2026-0001" in run(scenario()).entries
    assert [since for _, since in cisa.asked] == [None, None, "Wed, 23 Dec 2026 17:48:04 GMT"]
    assert minio.files == {svc.OBJECT: cisa.content}


@pytest.mark.parametrize("content", [b"", b"[]", json.dumps(published(count=3)).encode()])
def test_a_stored_file_that_isn_t_the_list_is_none(minio, content):
    minio.files[svc.OBJECT] = content
    assert run(svc.current()) is None


def test_a_stored_list_dated_in_the_future_doesn_t_keep_out_cisa_s(cisa, minio):
    minio.files[svc.OBJECT] = json.dumps(published("2062-12-23T17:48:01Z", entry("CVE-2026-0001"))).encode()

    async def scenario():
        assert await svc.current() is None
        assert (await svc.refresh()).released.day == 21
        return await svc.current()

    assert "CVE-2026-0001" not in run(scenario()).entries
    assert minio.files == {svc.OBJECT: cisa.content}


def test_switched_off_asks_nobody(cisa, minio, monkeypatch):
    assert refreshed() == 21
    cisa.asked.clear()
    monkeypatch.setenv(svc.ENABLED_ENV, "false")
    assert run(svc.current()) is None and refreshed() is None
    assert cisa.asked == []
