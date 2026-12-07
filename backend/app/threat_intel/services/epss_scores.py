"""The EPSS scores CoPilot keeps (#1424).

FIRST publishes a score for every CVE once a day (419,895 of them on 2026-12-06). Ranking findings
by EPSS needs the score of every CVE a search matches before a page is cut, which is too many to
look up on request, so CoPilot keeps the day's scores:

- **Getting them** (``refresh``: at startup, then hourly). Once FIRST has a day CoPilot doesn't, all
  of it is read from the API, 10,000 scores a page: 42 requests and 39 MB, about 2 minutes. Every
  page is asked for by that day's date, and a pull counts only when every row is of that day and as
  many came as FIRST says there are. Anything else leaves the scores as they were until the next try.
- **Keeping them**: one file in MinIO, laid out like FIRST's own daily file, so a restart pulls
  nothing. No table: they are only ever looked up by CVE.
- **Reading them** (``current``): sorted arrays in memory, searched by halving. 7 MB, where a dict of
  the same scores takes 62 MB.

Nothing here says which CVEs a deployment has. ``EPSS_ENABLED=false`` (air-gapped deployments): no
request and no scores.
"""

import asyncio
import gzip
import io
import os
import re
import time
from array import array
from bisect import bisect_left
from datetime import date
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from typing import Dict
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Tuple

import httpx
from loguru import logger
from miniopy_async.error import S3Error

from app.data_store.data_store_operations import create_bucket_if_not_exists
from app.data_store.data_store_session import create_session

ENABLED_ENV = "EPSS_ENABLED"
API_URL = "https://api.first.org/data/v1/epss"
#: The most scores FIRST gives a page.
PAGE_SIZE = 10_000
#: FIRST scores every published CVE, and there are only ever more. Fewer than this: still publishing.
MIN_SCORES = 300_000
MAX_SCORES = 2_000_000
#: How far back to look for a published day when CoPilot has no scores at all.
DAYS_BACK = 7
#: Waits before a page is asked for again; FIRST answers the odd 502.
RETRY_WAITS = (2, 10, 30)
REQUEST_TIMEOUT = httpx.Timeout(60.0, connect=10.0)

BUCKET = "epss-scores"
OBJECT = "scores.csv.gz"
#: How often a process looks for a newer file (another replica's), and how soon again after MinIO didn't answer.
CHECK_SECONDS = 600
RETRY_SECONDS = 60
MINIO_TIMEOUT_SECONDS = 10
_NOT_STORED = frozenset({"NoSuchKey", "NoSuchBucket"})

CVE_ID = re.compile(r"CVE-([0-9]{4})-([0-9]{4,8})")
SCORE_DATE = re.compile(r"score_date:([0-9]{4}-[0-9]{2}-[0-9]{2})")
#: A CVE's number (``cve_key``) to its score and percentile.
Rows = Dict[int, Tuple[float, float]]


class EpssPullError(Exception):
    """FIRST's scores could not be read in full; the text says why."""


class EpssScore(NamedTuple):
    """A CVE's score and percentile, both 0 to 1."""

    epss: float
    percentile: float

    @property
    def epss_text(self) -> str:
        return f"{self.epss:.9f}"  # as FIRST's API writes it

    @property
    def percentile_text(self) -> str:
        return f"{self.percentile:.9f}"


def cve_key(cve: Optional[str]) -> Optional[int]:
    """A CVE id as a number that sorts by year, then number; None for anything else (a GHSA id)."""
    match = CVE_ID.fullmatch(cve) if isinstance(cve, str) else None
    return int(match[1]) * 10**8 + int(match[2]) if match else None


class EpssScores:
    """One day's scores, read only."""

    def __init__(self, day: str, rows: Rows):
        ordered = sorted(rows)
        self.day = day
        self._keys = array("q", ordered)
        self._epss = array("f", (rows[key][0] for key in ordered))
        self._percentiles = array("f", (rows[key][1] for key in ordered))

    def __len__(self) -> int:
        return len(self._keys)

    def get(self, cve: Optional[str]) -> Optional[EpssScore]:
        """The CVE's score; None when EPSS doesn't know it, which isn't a score of 0."""
        key = cve_key(cve)
        if key is None:
            return None
        index = bisect_left(self._keys, key)
        if index == len(self._keys) or self._keys[index] != key:
            return None
        # FIRST publishes 5 decimals, which a 32-bit float holds once rounded.
        return EpssScore(round(self._epss[index], 5), round(self._percentiles[index], 5))

    def to_file(self) -> bytes:
        lines = [f"#score_date:{self.day}\ncve,epss,percentile\n"]
        for key, epss, percentile in zip(self._keys, self._epss, self._percentiles):
            lines.append(f"CVE-{key // 10**8}-{key % 10**8:04d},{epss:.5f},{percentile:.5f}\n")
        return gzip.compress("".join(lines).encode(), compresslevel=6)

    @classmethod
    def from_file(cls, content: bytes) -> "EpssScores":
        """Raises ``ValueError`` (or gzip's own error) for a file that isn't one of these."""
        lines = iter(gzip.decompress(content).decode().splitlines())
        day = SCORE_DATE.search(next(lines, ""))
        if day is None:
            raise ValueError("no score date")
        next(lines, None)  # the column names
        rows: Rows = {}
        for line in lines:
            cve, epss, percentile = line.split(",")
            key = cve_key(cve)
            if key is not None:
                rows[key] = (float(epss), float(percentile))
        return cls(day[1], rows)


# ── the scores in use ────────────────────────────────────────────────────────

_scores: Optional[EpssScores] = None
#: MinIO's etag of the file ``_scores`` came from.
_etag: Optional[str] = None
_next_check = 0.0
_load_lock: Optional[asyncio.Lock] = None
_refresh_lock: Optional[asyncio.Lock] = None


def epss_enabled() -> bool:
    """On unless ``EPSS_ENABLED`` says otherwise (``false``, ``0``, ``no``, ``off``)."""
    raw = os.getenv(ENABLED_ENV)
    if raw is None or not raw.strip():
        return True
    return raw.strip().lower() in ("1", "true", "yes", "on")


def forget() -> None:
    """Drops what this process holds (tests)."""
    global _scores, _etag, _next_check, _load_lock, _refresh_lock
    _scores, _etag, _next_check, _load_lock, _refresh_lock = None, None, 0.0, None, None


def _clock() -> float:
    return time.monotonic()


def _today() -> date:
    return datetime.now(timezone.utc).date()


async def current() -> Optional[EpssScores]:
    """The scores to use; None while EPSS is off or CoPilot has none yet. Never asks FIRST, never raises."""
    global _load_lock
    if not epss_enabled():
        return None
    if _clock() >= _next_check:
        _load_lock = _load_lock or asyncio.Lock()
        async with _load_lock:
            if _clock() >= _next_check:
                await _load()
    return _scores


async def _load() -> None:
    """Takes MinIO's file when it isn't the one in memory, which stays when MinIO can't be read."""
    global _scores, _etag, _next_check
    again_in = CHECK_SECONDS
    try:
        stored = await asyncio.wait_for(_read_if_changed(_etag), MINIO_TIMEOUT_SECONDS)
        if stored is not None:
            content, etag = stored
            _scores = await asyncio.to_thread(EpssScores.from_file, content)
            _etag = etag
    except Exception as e:  # noqa: BLE001 - a page without scores beats no page
        logger.warning(f"EPSS scores: the stored file could not be read: {type(e).__name__}")
        again_in = RETRY_SECONDS
    _next_check = _clock() + again_in


async def _read_if_changed(etag: Optional[str]) -> Optional[Tuple[bytes, Optional[str]]]:
    """MinIO's file and its etag; None when there is none or it is the one ``etag`` names."""
    async with await create_session() as client:
        try:
            stored = await client.stat_object(BUCKET, OBJECT)
            if stored.etag == etag:
                return None
            response = await client.get_object(BUCKET, OBJECT)
        except S3Error as e:
            if e.code in _NOT_STORED:
                return None
            raise
        try:
            return await response.read(), stored.etag
        finally:
            response.close()


async def _write(content: bytes) -> Optional[str]:
    """Replaces MinIO's file; its new etag."""
    await create_bucket_if_not_exists(BUCKET)
    async with await create_session() as client:
        written = await client.put_object(BUCKET, OBJECT, io.BytesIO(content), length=len(content), content_type="application/gzip")
        return written.etag


# ── getting them from FIRST ──────────────────────────────────────────────────


async def refresh() -> Optional[str]:
    """Gets FIRST's newest day unless CoPilot has it. The day taken, or None when there was nothing
    new. Raises ``EpssPullError`` when FIRST couldn't be read in full, which changes nothing."""
    global _refresh_lock
    if not epss_enabled():
        return None
    _refresh_lock = _refresh_lock or asyncio.Lock()
    async with _refresh_lock:
        held = await current()
        for day in _days_to_ask(held.day if held else None):
            rows = await _pull(day)
            if rows is not None:
                await _take(await asyncio.to_thread(EpssScores, day, rows))
                return day
    return None


def _days_to_ask(held: Optional[str]) -> List[str]:
    """Newest first, from today back to the day after the one held. A day FIRST hasn't published
    yet is a quick refusal its CDN doesn't cache, where "the newest scores" is cached for a day."""
    days = [(_today() - timedelta(days=back)).isoformat() for back in range(DAYS_BACK)]
    return [day for day in days if held is None or day > held]


async def _take(scores: EpssScores) -> None:
    """Stores the scores and uses them. MinIO refusing them costs a pull at the next start, no more."""
    global _scores, _etag, _next_check
    content = await asyncio.to_thread(scores.to_file)
    try:
        _etag = await _write(content)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"EPSS scores: the scores of {scores.day} could not be stored: {type(e).__name__}")
    _scores = scores
    _next_check = _clock() + CHECK_SECONDS


async def _pull(day: str) -> Optional[Rows]:
    """Every score of ``day``; None when FIRST hasn't published it (or not all of it)."""
    rows: Rows = {}
    other_ids = set()
    total: Optional[int] = None
    offset = 0
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        while total is None or offset < total:
            page = await _page(client, day, offset)
            if page is None:
                if offset:
                    raise EpssPullError(f"FIRST stopped giving the scores of {day} after {offset}")
                return None
            if total is None:
                total = page["total"]
                if total < MIN_SCORES:
                    logger.info(f"EPSS scores: FIRST has only {total} scores of {day} so far")
                    return None
                if total > MAX_SCORES:
                    raise EpssPullError(f"FIRST says it has {total} scores of {day}")
            elif page["total"] != total:
                raise EpssPullError(f"the scores of {day} changed while they were read")
            for cve, epss, percentile, scored_on in page["rows"]:
                if scored_on != day:
                    raise EpssPullError(f"FIRST gave scores of another day for {day}")
                key = cve_key(cve)
                if key is None:
                    other_ids.add(cve)
                else:
                    rows[key] = (epss, percentile)
            offset += len(page["rows"])
    if len(rows) + len(other_ids) != total:
        raise EpssPullError(f"FIRST gave {len(rows) + len(other_ids)} of the {total} scores of {day}")
    return rows


def _share(value: object) -> float:
    """A score or percentile as FIRST sends it, which goes into searches as a number: 0 to 1, or a ``ValueError``."""
    number = float(value)
    if not 0 <= number <= 1:  # nan too
        raise ValueError("not between 0 and 1")
    return number


async def _page(client: httpx.AsyncClient, day: str, offset: int) -> Optional[dict]:
    """One page, ``{"total", "rows"}``, tried a few times; None when FIRST has no scores of that day."""
    problem = ""
    for wait in (0, *RETRY_WAITS):
        await asyncio.sleep(wait)
        try:
            response = await client.get(API_URL, params={"date": day, "limit": PAGE_SIZE, "offset": offset})
            if response.status_code == 422:
                return None
            response.raise_for_status()
            body = response.json()
            rows = [(row["cve"], _share(row["epss"]), _share(row["percentile"]), row["date"]) for row in body["data"]]
            if rows:
                return {"total": int(body["total"]), "rows": rows}
            problem = "an empty page"
        except httpx.HTTPStatusError as e:
            problem = f"HTTP {e.response.status_code}"
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            problem = type(e).__name__
    raise EpssPullError(f"FIRST could not be read ({problem})")
