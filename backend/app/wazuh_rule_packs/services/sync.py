"""
The SOCFortress Wazuh rules release: fetched every hour, verified, and stored when it is newer (#1447).

SOCFortress publishes one signed bundle on the ``release`` branch of github.com/socfortress/Wazuh-Rules after every
merge to main (its README, "Releases"). This CoPilot fetches it from ``SOCFORTRESS_WAZUH_RULES_URL`` (default the raw
GitHub URL; an air-gapped CoPilot uploads the same file on the SOCFortress packs tab instead), with the ETag of the
release it holds, so an unchanged release is a 304. Nothing is sent but the request: no license, no deployment detail.

A release is trusted because of its signature (``domain/bundle.py``), never because of where it came from, and is
stored only when its number is higher than the stored one's: an earlier release is never stored over a later one
(SOCFortress can't be made to roll a CoPilot back by a stale cache or a replayed file), and the stored number with
other content is refused as a conflict. Storing a release changes nothing on the Wazuh manager.

``WAZUH_RULE_PACKS_SYNC=off`` makes no request at all.
"""

import asyncio
import os
from datetime import datetime
from datetime import timezone
from pathlib import Path
from typing import List
from typing import Optional
from typing import Tuple

import httpx
from fastapi import Request
from loguru import logger

from app.audit.models.audit import AuditAction
from app.audit.models.audit import AuditResult
from app.audit.services.audit import record_audit_event
from app.signed_release import FetchRefused
from app.signed_release import TrustedKey
from app.signed_release import fetch as fetch_release
from app.signed_release import load_trusted_keys as load_trust_list
from app.signed_release import utc_text
from app.wazuh_rule_packs.domain.bundle import MAX_BUNDLE_BYTES
from app.wazuh_rule_packs.domain.bundle import BundleRefused
from app.wazuh_rule_packs.domain.bundle import VerifiedRelease
from app.wazuh_rule_packs.domain.bundle import verify_bundle
from app.wazuh_rule_packs.domain.classify import changed_packs
from app.wazuh_rule_packs.schema.packs import FAILED_OUTCOMES
from app.wazuh_rule_packs.schema.packs import StoredRelease
from app.wazuh_rule_packs.schema.packs import SyncCheck
from app.wazuh_rule_packs.schema.packs import SyncOutcome
from app.wazuh_rule_packs.schema.packs import SyncStatus
from app.wazuh_rule_packs.services import store

JOB_ID = "sync_wazuh_rule_packs"
DEFAULT_URL = "https://raw.githubusercontent.com/socfortress/Wazuh-Rules/release/bundle.json"
FETCH_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
FETCH_DEADLINE_SECONDS = 90.0
MAX_REDIRECTS = 3
TRUSTED_KEYS_FILE = Path(__file__).resolve().parents[1] / "assets" / "release_keys.json"
SYSTEM_ACTOR = "system"
LABEL = "Wazuh rule packs"
_OFF_VALUES = frozenset({"off", "false", "0", "no", "disabled"})
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

# One check or upload at a time in this process. Replicas may check at once: a store is idempotent (same release, same
# objects), and an earlier release never replaces a later one.
_RUN_LOCK = asyncio.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def sync_enabled() -> bool:
    return (os.getenv("WAZUH_RULE_PACKS_SYNC") or "").strip().lower() not in _OFF_VALUES


def release_url() -> str:
    return (os.getenv("SOCFORTRESS_WAZUH_RULES_URL") or "").strip() or DEFAULT_URL


def _url_problem(url: str) -> Optional[str]:
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, TypeError, ValueError):
        return "SOCFORTRESS_WAZUH_RULES_URL is not a URL."
    if not parsed.host:
        return "SOCFORTRESS_WAZUH_RULES_URL has no host."
    if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.host in _LOOPBACK_HOSTS):
        return "SOCFORTRESS_WAZUH_RULES_URL must be an https URL."
    if parsed.userinfo:
        return "SOCFORTRESS_WAZUH_RULES_URL must have no user name or password."
    return None


def load_trusted_keys(path: Optional[Path] = None) -> List[TrustedKey]:
    return load_trust_list(path or TRUSTED_KEYS_FILE, LABEL)


def check_running() -> bool:
    """Whether a check or an upload is under way, so Check now answers 409 at once. Nothing is awaited between this
    test and taking the lock."""
    return _RUN_LOCK.locked()


class _Stop(Exception):
    def __init__(self, outcome: SyncOutcome, message: str):
        super().__init__(message)
        self.outcome = outcome
        self.message = message


_STATUS_TEXT = {
    404: (SyncOutcome.NOT_PUBLISHED, "SOCFortress has not published a Wazuh rules release at this address yet (HTTP 404)."),
}


async def _fetch(url: str, headers: dict, transport: Optional[httpx.AsyncBaseTransport]) -> Tuple[int, bytes, httpx.Headers]:
    try:
        async with asyncio.timeout(FETCH_DEADLINE_SECONDS):
            return await fetch_release(
                url,
                headers,
                timeout=FETCH_TIMEOUT,
                max_bytes=MAX_BUNDLE_BYTES,
                max_redirects=MAX_REDIRECTS,
                transport=transport,
            )
    except TimeoutError:
        raise _Stop(SyncOutcome.UNREACHABLE, f"The release didn't arrive within {int(FETCH_DEADLINE_SECONDS)} seconds.")
    except FetchRefused as e:
        if e.kind == FetchRefused.TOO_LARGE:
            raise _Stop(SyncOutcome.TOO_LARGE, f"The release is larger than {MAX_BUNDLE_BYTES // (1024 * 1024)} MiB: refused.")
        if e.kind == FetchRefused.COMPRESSED:
            raise _Stop(SyncOutcome.HTTP_ERROR, "The answer came compressed, which this CoPilot doesn't accept.")
        if e.kind == FetchRefused.OFF_ORIGIN:
            raise _Stop(SyncOutcome.REDIRECT_REFUSED, f"The answer redirected to another host than {e.origin_host}: not followed.")
        if e.kind == FetchRefused.NO_LOCATION:
            raise _Stop(SyncOutcome.HTTP_ERROR, f"The answer was a redirect (HTTP {e.status}) without a location.")
        raise _Stop(SyncOutcome.HTTP_ERROR, f"The answer redirected more than {MAX_REDIRECTS} times.")
    except httpx.HTTPError as e:
        raise _Stop(SyncOutcome.UNREACHABLE, f"The release couldn't be fetched ({type(e).__name__}).")


def _record(release: VerifiedRelease, previous: Optional[StoredRelease], source: str, **extra) -> StoredRelease:
    manifest = release.manifest
    previous_sequence = previous.sequence if previous else None
    return StoredRelease(
        sequence=manifest.sequence,
        commit=manifest.commit,
        created_at=manifest.created_at,
        key_id=release.key_id,
        bundle_sha256=release.bundle_sha256,
        manifest_sha256=release.manifest_sha256,
        stored_at=utc_text(_now()),
        source=source,
        previous_sequence=previous_sequence,
        changed_packs=changed_packs(manifest, previous_sequence),
        **extra,
    )


def _compare(release: VerifiedRelease, stored: Optional[StoredRelease]) -> Optional[_Stop]:
    """None: store it. Otherwise why not (up to date, older, conflict)."""
    if stored is None or release.sequence > stored.sequence:
        return None
    if release.sequence < stored.sequence:
        return _Stop(
            SyncOutcome.OLDER,
            f"Release {release.sequence} is earlier than release {stored.sequence}, which this CoPilot holds: not stored.",
        )
    if release.manifest_sha256 == stored.manifest_sha256:
        return _Stop(SyncOutcome.UP_TO_DATE, f"This CoPilot already holds release {stored.sequence}.")
    return _Stop(
        SyncOutcome.CONFLICT,
        f"This release is numbered {release.sequence}, like the one this CoPilot holds, but its content differs: not stored. "
        "SOCFortress never publishes two releases with one number; report this to SOCFortress.",
    )


async def _audit(
    outcome: SyncOutcome,
    message: str,
    release: Optional[VerifiedRelease],
    stored: Optional[StoredRelease],
    trigger: str,
    actor,
    request,
) -> None:
    await record_audit_event(
        action=AuditAction.WAZUH_RULES_RELEASE_SYNC,
        actor_user_id=getattr(actor, "id", None),
        actor_username=getattr(actor, "username", None) or SYSTEM_ACTOR,
        entity_type="wazuh_rules_release",
        entity_id=f"{store.BUCKET}/{store.STATE_OBJECT}",
        result=AuditResult.FAILURE if outcome in FAILED_OUTCOMES else AuditResult.SUCCESS,
        old_value={"sequence": stored.sequence, "commit": stored.commit, "manifest_sha256": stored.manifest_sha256} if stored else None,
        new_value={
            "outcome": outcome.value,
            "sequence": release.sequence if release else None,
            "commit": release.manifest.commit if release else None,
            "key_id": release.key_id if release else None,
            "manifest_sha256": release.manifest_sha256 if release else None,
            "bundle_sha256": release.bundle_sha256 if release else None,
            "trigger": trigger,
        },
        details=message,
        request=request,
    )


async def _accept(
    raw: bytes,
    keys: List[TrustedKey],
    stored: Optional[StoredRelease],
    source: str,
    trigger: str,
    actor,
    request,
    **extra,
) -> SyncCheck:
    """Verify RAW and store it when it is newer than STORED. Audits every release it verified or refused."""
    try:
        release = verify_bundle(raw, keys, _now())
    except BundleRefused as e:
        message = f"The release was refused: {e.message}"
        await _audit(SyncOutcome.VERIFICATION_FAILED, message, None, stored, trigger, actor, request)
        return SyncCheck(checked_at=utc_text(_now()), outcome=SyncOutcome.VERIFICATION_FAILED, message=message, trigger=trigger)
    refusal = _compare(release, stored)
    if refusal is not None:
        if refusal.outcome == SyncOutcome.UP_TO_DATE and stored is not None and extra.get("etag") and extra["etag"] != stored.etag:
            try:
                await store.write_state(stored.model_copy(update={"etag": extra["etag"]}))
            except Exception as e:  # noqa: BLE001 - only the next request's If-None-Match is lost
                logger.warning(f"{LABEL}: the ETag wasn't recorded: {type(e).__name__}")
        if refusal.outcome != SyncOutcome.UP_TO_DATE or trigger == "upload":
            await _audit(refusal.outcome, refusal.message, release, stored, trigger, actor, request)
        return SyncCheck(
            checked_at=utc_text(_now()),
            outcome=refusal.outcome,
            message=refusal.message,
            sequence=release.sequence,
            trigger=trigger,
        )
    record = _record(release, stored, source, **extra)
    try:
        await store.store_release(raw, record, stored)
    except Exception as e:  # noqa: BLE001 - reported, and the next check tries again
        message = f"Release {release.sequence} was verified but couldn't be stored in MinIO ({type(e).__name__})."
        return SyncCheck(
            checked_at=utc_text(_now()),
            outcome=SyncOutcome.STORAGE_ERROR,
            message=message,
            sequence=release.sequence,
            trigger=trigger,
        )
    message = f"Release {release.sequence} (commit {release.manifest.commit[:12]}) was stored."
    if record.changed_packs:
        message += f" Packs changed since release {record.previous_sequence}: {len(record.changed_packs)}."
    await _audit(SyncOutcome.STORED, message, release, stored, trigger, actor, request)
    from app.wazuh_rule_packs.services.notify import notify_release

    notify_release(record, release)
    return SyncCheck(checked_at=utc_text(_now()), outcome=SyncOutcome.STORED, message=message, sequence=release.sequence, trigger=trigger)


async def _check(trigger: str, actor, request, transport) -> SyncCheck:
    if not sync_enabled():
        raise _Stop(
            SyncOutcome.OFF,
            "Checking for SOCFortress releases is off on this CoPilot (WAZUH_RULE_PACKS_SYNC=off). Nothing was fetched.",
        )
    keys = load_trusted_keys()
    if not keys:
        raise _Stop(SyncOutcome.NOT_CONFIGURED, "This CoPilot version trusts no SOCFortress release key yet: nothing was fetched.")
    url = release_url()
    problem = _url_problem(url)
    if problem:
        raise _Stop(SyncOutcome.INVALID_URL, problem)
    try:
        stored = await store.read_state()
    except Exception as e:  # noqa: BLE001
        raise _Stop(SyncOutcome.STORAGE_ERROR, f"The stored release couldn't be read from MinIO ({type(e).__name__}).")
    headers = {"Accept": "application/json", "Accept-Encoding": "identity", "User-Agent": "SOCFortress-CoPilot"}
    if stored is not None and stored.etag:
        headers["If-None-Match"] = stored.etag
    status, body, response_headers = await _fetch(url, headers, transport)
    if status == 304:
        if "If-None-Match" not in headers:
            raise _Stop(SyncOutcome.HTTP_ERROR, "The answer was 304 to a request that named no release.")
        raise _Stop(SyncOutcome.UP_TO_DATE, f"No newer release than {stored.sequence} (HTTP 304).")
    if status != 200:
        outcome, message = _STATUS_TEXT.get(status, (SyncOutcome.HTTP_ERROR, f"The release's address answered HTTP {status}."))
        raise _Stop(outcome, message)
    etag = response_headers.get("etag")
    return await _accept(body, keys, stored, "github", trigger, actor, request, etag=etag if etag and len(etag) <= 200 else None)


async def run_sync(trigger: str = "scheduled", actor=None, request: Optional[Request] = None, transport=None) -> SyncCheck:
    """One check. TRIGGER: "scheduled", "startup" or "manual" (an admin's Check now, ACTOR). Never raises."""
    async with _RUN_LOCK:
        try:
            check = await _check(trigger, actor, request, transport)
        except _Stop as stop:
            check = SyncCheck(checked_at=utc_text(_now()), outcome=stop.outcome, message=stop.message, trigger=trigger)
        except Exception as e:  # noqa: BLE001 - a check never raises into the scheduler or the route
            check = SyncCheck(
                checked_at=utc_text(_now()),
                outcome=SyncOutcome.HTTP_ERROR,
                message=f"The check failed ({type(e).__name__}).",
                trigger=trigger,
            )
        await store.record_check(check)
    line = f"{LABEL}: {check.outcome.value}: {check.message}"
    (logger.warning if check.outcome in FAILED_OUTCOMES else logger.info)(line)
    return check


async def upload_release(raw: bytes, actor, request: Optional[Request] = None) -> SyncCheck:
    """An admin's upload of a bundle (air-gapped CoPilots): the same verification and ordering as a fetch. Never raises."""
    async with _RUN_LOCK:
        keys = load_trusted_keys()
        if not keys:
            check = SyncCheck(
                checked_at=utc_text(_now()),
                outcome=SyncOutcome.NOT_CONFIGURED,
                message="This CoPilot version trusts no SOCFortress release key yet: the file can't be verified.",
                trigger="upload",
            )
        else:
            try:
                stored = await store.read_state()
                check = await _accept(raw, keys, stored, "upload", "upload", actor, request, uploaded_by=getattr(actor, "username", None))
            except Exception as e:  # noqa: BLE001
                check = SyncCheck(
                    checked_at=utc_text(_now()),
                    outcome=SyncOutcome.STORAGE_ERROR,
                    message=f"The release couldn't be stored ({type(e).__name__}).",
                    trigger="upload",
                )
        await store.record_check(check)
    return check


async def get_status() -> SyncStatus:
    release = last = None
    try:
        release = await store.read_state()
        last = await store.read_last_check()
    except Exception as e:  # noqa: BLE001 - shown as no record
        logger.warning(f"{LABEL}: the records couldn't be read from MinIO ({type(e).__name__})")
    return SyncStatus(
        enabled=sync_enabled(),
        url=release_url(),
        trusted_key_ids=[key.key_id for key in load_trusted_keys()],
        running=check_running(),
        release=release,
        last_check=last,
    )
