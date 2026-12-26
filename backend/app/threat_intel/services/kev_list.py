"""CISA's list of known exploited vulnerabilities (KEV), which CoPilot keeps (#1468).

CISA puts a vulnerability on it once there is reliable evidence that attackers have used it, and something to do about it:
1,867 of them on 2026-12-23, and about one more a day. An EPSS score only says how likely that is.

- **Getting it** (``refresh``: at startup, then hourly). It is one file of 2 MB, and CISA is asked for it only if it changed
  since: by its date, since CISA's server doesn't go by the ETag. What isn't the list, is far too short or is dated in the
  future changes nothing. Nor does an earlier one, which some of CISA's servers can still have.
- **Keeping it**: in MinIO (``kept_file``), as it came. After a restart it is asked for once more in full.

Nothing here says which CVEs a deployment has. ``KEV_ENABLED=false`` (air-gapped deployments): no request and no list. Patch
Tuesday, which needs the Internet anyway, reads the list by itself.
"""

import asyncio
import json
import os
import re
from datetime import date
from datetime import datetime
from datetime import timedelta
from typing import Any
from typing import Dict
from typing import NamedTuple
from typing import Optional
from typing import Tuple

import httpx

from app.signed_release import FetchRefused
from app.signed_release import fetch
from app.threat_intel.services.kept_file import KeptFile
from app.time_utils import now_utc
from app.time_utils import to_naive_utc

ENABLED_ENV = "KEV_ENABLED"
LIST_URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
#: CISA hardly ever takes one off the list. With fewer than this it isn't all of it.
MIN_ENTRIES = 1_500
MAX_BYTES = 20 * 1024 * 1024
MAX_REDIRECTS = 3
DEADLINE_SECONDS = 60
REQUEST_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
#: Since 2022 CISA never went longer than 18 days without adding to it. A list as old as this is one that CoPilot no longer gets.
MAX_AGE = timedelta(days=30)

BUCKET = "kev-list"
OBJECT = "known_exploited_vulnerabilities.json"

_CVE = re.compile("CVE-[0-9]{4}-[0-9]{4,}")


class KevPullError(Exception):
    """CISA's list could not be read; the text says why."""


class KevEntry(NamedTuple):
    #: When CISA put it on the list.
    added: date
    #: Whether CISA knows of ransomware that used it.
    ransomware: bool


class KevList(NamedTuple):
    #: When CISA released it, in naive UTC.
    released: datetime
    #: By CVE.
    entries: Dict[str, KevEntry]

    def is_recent(self, now: datetime) -> bool:
        return now - self.released < MAX_AGE


def _entry(said: Any) -> Optional[Tuple[str, KevEntry]]:
    """An entry by its CVE. None for one that can't be read."""
    try:
        cve, added = said["cveID"], date.fromisoformat(said["dateAdded"])
        return (cve, KevEntry(added, said.get("knownRansomwareCampaignUse") == "Known")) if _CVE.fullmatch(cve) else None
    except (KeyError, TypeError, ValueError):
        return None


def read_list(content: bytes) -> KevList:
    """The list from CISA's file, just downloaded or stored. Raises ``ValueError`` for anything else, for one that is far too short,
    and for one dated in the future, which would keep out every later one."""
    said = json.loads(content)
    try:
        released, listed = to_naive_utc(datetime.fromisoformat(said["dateReleased"])), said["vulnerabilities"]
        entries = dict(entry for entry in map(_entry, listed) if entry)
    except (KeyError, TypeError) as e:
        raise ValueError(f"it isn't laid out as CISA's list: {type(e).__name__}") from e
    if len(entries) < MIN_ENTRIES:
        raise ValueError(f"it has only {len(entries)} vulnerabilities that can be read")
    if released > to_naive_utc(now_utc()) + timedelta(days=1):
        raise ValueError(f"it is dated {released:%Y-%m-%d}")
    return KevList(released, entries)


# ── the list in use ──────────────────────────────────────────────────────────

_kept = KeptFile("CISA's list of known exploited vulnerabilities", BUCKET, OBJECT, "application/json", read_list)
_refresh_lock = asyncio.Lock()
#: When CISA released the list that it gave last, and when that file changed, as CISA writes it.
_released = datetime.min
_changed: Optional[str] = None


def kev_enabled() -> bool:
    """On unless ``KEV_ENABLED`` says otherwise (``false``, ``0``, ``no``, ``off``)."""
    raw = os.getenv(ENABLED_ENV)
    if raw is None or not raw.strip():
        return True
    return raw.strip().lower() in ("1", "true", "yes", "on")


def forget() -> None:
    """Drops what this process holds (tests)."""
    global _refresh_lock, _released, _changed
    _refresh_lock, _released, _changed = asyncio.Lock(), datetime.min, None
    _kept.forget()


async def current() -> Optional[KevList]:
    """The list to use; None while it is off or CoPilot has none yet. Never asks CISA, never raises."""
    return await _kept.current() if kev_enabled() else None


# ── getting it from CISA ─────────────────────────────────────────────────────


async def refresh() -> Optional[KevList]:
    """Gets CISA's list when there is a newer one than CoPilot has. That one, or None when there was nothing new. Raises
    ``KevPullError`` when it couldn't be read, which changes nothing."""
    global _released, _changed
    if not kev_enabled():
        return None
    async with _refresh_lock:
        held = await current()
        # MinIO can have brought an older list back into use. Asked by date, CISA would say that nothing has changed since.
        in_use = held is not None and held.released >= _released
        content, changed = await _download(_changed if in_use else None)
        if content is None:
            return None
        try:
            newest = await asyncio.to_thread(read_list, content)
        except ValueError as e:
            raise KevPullError(f"CISA's answer isn't its list: {e}") from e
        _released, _changed = newest.released, changed
        if held and newest.released <= held.released:
            return None
        await _kept.keep(newest, content)
        return newest


async def _download(changed: Optional[str]) -> Tuple[Optional[bytes], Optional[str]]:
    """CISA's file, and when it changed. No file when that is still when it ``changed``."""
    headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
    if changed:
        headers["If-Modified-Since"] = changed
    limits = {"timeout": REQUEST_TIMEOUT, "max_bytes": MAX_BYTES, "max_redirects": MAX_REDIRECTS}
    try:
        async with asyncio.timeout(DEADLINE_SECONDS):
            status, content, answered = await fetch(LIST_URL, headers, **limits)
    except (httpx.HTTPError, TimeoutError) as e:
        raise KevPullError(f"CISA could not be reached ({type(e).__name__})") from e
    except FetchRefused as e:
        raise KevPullError(f"CISA's answer was refused ({e})") from e
    if status == 304 and changed:
        return None, changed
    if status != 200:
        raise KevPullError(f"CISA answered HTTP {status}")
    return content, answered.get("last-modified")
