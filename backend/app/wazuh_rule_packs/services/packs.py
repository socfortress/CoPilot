"""
The SOCFortress packs tab: the stored release against the Wazuh manager, dismissed updates, and a file's diff.

The stored bundle is verified again when it is read (cached per bundle hash, so once per process and release): MinIO
is no trust anchor. It is verified as of when it was stored, so a key that expires later doesn't make the release
this CoPilot already holds unreadable. The manager is read at most once a minute unless the admin refreshes.
"""

import asyncio
import difflib
import time
from typing import Optional
from typing import Tuple

from fastapi import HTTPException
from fastapi import Request
from loguru import logger

from app.audit.models.audit import AuditAction
from app.audit.models.audit import AuditResult
from app.audit.services.audit import record_audit_event
from app.connectors.wazuh_manager.services.ruleset_api import WazuhRulesetApi
from app.signed_release import parse_utc
from app.signed_release import utc_text
from app.wazuh_rule_packs.domain.bundle import BundleRefused
from app.wazuh_rule_packs.domain.bundle import VerifiedRelease
from app.wazuh_rule_packs.domain.bundle import verify_bundle
from app.wazuh_rule_packs.domain.classify import classify
from app.wazuh_rule_packs.domain.classify import classify_file
from app.wazuh_rule_packs.domain.classify import released_names
from app.wazuh_rule_packs.schema.packs import FileDiff
from app.wazuh_rule_packs.schema.packs import FileState
from app.wazuh_rule_packs.schema.packs import ManagerInfo
from app.wazuh_rule_packs.schema.packs import PackCounts
from app.wazuh_rule_packs.schema.packs import PacksOverview
from app.wazuh_rule_packs.schema.packs import StoredRelease
from app.wazuh_rule_packs.services import inventory
from app.wazuh_rule_packs.services import store
from app.wazuh_rule_packs.services.sync import _now
from app.wazuh_rule_packs.services.sync import load_trusted_keys

MANAGER_TTL_SECONDS = 60.0
MANAGER_DEADLINE_SECONDS = 120.0
MAX_DIFF_LINES = 4000

_verified: dict = {}  # bundle sha256 -> VerifiedRelease (the newest only)
_manager_cache: dict = {}  # "snapshot": (monotonic time, key, ManagerSnapshot)
_manager_lock = asyncio.Lock()


def manager_api():
    """The Wazuh manager every read and deploy of the packs goes through (tests give a fake)."""
    return WazuhRulesetApi()


async def stored_release() -> Tuple[Optional[StoredRelease], Optional[VerifiedRelease]]:
    """The stored release's record and its verified bundle; (None, None) when none is stored. Raises when MinIO fails
    or the stored bundle no longer verifies."""
    state = await store.read_state()
    if state is None:
        return None, None
    cached = _verified.get(state.bundle_sha256)
    if cached is not None:
        return state, cached
    raw = await store.read_bundle(state)
    if raw is None:
        raise BundleRefused("The stored release's bundle is missing from MinIO.")
    keys = load_trusted_keys()
    if not keys:
        raise BundleRefused("This CoPilot version trusts no SOCFortress release key.")
    release = verify_bundle(raw, keys, parse_utc(state.stored_at) or _now())
    if release.bundle_sha256 != state.bundle_sha256:
        raise BundleRefused("The stored bundle isn't the one its record names.")
    _verified.clear()
    _verified[state.bundle_sha256] = release
    return state, release


async def _snapshot(release: VerifiedRelease, refresh: bool):
    key = release.bundle_sha256
    async with _manager_lock:
        cached = _manager_cache.get("snapshot")
        if not refresh and cached and cached[1] == key and time.monotonic() - cached[0] < MANAGER_TTL_SECONDS:
            return cached[2], cached[3]
        async with asyncio.timeout(MANAGER_DEADLINE_SECONDS):
            snapshot = await inventory.read_manager(released_names(release.manifest), api=manager_api())
        read_at = utc_text(_now())
        _manager_cache["snapshot"] = (time.monotonic(), key, snapshot, read_at)
        return snapshot, read_at


def forget_manager_cache() -> None:
    _manager_cache.clear()


async def overview(refresh: bool = False) -> PacksOverview:
    try:
        state, release = await stored_release()
    except BundleRefused as e:
        raise HTTPException(status_code=409, detail=f"The stored release can't be used: {e.message} Check for a release again.")
    if release is None:
        return PacksOverview(manager=ManagerInfo(reachable=False, error="No release is stored yet."), counts=PackCounts())
    try:
        snapshot, read_at = await _snapshot(release, refresh)
    except (inventory.InventoryError, TimeoutError) as e:
        reason = "it didn't answer in time" if isinstance(e, TimeoutError) else str(e)
        logger.warning(f"Wazuh rule packs: the manager couldn't be read: {reason}")
        return PacksOverview(
            release=state,
            wazuh_tested=list(release.manifest.wazuh_tested),
            manager=ManagerInfo(reachable=False, error=f"The Wazuh manager couldn't be read: {reason}."),
            counts=PackCounts(packs=len(release.manifest.packs)),
        )
    ignored = {pack_id: entry["changed_in"] for pack_id, entry in (await store.read_ignored()).items()}
    result = classify(release.manifest, snapshot.inventory, ignored, state.previous_sequence)
    return PacksOverview(
        release=state,
        wazuh_tested=list(release.manifest.wazuh_tested),
        manager=ManagerInfo(reachable=True, version=snapshot.version, cluster_enabled=snapshot.cluster_enabled, read_at=read_at),
        counts=result.counts,
        packs=result.packs,
        retired=result.retired,
        local_files=result.local_files,
    )


async def _release_or_409() -> VerifiedRelease:
    try:
        _, release = await stored_release()
    except BundleRefused as e:
        raise HTTPException(status_code=409, detail=f"The stored release can't be used: {e.message}")
    if release is None:
        raise HTTPException(status_code=404, detail="No release is stored yet.")
    return release


async def set_ignored(pack_id: str, ignore: bool, actor, request: Optional[Request]) -> dict:
    """Dismiss a pack's update until the pack changes again (IGNORE), or show it again."""
    release = await _release_or_409()
    pack = release.pack(pack_id)
    if pack is None:
        raise HTTPException(status_code=404, detail="The stored release has no such pack.")
    ignored = await store.read_ignored()
    before = ignored.get(pack_id)
    if ignore:
        ignored[pack_id] = {"changed_in": pack.changed_in, "by": getattr(actor, "username", None), "at": utc_text(_now())}
    else:
        ignored.pop(pack_id, None)
    await store.write_ignored(ignored)
    await record_audit_event(
        action=AuditAction.WAZUH_RULES_PACK_IGNORE,
        actor_user_id=getattr(actor, "id", None),
        actor_username=getattr(actor, "username", None),
        entity_type="wazuh_rule_pack",
        entity_id=pack_id,
        result=AuditResult.SUCCESS,
        old_value={"ignored_changed_in": before.get("changed_in") if before else None},
        new_value={"ignored_changed_in": pack.changed_in if ignore else None},
        details="Update dismissed until the pack changes again" if ignore else "Update shown again",
        request=request,
    )
    return {"pack_id": pack_id, "ignored": ignore, "changed_in": pack.changed_in}


def _text(content: bytes) -> str:
    return content.decode("utf-8", errors="replace").replace("\r\n", "\n")


async def file_diff(pack_id: str, file_name: str) -> FileDiff:
    """The manager's copy of one of a pack's files against the release's (or the release's alone when it has none)."""
    release = await _release_or_409()
    pack = release.pack(pack_id)
    entry = release.file(file_name)
    if pack is None or entry is None or entry.pack != pack_id:
        raise HTTPException(status_code=404, detail="The stored release has no such file in that pack.")
    snapshot, _ = await _snapshot(release, refresh=False)
    status = classify_file(entry, snapshot.inventory)
    released = _text(release.files[entry.name])
    on_manager = status.installed_as or entry.name
    if status.state in (FileState.NEW, FileState.OWNED_ELSEWHERE):
        return FileDiff(name=entry.name, dir=entry.dir, state=status.state, release_content=released)
    state, content = await inventory.read_one(entry.dir, on_manager, api=manager_api())
    if state != "ok" or content is None:
        raise HTTPException(status_code=502, detail="The Wazuh manager's copy couldn't be read.")
    lines = list(
        difflib.unified_diff(
            _text(content).splitlines(keepends=True),
            released.splitlines(keepends=True),
            fromfile=f"manager/{entry.dir}/{on_manager}",
            tofile=f"release {release.sequence}/{entry.dir}/{entry.name}",
        ),
    )
    truncated = len(lines) > MAX_DIFF_LINES
    return FileDiff(
        name=entry.name,
        dir=entry.dir,
        state=status.state,
        installed_as=status.installed_as,
        diff="".join(lines[:MAX_DIFF_LINES]),
        truncated=truncated,
    )
